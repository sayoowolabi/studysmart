"""
Fetching each dataset from its live API. The settings for each source are in the "live"
part of its entry in data/source-manifest.json.

  Libraries  CKAN Action API (package_show) finds the current CSV file, which is then downloaded.
  Areas      OGC WFS GetFeature from Smart Dublin's GeoServer, as GeoJSON in the source CRS.
  Cafés      Overpass API, the query service for OpenStreetMap, with a second server as a fallback.

The Smart Dublin datasets are also looked up in CKAN to check their licence. If the
publisher changes it, the sync stops so that a person can review the new terms.
"""
import json
import urllib.parse
from dataclasses import dataclass
from datetime import datetime

from django.utils import timezone

from .http import FetchError, fetch


@dataclass
class Download:
    content: bytes
    url: str
    retrieved_at: datetime


def ckan_package(live):
    """The dataset's CKAN record, after checking the licence is still the expected one."""
    url = f"{live['ckan_api']}?{urllib.parse.urlencode({'id': live['package']})}"
    try:
        answer = json.loads(fetch(url))
        package = answer["result"]
        licence = package.get("license_title") or ""
    except (ValueError, KeyError, TypeError) as error:
        raise FetchError(f"{url} did not return a CKAN package: {error}") from error
    if not answer.get("success"):
        raise FetchError(f"CKAN reported a failure for {live['package']}.")
    if live["licence_must_contain"].casefold() not in licence.casefold():
        raise FetchError(
            f"The licence of {live['package']} is now {licence!r}. Review it before syncing again."
        )
    return package


def fetch_ckan_resource(live):
    """Downloads the dataset's file in the wanted format (for example CSV)."""
    package = ckan_package(live)
    urls = [resource.get("url") for resource in package.get("resources", [])
            if str(resource.get("format", "")).casefold() == live["format"].casefold()]
    if len(urls) != 1 or not urls[0]:
        raise FetchError(f"Expected one {live['format']} file in {live['package']}, found {len(urls)}.")
    retrieved_at = timezone.now()
    return Download(fetch(urls[0]), urls[0], retrieved_at)


def fetch_wfs(live):
    """GetFeature for one layer as GeoJSON. The server keeps its own CRS, and the import command transforms it with GDAL."""
    ckan_package(live)  # Licence check only.
    query = urllib.parse.urlencode({
        "service": "WFS", "version": "2.0.0", "request": "GetFeature",
        "typeNames": live["layer"], "outputFormat": "application/json",
    })
    url = f"{live['wfs_url']}?{query}"
    retrieved_at = timezone.now()
    return Download(fetch(url), url, retrieved_at)


def fetch_overpass(live, query):
    """
    Sends the Overpass query to each server in turn until one gives a complete answer.
    A response with a "remark" (for example a timeout on the server) is incomplete, so
    the next server is tried rather than importing part of the data.
    """
    problems = []
    for endpoint in live["endpoints"]:
        retrieved_at = timezone.now()
        try:
            content = fetch(endpoint, form={"data": query})
            remark = json.loads(content).get("remark")
        except FetchError as error:
            problems.append(str(error))
            continue
        except (ValueError, AttributeError) as error:
            problems.append(f"{endpoint} did not return Overpass JSON: {error}")
            continue
        if remark:
            problems.append(f"{endpoint} returned an incomplete answer: {remark}")
            continue
        return Download(content, endpoint, retrieved_at)
    raise FetchError("No Overpass server gave a complete answer. " + " | ".join(problems))
