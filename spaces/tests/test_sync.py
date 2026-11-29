"""
Live sync tests. Every API answer is faked by replacing spaces.importers.http._open,
so no test reaches the internet. The fake answers reuse the fictional fixture files.
"""
import hashlib
import io
import json
import shutil
import tempfile
import urllib.error
from datetime import timedelta
from io import StringIO
from pathlib import Path
from unittest import mock

from django.contrib.auth.models import Permission, User
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import connections
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from spaces.importers import http
from spaces.management.commands.sync_sources import SYNC_LOCK_ID
from spaces.models import AdministrativeArea, StudySpace, SyncRun
from spaces.sync import run_sync, start_background_sync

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

    def urls(self, prefix=""):
        return [request.full_url for request in self.requests if request.full_url.startswith(prefix)]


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
    def test_libraries_come_from_the_csv_that_ckan_lists(self):
        self.run_command("import_administrative_areas")
        before = timezone.now()
        self.run_command("import_libraries")
        libraries = StudySpace.objects.filter(source_dataset="dcc-libraries")
        self.assertTrue(libraries.exists())
        self.assertTrue(all(space.source_url == LIBRARY_CSV for space in libraries))
        self.assertTrue(all(space.source_retrieved_at >= before for space in libraries))
        # CKAN is asked first, then the file it lists is downloaded.
        self.assertEqual(self.network.urls()[-2:], [f"{CKAN_API}?id=dublin-city-libraries", LIBRARY_CSV])
        run = self.latest_run("dcc-libraries")
        self.assertEqual((run.mode, run.status, run.source_url), ("live", "succeeded", LIBRARY_CSV))
        self.assertEqual(run.counts["created"], libraries.count())
        self.assertEqual(run.content_sha256, hashlib.sha256(self.fixture("libraries.csv")).hexdigest())
        self.assertIsNotNone(run.finished_at)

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

    def test_a_newer_openstreetmap_timestamp_alone_does_not_change_cafes(self):
        # Every Overpass answer carries a new timestamp. Found in the first real live run,
        # where it made all 629 cafés look updated on the second sync.
        self.run_command("import_administrative_areas")
        first = json.loads(self.fixture("cafes.json"))
        first["osm3s"] = {"timestamp_osm_base": "2026-11-28T20:00:00Z"}
        second = {**first, "osm3s": {"timestamp_osm_base": "2026-11-29T03:00:00Z"}}
        self.network.routes[OVERPASS[0]] = [json.dumps(first).encode(), json.dumps(second).encode()]
        self.run_command("import_cafes")
        output, _ = self.run_command("import_cafes")
        counts = self.latest_run("osm-cafes").counts
        self.assertEqual((counts.get("created", 0), counts.get("updated", 0)), (0, 0))
        self.assertEqual(counts["unchanged"], StudySpace.objects.filter(source_dataset="osm-cafes").count())
        self.assertIn("OpenStreetMap data as of 2026-11-29T03:00:00Z", output)

    def test_areas_come_from_a_wfs_getfeature_request(self):
        self.run_command("import_administrative_areas")
        url = self.network.urls(WFS_URL)[0]
        for part in ("service=WFS", "request=GetFeature", "typeNames=sd%3Aareas", "outputFormat=application%2Fjson"):
            self.assertIn(part, url)
        self.assertTrue(AdministrativeArea.objects.exists())
        self.assertEqual(self.latest_run("dcc-administrative-areas").status, "succeeded")

    def test_a_wfs_answer_in_an_unexpected_crs_is_rejected(self):
        document = json.loads(self.fixture("areas.geojson"))
        document["crs"] = {"type": "name", "properties": {"name": "urn:ogc:def:crs:EPSG::2157"}}
        self.network.routes[WFS_URL] = json.dumps(document).encode()
        with self.assertRaisesMessage(CommandError, "conflicting declared CRS"):
            self.run_command("import_administrative_areas")
        self.assertFalse(AdministrativeArea.objects.exists())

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

    def test_a_dataset_without_exactly_one_csv_file_is_refused(self):
        self.run_command("import_administrative_areas")
        self.network.routes[f"{CKAN_API}?id=dublin-city-libraries"] = ckan_answer("dublin-city-libraries", formats=("XLSX",))
        with self.assertRaisesMessage(CommandError, "Expected one CSV file"):
            self.run_command("import_libraries")

    def test_cafes_fall_back_to_the_second_overpass_server(self):
        self.run_command("import_administrative_areas")
        timeout = urllib.error.URLError("timed out")
        self.network.routes = {OVERPASS[0]: [timeout, timeout, timeout], OVERPASS[1]: self.fixture("cafes.json"),
                               **{k: v for k, v in self.network.routes.items() if k != OVERPASS[0]}}
        self.run_command("import_cafes")
        self.assertEqual(len(self.network.urls(OVERPASS[0])), 3)  # The first try and two retries.
        self.assertEqual([call.args[0] for call in self.sleep.call_args_list], [2, 4])
        self.assertEqual(self.latest_run("osm-cafes").source_url, OVERPASS[1])
        self.assertTrue(StudySpace.objects.filter(source_dataset="osm-cafes").exists())
        # The query is sent as a POST form field, as Overpass expects.
        self.assertIn(b"data=", self.network.requests[-1].data)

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

    def test_client_errors_are_not_retried(self):
        not_found = urllib.error.HTTPError(WFS_URL, 404, "Not Found", {}, None)
        self.network.routes[WFS_URL] = [not_found]
        with self.assertRaisesMessage(CommandError, "answered HTTP 404"):
            self.run_command("import_administrative_areas")
        self.assertEqual(len(self.network.urls(WFS_URL)), 1)
        self.sleep.assert_not_called()

    def test_server_errors_are_retried(self):
        busy = urllib.error.HTTPError(WFS_URL, 503, "Service Unavailable", {}, None)
        self.network.routes[WFS_URL] = [busy, self.fixture("areas.geojson")]
        self.run_command("import_administrative_areas")
        self.assertEqual(len(self.network.urls(WFS_URL)), 2)

    def test_oversized_answers_are_refused(self):
        with mock.patch.object(http, "MAX_BYTES", 100):
            with self.assertRaisesMessage(CommandError, "more than 100 bytes"):
                self.run_command("import_administrative_areas")

    def test_snapshot_runs_are_recorded_and_dry_runs_are_not(self):
        self.run_command("import_administrative_areas", snapshot=True, dry_run=True)
        self.assertFalse(SyncRun.objects.exists())
        self.run_command("import_administrative_areas", snapshot=True)
        run = self.latest_run("dcc-administrative-areas")
        self.assertEqual((run.mode, run.status), ("snapshot", "succeeded"))
        self.assertEqual(self.network.requests, [])


class NetworkGuardTests(TestCase):
    def test_tests_cannot_reach_the_internet_by_accident(self):
        with self.assertRaisesMessage(http.FetchError, "Tests must not use the network"):
            http.fetch("https://example.org/")


class SyncSourcesTests(LiveSyncTestCase):
    def datasets_run(self):
        return list(SyncRun.objects.order_by("started_at", "pk").values_list("dataset", "status"))

    def test_an_empty_database_is_filled_by_sync_sources_alone(self):
        self.run_command("sync_sources")
        self.assertEqual(self.datasets_run(), [
            ("dcc-administrative-areas", "succeeded"), ("dcc-libraries", "succeeded"),
            ("osm-library-hours", "succeeded"), ("osm-cafes", "succeeded"),
        ])
        self.assertTrue(AdministrativeArea.objects.exists())
        self.assertEqual(set(StudySpace.objects.values_list("space_type", flat=True)), {"library", "cafe"})

    def test_areas_are_only_synced_when_missing_or_asked_for(self):
        self.run_command("sync_sources")
        SyncRun.objects.all().delete()
        self.run_command("sync_sources")
        self.assertEqual([dataset for dataset, _ in self.datasets_run()],
                         ["dcc-libraries", "osm-library-hours", "osm-cafes"])
        SyncRun.objects.all().delete()
        self.run_command("sync_sources", only=["areas"])
        self.assertEqual([dataset for dataset, _ in self.datasets_run()], ["dcc-administrative-areas"])

    def test_one_failed_source_does_not_stop_the_others(self):
        self.network.routes[f"{CKAN_API}?id=dublin-city-libraries"] = ckan_answer("dublin-city-libraries", licence="Unknown")
        with self.assertRaisesMessage(CommandError, "Sync finished with failures: libraries, library-hours"):
            self.run_command("sync_sources")
        self.assertEqual(self.datasets_run(), [
            ("dcc-administrative-areas", "succeeded"), ("dcc-libraries", "failed"),
            ("osm-library-hours", "failed"), ("osm-cafes", "succeeded"),
        ])

    def test_a_second_sync_cannot_start_while_one_is_running(self):
        # A second, separate connection to the test database plays the part of a sync that is already running.
        other = connections.create_connection("default")
        self.addCleanup(other.close)
        with other.cursor() as cursor:
            cursor.execute("SELECT pg_advisory_lock(%s)", [SYNC_LOCK_ID])
        with self.assertRaisesMessage(CommandError, "Another sync is already running"):
            self.run_command("sync_sources")
        self.assertFalse(SyncRun.objects.exists())
        with other.cursor() as cursor:
            cursor.execute("SELECT pg_advisory_unlock(%s)", [SYNC_LOCK_ID])
        self.run_command("sync_sources")  # Free again once the other sync has finished.
        self.assertEqual(SyncRun.objects.count(), 4)

    def test_snapshot_option_reads_the_committed_files(self):
        self.run_command("sync_sources", snapshot=True)
        self.assertEqual(self.network.requests, [])
        self.assertEqual(set(SyncRun.objects.values_list("mode", flat=True)), {"snapshot"})


class SyncRunModelTests(TestCase):
    def test_newest_runs_come_first(self):
        old = SyncRun.objects.create(dataset="osm-cafes", mode="live", started_at=timezone.now() - timedelta(days=1))
        new = SyncRun.objects.create(dataset="osm-cafes", mode="live")
        self.assertEqual(list(SyncRun.objects.all()), [new, old])
        self.assertIn("osm-cafes (live) running", str(new))


@override_settings(ALLOWED_HOSTS=["testserver"])
class SyncStatusApiTests(TestCase):
    URL = "/api/sync-status/"

    def finished(self, dataset, mode="live", status="succeeded", hours_ago=0):
        when = timezone.now() - timedelta(hours=hours_ago)
        return SyncRun.objects.create(dataset=dataset, mode=mode, status=status, started_at=when, finished_at=when)

    def refreshed_at(self):
        return self.client.get(self.URL).json()["data_refreshed_at"]

    def test_nothing_is_claimed_before_any_live_sync(self):
        response = self.client.get(self.URL)
        self.assertEqual(response.status_code, 200)
        self.assertIsNone(response.json()["data_refreshed_at"])
        self.assertEqual([item["dataset"] for item in response.json()["datasets"]],
                         ["dcc-administrative-areas", "dcc-libraries", "osm-cafes"])

    def test_the_data_is_as_old_as_its_oldest_part(self):
        libraries = self.finished("dcc-libraries", hours_ago=5)
        self.finished("osm-cafes", hours_ago=1)
        self.assertEqual(self.refreshed_at()[:19], libraries.finished_at.isoformat()[:19])

    def test_areas_do_not_affect_the_study_space_age(self):
        # Areas are only synced when asked, so an old area sync must not make the map look out of date.
        self.finished("dcc-administrative-areas", hours_ago=24 * 30)
        cafes = self.finished("osm-cafes", hours_ago=2)
        self.finished("dcc-libraries", hours_ago=1)
        self.assertEqual(self.refreshed_at()[:19], cafes.finished_at.isoformat()[:19])

    def test_snapshot_imports_are_not_a_refresh(self):
        self.finished("dcc-libraries", mode="snapshot")
        self.finished("osm-cafes", mode="snapshot")
        self.assertIsNone(self.refreshed_at())

    def test_a_failed_sync_keeps_the_last_success_and_shows_the_failure(self):
        success = self.finished("osm-cafes", hours_ago=26)
        self.finished("osm-cafes", status="failed")
        cafes = self.client.get(self.URL).json()["datasets"][2]
        self.assertEqual(cafes["latest_run_status"], "failed")
        self.assertEqual(cafes["last_live_sync"][:19], success.finished_at.isoformat()[:19])

    def test_only_get_is_allowed(self):
        self.assertEqual(self.client.post(self.URL).status_code, 405)


class BackgroundSyncTests(TestCase):
    def test_the_button_starts_a_thread_that_runs_sync_sources(self):
        with mock.patch("spaces.sync.threading.Thread") as thread:
            self.assertTrue(start_background_sync())
        self.assertIs(thread.call_args.kwargs["target"], run_sync)
        thread.return_value.start.assert_called_once()

    def test_no_second_sync_while_one_is_running(self):
        SyncRun.objects.create(dataset="osm-cafes", mode="live")
        with mock.patch("spaces.sync.threading.Thread") as thread:
            self.assertFalse(start_background_sync())
        thread.assert_not_called()

    def test_a_run_left_running_by_a_restart_stops_blocking_after_30_minutes(self):
        SyncRun.objects.create(dataset="osm-cafes", mode="live", started_at=timezone.now() - timedelta(minutes=31))
        with mock.patch("spaces.sync.threading.Thread"):
            self.assertTrue(start_background_sync())

    def test_the_thread_reports_problems_and_closes_its_connection(self):
        with mock.patch("spaces.sync.call_command", side_effect=CommandError("cafes failed")) as command, \
                mock.patch("spaces.sync.connection") as connection, self.assertLogs("spaces.sync", "WARNING"):
            run_sync()
        self.assertEqual(command.call_args.args, ("sync_sources",))
        connection.close.assert_called_once()


@override_settings(ALLOWED_HOSTS=["testserver"])
class SyncAdminTests(TestCase):
    def setUp(self):
        self.superuser = User.objects.create_superuser("admin", password="test-pass-123")
        self.staff = User.objects.create_user("staff", password="test-pass-123", is_staff=True)
        self.staff.user_permissions.add(Permission.objects.get(codename="view_syncrun"))
        self.list_url = reverse("admin:spaces_syncrun_changelist")
        self.refresh_url = reverse("admin:spaces_syncrun_refresh")

    def test_superusers_see_the_refresh_button_and_other_staff_do_not(self):
        self.client.force_login(self.superuser)
        self.assertContains(self.client.get(self.list_url), "Refresh now from the live APIs")
        self.client.force_login(self.staff)
        response = self.client.get(self.list_url)
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, "Refresh now")

    def test_refresh_starts_a_background_sync_and_returns_at_once(self):
        self.client.force_login(self.superuser)
        with mock.patch("spaces.admin.start_background_sync", return_value=True) as start:
            response = self.client.post(self.refresh_url, follow=True)
        start.assert_called_once()
        self.assertRedirects(response, self.list_url)
        self.assertContains(response, "A live sync has started")

    def test_refresh_while_a_sync_is_running_says_so(self):
        self.client.force_login(self.superuser)
        with mock.patch("spaces.admin.start_background_sync", return_value=False):
            response = self.client.post(self.refresh_url, follow=True)
        self.assertContains(response, "A sync is already running")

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

    def test_sync_runs_cannot_be_added_changed_or_deleted(self):
        run = SyncRun.objects.create(dataset="osm-cafes", mode="live")
        self.client.force_login(self.superuser)
        self.assertEqual(self.client.get(reverse("admin:spaces_syncrun_add")).status_code, 403)
        change_url = reverse("admin:spaces_syncrun_change", args=[run.pk])
        self.assertEqual(self.client.post(change_url, {"status": "succeeded"}).status_code, 403)
        self.assertEqual(self.client.post(reverse("admin:spaces_syncrun_delete", args=[run.pk])).status_code, 403)
        run.refresh_from_db()
        self.assertEqual(run.status, "running")
