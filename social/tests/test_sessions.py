# AI assistance: this file was partly written with Claude.
"""Tests for study sessions: the fairest place, who can see what, and expiry."""
from datetime import timedelta
from io import StringIO

from django.contrib.auth import get_user_model
from django.contrib.gis.geos import Point
from django.core.management import call_command
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APITestCase

from social.models import FriendRequest, SessionMember, StudySession
from spaces.models import StudySpace

User = get_user_model()
LIST = reverse("sessions:session-list")
LAT = 53.35
WEST, EAST = -6.27, -6.25  # About 1.3 km apart. The middle is -6.26.


class SessionTests(APITestCase):
    def setUp(self):
        self.aoife, self.brian, self.ciara = (User.objects.create_user(name) for name in ("aoife", "brian", "ciara"))
        FriendRequest.objects.create(from_user=self.brian, to_user=self.aoife, status="accepted")
        self.session = StudySession.objects.create(host=self.aoife)
        for user in (self.aoife, self.brian):
            SessionMember.objects.create(session=self.session, user=user)
        self.client.force_login(self.aoife)

    def space(self, name, lng, lat=LAT, **values):
        return StudySpace.objects.create(name=name, space_type="library", location=Point(lng, lat, srid=4326), **values)

    def url(self, name="detail"):
        return reverse(f"sessions:session-{name}", args=[self.session.pk])

    def share(self, user, lng, lat=LAT, **values):
        self.client.force_login(user)
        return self.client.post(self.url("location"), {"lat": lat, "lng": lng, **values}, format="json")

    def share_both(self, **values):
        self.share(self.aoife, WEST, **values)
        return self.share(self.brian, EAST, **values).json()

    def test_fairest_space_has_the_shortest_longest_trip(self):
        self.space("Beside Aoife", WEST)
        self.space("Middle", -6.26)
        data = self.share_both()
        self.assertEqual((data["state"], data["suggested_space"]["name"]), ("suggested", "Middle"))
        me = next(person for person in data["members"] if person["is_you"])
        # 0.01 degrees of longitude at 53.35 N is about 666 m, a 9 minute walk.
        self.assertAlmostEqual(me["distance_m"], 666, delta=3)
        self.assertEqual(me["walking_minutes"], 9)
        self.assertEqual(me["line"]["coordinates"], [[EAST, LAT], [-6.26, LAT]])

    def test_one_person_sharing_gets_no_suggestion(self):
        self.space("Middle", -6.26)
        data = self.share(self.aoife, WEST).json()
        self.assertEqual((data["state"], data["suggested_space"]), ("waiting", None))

    def test_a_tie_goes_to_the_lower_id(self):
        first = self.space("Z first", -6.26)
        self.space("A second", -6.26)
        self.assertEqual(self.share_both()["suggested_space"]["id"], first.pk)

    def test_a_tie_goes_to_the_smaller_total_before_the_lower_id(self):
        # Both people stand together, and a third stands so far away that their trip is the longest to either space.
        SessionMember.objects.create(session=self.session, user=self.ciara, location=Point(-6.23, LAT, srid=4326))
        # Mirror images north and south of Ciara's line, so Ciara's trip ties. Aoife and Brian are to the south.
        self.space("North", -6.26, LAT + 0.002)
        south = self.space("South", -6.26, LAT - 0.002)
        self.share(self.aoife, -6.26, LAT - 0.004)
        data = self.share(self.brian, -6.26, LAT - 0.004).json()
        self.assertEqual(data["suggested_space"]["id"], south.pk)

    def test_search_widens_to_5_km_and_then_gives_up(self):
        far = self.space("About 4 km north", -6.26, LAT + 0.036)
        self.assertEqual(self.share_both()["suggested_space"]["id"], far.pk)
        far.location = Point(-6.26, LAT + 0.09, srid=4326)  # About 10 km.
        far.save()
        data = self.share_both()
        self.assertEqual((data["state"], data["suggested_space"]), ("no_space_found", None))

    def test_open_now_leaves_out_a_space_known_to_be_closed(self):
        self.space("Closed", -6.26, opening_hours="off", hours_known=True)
        # Set directly, so the result does not depend on the time the test runs.
        StudySpace.objects.update(hours_known=True)
        unknown = self.space("Hours unknown", -6.262)
        StudySession.objects.update(open_now=True)
        self.assertEqual(self.share_both()["suggested_space"]["id"], unknown.pk)

    def test_exact_location_is_hidden_unless_its_owner_shows_it(self):
        self.space("Middle", -6.26)
        for show in (False, True):
            with self.subTest(show_exact=show):
                self.share(self.aoife, WEST, show_exact=show)
                data = self.share(self.brian, EAST).json()
                aoife = next(person for person in data["members"] if not person["is_you"])
                self.assertTrue(aoife["has_shared"])
                for field in ("location", "distance_m", "line"):
                    self.assertEqual(aoife[field] is not None, show)

    def test_taking_a_location_back_removes_it_and_the_suggestion(self):
        self.space("Middle", -6.26)
        self.share_both()
        data = self.client.delete(self.url("location")).json()
        self.assertEqual((data["state"], data["suggested_space"]), ("waiting", None))
        self.assertIsNone(SessionMember.objects.get(user=self.brian).location)

    def test_invalid_locations_are_refused(self):
        for body in ({}, {"lat": 91, "lng": 0}, {"lat": 53, "lng": 181}, {"lat": "NaN", "lng": 0}):
            with self.subTest(body=body):
                self.assertEqual(self.client.post(self.url("location"), body, format="json").status_code, 400)
        self.assertFalse(SessionMember.objects.filter(location__isnull=False).exists())

    def test_only_accepted_friends_can_be_invited(self):
        FriendRequest.objects.create(from_user=self.aoife, to_user=self.ciara)  # Only pending.
        for names in (["ciara"], ["nobody"], ["aoife"], ["brian", "ciara"], []):
            with self.subTest(names=names):
                self.assertEqual(self.client.post(LIST, {"usernames": names}, format="json").status_code, 400)
        response = self.client.post(LIST, {"usernames": ["Brian"]}, format="json")
        self.assertEqual(response.status_code, 201)
        self.assertEqual([person["username"] for person in response.json()["members"]], ["aoife", "brian"])

    def test_outsiders_and_visitors_get_403(self):
        self.client.force_login(self.ciara)
        self.assertEqual(self.client.get(LIST).json(), [])
        for login in (True, False):
            if not login:
                self.client.logout()
                self.assertEqual(self.client.get(LIST).status_code, 403)
            self.assertEqual(self.client.get(self.url()).status_code, 403)
            response = self.client.post(self.url("location"), {"lat": LAT, "lng": WEST}, format="json")
            self.assertEqual(response.status_code, 403)

    def test_expired_sessions_are_hidden_and_then_deleted_with_their_locations(self):
        kept = StudySession.objects.create(host=self.aoife)
        self.share(self.aoife, WEST)
        StudySession.objects.filter(pk=self.session.pk).update(expires_at=timezone.now() - timedelta(seconds=1))
        self.assertEqual(self.client.get(self.url()).status_code, 404)
        self.assertEqual(self.share(self.aoife, WEST).status_code, 404)
        call_command("clear_expired_sessions", verbosity=0, stdout=StringIO())
        self.assertEqual(list(StudySession.objects.all()), [kept])
        self.assertFalse(SessionMember.objects.exists())


class SessionPageTests(APITestCase):
    """The session pages are shells. The API decides what each person may see."""

    def setUp(self):
        self.aoife = User.objects.create_user("aoife")
        self.session = StudySession.objects.create(host=self.aoife)
        SessionMember.objects.create(session=self.session, user=self.aoife)
        self.page = reverse("social:session", args=[self.session.pk])

    def test_the_session_page_needs_a_login(self):
        self.assertRedirects(self.client.get(self.page), f"{reverse('social:login')}?next={self.page}")

    def test_the_page_points_its_script_at_this_session(self):
        self.client.force_login(self.aoife)
        response = self.client.get(self.page)
        self.assertContains(response, f'data-session-url="{reverse("sessions:session-detail", args=[self.session.pk])}"')
        self.assertContains(response, 'id="show-exact"')
        self.assertNotContains(response, 'id="show-exact" checked')  # Exact spot starts switched off.

    def test_a_missing_session_still_gets_the_page_and_its_api_answers_404(self):
        self.client.force_login(self.aoife)
        self.assertEqual(self.client.get(reverse("social:session", args=[999999])).status_code, 200)
        self.assertEqual(self.client.get(reverse("sessions:session-detail", args=[999999])).status_code, 404)
