# AI assistance: this file was partly written with Claude.
from datetime import timedelta

from django.conf import settings
from django.contrib.gis.db import models
from django.db.models import F, Q
from django.db.models.functions import Greatest, Least
from django.utils import timezone

from spaces.validators import validate_point


class FriendRequest(models.Model):
    """One row per pair of people. While pending it is a request, and once accepted it is a friendship."""

    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        ACCEPTED = "accepted", "Accepted"

    # Deleting either account also deletes the row.
    from_user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="requests_sent")
    to_user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="requests_received")
    status = models.CharField(max_length=10, choices=Status, default=Status.PENDING)
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created", "-pk"]
        constraints = [
            # Least and Greatest put the two ids in the same order, so A to B and B to A count as the same pair.
            models.UniqueConstraint(Least("from_user", "to_user"), Greatest("from_user", "to_user"),
                                    name="one_friend_request_per_pair"),
            models.CheckConstraint(condition=~Q(from_user=F("to_user")), name="no_friend_request_to_self"),
        ]

    def __str__(self):
        return f"{self.from_user} to {self.to_user} ({self.status})"


SESSION_LENGTH = timedelta(hours=3)


def session_end():
    return timezone.now() + SESSION_LENGTH


class StudySession(models.Model):
    """A short meet-up between friends. It ends 3 hours after it is created."""

    host = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="hosted_sessions")
    created = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField(default=session_end, db_index=True)
    open_now = models.BooleanField(default=False, help_text="Leave out places known to be closed.")
    # Empty until two people share a location. An import may also delete the space.
    suggested_space = models.ForeignKey("spaces.StudySpace", null=True, blank=True, on_delete=models.SET_NULL,
                                        related_name="+")

    class Meta:
        ordering = ["-created", "-pk"]

    def __str__(self):
        return f"Session {self.pk} by {self.host}"


class SessionMember(models.Model):
    """One person in one session. The location stays empty until they choose to share it."""

    session = models.ForeignKey(StudySession, on_delete=models.CASCADE, related_name="members")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="session_memberships")
    location = models.PointField(srid=4326, null=True, blank=True, spatial_index=True, validators=[validate_point])
    # Off by default. Without it, other members never receive this person's point or line.
    show_exact = models.BooleanField(default=False)
    shared_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["pk"]
        constraints = [models.UniqueConstraint(fields=["session", "user"], name="one_membership_per_session")]

    def __str__(self):
        return f"{self.user} in session {self.session_id}"
