# REST API

The API is built with Django REST Framework. 

- **Base URL (local):** `http://localhost:8000`
- **Format:** JSON. If you open an endpoint in a browser you get DRF's browsable API. Add `?format=json` or `.json` (for example `/api/spaces.json`) to get plain JSON.
- **Coordinates:** EPSG:4326 decimal degrees. Study spaces have `latitude` and `longitude` fields, and area boundaries are GeoJSON (`[longitude, latitude]`).
- **Distances:** metres, calculated by PostGIS.

## Authentication and permissions

| Operation | Who |
| --- | --- |
| Every `GET`, except `/api/friends/` and `/api/sessions/` | Anyone, no login |
| `POST /api/spaces/` | Users with the `spaces.add_studyspace` permission |
| `PATCH /api/spaces/{id}/` | Users with `spaces.change_studyspace` |
| `DELETE /api/spaces/{id}/` | Users with `spaces.delete_studyspace` |
| Everything under `/api/friends/` | Any logged-in user, for their own friends and requests only |
| Everything under `/api/sessions/` | Any logged-in user can start one. After that, only its members |

Authentication uses Django sessions: log in at `/admin/`, then use the browsable API, which includes the CSRF token. Writes without a valid CSRF token are rejected. HTTP Basic authentication is disabled because the local stack runs over plain HTTP. Superusers have all permissions.

## Endpoints

| Method | URL | Purpose |
| --- | --- | --- |
| GET | [`/api/`](#get-api) | Browsable index of the study-space endpoints |
| GET | [`/api/spaces/`](#get-apispaces) | List study spaces, with filters |
| GET | [`/api/spaces/{id}/`](#get-apispacesid) | One study space |
| POST | [`/api/spaces/`](#post-apispaces) | Create |
| PATCH | [`/api/spaces/{id}/`](#patch-apispacesid) | Update |
| DELETE | [`/api/spaces/{id}/`](#delete-apispacesid) | Delete |
| GET | [`/api/spaces/nearby/`](#get-apispacesnearby) | Radius search |
| GET | [`/api/spaces/nearest/`](#get-apispacesnearest) | Nearest study space |
| GET | [`/api/areas/`](#get-apiareas) | Administrative-area boundaries (GeoJSON) |
| GET | [`/api/areas/coverage/`](#get-apiareascoverage) | Libraries and cafés per area |
| GET | [`/api/areas/intersecting/`](#get-apiareasintersecting) | The area containing a point and the areas within a radius of it |
| GET | [`/api/sync-status/`](#get-apisync-status) | When the data was last synced from the live source APIs |
| GET, POST | [`/api/friends/`](#friends) | Your friends and requests, and sending a request |
| GET | [`/api/friends/search/`](#friends) | Find one person by whole username |
| POST | [`/api/friends/{id}/accept/`](#friends) | Accept a request |
| DELETE | [`/api/friends/{id}/`](#friends) | Reject or cancel a request, or remove a friend |
| GET, POST | [`/api/sessions/`](#study-sessions) | Your current study sessions, and starting one |
| GET | [`/api/sessions/{id}/`](#study-sessions) | One session and its suggested place |
| POST, DELETE | [`/api/sessions/{id}/location/`](#study-sessions) | Share or take back your location |

`PUT` isn't offered (405), so use `PATCH` instead. The area and sync-status endpoints are read-only.

## Pagination and rate limits

**Pagination.** Only `GET /api/spaces/` is paginated: 100 records per page by default, up to 1000 with `?page_size=`, pages chosen with `?page=`. The search endpoints (`nearby`, `nearest`) and the area endpoints are not paginated, because the radius and the map's result count already limit their size. A paginated response looks like this:

```json
{"count": 657, "next": "http://localhost:8000/api/spaces/?page=2", "previous": null, "results": [ ... ]}
```

The map page requests `page_size=1000` and follows `next` until it reaches the last page, so it always shows every matching record.

**Rate limits.** Every endpoint is limited, counted per client address:

| Who | Limit | Applies to |
| --- | --- | --- |
| Visitors (not logged in) | 300 requests per minute | Every request |
| Logged-in users | 60 requests per minute | `POST`, `PATCH`, `DELETE` only |
| Logged-in users | 30 requests per minute | `GET /api/friends/search/` |

Over the limit, the API answers `429 Too Many Requests` with a `Retry-After` header. Behind Nginx, Django reads the visitor's address from the `X-Forwarded-For` header Nginx adds (`NUM_PROXIES = 1`), so each visitor has their own limit. Counters are kept in a file cache shared by the Gunicorn worker processes.

---

### GET /api/

The DRF router's index. It only lists the router's endpoint (`spaces`). The area endpoints are separate views, listed above.

```json
{"spaces": "http://localhost:8000/api/spaces/"}
```

### Study-space object

Every study-space endpoint returns objects with these fields:

```json
{
  "id": 639,
  "name": "Filo",
  "space_type": "cafe",
  "latitude": 53.3651788,
  "longitude": -6.2714909,
  "location_method": "osm_center",
  "address": "20 Prospect Road, Dublin",
  "description": "",
  "indoor_seating": true,
  "outdoor_seating": true,
  "has_wifi": null,
  "has_outlets": true,
  "laptop_allowed": null,
  "facility_import_locked": false,
  "facility_verification_notes": "",
  "facility_verified_at": null,
  "source_dataset": "osm-cafes",
  "source_id": "way/970119309",
  "source_kind": "osm",
  "source_url": "https://www.openstreetmap.org/way/970119309",
  "source_licence": "Open Database Licence (ODbL) 1.0; OpenStreetMap contributors",
  "source_retrieved_at": "2026-10-27T12:23:13.194166Z",
  "imported_at": "2026-10-29T18:39:26.818066Z",
  "opening_hours": "Mo-Fr 07:30-17:00; Sa,Su 09:00-17:00",
  "opening_hours_source": "https://www.openstreetmap.org/way/970119309",
  "opening_status": {"open": true, "closes_at": "2026-11-30T17:00:00+00:00", "opens_at": null}
}
```

| Field | Notes |
| --- | --- |
| `space_type` | `library` or `cafe` |
| `latitude`, `longitude` | Stored together as a PostGIS point |
| `location_method` | `source_point`, `osm_center` (approximate centre) or `manual` |
| `indoor_seating`, `outdoor_seating`, `has_wifi`, `has_outlets`, `laptop_allowed` | `true` confirmed, `false` confirmed absent, `null` **unknown** |
| `facility_import_locked`, `facility_verified_at` | Read-only. Set when facilities are corrected |
| `source_*`, `imported_at` | Read-only provenance and attribution |
| `opening_hours`, `opening_hours_source` | Read-only. The hours in OpenStreetMap's `opening_hours` format, and where they came from. Empty when not recorded. They are changed by the imports or in the admin, not through the API |
| `opening_status` | Read-only, worked out for the moment of the request in Dublin time. `open` is `true`, `false`, or `null` when the hours are unknown or cannot be read. `closes_at` is when an open place next closes (`null` if it never closes, as for 24/7). `opens_at` is when a closed place next opens within a week. Both are ISO 8601 with the Dublin offset |

The search endpoints add `distance_m` (metres, one decimal place) and `walking_minutes`, a rough straight-line walking time at 1.3 m/s, rounded up, and at least 1. It does not follow streets. The raw `source_attributes` are not exposed.

---

### GET /api/spaces/

Lists study spaces, ordered by name, 100 per page (see [Pagination and rate limits](#pagination-and-rate-limits)). Add `page` and `page_size` (up to 1000) to choose the page. Filters apply before pagination, so `count` is the number of matching records.

| Query parameter | Values | Effect |
| --- | --- | --- |
| `type` | `library`, `cafe` | Only that type |
| `indoor_seating`, `outdoor_seating`, `has_wifi`, `has_outlets`, `laptop_allowed` | `true`, `false`, `unknown` (case-insensitive) | `true` only matches confirmed values, and `unknown` only matches unknown ones |
| `facilities_apply_to` | `library`, `cafe` | Applies the facility filters to that type only. Other types come back whatever their facilities are. Without it, facility filters apply to every type. No effect without a facility filter |
| `open_now` | `true`, `false` | `true` leaves out spaces that are **known to be closed** at this moment in Dublin. Spaces whose hours are unknown are kept, so unknown is never treated as closed. PostgreSQL checks for an `OpeningPeriod` row covering the current weekday and minute, before ordering and `LIMIT`, so `nearest` finds the nearest space that is not closed |

Filters combine with AND. The map page sends `facilities_apply_to=cafe`, so its café filters never remove libraries: `GET /api/spaces/?indoor_seating=true&facilities_apply_to=cafe` returns the cafés with confirmed indoor seating plus every library. Example: `GET /api/spaces/?type=cafe&indoor_seating=true` returns the 91 cafés with confirmed indoor seating.

### GET /api/spaces/{id}/

Returns one study-space object, or 404:

```json
{"detail": "No StudySpace matches the given query."}
```

### GET /api/spaces/nearby/

Study spaces within a radius of a point, nearest first. PostGIS: `ST_DistanceSphere` for filtering, ordering and the reported distance.

| Parameter | Required | Rules |
| --- | --- | --- |
| `lat` | yes | −90 to 90, finite |
| `lng` | yes | −180 to 180, finite |
| `radius` | yes | Metres, greater than 0, at most 10,000 |
| `type`, facility and `open_now` filters | no | As for `/api/spaces/` |

`GET /api/spaces/nearby/?lat=53.34371&lng=-6.25443&radius=300&type=cafe&indoor_seating=true` (Trinity College Dublin, 12 results, first one shown):

```json
[
  {
    "id": 147,
    "name": "O'Briens",
    "space_type": "cafe",
    "latitude": 53.3421624,
    "longitude": -6.2550835,
    "address": "3 Nassau Street, Dublin",
    "indoor_seating": true,
    "outdoor_seating": false,
    "has_wifi": false,
    "has_outlets": null,
    "laptop_allowed": null,
    "source_id": "node/2681836817",
    "…": "other study-space fields",
    "distance_m": 177.5,
    "walking_minutes": 3
  }
]
```

No matches returns `200 []`.

### GET /api/spaces/nearest/

The single closest study space matching the filters, with no distance limit. PostGIS: `ST_DistanceSphere` with `LIMIT 1`. Parameters are `lat` and `lng` (required, as above) and the optional `type` and facility filters. Filters are applied before the nearest is chosen. `line` is the GeoJSON line from the search point to the match, built by PostGIS (`ST_MakeLine`) in the same query, and the map draws it.

`GET /api/spaces/nearest/?lat=53.34371&lng=-6.25443&type=library`:

```json
{
  "id": 5,
  "name": "Dublin City Library and Archive",
  "space_type": "library",
  "latitude": 53.34309087,
  "longitude": -6.245279595,
  "address": "138-144 Pearse Street, D02HE37",
  "indoor_seating": null,
  "…": "other study-space fields",
  "distance_m": 611.3,
  "walking_minutes": 8,
  "line": {"type": "LineString", "coordinates": [[-6.25443, 53.34371], [-6.24528, 53.343091]]}
}
```

If nothing matches, it returns 404:

```json
{"detail": "No study space matches these filters."}
```

### POST /api/spaces/

Creates a study space. `name`, `space_type`, `latitude` and `longitude` are required. `address`, `description` and the facilities are optional, and facilities default to unknown. The record is always created as `source_kind = "manual"`, and any read-only fields the client sends (such as `source_kind`, `source_id` or `facility_import_locked`) are ignored.

```json
{"name": "Example Study Room", "space_type": "library", "latitude": 53.3438, "longitude": -6.2546, "address": "Example address"}
```

Response `201 Created`:

```json
{
  "id": 658,
  "name": "Example Study Room",
  "space_type": "library",
  "latitude": 53.3438,
  "longitude": -6.2546,
  "location_method": "manual",
  "address": "Example address",
  "description": "",
  "indoor_seating": null,
  "outdoor_seating": null,
  "has_wifi": null,
  "has_outlets": null,
  "laptop_allowed": null,
  "facility_import_locked": false,
  "facility_verification_notes": "",
  "facility_verified_at": null,
  "source_dataset": "manual",
  "source_id": "449107ea-37fa-498d-9d85-dc7957bdeded",
  "source_kind": "manual",
  "source_url": "",
  "source_licence": "",
  "source_retrieved_at": null,
  "imported_at": null
}
```

### PATCH /api/spaces/{id}/

Partial update. Sending only `latitude` or only `longitude` keeps the other coordinate. Rules:

- **Changing a facility** requires `facility_verification_notes` (the evidence). It then locks all five facilities against future imports and records `facility_verified_at`.
- **Imported records** (`source_kind` `official` or `osm`): `name`, `space_type`, the coordinates, `address` and `description` cannot be changed, because the next import would overwrite them. Correct the source data instead.

### DELETE /api/spaces/{id}/

Deletes a manually created record (`204 No Content`). Imported records return `409 Conflict`, because the next import would recreate them.

---

### GET /api/areas/

Administrative-area boundaries as a GeoJSON `FeatureCollection`, ordered by name. PostGIS: `ST_AsGeoJSON`, coordinates rounded to five decimal places (about 1 m). The current data has 5 features (about 330 KB).

```json
{
  "type": "FeatureCollection",
  "features": [
    {
      "type": "Feature",
      "id": 5,
      "geometry": {"type": "MultiPolygon", "coordinates": [[[[-6.19791, 53.34527], [-6.19794, 53.34532], "…"]]]},
      "properties": {"source_id": "central", "name": "CENTRAL"}
    }
  ]
}
```

With no areas imported, `features` is an empty list.

### GET /api/areas/coverage/

Library and café counts for each area, ordered by name. PostGIS: `ST_CoveredBy`. A space on a shared boundary counts in both areas, and spaces outside every area aren't counted. These counts cover the whole dataset and no filter changes them.

```json
[
  {"id": 5, "source_id": "central", "name": "CENTRAL", "library_count": 7, "cafe_count": 193, "total_count": 200},
  {"id": 1, "source_id": "north-central", "name": "NORTH CENTRAL", "library_count": 4, "cafe_count": 48, "total_count": 52},
  {"id": 4, "source_id": "north-west", "name": "NORTH WEST", "library_count": 2, "cafe_count": 10, "total_count": 12},
  {"id": 3, "source_id": "south-central", "name": "SOUTH CENTRAL", "library_count": 3, "cafe_count": 83, "total_count": 86},
  {"id": 2, "source_id": "south-east", "name": "SOUTH EAST", "library_count": 8, "cafe_count": 299, "total_count": 307}
]
```

### GET /api/areas/intersecting/

Which administrative area contains a search point, and which areas a circle around it reaches. The map page uses it for the line under the results summary.

| Parameter | Required | Rules |
| --- | --- | --- |
| `lat` | yes | −90 to 90, finite |
| `lng` | yes | −180 to 180, finite |
| `radius` | yes | Metres, greater than 0, at most 10,000 |

PostGIS builds the circle with `ST_Buffer` on the point cast to `geography`, so the radius is in metres and never degrees, casts it back to `geometry`, and tests each boundary with `ST_Intersects`. `containing_area` comes from `ST_Covers`.

`GET /api/areas/intersecting/?lat=53.34371&lng=-6.25443&radius=1000` (Trinity College Dublin):

```json
{
  "containing_area": {"id": 2, "source_id": "south-east", "name": "SOUTH EAST"},
  "intersecting_areas": [
    {"id": 5, "source_id": "central", "name": "CENTRAL"},
    {"id": 2, "source_id": "south-east", "name": "SOUTH EAST"}
  ]
}
```

- `intersecting_areas` is ordered by name and includes the containing area.
- A point outside every area returns `"containing_area": null`. Its circle may still reach an area, as for UCD Belfield. If it reaches none, `intersecting_areas` is `[]`.
- A point exactly on a shared boundary is covered by both areas, so `containing_area` is the first one by name.
- PostGIS approximates the circle with a polygon, so its edge can fall up to about 0.5% short of the radius.
- Study-space filters do not apply, and the response says nothing about study spaces: an area can be reached even if no study space there is within the radius.

### GET /api/sync-status/

When each dataset was last synced from its live API. The map uses `data_refreshed_at` for the "Study spaces updated … ago" line under the legend.

```json
{
  "data_refreshed_at": "2026-11-28T21:56:39.403377Z",
  "sync_in_progress": false,
  "datasets": [
    {"dataset": "dcc-administrative-areas", "last_live_sync": null, "latest_run_status": null},
    {"dataset": "dcc-libraries", "last_live_sync": "2026-11-28T21:56:39.403377Z", "latest_run_status": "succeeded"},
    {"dataset": "osm-cafes", "last_live_sync": "2026-11-28T21:57:59.145129Z", "latest_run_status": "succeeded"}
  ]
}
```

- `data_refreshed_at` is the **older** of the libraries' and cafés' latest successful live syncs, so it never claims the study spaces are fresher than their oldest part. It is `null` until both have been synced live at least once. Imports from the committed snapshots do not count as a refresh.
- Area boundaries are synced only when asked, so they do not affect `data_refreshed_at`.
- `latest_run_status` is the most recent run of that dataset, which may be `failed` while `last_live_sync` still shows the last success. The error itself is shown only in the admin.
- `sync_in_progress` is `true` while a sync started in the last 30 minutes is still running.

---

### Friends

Every friends endpoint needs a login (403 without one). `POST` and `DELETE` also need a CSRF token.

`GET /api/friends/search/?username=brian` finds one person. The whole username must match, ignoring capital letters. There is no way to list users.

```json
{"id": 7, "username": "brian", "relationship": "received"}
```

`relationship` is what that person is to you: `none`, `self`, `sent` (you asked them), `received` (they asked you) or `friend`. `id` is the request's ID, or `null` for `none` and `self`.

- `GET /api/friends/` returns three lists of these objects: `friends`, `received` and `sent`.
- `POST /api/friends/` with `{"username": "brian"}` sends a request (201). It answers 400 for yourself, a friend, a repeat request, or someone who already sent you one.
- `POST /api/friends/{id}/accept/` accepts a request (200). Only the receiver can do this. Anyone else gets 404.
- `DELETE /api/friends/{id}/` deletes a request or friendship (204). Only the two people in it can do this. Anyone else gets 404.
- An unknown username answers 404: `{"detail": "There is no user called \"nobody\"."}`

### Study sessions

Every endpoint needs a login, and `POST` and `DELETE` need a CSRF token. A session ends 3 hours after it starts. After that it answers 404. Someone who is not a member gets 403.

- `GET /api/sessions/` lists your current sessions.
- `POST /api/sessions/` with `{"usernames": ["brian"], "open_now": false}` starts one (201). You can invite 1 to 7 people, and all must be accepted friends (400 if not). `open_now` leaves out places known to be closed.
- `GET /api/sessions/{id}/` shows the members and the suggested place.
- `POST /api/sessions/{id}/location/` with `{"lat": 53.35, "lng": -6.27, "show_exact": false}` shares or updates your location.
- `DELETE /api/sessions/{id}/location/` takes your location back.

`state` is `waiting` (fewer than two people have shared), `suggested` or `no_space_found` (nothing within 5 km of the middle point).

Other members see your `location`, `distance_m` and `line` only if you send `show_exact: true`. Otherwise these are `null`. Everyone sees `walking_minutes`, a rough time for a straight line at 1.3 m/s, rounded up, the same as in the search results.

The suggested place is the one where the longest trip is shortest. Trips are rounded to a metre. A tie goes to the smaller total distance, then the lower ID.

## Errors

Validation errors use DRF's standard shape, `{"field": ["message"]}`, and other errors use `{"detail": "message"}`.

| Status | When | Example response |
| --- | --- | --- |
| 400 | Missing or invalid search parameters | `{"lat": ["This field is required."], "lng": ["This field is required."], "radius": ["This field is required."]}` |
| 400 | Radius out of range | `{"radius": ["Must be greater than 0 metres."]}` or `{"radius": ["Ensure this value is less than or equal to 10000."]}` |
| 400 | Coordinates out of range | `{"lat": ["Ensure this value is less than or equal to 90."]}` |
| 400 | Unknown type or filter value | `{"type": ["Use one of: library, cafe."]}`, `{"indoor_seating": ["Use true, false or unknown."]}`, `{"open_now": ["Use true or false."]}` |
| 400 | Invalid write | `{"space_type": ["\"university\" is not a valid choice."], "latitude": ["Ensure this value is less than or equal to 90."], "has_wifi": ["Must be a valid boolean."]}` |
| 400 | Facility change without evidence | `{"facility_verification_notes": ["Explain the evidence for protected facility values."]}` |
| 400 | Changing a source-owned field of an imported record | `{"name": ["This value comes from osm-cafes and would be overwritten by the next import."]}` |
| 400 | Malformed JSON | `{"detail": "JSON parse error - …"}` |
| 403 | Not logged in, missing permission or missing CSRF token | `{"detail": "Authentication credentials were not provided."}` |
| 404 | Unknown ID, or no nearest match | `{"detail": "No StudySpace matches the given query."}`, `{"detail": "No study space matches these filters."}` |
| 405 | `PUT`, or any write to a read-only endpoint | `{"detail": "Method \"PUT\" not allowed."}` |
| 404 | Page past the end of the list | `{"detail": "Invalid page."}` |
| 429 | Rate limit exceeded | `{"detail": "Request was throttled. Expected available in 42 seconds."}` |
| 409 | Deleting an imported record | `{"detail": "Imported records cannot be deleted because the next import would recreate them. Only manually created records can be deleted."}` |

Latitude, longitude and radius also reject `NaN` and infinity. Unknown query parameters are ignored.

(This document was made with assistance from OpenAI Codex)
