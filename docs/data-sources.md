# Data sources and import decisions

## Scope and schema

The app covers the Dublin City Council (DCC) area. The café download uses a bigger bounding box, and PostGIS `ST_Covers` (GeoDjango `boundary__covers`) then checks each café's point against the full set of imported DCC areas. Points that sit exactly on an area boundary are kept. Cafés inside the area are kept even when their seating is unknown.

The database schema, geometry types, indexes and import pipeline are in [database.md](database.md).

## Sources and licensing

| Dataset | Source and content | CRS and licence |
| --- | --- | --- |
| Libraries | [Libraries DCC](https://data.smartdublin.ie/dataset/dublin-city-libraries), CSV resource `73b280a0-6938-4599-9fac-2b8a370ed7fd`. 24 named library or service records in the downloaded snapshot | The CSV doesn't say which datum it uses, so I read the Latitude/Longitude columns as EPSG:4326 and checked them against the Dublin boundaries. The publisher lists Creative Commons Attribution (`cc-by`) without a version |
| Administrative areas | [Administrative Areas DCC](https://data.smartdublin.ie/dataset/administrative-areas-dcc), GeoJSON resource `13352b23-cc61-495a-9dc7-69416120e04d`. Five committee areas | The file says it is EPSG:2157 (ITM) and has Z values. The publisher lists `cc-by` without a version |
| Cafés | OpenStreetMap contributors, downloaded through the [Britain/Ireland Overpass instance](https://overpass.atownsend.org.uk/api/interpreter). `amenity=cafe` nodes, ways and relations | EPSG:4326. [Open Database Licence 1.0](https://www.openstreetmap.org/copyright) |
| University campus starting points | OpenStreetMap campus elements, looked up through Nominatim and Overpass on 2026-10-29. Each element ID is recorded in [spaces/universities.py](../spaces/universities.py). Campuses are only starting points for a search, not study spaces | EPSG:4326. Open Database Licence 1.0 |

DCC datasets are credited to Dublin City Council / Smart Dublin, with links back to the source. OSM records are credited to **© OpenStreetMap contributors**, with the ODbL link. Anyone exporting records should keep these terms for each source, and should check the ODbL terms before sharing a combined database.

The DCC library description says it was last reviewed in July 2021, and the CSV was published in September 2021. The administrative areas are a 2019 revision. When the catalogue metadata was last updated, or when I downloaded the data, doesn't mean the records were recently checked on the ground. In the same way, the OSM database timestamp and my download time are two different things.

I haven't checked any venue's facilities in person. A `true` value means the source says so explicitly. It doesn't guarantee the facility is available right now.

## Live sync

`python manage.py sync_sources` downloads each dataset from its live API and imports it through the same checks and insert-or-update code as the snapshots. On the server, cron runs it every night, and superusers can also start it from the *Refresh now* button in the admin. The settings for each source are in the `live` part of its entry in `data/source-manifest.json`.

| Dataset | Live API | Details |
| --- | --- | --- |
| Libraries | Smart Dublin **CKAN Action API** (`package_show?id=dublin-city-libraries`) | CKAN lists the dataset's files, and the one CSV file is downloaded. I used the CSV because it keeps the addresses, Eircodes and full-precision coordinates, which the WFS and DataStore versions of this dataset leave out |
| Administrative areas | Smart Dublin **OGC WFS** (`GetFeature`, layer `sd:DCC_5CommitteeAreas_2019_2157`, GeoJSON output) | The same five polygons as the file, in EPSG:2157 with Z values. GDAL transforms them to EPSG:4326, just like the snapshot. They are only synced with `sync_sources --only areas`, or when the database has no areas yet |
| Cafés | **Overpass API** at `overpass-api.de`, with `overpass.atownsend.org.uk` as a backup | The same query as the snapshot (below). If an answer has a `remark` it is incomplete, so the next server is tried, and a partial answer is never imported |
| Library opening hours | **Overpass API**, like the cafés, with the query `nwr["amenity"="library"](53.2,-6.5,53.5,-5.9); out center;` | Runs straight after the libraries. See [Opening hours](#opening-hours) |

Safeguards:

- Before downloading a Smart Dublin dataset, its CKAN record has to still say "Creative Commons Attribution". If the licence changes, the sync stops so someone can read the new terms first.
- Downloads use Python's `urllib`, with a 120-second timeout, a 50 MB limit and a plain `User-Agent` with no personal details. Network errors, 429 and 5xx answers are retried twice (after 2 s and then 4 s). Other errors aren't retried.
- Each dataset is imported in one transaction, and records missing from a download are never deleted. So if a sync fails or only gets part of the data, what's already stored stays as it was.
- A PostgreSQL advisory lock stops two syncs running at the same time.
- Every run is saved as a `SyncRun`, with its mode, status, source address, the SHA-256 of the downloaded data, the counts and any error. `GET /api/sync-status/` reports the latest successful live sync, and the map shows "Study spaces updated … ago".
- A new download time on its own doesn't count as a change, so a second sync of the same data reports every record as `unchanged`. The café import prints the OpenStreetMap database timestamp instead of storing it in every record, because it changes every minute.

I tested this against the real APIs on 28 November 2026 with an empty database. It created 5 areas, 24 libraries and 629 cafés, and a second run reported all of them as unchanged. The café sync took about 55 to 85 seconds, almost all of it waiting for Overpass.

Library and area names have to match the reviewed identity maps (`data/library-identities.json` and `data/area-identities.json`). A new name is rejected with a warning until someone adds it, so a renamed library can't accidentally become a duplicate.

## Opening hours

Opening hours come from OpenStreetMap's `opening_hours` tag. It's the only openly licensed source of hours that can be stored and shared. Commercial sources like Google Places don't allow their data to be stored in another database.

| Space type | Where the hours come from | Coverage (29 November 2026) |
| --- | --- | --- |
| Cafés | The café's own `opening_hours` tag, read by the café import | About a third of named cafés have hours |
| Libraries | The council's CSV has no hours. `import_library_hours` (dataset `osm-library-hours`) reads OpenStreetMap's own library records (`amenity=library`) and matches each one to a council library | 22 of 24 libraries matched, and 14 have readable hours. The Business Information Centre and the Music Library are services inside the Central Library, so they have no OSM record of their own |

**Matching libraries.** For each OSM library, PostGIS finds the council libraries within 500 m, using the same `ST_DistanceSphere` radius search as the API. An OSM library is accepted if its name agrees and it's within **500 m** (for example "Finglas Library" 178 m away, or "Dolphins Barn Public Library" for "Dolphin's Barn Library"), or if it's within **25 m** whatever its name (for example "Phibsborough Library" 3 m from "Phibsboro Library", or "Dublin City Library and Archive" 2 m from "Pearse Street Library"). Two names agree when all the distinctive words of one are in the other, ignoring apostrophes and words like "library", "public" and "Dublin City". A name match wins over a closer library with a different name. Libraries with no match are listed in the command output and keep the hours they had.

**Reading the hours.** [spaces/opening_hours.py](../spaces/opening_hours.py) understands day ranges and lists, several time ranges in a day, closed days (`off`), `24/7` and times past midnight, with rules separated by `;` or by a comma before a day. Public and school holiday rules (`PH`, `SH`) are skipped because the holiday dates aren't known. Anything else, like `sunrise-sunset`, open-ended times (`10:30+`) or month ranges, counts as **unknown** and is never treated as closed. On the snapshot data it read 344 of 348 café values and 42 of 43 library values.

**Corrections.** An administrator can type in checked hours in the admin. That locks them (`opening_hours_locked`) so later imports leave them alone, and the admin asks where they came from (for example the council's web page and the date it was checked). The admin shows the weekly periods it read, so mistakes are easy to spot.

The OSM library snapshot used by the tests and `--snapshot` is `data/raw/osm-libraries.json` (82 elements, downloaded on 29 November 2026 from the regional Overpass instance because the main one was full).

## Snapshot manifest and acquisition

`data/source-manifest.json` records, for each file, the path, the source URL, the exact SHA-256 hash of the downloaded file, the download time with its timezone, the licence and the source EPSG code. The café entry also records the query and the OSM database timestamp.

The snapshots in `data/raw/` are committed together with the manifest and identity maps, so a fresh clone gets exactly the recorded data with `--snapshot`. The tests and CI always use them, because a new Overpass download wouldn't match the recorded checksum. Committing them also keeps an exact copy of the data behind the import counts I report. `.gitattributes` marks `data/raw/**` as `-text`, so Git never changes the line endings and the checksums match on both Windows and Linux. The snapshots are left out of the Docker image, and Compose's source bind mount makes them available to the import commands. The sources' licences allow them to be shared, with the attribution given above and in the manifest. The test fixtures are separate, use clearly made-up places, and are never loaded into the app's database.

To refresh a snapshot from its source, download the files named in the manifest. In PowerShell:

```powershell
New-Item -ItemType Directory -Force data/raw | Out-Null
$manifest = Get-Content -Raw -Encoding UTF8 data/source-manifest.json | ConvertFrom-Json
Invoke-WebRequest -UseBasicParsing -Uri $manifest.'dcc-libraries'.source_url -OutFile data/raw/libraries.csv
Invoke-WebRequest -UseBasicParsing -Uri $manifest.'dcc-administrative-areas'.source_url -OutFile data/raw/areas.geojson
$query = $manifest.'osm-cafes'.query
$url = $manifest.'osm-cafes'.source_url + '?data=' + [uri]::EscapeDataString($query)
Invoke-WebRequest -UseBasicParsing -Uri $url -TimeoutSec 60 -OutFile data/raw/cafes.json
Get-FileHash data/raw/libraries.csv,data/raw/areas.geojson,data/raw/cafes.json -Algorithm SHA256
```

The Overpass query is:

```overpass
[out:json][timeout:25];
nwr["amenity"="cafe"](53.2,-6.5,53.5,-5.9);
out center;
```

Overpass is a free public service, so it's important to follow each server's usage policy and to back off after errors. Several servers were full or timed out while I was developing this, which is why the live sync retries, falls back to a second server, and only runs once a night. The tests never use the network. They use the snapshots, or fake API answers for the live code.

A fresh download will often have a different hash from the recorded one. In that case, check the new file and then update its hash, download time, source URL or query, and source CRS in the manifest. Don't turn off the checksum check, and don't overwrite an old snapshot before keeping the file needed to reproduce an earlier import. Overpass errors that come back as a JSON `remark` are rejected, even if some elements came back too.

Always read JSON as UTF-8. The default `Get-Content` encoding in Windows PowerShell 5.1 can break accented names and currency symbols. The Python importers always use UTF-8 (with an optional BOM), and the commands read the original bytes instead of letting PowerShell re-save the JSON.

## Identity and duplicates

Both models have a unique rule on `(source_dataset, source_id)`.

- OSM IDs include the element type, so `node/123`, `way/123` and `relation/123` are three different records.
- The library CSV has no permanent ID column, so `data/library-identities.json` gives the 24 libraries fixed IDs, each with its list of accepted source names. These are IDs I made for the app, not IDs from DCC.
- `data/area-identities.json` gives fixed IDs to the five official area names.
- These IDs must never be regenerated when a name changes. Instead, a reviewed alias is added under the existing ID. New or unclear aliases need a review, and records are never matched by row position or by a hash of the record.
- If the same source ID appears twice in one file with identical data, it is counted once. If the two copies differ, the command stops and rolls everything back.
- Imported records with the same name are reported as possible duplicates or shared names, not merged automatically. Chain branches and library services in the same building can genuinely share names, addresses or coordinates.
- The unique source ID stops an import from creating duplicates when it runs again. It doesn't prove that two different OSM elements are two different real places, which would need a manual check.
- A record is never deleted automatically just because it's missing from a later snapshot.

DCC lists the Central Library, the Music Library and the Business Information Centre as separate records, and some of them share an address. So the counts are counts of source records, not a checked count of separate buildings.

## Geometry handling and data quality

Model validation rejects geometry that is empty, not finite, out of range, invalid or three-dimensional. Points are built as `Point(longitude, latitude, srid=4326)`. If latitude and longitude were swapped but still gave a valid point somewhere in the world, the study-area check would reject it.

Importing the boundaries:

1. Compare the CRS the file declares (if any) with the EPSG code in the manifest.
2. Use GDAL to remove the Z values on purpose, and record `source_geometry_had_z` next to the original source properties.
3. Transform from the source CRS to EPSG:4326, then turn each Polygon into a MultiPolygon.
4. Validate the result before saving.

The downloaded DCC file has self-intersections in **NORTH WEST** and **CENTRAL**. By default the command reports and rejects invalid features. For this snapshot, which I looked at, `--repair-invalid` applies PostGIS `ST_MakeValid`, keeps the polygon parts and turns them into a MultiPolygon. It records the original problem and the repair method in `source_attributes.geometry_repair`, and reports each repair. The raw source file isn't changed. The repaired geometry still has to pass validation, and this doesn't claim that the source itself has been corrected.

Location imports need every area ID in the identity map to be present, so a half-imported set of boundaries can't quietly leave locations out.

OSM node coordinates are used as they are. For ways and relations, `out center` gives the centre of the bounding box, which isn't the entrance and isn't even guaranteed to be inside the building. `location_method=osm_center` records this, and a centre close to a boundary could end up on the wrong side of it. No geocoding or guessed coordinates are used.

Cafés with no name, and records with no usable coordinates, are reported and rejected. Unknown seating on its own is never a reason to reject a café.

## Facility mapping

All five facility fields are nullable Booleans:

| Value | Meaning |
| --- | --- |
| `True` | The source explicitly says yes |
| `False` | The source explicitly says no |
| SQL `NULL` / Python `None` | Missing, unclear, unsupported, conditional or conflicting information |

The original OSM tags are kept in `source_attributes.tags`, and libraries keep all their CSV columns unchanged in `source_attributes`. A library description that mentions computers or the internet doesn't count as proof of Wi-Fi, sockets or being allowed to use a laptop.

| Field | Mapping |
| --- | --- |
| `indoor_seating` | `indoor_seating=yes/no`. `bar_table` and unsupported values stay unknown |
| `outdoor_seating` | `yes/no`. Documented seating locations like `sidewalk`, `terrace`, `patio` and `garden` count as yes, and supported combinations of positive values separated by semicolons are accepted |
| `has_wifi` | `internet_access=wlan` (including supported combinations) and an explicit `wifi=yes/free` count as yes. `internet_access=no` or `wifi=no` count as no, unless another tag contradicts them |
| `has_outlets` | An explicit `power_supply=yes/no`, or a positive count or "yes" for a recognised mains socket type on the café itself (`socket:typea` to `typeo`, `schuko`, and `bs1363`, which is OSM's key for the Irish/UK type G socket). EV chargers, USB sockets, `electricity=yes` and `service:electricity` don't count as laptop outlets |
| `laptop_allowed` | An explicit `laptop=yes/no`. `restricted` and conditional rules stay unknown |

A general `internet_access=yes`, wired internet or public computers don't prove there's Wi-Fi. A zero count for one socket type doesn't prove there are no outlets at all. Conditional or seasonal tags and conflicting tags stay unknown and are reported. And even when a facility exists, that doesn't mean it's free.

Mapping references: [indoor seating](https://wiki.openstreetmap.org/wiki/Key:indoor_seating), [outdoor seating](https://wiki.openstreetmap.org/wiki/Key:outdoor_seating), [internet access](https://wiki.openstreetmap.org/wiki/Key:internet_access), [Wi-Fi](https://wiki.openstreetmap.org/wiki/Key:wifi), [power supply](https://wiki.openstreetmap.org/wiki/Key:power_supply), [socket types](https://wiki.openstreetmap.org/wiki/Key:socket:*), [laptop restrictions](https://wiki.openstreetmap.org/wiki/Key:laptop).

Confirmed indoor seating uses exactly this ORM condition:

```python
StudySpace.objects.filter(space_type="cafe", indoor_seating=True)
```

The full list of cafés still includes the ones where seating is false or unknown. Outdoor seating doesn't count towards the indoor seating filter. The API's `indoor_seating=true` filter and the map's "Indoor seating" filter use the same condition.

## Importing and administrator corrections

```powershell
docker compose exec web /usr/local/bin/python manage.py migrate
docker compose exec web /usr/local/bin/python manage.py sync_sources               # live APIs
docker compose exec web /usr/local/bin/python manage.py sync_sources --snapshot    # committed files
docker compose exec web /usr/local/bin/python manage.py import_administrative_areas --snapshot --repair-invalid --dry-run
```

Run a sync twice to check that the counts come back unchanged. The import commands accept `--snapshot`, `--manifest PATH` and `--dry-run`, and `sync_sources` accepts `--only areas libraries library-hours cafes`, `--snapshot` and `--manifest`. Paths inside a manifest are relative to the manifest's own folder. Each command reports how many records were read, created, updated, unchanged, duplicate, outside, rejected, and how many warnings there were.

Broken files or metadata fail before anything is written. Invalid single records are reported and skipped. Two records with the same ID but different data stop the whole transaction, and `--dry-run` rolls back everything. Records are validated before they are saved. Importing the same file again doesn't change `imported_at`, but a change to a source-owned field or to the provenance does.

The Django admin needs a login and the right model permissions. It has filters for the type and for Yes/No/Unknown facilities. The provenance and the raw source attributes are read-only. On imported records, the name, type, location, address and description are read-only too, because the next import would overwrite any manual edit.

Editing a facility in the admin automatically protects **all five facility values**, records when they were checked, and requires notes on the evidence. Imports still refresh the raw source attributes and provenance, but leave the protected facility values alone. To let the source control the facilities again, save the record with the lock unticked and no facility changes at the same time, then run the import again. Changing a protected value back to unknown is allowed.

This is a lock on the whole group of facilities on purpose, not a history of each field. The source kind still says where the record came from, and the lock, notes and check date show that its facilities are now maintained by hand.

## Testing

The import and facility-mapping tests use temporary manifests and made-up fixtures with a separate PostGIS test database, and they never use the network. The live sync tests ([test_sync.py](../spaces/tests/test_sync.py)) replace the network with fake API answers, and the download code refuses to run in tests unless it has been faked. They cover running an import again, manual protection, non-finite and swapped coordinates, conflicting IDs, incomplete answers, a changed licence and the CRS transformation. The full test suite and results are in [testing.md](testing.md).

(This document was made with assistance from OpenAI Codex)
