"""
Live sync tests. Every API answer is faked by replacing spaces.importers.http._open,
so no test reaches the internet. The fake answers reuse the fictional fixture files.
"""
import hashlib
import io
import json
import shutil
import tempfile
from io import StringIO
from pathlib import Path
from unittest import mock

from django.contrib.auth.models import Permission, User
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import Client, TestCase, override_settings
from django.urls import reverse

from spaces.importers import http
from spaces.models import StudySpace, SyncRun

FIXTURES = Path(__file__).parent / "fixtures"
CKAN_API = "https://ckan.example.org/api/3/action/package_show"
WFS_URL = "https://wfs.example.org/geoserver/wfs"
LIBRARY_CSV = "https://ckan.example.org/download/dublin-city-libraries.csv"
OVERPASS = ["https://overpass-one.example.org/api/interpreter", "https://overpass-two.example.org/api/interpreter"]
QUERY = "[out:json];nwr[amenity=cafe];out center;"
LIBRARY_QUERY = "[out:json];nwr[amenity=library];out center;"


def ckan_answer(package, licence="Creative Commons Attribution", formats=("CSV",)):
    """A CKAN package_show answer listing one file per format."""
    resources = [{"format": name, "url": f"https://ckan.example.org/download/{package}.{name.lower()}"} for name in formats]
    return json.dumps({"success": True, "result": {"license_title": licence, "resources": resources}}).encode()


class FakeNetwork:
    """
    Answers requests by URL prefix. An answer is bytes, an exception to raise, or a list of
    those used one per request. Every request is recorded so tests can check what was asked.
    """
    def __init__(self, routes):
        self.routes = routes
        self.requests = []

    def __call__(self, request):
        self.requests.append(request)
        for prefix, answer in self.routes.items():
            if request.full_url.startswith(prefix):
                if isinstance(answer, dict):  # Answers chosen by a word in the POSTed query.
                    answer = next(value for word, value in answer.items() if word.encode() in (request.data or b""))
                if isinstance(answer, list):
                    answer = answer.pop(0)
                if isinstance(answer, Exception):
                    raise answer
                return io.BytesIO(answer)
        raise AssertionError(f"Unexpected request to {request.full_url}")


class LiveSyncTestCase(TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        for path in FIXTURES.iterdir():
            shutil.copyfile(path, self.root / path.name)
        common = {"source_url": "https://example.org/synthetic-fixture", "licence": "Synthetic test data",
                  "retrieved_at": "2026-01-01T00:00:00Z", "source_srid": 4326}
        live_ckan = {"ckan_api": CKAN_API, "licence_must_contain": "Creative Commons Attribution"}
        entries = {
            "dcc-administrative-areas": {"file": "areas.geojson", "identity_map": "area-identities.json", **common,
                                         "live": {**live_ckan, "package": "administrative-areas-dcc",
                                                  "wfs_url": WFS_URL, "layer": "sd:areas"}},
            "dcc-libraries": {"file": "libraries.csv", "identity_map": "library-identities.json", **common,
                              "live": {**live_ckan, "package": "dublin-city-libraries", "format": "CSV"}},
            "osm-cafes": {"file": "cafes.json", "query": QUERY, **common, "live": {"endpoints": OVERPASS}},
            "osm-library-hours": {"file": "osm-libraries.json", "query": LIBRARY_QUERY, **common,
                                  "live": {"endpoints": OVERPASS}},
        }
        for entry in entries.values():
            entry["sha256"] = hashlib.sha256((self.root / entry["file"]).read_bytes()).hexdigest()
        self.manifest = self.root / "manifest.json"
        self.manifest.write_text(json.dumps(entries), encoding="utf-8")

        self.network = FakeNetwork({
            f"{CKAN_API}?id=administrative-areas-dcc": ckan_answer("administrative-areas-dcc"),
            f"{CKAN_API}?id=dublin-city-libraries": ckan_answer("dublin-city-libraries"),
            WFS_URL: self.fixture("areas.geojson"),
            LIBRARY_CSV: self.fixture("libraries.csv"),
            OVERPASS[0]: {"library": self.fixture("osm-libraries.json"), "cafe": self.fixture("cafes.json")},
        })
        patcher = mock.patch.object(http, "_open", self.network)
        patcher.start()
        self.addCleanup(patcher.stop)
        sleep = mock.patch.object(http.time, "sleep")  # Retries happen at once in tests.
        self.sleep = sleep.start()
        self.addCleanup(sleep.stop)

    def fixture(self, name):
        return (self.root / name).read_bytes()

    def run_command(self, name, **options):
        output, errors = StringIO(), StringIO()
        call_command(name, manifest=str(self.manifest), stdout=output, stderr=errors, **options)
        return output.getvalue(), errors.getvalue()

    def latest_run(self, dataset):
        return SyncRun.objects.filter(dataset=dataset).first()


class LiveImportTests(LiveSyncTestCase):
    def test_a_second_live_run_reports_every_record_unchanged(self):
        self.run_command("import_administrative_areas")
        self.run_command("import_libraries")
        first_fetch = {space.pk: space.source_retrieved_at for space in StudySpace.objects.all()}
        output, _ = self.run_command("import_libraries")
        counts = self.latest_run("dcc-libraries").counts
        self.assertEqual((counts.get("created", 0), counts.get("updated", 0)), (0, 0))
        self.assertEqual(counts["unchanged"], len(first_fetch))
        self.assertIn("created=0, updated=0", output)
        # Nothing changed, so each record still shows when its current values were fetched.
        self.assertEqual({space.pk: space.source_retrieved_at for space in StudySpace.objects.all()}, first_fetch)

    def test_a_changed_licence_stops_the_sync_and_keeps_the_old_data(self):
        self.run_command("import_administrative_areas")
        self.run_command("import_libraries")
        stored = StudySpace.objects.count()
        self.network.routes[f"{CKAN_API}?id=dublin-city-libraries"] = ckan_answer("dublin-city-libraries", licence="All rights reserved")
        with self.assertRaisesMessage(CommandError, "Review it before syncing again"):
            self.run_command("import_libraries")
        self.assertEqual(StudySpace.objects.count(), stored)
        run = self.latest_run("dcc-libraries")
        self.assertEqual(run.status, "failed")
        self.assertIn("All rights reserved", run.error)

    def test_incomplete_overpass_answers_are_rejected_and_old_cafes_kept(self):
        self.run_command("import_administrative_areas")
        self.run_command("import_cafes")
        stored = StudySpace.objects.filter(source_dataset="osm-cafes").count()
        incomplete = json.dumps({"elements": [], "remark": "runtime error: Query timed out"}).encode()
        self.network.routes[OVERPASS[0]] = incomplete
        self.network.routes[OVERPASS[1]] = incomplete
        with self.assertRaisesMessage(CommandError, "No Overpass server gave a complete answer"):
            self.run_command("import_cafes")
        self.assertEqual(StudySpace.objects.filter(source_dataset="osm-cafes").count(), stored)
        self.assertIn("Query timed out", self.latest_run("osm-cafes").error)


class NetworkGuardTests(TestCase):
    def test_tests_cannot_reach_the_internet_by_accident(self):
        with self.assertRaisesMessage(http.FetchError, "Tests must not use the network"):
            http.fetch("https://example.org/")


@override_settings(ALLOWED_HOSTS=["testserver"])
class SyncAdminTests(TestCase):
    def setUp(self):
        self.superuser = User.objects.create_superuser("admin", password="test-pass-123")
        self.staff = User.objects.create_user("staff", password="test-pass-123", is_staff=True)
        self.staff.user_permissions.add(Permission.objects.get(codename="view_syncrun"))
        self.list_url = reverse("admin:spaces_syncrun_changelist")
        self.refresh_url = reverse("admin:spaces_syncrun_refresh")

    def test_refresh_needs_a_superuser_a_post_and_a_csrf_token(self):
        with mock.patch("spaces.admin.start_background_sync") as start:
            self.assertEqual(self.client.post(self.refresh_url).status_code, 302)  # Not logged in, so to the login page.
            self.client.force_login(self.staff)
            self.assertEqual(self.client.post(self.refresh_url).status_code, 403)
            self.client.force_login(self.superuser)
            self.assertEqual(self.client.get(self.refresh_url).status_code, 405)
            csrf_client = Client(enforce_csrf_checks=True)
            csrf_client.force_login(self.superuser)
            self.assertEqual(csrf_client.post(self.refresh_url).status_code, 403)
        start.assert_not_called()
