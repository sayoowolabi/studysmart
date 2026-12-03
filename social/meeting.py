# AI assistance: this file was written with Claude.
"""Finds the fairest place to meet. All geometry work runs in PostGIS."""
import json
import math

from django.contrib.gis.db.models import Collect, PointField
from django.contrib.gis.db.models.functions import AsGeoJSON, Centroid, Distance
from django.contrib.gis.measure import D
from django.db.models import FloatField
from django.db.models.functions import Cast, Greatest, Round

from spaces.models import StudySpace
from spaces.opening_hours import dublin_now
from spaces.spatial import MakeLine
from spaces.views import open_now_filter

MIN_PEOPLE = 2
SEARCH_RADII_M = (2000, 5000)
WALKING_SPEED_M_PER_S = 1.3

# Geography measures in metres on the ground. Plain EPSG:4326 geometry would measure in degrees.
GEOGRAPHY = PointField(geography=True, srid=4326)


def as_geography(field):
    return Cast(field, GEOGRAPHY)


def fairest_space(members, open_now=False):
    """
    The space where the longest trip is shortest, or None. `members` is a queryset of SessionMember.
    Trips are rounded to a metre. Ties go to the smaller total distance, then the lower id.
    """
    shared = members.filter(location__isnull=False)
    points = list(shared.values_list("location", flat=True))
    if len(points) < MIN_PEOPLE:
        return None
    middle = shared.order_by().aggregate(middle=Centroid(Collect("location")))["middle"]

    spaces = StudySpace.objects.annotate(ground=as_geography("location"))
    if open_now:
        spaces = open_now_filter(spaces, dublin_now())
    trips = [Cast(Distance("ground", point), FloatField()) for point in points]
    total = trips[0]
    for trip in trips[1:]:
        total = total + trip
    ranked = spaces.annotate(longest=Round(Greatest(*trips)), total=Round(total)).order_by("longest", "total", "pk")
    for radius in SEARCH_RADII_M:
        best = ranked.filter(ground__dwithin=(middle, D(m=radius))).first()
        if best is not None:
            return best
    return None


def trips_to(members, space):
    """Each sharing member's straight line and rough walk to the space, keyed by member id."""
    shared = members.filter(location__isnull=False).annotate(
        distance=Distance(as_geography("location"), space.location),
        line=AsGeoJSON(MakeLine("location", space.location), precision=6),
    )
    return {
        member.pk: {
            "distance_m": round(member.distance.m, 1),
            "walking_minutes": math.ceil(member.distance.m / WALKING_SPEED_M_PER_S / 60),
            "line": json.loads(member.line),
        }
        for member in shared
    }
