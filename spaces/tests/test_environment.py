import os
import subprocess
import sys
from pathlib import Path

from django.contrib.staticfiles import finders
from django.db import connection
from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import reverse


@override_settings(ALLOWED_HOSTS=["testserver"])
class HomePageTests(TestCase):  # The page counts confirmed facilities, so it needs the database.
    def test_home_page(self):
        response = self.client.get(reverse("spaces:home"))
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "spaces/home.html")
        self.assertContains(response, "StudySmart")

    def test_scripts_never_insert_api_data_as_html(self):
        for name in ("api", "areas", "map", "markers", "results", "search", "status"):
            script = Path(finders.find(f"spaces/js/{name}.js")).read_text(encoding="utf-8")
            for unsafe in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write"):
                self.assertNotIn(unsafe, script, f"{name}.js uses {unsafe}")

    def test_security_headers_on_pages_and_api(self):
        # SecurityMiddleware sends nosniff, Referrer-Policy and Cross-Origin-Opener-Policy (Django defaults).
        # XFrameOptionsMiddleware sends DENY, so other sites cannot frame the map or the API.
        expected = {
            "X-Frame-Options": "DENY",
            "X-Content-Type-Options": "nosniff",
            "Referrer-Policy": "same-origin",
            "Cross-Origin-Opener-Policy": "same-origin",
        }
        for url in (reverse("spaces:home"), reverse("spaces:studyspace-list")):
            response = self.client.get(url)
            for header, value in expected.items():
                with self.subTest(url=url, header=header):
                    self.assertEqual(response.headers.get(header), value)


class DatabaseConnectionTests(TestCase):
    def test_postgis_is_available(self):
        with connection.cursor() as cursor:
            cursor.execute("SELECT current_database(), PostGIS_Version()")
            database_name, postgis_version = cursor.fetchone()
        self.assertEqual(database_name, connection.settings_dict["NAME"])
        self.assertTrue(postgis_version)


class SettingsEnvironmentTests(SimpleTestCase):
    def load_settings(self, setting="DEBUG", **overrides):
        """Imports the settings in a fresh process with the given environment and prints one setting."""
        environment = os.environ.copy()
        environment.pop("DJANGO_DEBUG", None)
        for name, value in overrides.items():
            if value is None:
                environment.pop(name, None)
            else:
                environment[name] = value
        return subprocess.run(
            [sys.executable, "-c", f"from studysmart.settings import {setting}; print({setting})"],
            env=environment,
            capture_output=True,
            text=True,
            check=False,
        )

    def test_https_hardening_clears_every_deployment_warning(self):
        environment = {**os.environ, "DJANGO_DEBUG": "False", "DJANGO_HTTPS": "True"}
        result = subprocess.run(
            [sys.executable, "manage.py", "check", "--deploy", "--fail-level", "WARNING"],
            env=environment, capture_output=True, text=True, check=False,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("no issues", result.stdout)

    def test_debug_defaults_to_false(self):
        result = self.load_settings()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), "False")
