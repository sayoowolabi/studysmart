"""
Opening hours: reading OpenStreetMap's format, open or closed at a fixed time, the open-now
filter in the API, and hours from imports. The clock is always fixed, never the real time.
"""
import hashlib
import json
import shutil
import tempfile
from datetime import datetime
from io import StringIO
from pathlib import Path
from unittest import mock

from django.contrib.gis.geos import Point
from django.core.management import call_command
from django.test import SimpleTestCase, TestCase, override_settings

from spaces import opening_hours as hours
from spaces.models import StudySpace

FIXTURES = Path(__file__).parent / "fixtures"
MON, TUE, WED, THU, FRI, SAT, SUN = range(7)


def dublin(year, month, day, hour, minute=0):
    return datetime(year, month, day, hour, minute, tzinfo=hours.DUBLIN)


# 30 November 2026 is a Monday.
MONDAY_NOON = dublin(2026, 11, 30, 12)


class ParseTests(SimpleTestCase):
    def test_hours_past_midnight_are_split_at_midnight(self):
        self.assertEqual(hours.parse("Sa 18:00-02:00"), [(SAT, 1080, 1440), (SUN, 0, 120)])
        # A range of days can wrap round the end of the week.
        self.assertEqual([day for day, _, _ in hours.parse("Fr-Mo 10:00-12:00")], [MON, FRI, SAT, SUN])

    def test_anything_else_is_unknown_never_closed(self):
        for text in ("", "  ", None, "sunrise-sunset", "Mo-Fr", "Mo,We,Fr 10:30+", "Nov-Mar Mo-Fr 09:00-17:00",
                     "by appointment", "Mo 25:00-26:00", "Mo 09:60-10:00", "Xx 09:00-17:00", "Mo-PH 09:00-17:00"):
            with self.subTest(text=text):
                self.assertIsNone(hours.parse(text))


class StatusTests(SimpleTestCase):
    def status(self, text, now):
        periods = hours.parse(text)
        return hours.status(periods or [], periods is not None, now)

    def test_dublin_summer_time(self):
        # 08:30 UTC in July is 09:30 in Dublin (Irish Standard Time, UTC+1), so a 09:00 opening has passed.
        utc = datetime(2026, 7, 6, 8, 30, tzinfo=hours.ZoneInfo("UTC"))
        self.assertTrue(self.status("Mo 09:00-17:00", utc)["open"])


def make_space(name, opening_hours="", space_type="cafe", lat=53.35, lng=-6.26, **extra):
    return StudySpace.objects.create(name=name, space_type=space_type, location=Point(lng, lat, srid=4326),
                                     opening_hours=opening_hours, **extra)


@override_settings(ALLOWED_HOSTS=["testserver"])
class OpenNowApiTests(TestCase):
    def setUp(self):
        self.open_cafe = make_space("Open Cafe", "Mo-Fr 09:00-17:00", lat=53.3510)
        self.closed_cafe = make_space("Closed Cafe", "Mo-Fr 18:00-22:00", lat=53.3501)
        self.unknown_library = make_space("Unknown Library", "", space_type="library", lat=53.3520)
        clock = mock.patch("spaces.views.dublin_now", return_value=MONDAY_NOON)
        clock.start()
        self.addCleanup(clock.stop)
        serializer_clock = mock.patch("spaces.opening_hours.dublin_now", return_value=MONDAY_NOON)
        serializer_clock.start()
        self.addCleanup(serializer_clock.stop)

    def names(self, url):
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200, response.content)
        data = response.json()
        rows = data["results"] if isinstance(data, dict) and "results" in data else data
        return {row["name"] for row in (rows if isinstance(rows, list) else [rows])}

    def test_open_now_leaves_out_only_spaces_known_to_be_closed(self):
        self.assertEqual(self.names("/api/spaces/?open_now=true"), {"Open Cafe", "Unknown Library"})
        self.assertEqual(self.names("/api/spaces/?open_now=false"), {"Open Cafe", "Closed Cafe", "Unknown Library"})


class HoursImportTests(TestCase):
    """Café hours from the OSM tag, and library hours matched from OSM libraries."""

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        for path in FIXTURES.iterdir():
            shutil.copyfile(path, self.root / path.name)
        common = {"source_url": "https://example.org/synthetic-fixture", "licence": "Synthetic test data",
                  "retrieved_at": "2026-01-01T00:00:00Z", "source_srid": 4326}
        entries = {
            "dcc-administrative-areas": {"file": "areas.geojson", "identity_map": "area-identities.json", **common},
            "dcc-libraries": {"file": "libraries.csv", "identity_map": "library-identities.json", **common},
            "osm-cafes": {"file": "cafes.json", "query": "cafes", **common},
            "osm-library-hours": {"file": "osm-libraries.json", "query": "libraries", **common},
        }
        for entry in entries.values():
            entry["sha256"] = hashlib.sha256((self.root / entry["file"]).read_bytes()).hexdigest()
        self.manifest = self.root / "manifest.json"
        self.manifest.write_text(json.dumps(entries), encoding="utf-8")

    def run_command(self, name):
        output = StringIO()
        call_command(name, manifest=str(self.manifest), snapshot=True, stdout=output, stderr=StringIO())
        return output.getvalue()

    def test_locked_hours_survive_an_import(self):
        self.run_command("import_administrative_areas")
        self.run_command("import_cafes")
        cafe = StudySpace.objects.filter(source_dataset="osm-cafes").first()
        cafe.opening_hours, cafe.opening_hours_source, cafe.opening_hours_locked = "Mo 09:00-10:00", "Checked by phone, 29 Nov 2026", True
        cafe.save()
        self.run_command("import_cafes")
        cafe.refresh_from_db()
        self.assertEqual(cafe.opening_hours, "Mo 09:00-10:00")
