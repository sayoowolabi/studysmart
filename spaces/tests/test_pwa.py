"""Tests for the Progressive Web App: what the service worker never handles, and the cached files."""
from django.contrib.staticfiles import finders
from django.test import SimpleTestCase, override_settings

from spaces import pwa


@override_settings(ALLOWED_HOSTS=["testserver"])
class ServiceWorkerTests(SimpleTestCase):
    def setUp(self):
        self.response = self.client.get("/sw.js")
        self.script = self.response.content.decode()

    def test_api_admin_and_account_pages_are_never_cached(self):
        self.assertIn('const NEVER_HANDLED = ["/api/", "/admin/", "/accounts/"];', self.script)
        # Only same-site GET requests are handled. Map tiles and form posts go straight to the network.
        self.assertIn('request.method !== "GET" || url.origin !== self.location.origin', self.script)

    def test_install_skips_the_browser_cache(self):
        # Otherwise a new version could store last week's copy of a file from the browser's HTTP cache.
        self.assertIn('new Request(url, {cache: "reload"})', self.script)


class AppShellTests(SimpleTestCase):
    def test_every_shell_file_exists(self):
        # One missing file would make the service worker's install fail.
        for name in pwa.SHELL_STATIC_FILES:
            self.assertIsNotNone(finders.find(name), name)
