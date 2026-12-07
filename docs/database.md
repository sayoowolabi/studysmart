# Database

StudySmart stores its data in PostgreSQL 17 with PostGIS 3.6. The schema is defined by Django models in [spaces/models.py](../spaces/models.py) and [social/models.py](../social/models.py), and created by five migrations: three in [spaces/migrations/](../spaces/migrations/) (the study spaces and areas, the sync log, opening hours) and two in [social/migrations/](../social/migrations/) (friend requests, study sessions). The rest of the database (users, permissions, Django's login sessions, admin log) is Django's standard schema.

## Schema

```mermaid
erDiagram
    StudySpace {
        bigint id PK
        varchar name "required"
        varchar space_type "library or cafe; check constraint; B-tree index"
        geometry location "Point, SRID 4326; GiST index"
        varchar location_method "source_point, osm_center or manual"
        text address
        text description
        boolean indoor_seating "nullable: unknown"
        boolean outdoor_seating "nullable: unknown"
        boolean has_wifi "nullable: unknown"
        boolean has_outlets "nullable: unknown"
        boolean laptop_allowed "nullable: unknown"
        boolean facility_import_locked
        text facility_verification_notes
        timestamptz facility_verified_at
        text opening_hours "OpenStreetMap format; empty when not recorded"
        varchar opening_hours_source
        boolean opening_hours_locked
        boolean hours_known "set on save from opening_hours"
        varchar source_dataset "unique with source_id"
        varchar source_id "unique with source_dataset"
        varchar source_kind "official, osm, manual or demo"
        varchar source_url
        varchar source_licence
        timestamptz source_retrieved_at
        integer source_srid
        jsonb source_attributes "original source record"
        timestamptz imported_at
    }
    AdministrativeArea {
        bigint id PK
        varchar name "required"
        geometry boundary "MultiPolygon, SRID 4326; GiST index"
        varchar source_dataset "unique with source_id"
        varchar source_id "unique with source_dataset"
        varchar source_kind
        varchar source_url
        varchar source_licence
        timestamptz source_retrieved_at
        integer source_srid
        jsonb source_attributes
        timestamptz imported_at
    }
    AdministrativeArea ||..o{ StudySpace : "contains (spatial, ST_CoveredBy; no foreign key)"
    StudySpace ||--o{ OpeningPeriod : "opening_periods"
    OpeningPeriod {
        bigint id PK
        bigint space_id FK "cascade delete"
        smallint weekday "0 Monday to 6 Sunday"
        smallint opens "minutes after midnight"
        smallint closes "minutes after midnight, up to 1440"
    }
    AuthUser ||--o{ FriendRequest : "from_user, to_user"
    AuthUser {
        integer id PK
        varchar username "unique; Django's auth_user table"
    }
    FriendRequest {
        bigint id PK
        integer from_user_id FK "cascade delete"
        integer to_user_id FK "cascade delete"
        varchar status "pending or accepted"
        timestamptz created
    }
    AuthUser ||--o{ StudySession : "host"
    AuthUser ||--o{ SessionMember : "user"
    StudySession ||--o{ SessionMember : "members"
    StudySpace |o--o{ StudySession : "suggested_space"
    StudySession {
        bigint id PK
        integer host_id FK "cascade delete"
        bigint suggested_space_id FK "nullable; emptied if the space is deleted"
        boolean open_now
        timestamptz created
        timestamptz expires_at "3 hours after it starts"
    }
    SessionMember {
        bigint id PK
        bigint session_id FK "cascade delete"
        integer user_id FK "cascade delete"
        geometry location "nullable Point, 4326"
        boolean show_exact "default false"
        timestamptz shared_at "nullable"
    }
    SyncRun {
        bigint id PK
        varchar dataset "dcc-libraries, osm-cafes or dcc-administrative-areas"
        varchar mode "live or snapshot"
        varchar status "running, succeeded or failed"
        timestamptz started_at
        timestamptz finished_at "nullable while running"
        varchar source_url
        varchar content_sha256 "of the downloaded data"
        jsonb counts "read, created, updated, unchanged, ..."
        text error
    }
```

`SyncRun` has no foreign keys. It is a log of imports, one row per dataset per run, written by the import commands and shown read-only in the admin. An index on `(dataset, status, finished_at)` serves the sync-status endpoint's "latest successful run" queries.

### Models

Both models inherit the abstract `SourceRecord` class, which adds the provenance fields (`source_*` and `imported_at`) without creating a separate table.

**StudySpace**: one row per library or café.

| Field | Type | Rules |
| --- | --- | --- |
| `id` | bigint | Primary key |
| `name` | varchar(255) | Not blank |
| `space_type` | varchar(10) | `library` or `cafe`, enforced by a database check constraint |
| `location` | geometry(Point, 4326) | Two-dimensional, finite, within longitude/latitude ranges (`validate_point`) |
| `location_method` | varchar(20) | `source_point` (coordinates from the source), `osm_center` (approximate centre of an OSM way or relation) or `manual` |
| `address`, `description` | text | Optional |
| `indoor_seating`, `outdoor_seating`, `has_wifi`, `has_outlets`, `laptop_allowed` | boolean, nullable | `true` confirmed, `false` confirmed absent, `NULL` unknown |
| `facility_import_locked` | boolean | When true, imports do not change the five facilities |
| `facility_verification_notes` | text | Required while the lock is on |
| `facility_verified_at` | timestamptz | Set automatically when an administrator changes a facility |
| `opening_hours` | text | The hours in OpenStreetMap's format, from the café's OSM tag or a matched OSM library. Empty when not recorded |
| `opening_hours_source` | varchar | Where the hours came from: the OSM element, or a web page and date for hours checked by an administrator |
| `opening_hours_locked` | boolean | When true, imports don't change the hours. Needs `opening_hours_source` |
| `hours_known` | boolean | Set by `save()`: true when `opening_hours` could be read. False means unknown, never closed |
| provenance fields | see below | |

**AdministrativeArea**: one row per Dublin City Council administrative area (five in the current data).

| Field | Type | Rules |
| --- | --- | --- |
| `id` | bigint | Primary key |
| `name` | varchar(255) | Not blank |
| `boundary` | geometry(MultiPolygon, 4326) | Two-dimensional, valid, within longitude/latitude ranges (`validate_boundary`) |
| provenance fields | see below | |

**Provenance fields** (both models)

| Field | Meaning |
| --- | --- |
| `source_dataset` | Which import produced the row: `dcc-libraries`, `osm-cafes`, `dcc-administrative-areas`, or `manual` |
| `source_id` | The record's stable identifier within that dataset, for example `way/970119309` or `ballyfermot-library`. Manual records get a random UUID |
| `source_kind` | `official`, `osm`, `manual` or `demo` |
| `source_url`, `source_licence` | Where the record came from and its licence, kept for attribution |
| `source_retrieved_at` | When the record's current values were downloaded. A sync that finds no change leaves it as it is, and the time of the latest check is in `SyncRun` |
| `source_srid` | The coordinate system of the original data (4326, or 2157 for the area boundaries) |
| `source_attributes` | The original source record, unchanged (CSV columns or OSM tags), plus any geometry-repair record |
| `imported_at` | When an import last created or changed the row |

**OpeningPeriod**: one row per opening period per weekday, rebuilt by `StudySpace.save()` whenever `opening_hours` changes (in the same transaction). For example `Mo-Fr 09:00-17:00` becomes five rows with `opens = 540` and `closes = 1020`. A period past midnight, such as `18:00-02:00`, becomes two rows, one on each day. The open-now filter asks PostgreSQL whether a row covers the current weekday and minute (`EXISTS`), so it runs in the database before `ORDER BY` and `LIMIT`. The raw text stays the source of truth, so the rows can always be rebuilt.

**User accounts** use Django's built-in `auth_user` table, so they needed no new table. Only `username` and `password` are filled in. The password column holds a PBKDF2-SHA256 hash, never the password itself. `email`, `first_name` and `last_name` stay empty. Friends and study sessions link to it with foreign keys that are deleted with the user.

**FriendRequest**: one row per pair of people. `pending` is a request and `accepted` is a friendship. Rejecting, cancelling or removing a friend deletes the row, and so does deleting either account.

**StudySession** and **SessionMember**: a session and the people in it. `location` is empty until a person shares it, and `clear_expired_sessions` deletes old sessions with their locations. Distances use `geography`, so they are in metres. The search casts each space's point to `geography`, so it does not use the GiST index, which is fine for about 650 rows.

### Relationships

`OpeningPeriod` belongs to one `StudySpace` (foreign key, deleted with it). There is **no foreign key** between `StudySpace` and `AdministrativeArea`. Which area contains a study space is a spatial relationship, computed with `ST_CoveredBy` when the area coverage endpoint is called. This keeps counts correct after any import or edit, with no stored value to go stale. A point exactly on a shared boundary is counted in both areas.

## Coordinate reference systems

- All stored geometry uses **EPSG:4326** (WGS 84 longitude/latitude), the coordinate system of the libraries, the OSM data and Leaflet. Stored geometry is never transformed at query time. The only projection during a query happens inside `ST_Buffer` on `geography`, for the search circle.
- The administrative-area file is in **EPSG:2157** (Irish Transverse Mercator) and includes Z values. The import checks that the file's declared CRS matches the manifest, removes the Z dimension, transforms to EPSG:4326 with GDAL, converts polygons to multipolygons and validates the result. The original SRID is kept in `source_srid`.
- Two source boundaries are self-intersecting. They are imported only with the explicit `--repair-invalid` flag, which applies PostGIS `ST_MakeValid` and records the original validity reason in `source_attributes`.
- Points are built as `Point(longitude, latitude, srid=4326)`. The API exposes plain `latitude` and `longitude` fields, so clients never deal with axis order.
- Distances use `ST_DistanceSphere`, which returns metres for longitude/latitude geometry. Compared with the more exact spheroid, the error is under 0.5% at city scale.

## Indexes and constraints

Read from the running database (`pg_indexes`, `pg_constraint`):

| Table | Index or constraint | Kind | Purpose |
| --- | --- | --- | --- |
| `spaces_studyspace` | `spaces_studyspace_location_…_id` | GiST on `location` | Spatial index used by containment (`ST_CoveredBy`) |
| `spaces_studyspace` | `spaces_studyspace_space_type_…` | B-tree on `space_type` | Type filter |
| `spaces_studyspace` | `unique_study_space_source` | Unique (`source_dataset`, `source_id`) | No duplicate imports |
| `spaces_studyspace` | `valid_study_space_type` | Check | Only `library` or `cafe` |
| `spaces_openingperiod` | `opening_space_day_idx` | B-tree on (`space_id`, `weekday`) | The open-now `EXISTS` check for each study space |
| `spaces_openingperiod` | `opening_weekday_valid`, `opening_period_valid` | Check | `weekday` 0 to 6, and `opens < closes <= 1440` |
| `social_friendrequest` | `one_friend_request_per_pair` | Unique on the smaller and larger user ID | One row per pair, whoever asked first |
| `social_friendrequest` | `no_friend_request_to_self` | Check | Nobody can add themselves |
| `social_sessionmember` | `one_membership_per_session` | Unique (`session_id`, `user_id`) | Nobody is in a session twice |
| `social_studysession` | `social_studysession_expires_at_…` | B-tree on `expires_at` | Finds expired sessions |
| `spaces_administrativearea` | `spaces_administrativearea_boundary_…_id` | GiST on `boundary` | Spatial index available to `ST_Intersects` and `ST_Covers` |
| `spaces_administrativearea` | `unique_administrative_area_source` | Unique (`source_dataset`, `source_id`) | No duplicate imports |
| both | `…_pkey` and `…_source_srid_check` | Primary key, and a check that `source_srid >= 0` | |

Geometry validity, coordinate ranges and finiteness are enforced by model validation (`full_clean()`), which the API, the admin and the imports all call before saving. They are not database constraints, so raw SQL could bypass them.

`ST_DistanceSphere` on `geometry` columns cannot use the GiST index, so radius and nearest searches scan the table (a few milliseconds for 657 rows). A geography column or a projected (ITM) expression index would make them index-assisted if the data grew substantially.

## Spatial queries

All spatial queries are in [spaces/spatial.py](../spaces/spatial.py):

| Operation | GeoDjango | PostGIS |
| --- | --- | --- |
| Radius search | `annotate(distance=Distance("location", point)).filter(distance__lte=D(m=radius))`, ordered by distance | `ST_DistanceSphere` |
| Nearest | The same distance annotation, ordered, `.first()` | `ST_DistanceSphere` with `LIMIT 1` |
| Line to the nearest | `annotate(line_geojson=AsGeoJSON(MakeLine(point, "location")))` in the same query | `ST_MakeLine`, `ST_AsGeoJSON` |
| Area counts | `filter(location__coveredby=Subquery(boundary))`, grouped by `space_type` | `ST_CoveredBy` |
| Area containing a point | `filter(boundary__covers=point).first()` | `ST_Covers` |
| Areas reached by a search (buffer and intersection) | `filter(boundary__intersects=GeodesicBuffer(point, radius))` | `ST_Intersects`, `ST_Buffer` on `point::geography`, cast back to `geometry` |
| Boundary GeoJSON | `annotate(geojson=AsGeoJSON("boundary", precision=5))` | `ST_AsGeoJSON` |

The same distance annotation is used to filter, order and report, so a returned `distance_m` never exceeds the requested radius. Type and facility filters are applied in the same query, before ordering.

**Why the buffer goes through `geography`.** Boundaries are stored in degrees, and `ST_Buffer` on EPSG:4326 `geometry` would treat the radius as degrees. At Dublin's latitude a degree of longitude is about 66 km and a degree of latitude about 111 km, so such a "circle" would also be the wrong shape. With `geography`, the radius is in metres: PostGIS projects the point to a metric system that suits its location, buffers it there and projects the result back. The result is cast to `geometry` so that `ST_Intersects` can compare it with the stored boundaries. The circle is approximated by a polygon, so its edge can fall up to about 0.5% short of the radius. `test_spatial.py` checks this with fictional squares of known size, including one test where two squares are equally far away in degrees but only the closer one on the ground is reached.

### PostGIS functions used

| Function | Where | Purpose |
| --- | --- | --- |
| `ST_DistanceSphere` | `with_distance()` in `spatial.py`, through GeoDjango's `Distance` | Distance in metres for radius and nearest searches |
| `ST_CoveredBy` | `area_coverage()` | Study spaces inside each area, including on its edge |
| `ST_Covers` | `areas_around()` and the location imports (`importers/common.py`) | Finding the area a search point is in, and keeping only imported points that are inside an area |
| `ST_MakeLine` | `nearest_space()` | The line from the search point to the nearest match |
| `ST_AsGeoJSON` | `nearest_space()`, `area_boundaries()` | Geometry as GeoJSON for Leaflet |
| `ST_Buffer` | `GeodesicBuffer` in `spatial.py` | The search circle, in metres |
| `ST_Intersects` | `areas_around()` | Areas that the search circle reaches |
| `ST_Transform` | My code never calls it directly. PostGIS calls it inside `ST_Buffer(geography, …)` | Projecting the search point to a metric system and back. Boundary files are transformed from ITM at import by GDAL, not PostGIS |
| `ST_MakeValid` | `import_administrative_areas --repair-invalid`, with `ST_CollectionExtract` and `ST_Multi` | Explicit repair of the two self-intersecting source boundaries |

## Data import

Four management commands load the data, from the live source APIs by default or from the committed snapshots in `data/raw/` with `--snapshot` (sources and licences in [data-sources.md](data-sources.md)). `sync_sources` runs them in order and records one `SyncRun` per dataset. The counts below are for the snapshots:

```text
import_administrative_areas --repair-invalid   5 areas      (must run first)
import_libraries                               24 libraries
import_library_hours                           hours for the libraries (22 of 24 matched, 14 with readable hours)
import_cafes                                   633 cafés
```

`import_library_hours` adds no records. The council's library list has no opening hours, so it takes them from OpenStreetMap's own library records. PostGIS finds the OSM libraries near each council library, and one is accepted when its name agrees and it is within 500 m, or when it is within 25 m whatever its name. A name match is preferred over a nearer library with another name. Hours that an administrator has locked are never changed.

The other three commands each:

1. Reads `data/source-manifest.json`. With `--snapshot` it verifies the file's **SHA-256 checksum** before reading any record. In live mode it downloads the data, and the SHA-256 of what was downloaded is stored in the `SyncRun`.
2. Parses each record, builds the geometry, and validates it with the model's own `full_clean()`. Invalid records are reported and skipped, and a broken file fails before anything is written.
3. For libraries and cafés, keeps only points covered by an imported area. The rest are reported as `outside`. Location imports refuse to run until all five areas exist.
4. **Upserts** on `(source_dataset, source_id)`. New records are created, changed records updated, identical records left untouched. Facility values are skipped for records whose facilities are locked, and opening hours for records whose hours are locked.
5. Runs the whole file in one transaction. `--dry-run` rolls everything back, and two records with the same ID but different data stop the import.
6. Never deletes a record because it is missing from a newer download, so a failed or partial download can never remove data.

Running the same import twice reports every record as `unchanged`, which was verified on a clean installation (see [deployment.md](deployment.md#clean-installation-verification)). Library records have no stable ID in the source CSV, so `data/library-identities.json` assigns fixed IDs with reviewed name aliases.

## Unknown, confirmed and verified facilities

| Status | How it is stored | Where it comes from |
| --- | --- | --- |
| Confirmed | `true` | An explicit positive source tag, for example OSM `indoor_seating=yes` or `internet_access=wlan` |
| Confirmed absent | `false` | An explicit negative source tag, for example `indoor_seating=no` |
| Unknown | `NULL` | Missing, ambiguous, conditional or conflicting source information |
| Verified by an administrator | Any value with `facility_import_locked = true`, notes and `facility_verified_at` | A correction through the admin or the API, with evidence notes. Later imports don't overwrite it |

The API filter `<facility>=true` matches only confirmed values, and `unknown` matches only `NULL`. The interface never displays unknown as yes or no.

All five facilities are stored, imported and available through the API, but the map page shows only indoor seating, outdoor seating and Wi-Fi. Power outlets and laptop permission are almost never recorded (see below), so they are kept for the API and future data rather than shown as "Unknown" on nearly every record. For the same reason, library cards and popups show no facility list unless a library facility becomes known (for example through an administrator correction).

Current data (2026-10-30):

| Facility | Cafés: true / false / unknown | Libraries |
| --- | --- | --- |
| Indoor seating | 91 / 3 / 539 | all 24 unknown |
| Outdoor seating | 123 / 90 / 420 | all 24 unknown |
| Wi-Fi | 29 / 10 / 594 | all 24 unknown |
| Power outlets | 1 / 0 / 632 | all 24 unknown |
| Laptops allowed | 0 / 0 / 633 | all 24 unknown |

At the moment no record is administrator-verified, manual or demo data. Every row is either `official` (Dublin City Council) or `osm` (OpenStreetMap). 112 cafés have an approximate position (`osm_center`), and the other 521 cafés and all the libraries use the coordinates from the source.

(This document was made with assistance from OpenAI Codex)
