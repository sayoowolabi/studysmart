"""
Opening hours for the council libraries, taken from OpenStreetMap.

The council's library list has no opening hours, but OpenStreetMap has its own library
records and many of them have hours. PostGIS finds the OSM libraries near each council
library, and one is accepted as the same library when
  its name agrees and it is within NAME_MATCH_M (500 m), for example "Finglas Library"
  178 m away, because a matching library name nearby is strong evidence, or
  it is within SAME_PLACE_M (25 m) whatever its name, for example "Phibsborough Library"
  3 m from "Phibsboro Library", because two libraries do not stand on the same spot.
A name match is preferred over a nearer library with another name. Hours an administrator
has checked and locked are never changed, and a library with no match keeps its hours.
"""
import re
from collections import Counter

from django.core.management.base import CommandError
from django.db import transaction

from spaces.importers.common import SourceImportCommand, parse_json, source_point
from spaces.importers.live import fetch_overpass
from spaces.models import StudySpace
from spaces.spatial import spaces_within

NAME_MATCH_M = 500
SAME_PLACE_M = 25
# Words that say nothing about which library it is, so they are ignored when comparing names.
GENERIC_WORDS = {"library", "libraries", "public", "branch", "the", "and", "dublin", "city", "council", "dcc"}


def name_words(name):
    # Apostrophes are dropped, so "Dolphin's Barn" and "Dolphins Barn" give the same words.
    words = re.findall(r"[a-z0-9]+", re.sub(r"['’]", "", name.casefold()))
    return {word for word in words if word not in GENERIC_WORDS}


def names_agree(first, second):
    """True when the distinctive words of one name are all in the other, such as {"central"} and {"central"}."""
    a, b = name_words(first), name_words(second)
    return bool(a and b) and (a <= b or b <= a)


class Command(SourceImportCommand):
    help = "Add OpenStreetMap opening hours to the council libraries (live from Overpass, or --snapshot)."
    dataset = "osm-library-hours"
    model = StudySpace
    source_kind = "osm"

    def fetch_live(self, live):
        return fetch_overpass(live, self.entry["query"])

    def import_records(self, content, metadata):
        """Matches OSM libraries to council libraries and copies their hours. Returns the counts."""
        document = parse_json(content, "Overpass")
        if not isinstance(document, dict) or not isinstance(document.get("elements"), list):
            raise CommandError("Expected an Overpass JSON document with an elements list.")
        if document.get("remark"):
            raise CommandError("Overpass reported an incomplete answer, so no hours were changed.")
        libraries = StudySpace.objects.filter(source_dataset="dcc-libraries")
        if not libraries.exists():
            raise CommandError("Import the council libraries before their opening hours.")

        # For each council library, every acceptable OSM library: (name agrees, distance, element).
        candidates = {}
        counts = Counter()
        for element in document["elements"]:
            tags = element.get("tags") or {}
            coordinates = element if element.get("type") == "node" else element.get("center") or {}
            if tags.get("amenity") != "library" or not tags.get("name"):
                continue
            counts["read"] += 1
            try:
                point = source_point(coordinates.get("lon"), coordinates.get("lat"))
            except (TypeError, ValueError):
                counts["rejected"] += 1
                continue
            for library in spaces_within(libraries, point, NAME_MATCH_M):
                agrees = names_agree(library.name, tags["name"])
                if agrees or library.distance.m <= SAME_PLACE_M:
                    candidates.setdefault(library.pk, []).append((agrees, library.distance.m, element))

        with transaction.atomic():
            for library in libraries:
                # Name matches first, then the nearest.
                matches = sorted(candidates.get(library.pk, []), key=lambda match: (not match[0], match[1]))
                if not matches:
                    counts["unmatched"] += 1
                    self.stderr.write(f"No OpenStreetMap library matched {library.name!r}.")
                    continue
                counts["matched"] += 1
                if library.opening_hours_locked:
                    counts["locked"] += 1
                    continue
                element = matches[0][2]
                opening_hours = element["tags"].get("opening_hours", "").strip()
                source = f"https://www.openstreetmap.org/{element['type']}/{element['id']}" if opening_hours else ""
                if (library.opening_hours, library.opening_hours_source) == (opening_hours, source):
                    counts["unchanged"] += 1
                    continue
                library.opening_hours, library.opening_hours_source = opening_hours, source
                library.save(update_fields=["opening_hours", "opening_hours_source"])
                counts["updated"] += 1
            if self.options["dry_run"]:
                transaction.set_rollback(True)
        with_hours = libraries.filter(hours_known=True).count()
        self.stdout.write(f"{self.dataset}: " + ", ".join(
            f"{key}={counts[key]}" for key in ("read", "matched", "updated", "unchanged", "locked", "unmatched", "rejected")
        ) + f". {with_hours} of {libraries.count()} libraries now have readable hours.")
        return counts
