from django.test import SimpleTestCase

from spaces.importers.osm import parse_facilities
from spaces.models import FACILITY_FIELDS


class FacilityTagTests(SimpleTestCase):
    def facilities(self, tags):
        return parse_facilities(tags)[0]

    def test_absent_tags_remain_unknown(self):
        self.assertEqual(self.facilities({}), dict.fromkeys(FACILITY_FIELDS))

    def test_explicit_yes_and_no(self):
        mapping = {
            "indoor_seating": "indoor_seating", "outdoor_seating": "outdoor_seating",
            "has_wifi": "wifi", "has_outlets": "power_supply", "laptop_allowed": "laptop",
        }
        for field, tag in mapping.items():
            for value, expected in (("yes", True), ("no", False)):
                with self.subTest(field=field, value=value):
                    self.assertIs(self.facilities({tag: value})[field], expected)
