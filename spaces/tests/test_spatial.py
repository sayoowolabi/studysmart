"""Spatial API tests with fictional points and squares whose distances are known.

Along a meridian, 0.01 degrees of latitude is about 1,112 m (2*pi*R/36,000 with
R of about 6,371 km), and 0.005 degrees is about 556 m.
"""
from django.contrib.gis.db.models.fields import get_srid_info
from django.contrib.gis.geos import MultiPolygon, Point, Polygon
from django.db import connection
from django.test import SimpleTestCase
from django.urls import reverse
from rest_framework.test import APITestCase

from spaces.models import AdministrativeArea, StudySpace
from spaces.spatial import walking_minutes

NEARBY_URL = reverse("spaces:studyspace-nearby")
NEAREST_URL = reverse("spaces:studyspace-nearest")
COVERAGE_URL = reverse("spaces:area-coverage")
AREAS_URL = reverse("spaces:area-list")
INTERSECTING_URL = reverse("spaces:area-intersecting")


def setUpModule():
    # The first Distance query in a process makes GeoDjango read EPSG:4326's units from
    # spatial_ref_sys and cache them. Load that cache now, so assertNumQueries counts only
    # the query under test, whichever test runs first (CI shuffles the order).
    get_srid_info(4326, connection)

ORIGIN_LAT, ORIGIN_LNG = 53.35, -6.26


def make_space(name, latitude, longitude=ORIGIN_LNG, **overrides):
    values = {
        "name": name, "space_type": "cafe",
        "location": Point(longitude, latitude, srid=4326),
    }
    values.update(overrides)
    return StudySpace.objects.create(**values)


def make_area(name, bbox):
    square = Polygon.from_bbox(bbox)
    square.srid = 4326
    return AdministrativeArea.objects.create(
        name=name, source_id=name.lower(), boundary=MultiPolygon(square, srid=4326),
    )


def search(url, **params):
    params = {"lat": ORIGIN_LAT, "lng": ORIGIN_LNG, **params}
    return url + "?" + "&".join(f"{key}={value}" for key, value in params.items())


class WalkingMinutesTests(SimpleTestCase):
    def test_rounds_up_to_whole_minutes_with_at_least_one(self):
        # One minute at 1.3 m/s is 78 m.
        cases = {0: 1, 1: 1, 78: 1, 79: 2, 156: 2, 780: 10}
        self.assertEqual({metres: walking_minutes(metres) for metres in cases}, cases)


class NearbyTests(APITestCase):
    def setUp(self):
        make_space("Origin Library", ORIGIN_LAT, space_type="library")
        make_space("Unknown-Seat Cafe", ORIGIN_LAT + 0.005)
        make_space("Seated Cafe", ORIGIN_LAT + 0.01, indoor_seating=True)

    def test_results_are_ordered_with_distances_in_metres(self):
        with self.assertNumQueries(2):  # the search, then every result's opening periods in one query
            response = self.client.get(search(NEARBY_URL, radius=2000))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            [item["name"] for item in response.data],
            ["Origin Library", "Unknown-Seat Cafe", "Seated Cafe"],
        )
        for item, expected in zip(response.data, (0, 556, 1112)):
            self.assertAlmostEqual(item["distance_m"], expected, delta=1)
        # 1.3 m/s is 78 m a minute, rounded up, and never less than 1 minute.
        self.assertEqual([item["walking_minutes"] for item in response.data], [1, 8, 15])

    def test_type_and_confirmed_indoor_seating_filters(self):
        response = self.client.get(search(NEARBY_URL, radius=2000, type="cafe", indoor_seating="true"))
        self.assertEqual([item["name"] for item in response.data], ["Seated Cafe"])

    def test_no_matches_returns_empty_list(self):
        response = self.client.get(search(NEARBY_URL, lat=53.0, radius=1000))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data, [])

    def test_invalid_parameters_are_rejected(self):
        for params, field in (
            ({"lat": 91, "radius": 100}, "lat"),
            ({"lng": -181, "radius": 100}, "lng"),
            ({"lat": "north", "radius": 100}, "lat"),
            ({"lat": "nan", "radius": 100}, "lat"),
            ({"lng": "inf", "radius": 100}, "lng"),
            ({"radius": 0}, "radius"),
            ({"radius": -5}, "radius"),
            ({"radius": 10001}, "radius"),
            ({"radius": "nan"}, "radius"),
            ({}, "radius"),
        ):
            with self.subTest(params=params):
                response = self.client.get(search(NEARBY_URL, **params))
                self.assertEqual(response.status_code, 400)
                self.assertIn(field, response.data)

    def test_missing_coordinates_and_invalid_filters_are_rejected(self):
        response = self.client.get(NEARBY_URL + "?radius=100")
        self.assertEqual(response.status_code, 400)
        self.assertIn("lat", response.data)
        self.assertIn("lng", response.data)
        response = self.client.get(search(NEARBY_URL, radius=100, indoor_seating="maybe"))
        self.assertEqual(response.status_code, 400)


class NearestTests(APITestCase):
    def setUp(self):
        make_space("Unknown-Seat Cafe", ORIGIN_LAT + 0.005)
        make_space("Seated Cafe", ORIGIN_LAT + 0.01, indoor_seating=True)

    def test_nearest_with_distance(self):
        with self.assertNumQueries(2):  # the search, then the result's opening periods
            response = self.client.get(search(NEAREST_URL))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["name"], "Unknown-Seat Cafe")
        self.assertAlmostEqual(response.data["distance_m"], 556, delta=1)
        self.assertEqual(response.data["walking_minutes"], 8)

    def test_no_match_returns_404(self):
        response = self.client.get(search(NEAREST_URL, type="library"))
        self.assertEqual(response.status_code, 404)
        self.assertIn("detail", response.data)


class CoverageTests(APITestCase):
    def setUp(self):
        # Two fictional squares sharing the edge at longitude -6.25.
        make_area("West", (-6.30, 53.30, -6.25, 53.40))
        make_area("East", (-6.25, 53.30, -6.20, 53.40))
        make_space("West Library", 53.35, -6.28, space_type="library")
        make_space("West Cafe", 53.35, -6.27)
        make_space("East Cafe", 53.35, -6.22)
        make_space("Border Cafe", 53.35, -6.25)
        make_space("Outside Cafe", 53.35, -6.10)

    def test_counts_per_area(self):
        with self.assertNumQueries(3):  # one for the area list, one count per area
            response = self.client.get(COVERAGE_URL)
        self.assertEqual(response.status_code, 200)
        counts = {
            area["name"]: (area["library_count"], area["cafe_count"], area["total_count"])
            for area in response.data
        }
        # The border café is covered by both squares. The outside café is covered by neither.
        self.assertEqual(counts, {"West": (1, 2, 3), "East": (0, 2, 2)})
        self.assertEqual([area["name"] for area in response.data], ["East", "West"])
        self.assertEqual(
            set(response.data[0]),
            {"id", "source_id", "name", "library_count", "cafe_count", "total_count"},
        )

    def test_containment_uses_the_exact_polygon_not_its_bounding_box(self):
        # An L-shaped area. Its bounding box includes the empty top-right notch.
        l_shape = Polygon((
            (-5.00, 53.00), (-4.90, 53.00), (-4.90, 53.05), (-4.95, 53.05),
            (-4.95, 53.10), (-5.00, 53.10), (-5.00, 53.00),
        ), srid=4326)
        AdministrativeArea.objects.create(
            name="L-Shape", source_id="l-shape", boundary=MultiPolygon(l_shape, srid=4326),
        )
        make_space("Lower Arm Cafe", 53.02, -4.92)
        make_space("Upper Arm Library", 53.08, -4.98, space_type="library")
        make_space("Corner Cafe", 53.00, -5.00)           # on a corner, so covered
        make_space("Notch Cafe", 53.08, -4.92)            # inside the bounding box only
        make_space("Just Outside Cafe", 53.02, -5.00001)  # about 0.7 m west of the edge
        area = next(a for a in self.client.get(COVERAGE_URL).data if a["name"] == "L-Shape")
        self.assertEqual((area["library_count"], area["cafe_count"], area["total_count"]), (1, 2, 3))


class AreaIntersectionTests(APITestCase):
    """
    Distances at the origin's latitude. 0.02 degrees of latitude is about 2,226 m and
    0.03 degrees is about 3,339 m. 0.03 degrees of longitude is only about 1,993 m and
    0.01 degrees is about 664 m. The buffer's edge can fall up to 0.5% short of the radius,
    because PostGIS draws the circle as a polygon, so the test radii stay clear of that.
    """

    def setUp(self):
        make_area("Home", (-6.27, 53.34, -6.25, 53.36))

    def areas(self, **params):
        response = self.client.get(search(INTERSECTING_URL, **params))
        self.assertEqual(response.status_code, 200)
        return response.data

    def names(self, **params):
        return [area["name"] for area in self.areas(**params)["intersecting_areas"]]

    def test_buffer_touching_or_short_of_a_neighbouring_area(self):
        make_area("North", (-6.27, 53.37, -6.25, 53.38))  # Its edge is about 2,226 m north of the origin.
        self.assertEqual(self.names(radius=2100), ["Home"])
        self.assertEqual(self.names(radius=2350), ["Home", "North"])

    def test_buffer_is_measured_in_metres_not_degrees(self):
        # Both edges are 0.03 degrees away, but the eastern one is far closer on the ground.
        make_area("East", (-6.23, 53.34, -6.22, 53.36))
        make_area("North", (-6.27, 53.38, -6.25, 53.39))
        self.assertEqual(self.names(radius=2500), ["East", "Home"])
        self.assertEqual(self.names(radius=3500), ["East", "Home", "North"])


class AreaBoundaryTests(APITestCase):
    def setUp(self):
        make_area("West", (-6.30, 53.30, -6.25, 53.40))
        make_area("East", (-6.25, 53.30, -6.20, 53.40))

    def test_boundaries_are_geojson_in_longitude_latitude_order(self):
        with self.assertNumQueries(1):
            response = self.client.get(AREAS_URL)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["type"], "FeatureCollection")
        self.assertEqual(
            [feature["properties"]["name"] for feature in response.data["features"]],
            ["East", "West"],
        )
        west = response.data["features"][1]
        self.assertEqual(west["type"], "Feature")
        self.assertEqual(west["properties"], {"source_id": "west", "name": "West"})
        self.assertEqual(west["geometry"]["type"], "MultiPolygon")
        # GeoJSON positions are [longitude, latitude]. Dublin is about [-6.3, 53.3], not [53.3, -6.3].
        ring = west["geometry"]["coordinates"][0][0]
        self.assertEqual(ring[0], ring[-1])
        self.assertEqual(
            {tuple(position) for position in ring},
            {(-6.3, 53.3), (-6.3, 53.4), (-6.25, 53.4), (-6.25, 53.3)},
        )
