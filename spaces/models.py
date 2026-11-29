import uuid

from django.contrib.gis.db import models
from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from . import opening_hours as hours
from .validators import validate_boundary, validate_point

FACILITY_FIELDS = (
    "indoor_seating", "outdoor_seating", "has_wifi", "has_outlets", "laptop_allowed",
)
# Imports overwrite these fields, so manual edits to imported records would be lost.
SOURCE_OWNED_FIELDS = ("name", "space_type", "location", "address", "description")
# Set by imports unless an administrator has checked the hours and locked them.
OPENING_HOURS_FIELDS = ("opening_hours", "opening_hours_source")


class SourceRecord(models.Model):
    class SourceKind(models.TextChoices):
        OFFICIAL = "official", "Official dataset"
        OSM = "osm", "OpenStreetMap"
        MANUAL = "manual", "Manual record"
        DEMO = "demo", "Demonstration data"

    source_dataset = models.CharField(max_length=100, default="manual")
    source_id = models.CharField(max_length=255, default=uuid.uuid4)
    source_kind = models.CharField(max_length=10, choices=SourceKind, default=SourceKind.MANUAL)
    source_url = models.URLField(max_length=2048, blank=True)
    source_licence = models.CharField(max_length=255, blank=True)
    source_retrieved_at = models.DateTimeField(null=True, blank=True)
    source_srid = models.PositiveIntegerField(default=4326)
    source_attributes = models.JSONField(default=dict, blank=True)
    imported_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        abstract = True

    def clean(self):
        super().clean()
        errors = {}
        for field in ("name", "source_dataset", "source_id"):
            if not str(getattr(self, field) or "").strip():
                errors[field] = "This value must not be blank."
        if not isinstance(self.source_attributes, dict):
            errors["source_attributes"] = "Source attributes must be a JSON object."
        if errors:
            raise ValidationError(errors)

    def __str__(self):
        return self.name


class StudySpace(SourceRecord):
    class SpaceType(models.TextChoices):
        LIBRARY = "library", "Library"
        CAFE = "cafe", "Café"

    class LocationMethod(models.TextChoices):
        SOURCE_POINT = "source_point", "Source coordinates"
        OSM_CENTER = "osm_center", "Approximate Overpass centre"
        MANUAL = "manual", "Manually supplied point"

    name = models.CharField(max_length=255)
    space_type = models.CharField(max_length=10, choices=SpaceType, db_index=True)
    location = models.PointField(srid=4326, spatial_index=True, validators=[validate_point])
    location_method = models.CharField(
        max_length=20, choices=LocationMethod, default=LocationMethod.MANUAL,
    )
    address = models.TextField(blank=True)
    description = models.TextField(blank=True)
    indoor_seating = models.BooleanField(null=True, blank=True, default=None)
    outdoor_seating = models.BooleanField(null=True, blank=True, default=None)
    has_wifi = models.BooleanField(null=True, blank=True, default=None)
    has_outlets = models.BooleanField(null=True, blank=True, default=None)
    laptop_allowed = models.BooleanField(null=True, blank=True, default=None)
    facility_import_locked = models.BooleanField(
        default=False,
        help_text="Protect all five facility values from imports. Admin facility edits enable this.",
    )
    facility_verification_notes = models.TextField(blank=True)
    facility_verified_at = models.DateTimeField(null=True, blank=True)
    opening_hours = models.TextField(
        blank=True, help_text="In OpenStreetMap's format, for example: Mo-Fr 09:00-17:00; Sa 10:00-13:00",
    )
    opening_hours_source = models.CharField(
        max_length=2048, blank=True,
        help_text="Where the hours come from, for example the OpenStreetMap element or a web page and the date it was checked.",
    )
    opening_hours_locked = models.BooleanField(
        default=False, help_text="Hours checked by an administrator. Imports leave them unchanged.",
    )
    # True when opening_hours could be read. Kept up to date by save(), never edited directly.
    hours_known = models.BooleanField(default=False, editable=False)

    class Meta:
        ordering = ["name", "pk"]
        constraints = [
            models.UniqueConstraint(
                fields=["source_dataset", "source_id"], name="unique_study_space_source",
            ),
            models.CheckConstraint(
                condition=models.Q(space_type__in=["library", "cafe"]),
                name="valid_study_space_type",
            ),
        ]

    @property
    def is_imported(self):
        # Import commands own these records and recreate or overwrite them on re-import.
        return self.source_kind in {self.SourceKind.OFFICIAL, self.SourceKind.OSM}

    def clean(self):
        super().clean()
        if self.facility_import_locked and not self.facility_verification_notes.strip():
            raise ValidationError({
                "facility_verification_notes": "Explain the evidence for protected facility values.",
            })
        if self.opening_hours_locked and not self.opening_hours_source.strip():
            raise ValidationError({
                "opening_hours_source": "Say where the checked hours come from and when they were checked.",
            })

    def save(self, *args, **kwargs):
        """
        Saves the record and, when the hours text may have changed, rebuilds its rows in
        OpeningPeriod, so the open-now filter in the database always matches the text.
        """
        periods = hours.parse(self.opening_hours)
        self.hours_known = periods is not None
        update_fields = kwargs.get("update_fields")
        hours_changed = update_fields is None or "opening_hours" in update_fields
        if update_fields is not None and hours_changed:
            kwargs["update_fields"] = {*update_fields, "hours_known"}
        with transaction.atomic():
            super().save(*args, **kwargs)
            if hours_changed:
                self.opening_periods.all().delete()
                OpeningPeriod.objects.bulk_create(
                    OpeningPeriod(space=self, weekday=day, opens=opens, closes=closes)
                    for day, opens, closes in periods or []
                )

    def opening_status(self, now=None):
        """Open or closed at a moment (now by default), and when that changes. See opening_hours.status()."""
        periods = [(period.weekday, period.opens, period.closes) for period in self.opening_periods.all()]
        return hours.status(periods, self.hours_known, now)


class OpeningPeriod(models.Model):
    """
    One period a study space is open on one weekday, built from StudySpace.opening_hours.
    Storing the hours as rows lets PostgreSQL filter by "open now" before LIMIT 1, so the
    nearest search finds the nearest space that is open, not just the nearest space.
    """
    space = models.ForeignKey(StudySpace, on_delete=models.CASCADE, related_name="opening_periods")
    weekday = models.PositiveSmallIntegerField(help_text="0 is Monday, 6 is Sunday.")
    opens = models.PositiveSmallIntegerField(help_text="Minutes after midnight, so 08:30 is 510.")
    closes = models.PositiveSmallIntegerField(help_text="Minutes after midnight, up to 1440 (24:00).")

    class Meta:
        ordering = ["space", "weekday", "opens"]
        indexes = [models.Index(fields=["space", "weekday"], name="opening_space_day_idx")]
        constraints = [
            models.CheckConstraint(condition=models.Q(weekday__lte=6), name="opening_weekday_valid"),
            models.CheckConstraint(
                condition=models.Q(opens__lt=models.F("closes"), closes__lte=1440), name="opening_period_valid",
            ),
        ]

    def __str__(self):
        return f"{hours.DAYS[self.weekday]} {self.opens // 60:02}:{self.opens % 60:02}-{self.closes // 60:02}:{self.closes % 60:02}"


class AdministrativeArea(SourceRecord):
    name = models.CharField(max_length=255)
    boundary = models.MultiPolygonField(
        srid=4326, spatial_index=True, validators=[validate_boundary],
    )

    class Meta:
        ordering = ["name", "pk"]
        constraints = [
            models.UniqueConstraint(
                fields=["source_dataset", "source_id"], name="unique_administrative_area_source",
            ),
        ]


class SyncRun(models.Model):
    """
    One import of one dataset, from its live API or from the committed snapshot.
    It is saved before the import starts and updated when it ends, outside the import's
    transaction, so a failed sync is still recorded even though its data changes are undone.
    """
    class Mode(models.TextChoices):
        LIVE = "live", "Live API"
        SNAPSHOT = "snapshot", "Committed snapshot"

    class Status(models.TextChoices):
        RUNNING = "running", "Running"
        SUCCEEDED = "succeeded", "Succeeded"
        FAILED = "failed", "Failed"

    dataset = models.CharField(max_length=100)
    mode = models.CharField(max_length=10, choices=Mode)
    status = models.CharField(max_length=10, choices=Status, default=Status.RUNNING)
    started_at = models.DateTimeField(default=timezone.now)
    finished_at = models.DateTimeField(null=True, blank=True)
    source_url = models.URLField(max_length=2048, blank=True)
    # SHA-256 of the downloaded data, so a run can be matched to exactly what the source sent.
    content_sha256 = models.CharField(max_length=64, blank=True)
    # read, created, updated, unchanged, duplicate, outside, rejected and warnings.
    counts = models.JSONField(default=dict, blank=True)
    error = models.TextField(blank=True)

    class Meta:
        ordering = ["-started_at", "-pk"]
        indexes = [models.Index(fields=["dataset", "status", "-finished_at"], name="syncrun_latest_idx")]

    def __str__(self):
        return f"{self.dataset} ({self.mode}) {self.status} at {self.started_at:%Y-%m-%d %H:%M}"
