# AI assistance: this file was partly written with Claude.
"""Tests for user accounts: sign-up, login and logout, the failed-login limit, and deleting an account."""
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import TestCase, override_settings
from django.urls import reverse

from social import login_limit

User = get_user_model()
PASSWORD = "quiet-desk-by-the-window"


def logged_in_user_id(client):
    return client.session.get("_auth_user_id")


class SignUpTests(TestCase):
    url = reverse("social:signup")

    def sign_up(self, username="aoife", password1=PASSWORD, password2=PASSWORD):
        return self.client.post(self.url, {"username": username, "password1": password1, "password2": password2})

    def test_sign_up_creates_the_user_and_logs_them_in(self):
        response = self.sign_up()
        self.assertRedirects(response, reverse("spaces:home"))
        user = User.objects.get(username="aoife")
        self.assertEqual(logged_in_user_id(self.client), str(user.pk))
        self.assertEqual(user.email, "")
        self.assertFalse(user.is_staff)

    def test_duplicate_username_is_rejected_whatever_the_case(self):
        User.objects.create_user("aoife", password=PASSWORD)
        response = self.sign_up(username="Aoife")
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "A user with that username already exists.")
        self.assertEqual(User.objects.count(), 1)

    def test_weak_password_is_rejected(self):
        response = self.sign_up(password1="password", password2="password")
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "This password is too common.")
        self.assertFalse(User.objects.exists())


class LoginLogoutTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("aoife", password=PASSWORD)

    def test_correct_login_logs_in_and_returns_to_the_map(self):
        response = self.client.post(reverse("social:login"), {"username": "aoife", "password": PASSWORD})
        self.assertRedirects(response, reverse("spaces:home"))
        self.assertEqual(logged_in_user_id(self.client), str(self.user.pk))

    def test_ordinary_users_can_read_the_api_but_not_change_it(self):
        self.client.force_login(self.user)
        self.assertEqual(self.client.get(reverse("spaces:studyspace-list")).status_code, 200)
        response = self.client.post(reverse("spaces:studyspace-list"), {}, content_type="application/json")
        self.assertEqual(response.status_code, 403)


# Tests normally use a cache that stores nothing. The limit needs a real one.
@override_settings(CACHES={"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}})
class LoginLimitTests(TestCase):
    def setUp(self):
        cache.clear()
        self.user = User.objects.create_user("aoife", password=PASSWORD)
        User.objects.create_user("ciaran", password=PASSWORD)

    def attempt(self, username="aoife", password="wrong", ip_address="203.0.113.5"):
        return self.client.post(
            reverse("social:login"), {"username": username, "password": password}, REMOTE_ADDR=ip_address,
        )

    def fail(self, times, **kwargs):
        for _ in range(times):
            self.assertEqual(self.attempt(**kwargs).status_code, 200)

    def test_blocked_after_repeated_failures_even_with_the_right_password(self):
        self.fail(login_limit.MAX_FAILURES)
        response = self.attempt(password=PASSWORD)
        self.assertEqual(response.status_code, 429)
        self.assertContains(response, "Too many failed attempts", status_code=429)
        self.assertIsNone(logged_in_user_id(self.client))

    def test_the_owner_from_another_address_is_not_blocked(self):
        self.fail(login_limit.MAX_FAILURES)
        self.assertEqual(self.attempt(password=PASSWORD, ip_address="198.51.100.7").status_code, 302)


class DeleteAccountTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("aoife", password=PASSWORD)

    def test_visitors_are_sent_to_login(self):
        for response in (self.client.get(reverse("social:account")), self.client.post(reverse("social:delete"))):
            self.assertEqual(response.status_code, 302)
            self.assertTrue(response["Location"].startswith(reverse("social:login")))

    def test_wrong_password_keeps_the_account(self):
        self.client.force_login(self.user)
        response = self.client.post(reverse("social:delete"), {"password": "wrong"})
        self.assertEqual(response.status_code, 400)
        self.assertContains(response, "That password is not correct.", status_code=400)
        self.assertTrue(User.objects.filter(pk=self.user.pk).exists())

    def test_right_password_deletes_the_account_and_logs_out(self):
        self.client.force_login(self.user)
        response = self.client.post(reverse("social:delete"), {"password": PASSWORD})
        self.assertRedirects(response, reverse("spaces:home"))
        self.assertFalse(User.objects.filter(pk=self.user.pk).exists())
        self.assertIsNone(logged_in_user_id(self.client))

    def test_staff_cannot_delete_themselves_here(self):
        admin = User.objects.create_superuser("admin", password=PASSWORD)
        self.client.force_login(admin)
        self.assertNotContains(self.client.get(reverse("social:account")), f'action="{reverse("social:delete")}"')
        response = self.client.post(reverse("social:delete"), {"password": PASSWORD})
        self.assertEqual(response.status_code, 403)
        self.assertTrue(User.objects.filter(pk=admin.pk).exists())


class NavigationTests(TestCase):
    """The way into study sessions is on the map page for everyone, and the page itself needs an account."""

    sessions_url = reverse("social:sessions")

    def test_the_map_links_to_study_sessions_when_logged_out(self):
        response = self.client.get(reverse("spaces:home"))
        # The header button, the card above the results and the phone tab.
        self.assertContains(response, f'href="{self.sessions_url}"', count=3)
        self.assertContains(response, "Log in")

    def test_visitors_are_sent_to_login_and_then_back(self):
        response = self.client.get(self.sessions_url)
        self.assertRedirects(response, f"{reverse('social:login')}?next={self.sessions_url}")

    def test_logged_in_users_see_the_sessions_page_and_their_account_link(self):
        user = User.objects.create_user("aoife", password=PASSWORD)
        self.client.force_login(user)
        self.assertEqual(self.client.get(self.sessions_url).status_code, 200)
        response = self.client.get(reverse("spaces:home"))
        self.assertContains(response, "Your account, aoife")
        self.assertNotContains(response, f'href="{reverse("social:login")}"')
