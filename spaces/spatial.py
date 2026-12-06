"""Spatial queries for the API. All geometry work runs in PostGIS, not Python."""
import json
import math

from django.contrib.gis.db.models import LineStringField, PolygonField
from django.contrib.gis.db.models.functions import AsGeoJSON, Distance, GeoFunc
from django.contrib.gis.geos import Point
from django.contrib.gis.measure import D
from django.db.models import Count, Subquery

from .models import AdministrativeArea, StudySpace


# An average walking pace. Used for the search results and for study sessions.
WALKING_SPEED_M_PER_S = 1.3


def walking_minutes(metres):
    """A rough straight-line walk, rounded up and never less than 1 minute. It does not follow streets."""
    return max(1, math.ceil(metres / WALKING_SPEED_M_PER_S / 60))


def search_point(latitude, longitude):
    # GeoDjango points are (x=longitude, y=latitude), in the same EPSG:4326 as stored data.
    return Point(longitude, latitude, srid=4326)


def with_distance(queryset, point):
    # For longitude/latitude geometry GeoDjango uses ST_DistanceSphere, which returns metres.
    # The same annotation is used to filter, sort and report, so the three always agree.
    return queryset.annotate(distance=Distance("location", point)).order_by("distance", "pk")


def spaces_within(queryset, point, radius_m):
    """Study spaces whose distance from the point is at most radius_m metres, nearest first."""
    return with_distance(queryset, point).filter(distance__lte=D(m=radius_m))


class MakeLine(GeoFunc):
    """ST_MakeLine(a, b) builds the straight line between two points in the same row."""

    function = "ST_MakeLine"
    geom_param_pos = (0, 1)
    output_field = LineStringField(srid=4326)


def nearest_space(queryset, point):
    """
    The single closest study space (SQL LIMIT 1), or None if nothing matches.
    PostGIS also returns the line from the search point to it as GeoJSON (line_geojson).
    """
    line = AsGeoJSON(MakeLine(point, "location"), precision=6)
    return with_distance(queryset, point).annotate(line_geojson=line).first()


def area_coverage():
    """Library and café counts inside each administrative area, ordered by area name."""
    coverage = []
    for area in AdministrativeArea.objects.values("id", "source_id", "name"):
        # A subquery keeps the large boundary polygon inside the database.
        boundary = AdministrativeArea.objects.filter(pk=area["id"]).values("boundary")
        # ST_CoveredBy includes points on an edge, so a point on a shared border counts in both
        # areas. order_by() clears the model's default ordering so rows group by type only.
        counts = dict(
            StudySpace.objects.filter(location__coveredby=Subquery(boundary))
            .order_by()
            .values_list("space_type")
            .annotate(count=Count("pk"))
        )
        coverage.append({
            **area,
            "library_count": counts.get(StudySpace.SpaceType.LIBRARY, 0),
            "cafe_count": counts.get(StudySpace.SpaceType.CAFE, 0),
            "total_count": sum(counts.values()),
        })
    return coverage


class GeodesicBuffer(GeoFunc):
    """
    ST_Buffer(point::geography, metres)::geometry makes a circle measured in metres on the ground.
    On geometry in EPSG:4326 the radius would be in degrees, and at Dublin's latitude a degree
    of longitude is only about 60% as long as a degree of latitude.
    """

    function = "ST_Buffer"
    arg_joiner = "::geography, "  # Between the two arguments, so it casts only the point.
    template = "%(function)s(%(expressions)s)::geometry"
    geom_param_pos = (0,)
    output_field = PolygonField(srid=4326)


def areas_around(point, radius_m):
    """The area that contains the point (None if it is outside them all) and every area the radius reaches."""
    areas = AdministrativeArea.objects.values("id", "source_id", "name")
    return {
        # ST_Covers includes the edge, like ST_CoveredBy in area_coverage(). A point on a shared
        # border is covered by both areas, and the first by name is reported.
        "containing_area": areas.filter(boundary__covers=point).first(),
        "intersecting_areas": list(areas.filter(boundary__intersects=GeodesicBuffer(point, radius_m))),
    }


# Five decimal places of a degree is about 1 m, which is ample for a map outline and
# makes the response roughly a quarter smaller than full precision.
BOUNDARY_PRECISION = 5


def area_boundaries():
    """Administrative-area outlines as a GeoJSON FeatureCollection, ordered by area name."""
    # PostGIS writes the geometry JSON (ST_AsGeoJSON). GeoJSON positions are
    # [longitude, latitude], which Leaflet's L.geoJSON reads correctly.
    areas = AdministrativeArea.objects.annotate(
        geojson=AsGeoJSON("boundary", precision=BOUNDARY_PRECISION),
    ).values("id", "source_id", "name", "geojson")
    return {
        "type": "FeatureCollection",
        "features": [
            {
                "type": "Feature",
                "id": area["id"],
                "geometry": json.loads(area["geojson"]),
                "properties": {"source_id": area["source_id"], "name": area["name"]},
            }
            for area in areas
        ],
    }
