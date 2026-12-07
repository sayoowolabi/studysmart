# AI assistance: this file was partly written with Claude.
"""The friends API. Every query starts from the logged-in user, so nobody can see or change other people's requests."""
from django.contrib.auth import get_user_model
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.http import Http404
from django.shortcuts import get_object_or_404
from rest_framework import status
from rest_framework.exceptions import ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView

from .models import FriendRequest

PENDING = FriendRequest.Status.PENDING
ACCEPTED = FriendRequest.Status.ACCEPTED


def requests_of(user):
    return FriendRequest.objects.filter(Q(from_user=user) | Q(to_user=user)).select_related("from_user", "to_user")


def find_user(username):
    """Finds one active user by their whole username. Capital letters do not matter."""
    # PostgreSQL cannot search for a NUL character, so it is refused first.
    if not isinstance(username, str) or not username.strip() or "\x00" in username:
        raise ValidationError({"username": ["Enter a username."]})
    username = username.strip()
    user = get_user_model().objects.filter(username__iexact=username, is_active=True).first()
    if user is None:
        raise Http404(f'There is no user called "{username}".')
    return user


def describe(friend_request, user):
    """The other person in a request, and what they are to this user."""
    sent = friend_request.from_user_id == user.pk
    if friend_request.status == ACCEPTED:
        relationship = "friend"
    else:
        relationship = "sent" if sent else "received"
    other = friend_request.to_user if sent else friend_request.from_user
    return {"id": friend_request.pk, "username": other.username, "relationship": relationship}


def profile(other, user):
    """A search result: who was found, and what they are to this user. The page uses it to choose the buttons."""
    if other == user:
        return {"id": None, "username": other.username, "relationship": "self"}
    friend_request = requests_of(user).filter(Q(from_user=other) | Q(to_user=other)).first()
    if friend_request is None:
        return {"id": None, "username": other.username, "relationship": "none"}
    return describe(friend_request, user)


class FriendsView(APIView):
    """GET lists the user's friends and requests. POST sends a request to one username."""

    permission_classes = [IsAuthenticated]

    def get(self, request):
        people = [describe(item, request.user) for item in requests_of(request.user)]
        return Response({
            "friends": [person for person in people if person["relationship"] == "friend"],
            "received": [person for person in people if person["relationship"] == "received"],
            "sent": [person for person in people if person["relationship"] == "sent"],
        })

    def post(self, request):
        username = request.data.get("username") if isinstance(request.data, dict) else None
        other = find_user(username)
        problems = {
            "self": "You cannot add yourself.",
            "friend": "You are already friends.",
            "sent": "You have already sent a request to this person.",
            "received": "This person has already sent you a request. Accept or reject it instead.",
        }
        relationship = profile(other, request.user)["relationship"]
        if relationship in problems:
            raise ValidationError({"username": [problems[relationship]]})
        try:
            with transaction.atomic():
                friend_request = FriendRequest.objects.create(from_user=request.user, to_user=other)
        except IntegrityError:
            # Both people pressed the button at the same moment. The database kept only the first request.
            raise ValidationError({"username": ["There is already a request between you."]})
        return Response(describe(friend_request, request.user), status=status.HTTP_201_CREATED)


class FriendSearchView(APIView):
    """Finds one person by their whole username. There is no list of users to browse."""

    permission_classes = [IsAuthenticated]
    throttle_classes = [ScopedRateThrottle]  # Slows down anyone trying lots of names.
    throttle_scope = "friend_search"

    def get(self, request):
        return Response(profile(find_user(request.query_params.get("username")), request.user))


class AcceptFriendView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request, pk):
        # Only a pending request sent to this user can be accepted. Anything else is a 404.
        waiting = FriendRequest.objects.filter(pk=pk, to_user=request.user, status=PENDING)
        # update() returns how many rows changed, which is 0 if the sender cancelled a moment ago.
        if not waiting.update(status=ACCEPTED):
            raise Http404
        return Response(describe(get_object_or_404(requests_of(request.user), pk=pk), request.user))


class FriendDetailView(APIView):
    """DELETE rejects a request, cancels one, or removes a friend. All three delete the row."""

    permission_classes = [IsAuthenticated]

    def delete(self, request, pk):
        get_object_or_404(requests_of(request.user), pk=pk).delete()
        return Response(status=status.HTTP_204_NO_CONTENT)
