# AI assistance: parts of this file were written with Claude.
"""Shared import steps: live or snapshot source, checks, and insert-or-update by source key in a transaction."""
import hashlib
import json
from collections import Counter
from pathlib import Path

from django.contrib.gis.gdal import GDALException
from django.contrib.gis.geos import GEOSException, Point
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from spaces.models import AdministrativeArea, FACILITY_FIELDS, OPENING_HOURS_FIELDS, SyncRun

from .http import FetchError


def read_json(path):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8-sig"))
    except (OSError, UnicodeError, ValueError) as exc:
        raise CommandError(f"Cannot read JSON file {path}: {exc}") from exc


def parse_json(content, label):
    """Downloaded or snapshot bytes as JSON. utf-8-sig also accepts a file that starts with a BOM."""
    try:
        return json.loads(content.decode("utf-8-sig"))
    except (UnicodeError, ValueError) as exc:
        raise CommandError(f"Cannot read the {label} data as JSON: {exc}") from exc


def load_identities(path):
    mapping = read_json(path)
    if not isinstance(mapping, dict):
        raise CommandError("Identity mapping must be an object of stable IDs and name aliases.")
    aliases = {}
    for stable_id, names in mapping.items():
        if not stable_id or not isinstance(names, list) or not names:
            raise CommandError("Each stable ID needs a non-empty list of name aliases.")
        for name in names:
            if not isinstance(name, str) or not name.strip():
                raise CommandError("Identity aliases must be non-empty strings.")
            key = name.strip().casefold()
            if key in aliases:
                raise CommandError(f"Ambiguous identity alias: {name}")
            aliases[key] = stable_id
    return aliases


def source_point(longitude, latitude):
    # GeoDjango points take longitude first, then latitude. Values stay in EPSG:4326.
    if isinstance(longitude, bool) or isinstance(latitude, bool):
        raise ValueError("Boolean coordinates are invalid.")
    if longitude is None or latitude is None or longitude == "" or latitude == "":
        raise ValueError("Missing coordinates.")
    return Point(float(longitude), float(latitude), srid=4326)


class SourceImportCommand(BaseCommand):
    """
    Shared steps of the four import commands. The data comes from the live API by default,
    or from the committed file in data/raw/ with --snapshot. Either way it goes through the
    same checks and the same insert-or-update code, and each run is recorded as a SyncRun.
    Each command supplies load_records(content), parse_record(row) and fetch_live(live).
    import_library_hours adds no records, so it replaces import_records with its own.
    """
    dataset = None
    model = None
    source_kind = None
    uses_study_area = False

    def add_arguments(self, parser):
        parser.add_argument("--manifest", default="data/source-manifest.json")
        parser.add_argument(
            "--snapshot", action="store_true",
            help="Read the committed file in data/raw/ instead of the live API (used by tests and CI).",
        )
        parser.add_argument("--dry-run", action="store_true", help="Validate and roll back all writes.")

    def read_manifest(self, manifest_path):
        manifest_path = Path(manifest_path)
        self.manifest = read_json(manifest_path)
        self.manifest_directory = manifest_path.parent
        try:
            self.entry = self.manifest[self.dataset]
            if not isinstance(self.entry["licence"], str) or not self.entry["licence"].strip():
                raise ValueError("Missing licence.")
            if type(self.entry["source_srid"]) is not int or self.entry["source_srid"] <= 0:
                raise ValueError("source_srid must be an explicit positive EPSG code.")
        except (KeyError, TypeError, ValueError) as exc:
            raise CommandError(f"Invalid {self.dataset} manifest entry: {exc}") from exc

    def metadata(self, source_url, retrieved_at):
        return {
            "source_kind": self.source_kind,
            "source_url": source_url,
            "source_licence": self.entry["licence"],
            "source_retrieved_at": retrieved_at,
            "source_srid": self.entry["source_srid"],
        }

    def load_snapshot(self):
        """The committed file, after checking it is exactly the file the manifest describes."""
        entry = self.entry
        try:
            content = (self.manifest_directory / entry["file"]).read_bytes()
            retrieved = parse_datetime(entry["retrieved_at"])
            expected_hash = entry["sha256"]
            if not retrieved or not timezone.is_aware(retrieved):
                raise ValueError("retrieved_at must be an ISO timestamp with a timezone.")
            if not isinstance(expected_hash, str) or len(expected_hash) != 64:
                raise ValueError("sha256 must contain 64 hexadecimal characters.")
            if hashlib.sha256(content).hexdigest() != expected_hash.lower():
                raise ValueError("Snapshot checksum does not match the manifest.")
            if not isinstance(entry["source_url"], str) or not entry["source_url"].strip():
                raise ValueError("Missing source_url.")
        except (KeyError, TypeError, ValueError, OSError) as exc:
            raise CommandError(f"Invalid {self.dataset} manifest entry: {exc}") from exc
        return content, self.metadata(entry["source_url"], retrieved)

    def load_live(self):
        """A fresh download from the source API. Each record keeps the time it was fetched."""
        if not isinstance(self.entry.get("live"), dict):
            raise CommandError(f"The manifest has no live API settings for {self.dataset}. Use --snapshot.")
        download = self.fetch_live(self.entry["live"])
        return download.content, self.metadata(download.url, download.retrieved_at)

    def handle(self, *args, **options):
        self.options = options
        self.read_manifest(options["manifest"])
        mode = SyncRun.Mode.SNAPSHOT if options["snapshot"] else SyncRun.Mode.LIVE
        # Dry runs change nothing, so they are not recorded.
        run = None if options["dry_run"] else SyncRun.objects.create(dataset=self.dataset, mode=mode)
        try:
            content, metadata = self.load_snapshot() if options["snapshot"] else self.load_live()
            if run:
                run.source_url = metadata["source_url"]
                run.content_sha256 = hashlib.sha256(content).hexdigest()
            counts = self.import_records(content, metadata)
        except Exception as exc:
            if run:
                run.status = SyncRun.Status.FAILED
                run.error = str(exc)
                run.finished_at = timezone.now()
                run.save()
            if isinstance(exc, FetchError):
                raise CommandError(str(exc)) from exc
            raise
        if run:
            run.status = SyncRun.Status.SUCCEEDED
            run.counts = dict(counts)
            run.finished_at = timezone.now()
            run.save()

    def import_records(self, content, metadata):
        """Checks every record and inserts or updates it, all in one transaction. Returns the counts."""
        options = self.options
        records = self.load_records(content)
        if self.uses_study_area:
            try:
                area_entry = self.manifest["dcc-administrative-areas"]
                required_ids = set(load_identities(
                    self.manifest_directory / area_entry["identity_map"],
                ).values())
            except (KeyError, TypeError) as exc:
                raise CommandError("The manifest needs a DCC area identity mapping.") from exc
            imported_ids = set(AdministrativeArea.objects.filter(
                source_dataset="dcc-administrative-areas",
            ).values_list("source_id", flat=True))
            missing = required_ids - imported_ids
            if not required_ids or missing:
                raise CommandError(
                    "Import DCC administrative areas completely before importing locations. "
                    f"Missing IDs: {sorted(missing)}"
                )
        counts = Counter()
        seen = {}
        with transaction.atomic():
            for number, row in enumerate(records, 1):
                counts["read"] += 1
                try:
                    if not isinstance(row, dict):
                        raise ValueError("Each record must be an object.")
                    defaults, issues = self.parse_record(row)
                    source_id = defaults.pop("source_id")
                    defaults = {**metadata, **defaults}
                    candidate = self.model(
                        source_dataset=self.dataset, source_id=source_id, **defaults,
                    )
                    candidate.full_clean(validate_unique=False, validate_constraints=False)
                except (KeyError, TypeError, ValueError, ValidationError, GEOSException, GDALException) as exc:
                    counts["rejected"] += 1
                    self.stderr.write(f"Rejected row {number}: {exc}")
                    continue

                if source_id in seen:
                    if seen[source_id] != defaults:
                        raise CommandError(f"Conflicting duplicate source ID {source_id}; all writes rolled back.")
                    counts["duplicate"] += 1
                    continue
                seen[source_id] = defaults
                for issue in issues:
                    counts["warnings"] += 1
                    self.stderr.write(f"{source_id}: {issue}")

                if self.uses_study_area and not AdministrativeArea.objects.filter(
                    source_dataset="dcc-administrative-areas",
                    boundary__covers=candidate.location,
                ).exists():
                    counts["outside"] += 1
                    self.stderr.write(f"Outside DCC study area: {source_id}")
                    continue

                existing = self.model.objects.filter(
                    source_dataset=self.dataset, source_id=source_id,
                ).first()
                if existing is None:
                    candidate.imported_at = timezone.now()
                    candidate.save()
                    counts["created"] += 1
                else:
                    if getattr(existing, "facility_import_locked", False):
                        defaults = {k: v for k, v in defaults.items() if k not in FACILITY_FIELDS}
                    if getattr(existing, "opening_hours_locked", False):
                        defaults = {k: v for k, v in defaults.items() if k not in OPENING_HOURS_FIELDS}
                    # A new fetch time alone is not a change, otherwise every live sync would
                    # update every record. It is saved together with any real change.
                    changes = {k: v for k, v in defaults.items()
                               if k != "source_retrieved_at" and getattr(existing, k) != v}
                    if changes:
                        changes["source_retrieved_at"] = defaults["source_retrieved_at"]
                        for field, value in changes.items():
                            setattr(existing, field, value)
                        existing.imported_at = timezone.now()
                        existing.save(update_fields=[*changes, "imported_at"])
                        counts["updated"] += 1
                    else:
                        counts["unchanged"] += 1
            if options["dry_run"]:
                transaction.set_rollback(True)
        label = "DRY RUN (rolled back)" if options["dry_run"] else self.dataset
        self.stdout.write(label + ": " + ", ".join(
            f"{key}={counts[key]}" for key in
            ("read", "created", "updated", "unchanged", "duplicate", "outside", "rejected", "warnings")
        ))
        self.report_duplicates()
        return counts

    def report_duplicates(self):
        # The same name can belong to different branches, so report it instead of merging automatically.
        if self.uses_study_area:
            from django.db.models import Count
            from django.db.models.functions import Lower

            candidates = self.model.objects.filter(source_dataset=self.dataset).order_by().annotate(
                folded_name=Lower("name"),
            ).values("folded_name").annotate(total=Count("pk")).filter(total__gt=1)
            for candidate in candidates:
                self.stderr.write(
                    f"Review possible duplicate/shared name: {candidate['folded_name']!r} "
                    f"({candidate['total']} records; not merged)"
                )
