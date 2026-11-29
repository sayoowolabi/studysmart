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
from spaces.management.commands.import_library_hours import names_agree
from spaces.models import OpeningPeriod, StudySpace
from spaces.serializers import StudySpaceSerializer

FIXTURES = Path(__file__).parent / "fixtures"
MON, TUE, WED, THU, FRI, SAT, SUN = range(7)


def dublin(year, month, day, hour, minute=0):
    return datetime(year, month, day, hour, minute, tzinfo=hours.DUBLIN)


# 30 November 2026 is a Monday.
MONDAY_NOON = dublin(2026, 11, 30, 12)


class ParseTests(SimpleTestCase):
    def test_days_and_times(self):
        self.assertEqual(hours.parse("Mo-Fr 08:00-18:00; Sa 10:00-16:00"),
                         [(day, 480, 1080) for day in range(5)] + [(SAT, 600, 960)])

    def test_lists_ranges_and_several_times_a_day(self):
        self.assertEqual(hours.parse("Mo,We-Fr 09:00-13:00,14:00-17:30"), [
            (MON, 540, 780), (MON, 840, 1050), (WED, 540, 780), (WED, 840, 1050),
            (THU, 540, 780), (THU, 840, 1050), (FRI, 540, 780), (FRI, 840, 1050),
        ])

    def test_a_comma_before_a_day_starts_a_new_rule(self):
        # Common in Dublin, although OpenStreetMap's guidelines use a semicolon.
        self.assertEqual(hours.parse("Mo-Fr 08:00-18:00, Sa 09:00-17:00"),
                         hours.parse("Mo-Fr 08:00-18:00; Sa 09:00-17:00"))

    def test_a_comma_between_days_only_lists_them(self):
        self.assertEqual(hours.parse("Mo-Fr 08:00-16:00; Sa, Su 10:00-17:00")[-2:], [(SAT, 600, 1020), (SUN, 600, 1020)])

    def test_a_later_rule_replaces_earlier_ones_for_its_days(self):
        self.assertEqual(hours.parse("Mo-Fr 10:00-20:00; Th 10:00-22:00")[3], (THU, 600, 1320))
        self.assertNotIn(FRI, [day for day, _, _ in hours.parse("Mo-Fr 09:00-17:00; Fr off")])

    def test_closed_days_and_every_day(self):
        self.assertEqual(hours.parse("Mo-Fr 09:00-17:00; Sa,Su Off")[-1], (FRI, 540, 1020))
        self.assertEqual(hours.parse("09:00-17:00"), [(day, 540, 1020) for day in range(7)])
        self.assertEqual(hours.parse("24/7"), [(day, 0, 1440) for day in range(7)])
        self.assertEqual(hours.parse("Mo-Su 00:00-24:00"), hours.parse("24/7"))

    def test_hours_past_midnight_are_split_at_midnight(self):
        self.assertEqual(hours.parse("Sa 18:00-02:00"), [(SAT, 1080, 1440), (SUN, 0, 120)])
        # A range of days can wrap round the end of the week.
        self.assertEqual([day for day, _, _ in hours.parse("Fr-Mo 10:00-12:00")], [MON, FRI, SAT, SUN])

    def test_holiday_rules_are_left_out(self):
        self.assertEqual(hours.parse("Mo-Fr 09:00-17:00; PH off; SH off"), hours.parse("Mo-Fr 09:00-17:00"))
        self.assertEqual(hours.parse("Mo-Su,PH 09:00-17:00"), hours.parse("Mo-Su 09:00-17:00"))

    def test_spaces_around_the_dash_are_accepted(self):
        self.assertEqual(hours.parse("Mo, We 13:00 - 20:00"), [(MON, 780, 1200), (WED, 780, 1200)])

    def test_anything_else_is_unknown_never_closed(self):
        for text in ("", "  ", None, "sunrise-sunset", "Mo-Fr", "Mo,We,Fr 10:30+", "Nov-Mar Mo-Fr 09:00-17:00",
                     "by appointment", "Mo 25:00-26:00", "Mo 09:60-10:00", "Xx 09:00-17:00", "Mo-PH 09:00-17:00"):
            with self.subTest(text=text):
                self.assertIsNone(hours.parse(text))


class StatusTests(SimpleTestCase):
    def status(self, text, now):
        periods = hours.parse(text)
        return hours.status(periods or [], periods is not None, now)

    def test_open_with_the_closing_time(self):
        result = self.status("Mo-Fr 09:00-17:00", MONDAY_NOON)
        self.assertEqual((result["open"], result["closes_at"]), (True, dublin(2026, 11, 30, 17)))

    def test_closed_with_the_next_opening_time(self):
        result = self.status("Mo-Fr 09:00-17:00", dublin(2026, 12, 4, 18))  # Friday evening
        self.assertEqual((result["open"], result["opens_at"]), (False, dublin(2026, 12, 7, 9)))  # Monday

    def test_closing_time_is_exclusive(self):
        self.assertFalse(self.status("Mo 09:00-17:00", dublin(2026, 11, 30, 17))["open"])
        self.assertTrue(self.status("Mo 09:00-17:00", dublin(2026, 11, 30, 16, 59))["open"])

    def test_late_opening_closes_after_midnight(self):
        result = self.status("Sa 18:00-02:00", dublin(2026, 12, 5, 23, 30))
        self.assertEqual(result["closes_at"], dublin(2026, 12, 6, 2))

    def test_always_open_never_closes(self):
        result = self.status("24/7", MONDAY_NOON)
        self.assertEqual((result["open"], result["closes_at"]), (True, None))

    def test_unknown_hours_are_neither_open_nor_closed(self):
        self.assertEqual(self.status("sunrise-sunset", MONDAY_NOON), {"open": None, "closes_at": None, "opens_at": None})

    def test_dublin_summer_time(self):
        # 08:30 UTC in July is 09:30 in Dublin (Irish Standard Time, UTC+1), so a 09:00 opening has passed.
        utc = datetime(2026, 7, 6, 8, 30, tzinfo=hours.ZoneInfo("UTC"))
        self.assertTrue(self.status("Mo 09:00-17:00", utc)["open"])


def make_space(name, opening_hours="", space_type="cafe", lat=53.35, lng=-6.26, **extra):
    return StudySpace.objects.create(name=name, space_type=space_type, location=Point(lng, lat, srid=4326),
                                     opening_hours=opening_hours, **extra)


class OpeningPeriodTests(TestCase):
    def test_saving_builds_the_period_rows(self):
        space = make_space("Cafe", "Mo-Fr 09:00-17:00")
        self.assertTrue(space.hours_known)
        self.assertEqual(space.opening_periods.count(), 5)
        self.assertEqual(str(space.opening_periods.first()), "Mo 09:00-17:00")

    def test_changing_the_hours_replaces_the_rows(self):
        space = make_space("Cafe", "Mo-Fr 09:00-17:00")
        space.opening_hours = "sunrise-sunset"
        space.save(update_fields=["opening_hours"])
        space.refresh_from_db()
        self.assertFalse(space.hours_known)
        self.assertFalse(OpeningPeriod.objects.filter(space=space).exists())

    def test_saving_other_fields_leaves_the_rows_alone(self):
        space = make_space("Cafe", "Mo 09:00-17:00")
        with mock.patch.object(OpeningPeriod.objects, "bulk_create") as rebuild:
            space.has_wifi = True
            space.save(update_fields=["has_wifi"])
        rebuild.assert_not_called()

    def test_locked_hours_need_a_source(self):
        space = make_space("Cafe", "Mo 09:00-17:00", opening_hours_locked=True)
        with self.assertRaisesMessage(Exception, "Say where the checked hours come from"):
            space.full_clean()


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

    def test_open_now_combines_with_radius_and_type(self):
        url = "/api/spaces/nearby/?lat=53.35&lng=-6.26&radius=200&open_now=true&type=cafe"
        self.assertEqual(self.names(url), {"Open Cafe"})

    def test_nearest_finds_the_nearest_space_that_is_not_closed(self):
        # The closed café is the nearest one, so the filter must run in SQL before LIMIT 1.
        self.assertEqual(self.names("/api/spaces/nearest/?lat=53.35&lng=-6.26&type=cafe"), {"Closed Cafe"})
        self.assertEqual(self.names("/api/spaces/nearest/?lat=53.35&lng=-6.26&type=cafe&open_now=true"), {"Open Cafe"})

    def test_invalid_value_is_rejected(self):
        response = self.client.get("/api/spaces/?open_now=maybe")
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json(), {"open_now": ["Use true or false."]})

    def test_each_space_reports_its_status_in_dublin_time(self):
        rows = {row["name"]: row for row in self.client.get("/api/spaces/").json()["results"]}
        self.assertEqual(rows["Open Cafe"]["opening_status"],
                         {"open": True, "closes_at": "2026-11-30T17:00:00+00:00", "opens_at": None})
        self.assertEqual(rows["Closed Cafe"]["opening_status"],
                         {"open": False, "closes_at": None, "opens_at": "2026-11-30T18:00:00+00:00"})
        self.assertEqual(rows["Unknown Library"]["opening_status"], {"open": None, "closes_at": None, "opens_at": None})
        self.assertEqual(rows["Open Cafe"]["opening_hours"], "Mo-Fr 09:00-17:00")

    def test_hours_cannot_be_changed_through_the_api(self):
        # Hours come from the sources or the admin, so the API ignores them in writes.
        fields = StudySpaceSerializer().fields
        for name in ("opening_hours", "opening_hours_source", "opening_status"):
            self.assertTrue(fields[name].read_only, name)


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

    def test_cafe_hours_come_from_the_osm_tag(self):
        self.run_command("import_administrative_areas")
        self.run_command("import_cafes")
        stored = StudySpace.objects.filter(source_dataset="osm-cafes").first()
        # Give that café opening hours in the source, then import again.
        cafes = json.loads((self.root / "cafes.json").read_text(encoding="utf-8"))
        element = next(e for e in cafes["elements"] if f"{e['type']}/{e['id']}" == stored.source_id)
        element["tags"]["opening_hours"] = "Mo-Fr 08:00-16:00"
        (self.root / "cafes.json").write_text(json.dumps(cafes), encoding="utf-8")
        self.entries_refresh("osm-cafes", "cafes.json")
        self.run_command("import_cafes")
        cafe = StudySpace.objects.get(pk=stored.pk)
        self.assertEqual(cafe.opening_hours, "Mo-Fr 08:00-16:00")
        self.assertEqual(cafe.opening_hours_source, f"https://www.openstreetmap.org/{element['type']}/{element['id']}")
        self.assertEqual(cafe.opening_periods.count(), 5)
        self.assertIn("unchanged=", self.run_command("import_cafes"))
        self.assertEqual(cafe.opening_periods.count(), 5)

    def test_locked_hours_survive_an_import(self):
        self.run_command("import_administrative_areas")
        self.run_command("import_cafes")
        cafe = StudySpace.objects.filter(source_dataset="osm-cafes").first()
        cafe.opening_hours, cafe.opening_hours_source, cafe.opening_hours_locked = "Mo 09:00-10:00", "Checked by phone, 29 Nov 2026", True
        cafe.save()
        self.run_command("import_cafes")
        cafe.refresh_from_db()
        self.assertEqual(cafe.opening_hours, "Mo 09:00-10:00")

    def test_library_hours_come_from_the_matching_osm_library(self):
        self.run_command("import_administrative_areas")
        self.run_command("import_libraries")
        output = self.run_command("import_library_hours")
        library = StudySpace.objects.get(source_dataset="dcc-libraries")
        # The fixture's OSM library 23 m away with the same name, not the nearer one (17 m)
        # with another name, nor the one with the same name 6 km away.
        self.assertEqual(library.opening_hours, "Mo-Fr 10:00-17:00; Sa 10:00-13:00")
        self.assertEqual(library.opening_hours_source, "https://www.openstreetmap.org/node/101")
        self.assertTrue(library.hours_known)
        self.assertIn("matched=1, updated=1", output)
        self.assertIn("matched=1, updated=0, unchanged=1", self.run_command("import_library_hours"))

    def test_a_library_on_the_same_spot_matches_whatever_its_name(self):
        # Like "Phibsborough Library" 3 m from the council's "Phibsboro Library".
        document = json.loads((self.root / "osm-libraries.json").read_text(encoding="utf-8"))
        document["elements"] = [e for e in document["elements"] if e["id"] != 101]
        (self.root / "osm-libraries.json").write_text(json.dumps(document), encoding="utf-8")
        self.entries_refresh("osm-library-hours", "osm-libraries.json")
        self.run_command("import_administrative_areas")
        self.run_command("import_libraries")
        self.run_command("import_library_hours")
        library = StudySpace.objects.get(source_dataset="dcc-libraries")
        self.assertEqual(library.opening_hours_source, "https://www.openstreetmap.org/node/102")

    def test_library_hours_respect_the_lock(self):
        self.run_command("import_administrative_areas")
        self.run_command("import_libraries")
        library = StudySpace.objects.get(source_dataset="dcc-libraries")
        library.opening_hours, library.opening_hours_source, library.opening_hours_locked = "Tu 10:00-11:00", "Council website, 29 Nov 2026", True
        library.save()
        self.assertIn("locked=1", self.run_command("import_library_hours"))
        library.refresh_from_db()
        self.assertEqual(library.opening_hours, "Tu 10:00-11:00")

    def entries_refresh(self, dataset, filename):
        entries = json.loads(self.manifest.read_text(encoding="utf-8"))
        entries[dataset]["sha256"] = hashlib.sha256((self.root / filename).read_bytes()).hexdigest()
        self.manifest.write_text(json.dumps(entries), encoding="utf-8")


class NameMatchingTests(SimpleTestCase):
    def test_names_agree_when_their_distinctive_words_match(self):
        self.assertTrue(names_agree("Central Library", "Central Library"))
        self.assertTrue(names_agree("Dublin City Library and Archive", "Dublin City Library & Archive"))
        self.assertTrue(names_agree("Ballyfermot Library", "Ballyfermot Public Library"))
        self.assertTrue(names_agree("Dolphin's Barn Library", "Dolphins Barn Public Library"))

    def test_different_or_empty_names_do_not_agree(self):
        self.assertFalse(names_agree("Marino Library", "Raheny Library"))
        self.assertFalse(names_agree("Library", "Public Library"))  # Nothing distinctive left.
