# AI assistance: this file was partly written with Claude.
"""The study sessions API. Only members can open a session, and an expired session counts as gone."""
from django.contrib.gis.geos import Point
from django.db import transaction
from django.http import Http404
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import serializers, status
from rest_framework.exceptions import ValidationError
from rest_framework.permissions import BasePermission, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from spaces.serializers import PointQuerySerializer

from .friends_api import ACCEPTED, requests_of
from .meeting import fairest_space, trips_to
from .models import SessionMember, StudySession

MAX_INVITES = 7  # Eight people with the host.


class NewSessionSerializer(serializers.Serializer):
    usernames = serializers.ListField(child=serializers.CharField(max_length=150), min_length=1,
                                      max_length=MAX_INVITES)
    open_now = serializers.BooleanField(default=False)


class LocationSerializer(PointQuerySerializer):
    # Must be switched on each time, so leaving it out never reveals a location.
    show_exact = serializers.BooleanField(default=False)


def live_sessions():
    return StudySession.objects.filter(expires_at__gt=timezone.now()).select_related("host", "suggested_space")


class IsSessionMember(BasePermission):
    """Must be logged in and in the session. A missing or expired session answers 404 first."""

    message = "You are not in this study session."

    def has_permission(self, request, view):
        if not request.user.is_authenticated:
            return False
        session = get_object_or_404(live_sessions(), pk=view.kwargs["pk"])
        return session.members.filter(user=request.user).exists()


def friends_named(user, usernames):
    """The user's accepted friends with these usernames. Anyone else is refused."""
    friends = {}
    for item in requests_of(user).filter(status=ACCEPTED):
        other = item.to_user if item.from_user_id == user.pk else item.from_user
        if other.is_active:
            friends[other.username.lower()] = other
    invited = {}
    for username in usernames:
        friend = friends.get(username.strip().lower())
        if friend is None:
            raise ValidationError({"usernames": [f'"{username}" is not one of your friends.']})
        invited[friend.pk] = friend  # Naming someone twice invites them once.
    return list(invited.values())


def summary(session):
    return {
        "id": session.pk, "host": session.host.username, "created": session.created,
        "expires_at": session.expires_at, "open_now": session.open_now,
    }


def describe(session, user):
    """A session as one member may see it."""
    space = session.suggested_space
    trips = trips_to(session.members.all(), space) if space else {}
    people = []
    for member in session.members.select_related("user"):
        trip = trips.get(member.pk, {})
        person = {
            "username": member.user.username,
            "is_you": member.user_id == user.pk,
            "has_shared": member.location is not None,
            "show_exact": member.show_exact,
            "walking_minutes": trip.get("walking_minutes"),
            # These three reveal where someone is. The line starts at their location.
            "location": None, "distance_m": None, "line": None,
        }
        if member.location is not None and (person["is_you"] or member.show_exact):
            person["location"] = {"lat": member.location.y, "lng": member.location.x}
            person["distance_m"] = trip.get("distance_m")
            person["line"] = trip.get("line")
        people.append(person)
    shared = sum(person["has_shared"] for person in people)
    if space:
        state = "suggested"
    else:
        state = "waiting" if shared < 2 else "no_space_found"
    return {
        **summary(session), "state": state, "members": people,
        "suggested_space": space and {
            "id": space.pk, "name": space.name, "space_type": space.space_type, "address": space.address,
            "latitude": space.location.y, "longitude": space.location.x,
        },
    }


class SessionsView(APIView):
    """GET lists the user's current sessions. POST starts one with at least one friend."""

    permission_classes = [IsAuthenticated]

    def get(self, request):
        return Response([summary(session) for session in live_sessions().filter(members__user=request.user)])

    def post(self, request):
        data = NewSessionSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        friends = friends_named(request.user, data.validated_data["usernames"])
        with transaction.atomic():
            session = StudySession.objects.create(host=request.user, open_now=data.validated_data["open_now"])
            SessionMember.objects.bulk_create(
                SessionMember(session=session, user=person) for person in [request.user, *friends]
            )
        return Response(describe(session, request.user), status=status.HTTP_201_CREATED)


class SessionDetailView(APIView):
    permission_classes = [IsSessionMember]

    def get(self, request, pk):
        return Response(describe(get_object_or_404(live_sessions(), pk=pk), request.user))


class SessionLocationView(APIView):
    """POST shares or updates the user's own location. DELETE takes it back."""

    permission_classes = [IsSessionMember]

    def save(self, request, pk, **values):
        with transaction.atomic():
            # The lock makes people who share at the same moment take turns, so nobody is missed.
            session = StudySession.objects.select_for_update().filter(pk=pk, expires_at__gt=timezone.now()).first()
            if session is None:
                raise Http404
            session.members.filter(user=request.user).update(**values)
            session.suggested_space = fairest_space(session.members.all(), session.open_now)
            session.save(update_fields=["suggested_space"])
        return Response(describe(session, request.user))

    def post(self, request, pk):
        data = LocationSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        point = Point(data.validated_data["lng"], data.validated_data["lat"], srid=4326)
        return self.save(request, pk, location=point, show_exact=data.validated_data["show_exact"],
                         shared_at=timezone.now())

    def delete(self, request, pk):
        return self.save(request, pk, location=None, show_exact=False, shared_at=None)
