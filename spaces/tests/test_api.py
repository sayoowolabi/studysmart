"""REST API tests use fictional records and a separate PostGIS test database."""
from unittest import mock

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.contrib.gis.geos import Point
from django.core.cache import cache
from django.test import override_settings
from django.urls import reverse
from rest_framework.test import APIClient, APITestCase
from rest_framework.throttling import SimpleRateThrottle

from spaces.models import FACILITY_FIELDS, StudySpace

LIST_URL = reverse("spaces:studyspace-list")


def detail_url(space):
    return reverse("spaces:studyspace-detail", args=[space.pk])


def make_space(**overrides):
    values = {
        "name": "Fictional Test Space", "space_type": "cafe",
        "location": Point(-6.26, 53.35, srid=4326),
    }
    values.update(overrides)
    return StudySpace.objects.create(**values)


def make_imported_cafe():
    return make_space(
        name="Fictional Imported Cafe", source_dataset="osm-cafes",
        source_id="node/1", source_kind="osm",
    )


def valid_payload(**overrides):
    payload = {
        "name": "Fictional New Library", "space_type": "library",
        "latitude": 53.34, "longitude": -6.27,
    }
    payload.update(overrides)
    return payload


class APITestBase(APITestCase):
    def login_with_permissions(self, *codenames):
        user = get_user_model().objects.create_user(username="fixture-editor")
        user.user_permissions.set(Permission.objects.filter(codename__in=codenames))
        self.client.force_login(user)
        return user

    def login_as_editor(self):
        return self.login_with_permissions(
            "add_studyspace", "change_studyspace", "delete_studyspace",
        )


class ReadTests(APITestBase):
    def test_anonymous_list_detail_and_missing_record(self):
        space = make_space()
        response = self.client.get(LIST_URL)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["count"], 1)
        self.assertEqual(self.client.get(detail_url(space)).status_code, 200)
        missing = reverse("spaces:studyspace-detail", args=[999999])
        self.assertEqual(self.client.get(missing).status_code, 404)

    def test_coordinates_are_latitude_longitude_not_swapped(self):
        data = self.client.get(detail_url(make_space())).data
        self.assertAlmostEqual(data["latitude"], 53.35)
        self.assertAlmostEqual(data["longitude"], -6.26)

    def test_unknown_facilities_are_returned_as_null(self):
        data = self.client.get(detail_url(make_space())).data
        for field in FACILITY_FIELDS:
            self.assertIsNone(data[field])


class FilterTests(APITestBase):
    def setUp(self):
        make_space(name="Seated Cafe", indoor_seating=True)
        make_space(name="Standing Cafe", indoor_seating=False)
        make_space(name="Unknown Cafe", indoor_seating=None)
        make_space(name="Seated Library", space_type="library", indoor_seating=True)

    def list_names(self, query):
        response = self.client.get(LIST_URL + query)
        self.assertEqual(response.status_code, 200, response.data)
        return sorted(item["name"] for item in response.data["results"])

    def test_confirmed_indoor_seating_excludes_false_and_unknown(self):
        self.assertEqual(self.list_names("?type=cafe&indoor_seating=true"), ["Seated Cafe"])

    def test_invalid_filter_values_are_rejected(self):
        for query in ("?type=university", "?indoor_seating=maybe", "?facilities_apply_to=pub"):
            with self.subTest(query=query):
                self.assertEqual(self.client.get(LIST_URL + query).status_code, 400)


class PermissionTests(APITestBase):
    def test_session_writes_require_csrf_token(self):
        client = APIClient(enforce_csrf_checks=True)
        client.force_login(self.login_as_editor())
        self.assertEqual(client.post(LIST_URL, valid_payload(), format="json").status_code, 403)
        self.assertFalse(StudySpace.objects.exists())

    def test_each_operation_needs_its_own_model_permission(self):
        self.login_with_permissions("add_studyspace")
        response = self.client.post(LIST_URL, valid_payload(), format="json")
        self.assertEqual(response.status_code, 201, response.data)
        space = StudySpace.objects.get(pk=response.data["id"])
        self.assertEqual(self.client.patch(detail_url(space), {"name": "X"}, format="json").status_code, 403)
        self.assertEqual(self.client.delete(detail_url(space)).status_code, 403)
        space.refresh_from_db()
        self.assertEqual(space.name, "Fictional New Library")

    def test_no_api_endpoint_accepts_anonymous_writes(self):
        space = make_space()
        urls = [
            LIST_URL, detail_url(space),
            reverse("spaces:studyspace-nearby"), reverse("spaces:studyspace-nearest"),
            reverse("spaces:area-list"), reverse("spaces:area-coverage"),
        ]
        for url in urls:
            for method in ("post", "put", "patch", "delete"):
                with self.subTest(url=url, method=method):
                    response = getattr(self.client, method)(url, valid_payload(), format="json")
                    # 403 means login is required. 405 means the endpoint is read-only.
                    self.assertIn(response.status_code, (403, 405))
        self.assertEqual(list(StudySpace.objects.values_list("name", flat=True)), ["Fictional Test Space"])


class WriteTests(APITestBase):
    def setUp(self):
        self.login_as_editor()

    def test_valid_create_is_a_manual_record(self):
        response = self.client.post(LIST_URL, valid_payload(), format="json")
        self.assertEqual(response.status_code, 201, response.data)
        space = StudySpace.objects.get(pk=response.data["id"])
        self.assertEqual((space.location.x, space.location.y), (-6.27, 53.34))
        self.assertEqual(space.source_kind, "manual")

    def test_missing_required_fields(self):
        response = self.client.post(LIST_URL, {}, format="json")
        self.assertEqual(response.status_code, 400)
        for field in ("name", "space_type", "latitude", "longitude"):
            self.assertIn(field, response.data)

    def test_invalid_coordinates_are_rejected(self):
        for overrides in (
            {"latitude": 91}, {"longitude": -180.5}, {"longitude": "west"},
            {"latitude": "NaN"}, {"longitude": "Infinity"},
        ):
            with self.subTest(overrides=overrides):
                response = self.client.post(LIST_URL, valid_payload(**overrides), format="json")
                self.assertEqual(response.status_code, 400)
        self.assertFalse(StudySpace.objects.exists())

    def test_read_only_provenance_fields_cannot_be_spoofed(self):
        # Claiming to be an imported OSM record would make the record undeletable.
        response = self.client.post(LIST_URL, valid_payload(
            source_kind="osm", source_dataset="osm-cafes", source_id="node/1",
            facility_import_locked=True, facility_verified_at="2020-01-01T00:00:00Z",
            imported_at="2020-01-01T00:00:00Z",
        ), format="json")
        self.assertEqual(response.status_code, 201, response.data)
        space = StudySpace.objects.get()
        self.assertEqual((space.source_kind, space.source_dataset), ("manual", "manual"))
        self.assertNotEqual(space.source_id, "node/1")
        self.assertFalse(space.facility_import_locked)
        self.assertIsNone(space.facility_verified_at)
        self.assertIsNone(space.imported_at)
        self.assertEqual(self.client.delete(detail_url(space)).status_code, 204)

    def test_delete_manual_record_but_not_imported_record(self):
        manual, imported = make_space(), make_imported_cafe()
        self.assertEqual(self.client.delete(detail_url(manual)).status_code, 204)
        self.assertEqual(self.client.delete(detail_url(imported)).status_code, 409)
        self.assertEqual(list(StudySpace.objects.all()), [imported])


class UpdateTests(APITestBase):
    def setUp(self):
        self.login_as_editor()
        self.space = make_space()

    def test_patch_updates_manual_record_and_keeps_the_other_coordinate(self):
        response = self.client.patch(
            detail_url(self.space), {"name": "Renamed Space", "latitude": 53.36}, format="json",
        )
        self.assertEqual(response.status_code, 200, response.data)
        self.space.refresh_from_db()
        self.assertEqual(self.space.name, "Renamed Space")
        self.assertEqual((self.space.location.x, self.space.location.y), (-6.26, 53.36))


class PaginationTests(APITestBase):
    def setUp(self):
        for name in ("Fictional A", "Fictional B", "Fictional C"):
            make_space(name=name)

    def test_list_is_paginated_in_name_order(self):
        first = self.client.get(LIST_URL + "?page_size=2").data
        self.assertEqual(first["count"], 3)
        self.assertEqual([item["name"] for item in first["results"]], ["Fictional A", "Fictional B"])
        self.assertIsNone(first["previous"])
        second = self.client.get(first["next"]).data
        self.assertEqual([item["name"] for item in second["results"]], ["Fictional C"])
        self.assertIsNone(second["next"])


# Tests normally run with a dummy cache, which never throttles. These tests use a real memory cache.
@override_settings(CACHES={"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}})
class ThrottleTests(APITestBase):
    def setUp(self):
        cache.clear()
        self.rates = mock.patch.dict(SimpleRateThrottle.THROTTLE_RATES, {"anon": "2/min", "write": "1/min"})
        self.rates.start()
        self.addCleanup(self.rates.stop)

    def test_anonymous_requests_over_the_limit_get_429(self):
        for _ in range(2):
            self.assertEqual(self.client.get(LIST_URL).status_code, 200)
        response = self.client.get(LIST_URL)
        self.assertEqual(response.status_code, 429)
        self.assertIn("detail", response.data)
        self.assertIn("Retry-After", response.headers)
