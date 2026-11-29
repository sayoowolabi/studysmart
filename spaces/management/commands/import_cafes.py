# AI assistance (Claude): added the Overpass response checks and the conversion of named OSM cafés into StudySpace records.
from django.core.management.base import CommandError

from spaces.importers.common import SourceImportCommand, parse_json, source_point
from spaces.importers.live import fetch_overpass
from spaces.importers.osm import parse_facilities
from spaces.models import StudySpace


class Command(SourceImportCommand):
    help = "Import all usable OSM cafe records in DCC (live from Overpass, or --snapshot), including unknown-seat cafes."
    dataset = "osm-cafes"
    model = StudySpace
    source_kind = "osm"
    uses_study_area = True

    def fetch_live(self, live):
        return fetch_overpass(live, self.entry["query"])

    def load_records(self, content):
        if self.entry["source_srid"] != 4326:
            raise CommandError("OSM coordinates must be EPSG:4326.")
        document = parse_json(content, "Overpass")
        if not isinstance(document, dict) or not isinstance(document.get("elements"), list):
            raise CommandError("Expected an Overpass JSON document with an elements list.")
        if document.get("remark"):
            raise CommandError("Overpass reported an incomplete/error response; refusing partial import.")
        # How current the OpenStreetMap copy was. It is the same for every café in the answer,
        # so it is reported once here rather than stored in each record, where it would make
        # every café look changed on every sync.
        self.stdout.write(f"OpenStreetMap data as of {document.get('osm3s', {}).get('timestamp_osm_base', 'unknown')}")
        return document["elements"]

    def parse_record(self, row):
        element_type, element_id = row["type"], row["id"]
        if element_type not in {"node", "way", "relation"} or type(element_id) is not int or element_id <= 0:
            raise ValueError("A valid OSM element type and positive integer ID are required.")
        tags = row["tags"]
        if not isinstance(tags, dict) or tags.get("amenity") != "cafe":
            raise ValueError("Element must explicitly have amenity=cafe.")
        if not all(isinstance(key, str) and isinstance(value, str) for key, value in tags.items()):
            raise ValueError("OSM tag keys and values must be strings.")
        name = tags.get("name", "").strip()
        if not name:
            raise ValueError("Cafe has no name; no real-world name will be invented.")
        coordinates = row if element_type == "node" else row["center"]
        if not isinstance(coordinates, dict):
            raise ValueError("Missing representative centre coordinates.")
        location = source_point(coordinates.get("lon"), coordinates.get("lat"))
        facilities, issues = parse_facilities(tags)
        opening_hours = tags.get("opening_hours", "").strip()
        address_parts = [
            " ".join(tags[key] for key in ("addr:housenumber", "addr:street") if tags.get(key)),
            tags.get("addr:city", ""), tags.get("addr:postcode", ""),
        ]
        return {
            "source_id": f"{element_type}/{element_id}",
            "source_url": f"https://www.openstreetmap.org/{element_type}/{element_id}",
            "name": name, "space_type": "cafe", "location": location,
            "location_method": "source_point" if element_type == "node" else "osm_center",
            "address": ", ".join(part for part in address_parts if part),
            "description": tags.get("description", ""),
            "opening_hours": opening_hours,
            "opening_hours_source": f"https://www.openstreetmap.org/{element_type}/{element_id}" if opening_hours else "",
            "source_attributes": {"tags": tags, "osm_type": element_type, "osm_id": element_id},
            **facilities,
        }, issues
