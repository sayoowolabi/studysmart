import json

from django.db import DatabaseError
from django.db.models import Count, Q
from django.http import JsonResponse
from django.shortcuts import render
from django.templatetags.static import static
from django.urls import reverse
from rest_framework import status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import APIException, NotFound, ValidationError
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from . import pwa
from .sync import sync_status
from .models import FACILITY_FIELDS, StudySpace
from .pagination import StudySpacePagination
from .serializers import (
    NearbyQuerySerializer, PointQuerySerializer, StudySpaceDistanceSerializer,
    StudySpaceNearestSerializer, StudySpaceSerializer,
)
from .spatial import (
    area_boundaries, area_coverage, areas_around, nearest_space, search_point, spaces_within,
)
from .universities import CAMPUSES

# "unknown" matches SQL NULL, so unknown facilities are never treated as true or false.
FACILITY_FILTER_VALUES = {"true": True, "false": False, "unknown": None}


# Search radii offered on the map page, in metres. Tests check they are within the API's limit.
RADIUS_CHOICES_M = (500, 1000, 2000, 5000)

# How many nearest results the map page lists. The first one is selected by default.
RESULT_SIZE_CHOICES = (10, 25, 50)

# Facility filters offered on the map page, in display order. Power outlets and laptop
# permission are still API filters but are not offered here, because almost no source records them.
MAP_FACILITY_FILTERS = (
    ("indoor_seating", "Indoor seating"),
    ("has_wifi", "Wi-Fi"),
)


def confirmed_facility_counts():
    """Cafés confirming each map facility (value true), or None if the database is unavailable."""
    try:
        return StudySpace.objects.filter(space_type=StudySpace.SpaceType.CAFE).aggregate(**{
            field: Count("pk", filter=Q(**{field: True})) for field, _ in MAP_FACILITY_FILTERS
        })
    except DatabaseError:
        return None


def home(request):
    # A filter with no confirmed records could only ever return nothing, so the template
    # disables it. It becomes available on the next page load once confirmed data exists.
    counts = confirmed_facility_counts()
    facility_filters = [
        {"field": field, "label": label, "confirmed": None if counts is None else counts[field]}
        for field, label in MAP_FACILITY_FILTERS
    ]
    return render(request, "spaces/home.html", {
        "facility_filters": facility_filters,
        "campuses": CAMPUSES,
        "radius_choices": RADIUS_CHOICES_M,
        "result_size_choices": RESULT_SIZE_CHOICES,
    })


def about(request):
    """A short page explaining what StudySmart is for and how to use the map."""
    return render(request, "spaces/about.html", {
        "radius_choices": RADIUS_CHOICES_M,
        "result_size_choices": RESULT_SIZE_CHOICES,
    })


def offline(request):
    """Shown by the service worker when a page is requested offline and is not in its cache."""
    return render(request, "spaces/offline.html")


def service_worker(request):
    """
    The service worker script. Served from the site root rather than /static/ because a
    service worker only controls pages under its own path, and it must control the whole app.
    """
    response = render(request, "spaces/sw.js", {
        "cache_version": pwa.cache_version(),
        "precache_urls": json.dumps(pwa.precache_urls()),
        "shell_pages": json.dumps(pwa.shell_page_urls()),
        "offline_url": json.dumps(reverse(pwa.OFFLINE_PAGE_ROUTE)),
        "static_prefix": json.dumps(static("spaces/")),
    }, content_type="application/javascript")
    # The browser must check for a new version on every visit, never use an old copy.
    response["Cache-Control"] = "no-cache"
    return response


def manifest(request):
    """The web app manifest. It tells the browser how to install StudySmart as an app."""
    icon = static("spaces/icons/icon.svg")
    return JsonResponse({
        "id": "/",
        "name": "StudySmart: Dublin study spaces",
        "short_name": "StudySmart",
        "description": "Find a library or café to study in Dublin.",
        "start_url": reverse("spaces:home"),
        "scope": "/",
        "display": "standalone",
        "background_color": "#faf7f2",
        "theme_color": "#5a54d6",
        "icons": [
            {"src": static("spaces/icons/icon-192.png"), "sizes": "192x192", "type": "image/png"},
            {"src": static("spaces/icons/icon-512.png"), "sizes": "512x512", "type": "image/png"},
            {"src": static("spaces/icons/icon-maskable-512.png"), "sizes": "512x512", "type": "image/png",
             "purpose": "maskable"},
            {"src": icon, "sizes": "any", "type": "image/svg+xml"},
        ],
    }, content_type="application/manifest+json", json_dumps_params={"ensure_ascii": False})


class ImportedRecordConflict(APIException):
    status_code = status.HTTP_409_CONFLICT
    default_detail = (
        "Imported records cannot be deleted because the next import would recreate them. "
        "Only manually created records can be deleted."
    )
    default_code = "imported_record"


def valid_space_type(params, name):
    value = params.get(name)
    if value is not None and value not in StudySpace.SpaceType.values:
        raise ValidationError({name: [f"Use one of: {', '.join(StudySpace.SpaceType.values)}."]})
    return value


def filter_study_spaces(queryset, params):
    """
    Apply ?type= and tri-state facility filters, rejecting unrecognised values.
    ?facilities_apply_to=<type> limits the facility filters to that type. Other types
    are returned whatever their facilities. The map page uses this for cafés.
    """
    space_type = valid_space_type(params, "type")
    if space_type is not None:
        queryset = queryset.filter(space_type=space_type)
    facilities_apply_to = valid_space_type(params, "facilities_apply_to")

    facility_filter = Q()
    for field in FACILITY_FIELDS:
        value = params.get(field)
        if value is None:
            continue
        if value.lower() not in FACILITY_FILTER_VALUES:
            raise ValidationError({field: ["Use true, false or unknown."]})
        expected = FACILITY_FILTER_VALUES[value.lower()]
        if expected is None:
            facility_filter &= Q(**{f"{field}__isnull": True})
        else:
            facility_filter &= Q(**{field: expected})

    # An empty Q() would turn "filter OR other types" into "other types only", so skip it.
    if facility_filter and facilities_apply_to is not None:
        facility_filter |= ~Q(space_type=facilities_apply_to)
    return queryset.filter(facility_filter)


class StudySpaceViewSet(viewsets.ModelViewSet):
    """Anyone can read. Writes need the matching Django model permission."""

    queryset = StudySpace.objects.all()
    serializer_class = StudySpaceSerializer
    pagination_class = StudySpacePagination  # Applies to the list action only.
    http_method_names = ["get", "post", "patch", "delete", "head", "options"]

    def get_queryset(self):
        queryset = super().get_queryset()
        if self.action in {"list", "nearby", "nearest"}:
            queryset = filter_study_spaces(queryset, self.request.query_params)
        return queryset

    def perform_destroy(self, instance):
        if instance.is_imported:
            raise ImportedRecordConflict()
        instance.delete()

    def validated_query(self, serializer_class):
        query = serializer_class(data=self.request.query_params)
        query.is_valid(raise_exception=True)
        return query.validated_data

    @action(detail=False)
    def nearby(self, request):
        """GET /api/spaces/nearby/?lat=&lng=&radius= (metres), nearest first."""
        query = self.validated_query(NearbyQuerySerializer)
        point = search_point(query["lat"], query["lng"])
        spaces = spaces_within(self.get_queryset(), point, query["radius"])
        return Response(StudySpaceDistanceSerializer(spaces, many=True).data)

    @action(detail=False)
    def nearest(self, request):
        """GET /api/spaces/nearest/?lat=&lng= for the closest space matching the filters."""
        query = self.validated_query(PointQuerySerializer)
        space = nearest_space(self.get_queryset(), search_point(query["lat"], query["lng"]))
        if space is None:
            raise NotFound("No study space matches these filters.")
        return Response(StudySpaceNearestSerializer(space).data)


class AreaCoverageView(APIView):
    """GET /api/areas/coverage/ returns library and café counts per administrative area."""

    # Set explicitly because the default model-permission class needs a queryset. GET is the only method.
    permission_classes = [AllowAny]

    def get(self, request):
        return Response(area_coverage())


class AreaIntersectionView(APIView):
    """GET /api/areas/intersecting/?lat=&lng=&radius= returns the areas around a search point."""

    permission_classes = [AllowAny]

    def get(self, request):
        query = NearbyQuerySerializer(data=request.query_params)
        query.is_valid(raise_exception=True)
        point = search_point(query.validated_data["lat"], query.validated_data["lng"])
        return Response(areas_around(point, query.validated_data["radius"]))


class AreaBoundaryView(APIView):
    """GET /api/areas/ returns administrative-area outlines as GeoJSON for the map overlay."""

    permission_classes = [AllowAny]

    def get(self, request):
        return Response(area_boundaries())


class SyncStatusView(APIView):
    """GET /api/sync-status/ returns when the data was last refreshed from the live source APIs."""

    permission_classes = [AllowAny]

    def get(self, request):
        return Response(sync_status())
