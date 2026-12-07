# AI assistance: this file was partly written with Claude.
"""Tests for friends: searching, sending, accepting and deleting requests, and keeping them private."""
from django.contrib.auth import get_user_model
from django.db import IntegrityError, transaction
from django.urls import reverse
from rest_framework.test import APITestCase

from social.models import FriendRequest

User = get_user_model()
LIST = reverse("friends:friend-list")
SEARCH = reverse("friends:friend-search")


class FriendTests(APITestCase):
    def setUp(self):
        self.aoife, self.brian, self.ciara = (User.objects.create_user(name) for name in ("aoife", "brian", "ciara"))
        self.client.force_login(self.aoife)

    def make_request(self, sender, receiver):
        return FriendRequest.objects.create(from_user=sender, to_user=receiver)

    def accept(self, friend_request):
        return self.client.post(reverse("friends:friend-accept", args=[friend_request.pk]))

    def delete(self, friend_request):
        return self.client.delete(reverse("friends:friend-detail", args=[friend_request.pk]))

    def relationship_with(self, username):
        return self.client.get(SEARCH, {"username": username}).json()["relationship"]

    def test_login_is_required_everywhere(self):
        friend_request = self.make_request(self.brian, self.aoife)
        self.client.logout()
        responses = [
            self.client.get(LIST), self.client.post(LIST, {"username": "brian"}),
            self.client.get(SEARCH, {"username": "brian"}), self.accept(friend_request), self.delete(friend_request),
        ]
        self.assertEqual([response.status_code for response in responses], [403] * 5)
        page = self.client.get(reverse("social:friends"))
        self.assertRedirects(page, f"{reverse('social:login')}?next=/accounts/friends/")

    def test_search_finds_one_person_by_whole_username(self):
        response = self.client.get(SEARCH, {"username": "Brian"})
        self.assertEqual(response.json(), {"id": None, "username": "brian", "relationship": "none"})
        self.assertEqual(self.client.get(SEARCH, {"username": "bri"}).status_code, 404)

    def test_unknown_or_missing_username(self):
        response = self.client.get(SEARCH, {"username": "nobody"})
        self.assertEqual(response.status_code, 404)
        self.assertEqual(response.json()["detail"], 'There is no user called "nobody".')
        self.assertEqual(self.client.post(LIST, {"username": "nobody"}).status_code, 404)
        for value in ("", "a\x00b"):
            self.assertEqual(self.client.get(SEARCH, {"username": value}).status_code, 400)

    def test_sender_and_receiver_see_different_options(self):
        self.assertEqual(self.client.post(LIST, {"username": "brian"}).status_code, 201)
        self.assertEqual(self.relationship_with("brian"), "sent")
        self.client.force_login(self.brian)
        self.assertEqual(self.relationship_with("aoife"), "received")
        self.assertEqual([person["username"] for person in self.client.get(LIST).json()["received"]], ["aoife"])

    def test_repeat_reverse_and_self_requests_are_rejected(self):
        self.make_request(self.aoife, self.brian)
        self.make_request(self.ciara, self.aoife)
        for username in ("brian", "ciara", "aoife"):
            with self.subTest(username=username):
                self.assertEqual(self.client.post(LIST, {"username": username}).status_code, 400)
        self.assertEqual(FriendRequest.objects.count(), 2)

    def test_database_refuses_a_second_request_for_a_pair_and_a_request_to_self(self):
        self.make_request(self.aoife, self.brian)
        for sender, receiver in ((self.brian, self.aoife), (self.ciara, self.ciara)):
            with self.subTest(sender=sender), self.assertRaises(IntegrityError), transaction.atomic():
                self.make_request(sender, receiver)

    def test_only_the_receiver_can_accept(self):
        friend_request = self.make_request(self.brian, self.aoife)
        for other in (self.brian, self.ciara):
            self.client.force_login(other)
            self.assertEqual(self.accept(friend_request).status_code, 404)
        self.client.force_login(self.aoife)
        self.assertEqual(self.accept(friend_request).status_code, 200)
        self.assertEqual(self.relationship_with("brian"), "friend")

    def test_rejecting_deletes_the_request_so_it_can_be_sent_again(self):
        self.assertEqual(self.delete(self.make_request(self.brian, self.aoife)).status_code, 204)
        self.assertFalse(FriendRequest.objects.exists())
        self.client.force_login(self.brian)
        self.assertEqual(self.client.post(LIST, {"username": "aoife"}).status_code, 201)

    def test_other_people_cannot_see_or_delete_a_request(self):
        friend_request = self.make_request(self.brian, self.ciara)
        self.assertEqual(self.client.get(LIST).json(), {"friends": [], "received": [], "sent": []})
        self.assertEqual(self.delete(friend_request).status_code, 404)
        self.assertTrue(FriendRequest.objects.exists())

    def test_deleting_an_account_deletes_its_requests_and_friends(self):
        self.make_request(self.aoife, self.brian)
        FriendRequest.objects.create(from_user=self.ciara, to_user=self.aoife, status="accepted")
        self.aoife.delete()
        self.assertFalse(FriendRequest.objects.exists())
