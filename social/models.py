# AI assistance: this file was written with Claude.
from django.conf import settings
from django.db import models
from django.db.models import F, Q
from django.db.models.functions import Greatest, Least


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
