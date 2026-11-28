"""
Starting a sync from the admin, and reporting how fresh the data is.

The admin "Refresh now" button runs sync_sources in a background thread, because a café
download can take over a minute, longer than Gunicorn lets a request run (30 s).
The page returns at once and the sync-run list shows the result when it is done.
"""
import logging
import threading
from datetime import timedelta
from io import StringIO

from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import connection
from django.utils import timezone

from .models import SyncRun

logger = logging.getLogger(__name__)

# The datasets the map's study spaces come from. Areas are left out because they are
# only synced when asked, so their age says nothing about the study-space data.
STUDY_SPACE_DATASETS = ("dcc-libraries", "osm-cafes")
DATASETS = ("dcc-administrative-areas", *STUDY_SPACE_DATASETS)
# A run still marked "running" after this long was stopped part way (for example by a
# restart), so it no longer blocks the button.
STALE_AFTER = timedelta(minutes=30)


def sync_in_progress():
    return SyncRun.objects.filter(
        status=SyncRun.Status.RUNNING, started_at__gte=timezone.now() - STALE_AFTER,
    ).exists()


def start_background_sync():
    """Starts sync_sources in a background thread. Returns False if a sync is already running."""
    if sync_in_progress():
        return False
    threading.Thread(target=run_sync, name="studysmart-sync", daemon=True).start()
    return True


def run_sync():
    """The background thread's work. Every result and error is stored in that source's SyncRun."""
    try:
        call_command("sync_sources", stdout=StringIO(), stderr=StringIO())
    except CommandError as error:
        logger.warning("Background sync finished with problems: %s", error)
    except Exception:
        logger.exception("Background sync stopped unexpectedly.")
    finally:
        connection.close()  # The thread has its own database connection.


def sync_status():
    """
    The latest successful live sync of each dataset, and the study-space data's age.
    data_refreshed_at is the older of the libraries' and cafés' latest live syncs, so
    the map never claims the data is fresher than its oldest part. It is None until
    both have been synced live at least once (a snapshot import is not a refresh).
    """
    datasets = []
    for dataset in DATASETS:
        success = SyncRun.objects.filter(
            dataset=dataset, mode=SyncRun.Mode.LIVE, status=SyncRun.Status.SUCCEEDED,
        ).order_by("-finished_at").first()
        latest = SyncRun.objects.filter(dataset=dataset).first()
        datasets.append({
            "dataset": dataset,
            "last_live_sync": success.finished_at if success else None,
            "latest_run_status": latest.status if latest else None,
        })
    refreshed = [item["last_live_sync"] for item in datasets if item["dataset"] in STUDY_SPACE_DATASETS]
    return {
        "data_refreshed_at": min(refreshed) if all(refreshed) else None,
        "sync_in_progress": sync_in_progress(),
        "datasets": datasets,
    }
