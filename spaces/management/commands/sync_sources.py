"""
Fetches every source from its live API and updates PostGIS, one SyncRun per source.

  python manage.py sync_sources                  libraries, their hours, then cafés (areas too if none are stored yet)
  python manage.py sync_sources --only areas     just the area boundaries, which rarely change
  python manage.py sync_sources --snapshot       the committed files instead of the live APIs

It is run each night by cron on the server, and by the admin "Refresh now" button.
"""
from contextlib import contextmanager

from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandError
from django.db import connection

from spaces.models import AdministrativeArea

# The import command for each source, in the order they must run. Libraries and cafés
# are checked against the area boundaries, so areas always come first. Library hours
# are added to libraries that already exist, so they come straight after them.
SOURCES = {
    "areas": "import_administrative_areas",
    "libraries": "import_libraries",
    "library-hours": "import_library_hours",
    "cafes": "import_cafes",
}
# Any fixed number works. PostgreSQL uses it to name the lock that stops two syncs overlapping.
SYNC_LOCK_ID = 26_2026


@contextmanager
def sync_lock():
    """
    A PostgreSQL advisory lock, held for the whole sync. If the nightly sync and the
    admin button start at the same time, the second one stops instead of running twice.
    """
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_try_advisory_lock(%s)", [SYNC_LOCK_ID])
        acquired = cursor.fetchone()[0]
    if not acquired:
        raise CommandError("Another sync is already running. Try again when it has finished.")
    try:
        yield
    finally:
        with connection.cursor() as cursor:
            cursor.execute("SELECT pg_advisory_unlock(%s)", [SYNC_LOCK_ID])


class Command(BaseCommand):
    help = "Fetch the live source APIs and update PostGIS (areas if needed, then libraries, their hours and cafés)."

    def add_arguments(self, parser):
        parser.add_argument("--only", nargs="+", choices=list(SOURCES), help="Sync only these sources.")
        parser.add_argument("--snapshot", action="store_true", help="Use the committed files, not the live APIs.")
        parser.add_argument("--manifest", default="data/source-manifest.json")

    def handle(self, *args, **options):
        if options["only"]:
            chosen = [name for name in SOURCES if name in options["only"]]
        else:
            # Boundaries rarely change, so they are only synced when asked, or when a
            # fresh database has none yet. This lets one command fill an empty database.
            chosen = ["libraries", "library-hours", "cafes"]
            if not AdministrativeArea.objects.exists():
                chosen.insert(0, "areas")

        failed = []
        with sync_lock():
            for name in chosen:
                self.stdout.write(f"Syncing {name}…")
                extra = {"repair_invalid": True} if name == "areas" else {}
                try:
                    call_command(
                        SOURCES[name], snapshot=options["snapshot"], manifest=options["manifest"],
                        stdout=self.stdout, stderr=self.stderr, **extra,
                    )
                except CommandError as error:
                    # One failed source must not stop the others. Its old data stays in place.
                    failed.append(name)
                    self.stderr.write(f"{name} failed: {error}")
        if failed:
            raise CommandError(f"Sync finished with failures: {', '.join(failed)}. See the sync runs in the admin.")
        self.stdout.write(self.style.SUCCESS(f"Sync finished: {', '.join(chosen)}."))
