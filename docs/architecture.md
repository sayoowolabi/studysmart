# Architecture

StudySmart has three tiers: the frontend in the browser, a Django/GeoDjango middle tier with a REST API, and a PostgreSQL/PostGIS database. The server side runs in Docker Compose, and Nginx is the only way in, sitting in front of Gunicorn and Django. The same stack runs on my laptop and on the live Azure server, where Nginx also handles HTTPS ([deployment.md](deployment.md#cloud-deployment-on-azure)). All the spatial work (distances, radius filtering, nearest neighbour, containment, buffering, intersection and GeoJSON conversion) happens in PostGIS. The browser just shows the results.

## Components

```mermaid
flowchart TB
    subgraph Browser["Browser"]
        direction TB
        Page["home.html<br/>full-screen map, floating panel or bottom sheet,<br/>search bar, filter chips"]
        Main["map.js<br/>creates Leaflet map, starts modules"]
        Search["search.js<br/>starting point, filters, searches,<br/>card ↔ marker selection"]
        Results["results.js<br/>result cards"]
        Markers["markers.js<br/>markers and popups"]
        Areas["areas.js<br/>boundary overlay"]
        Sheet["sheet.js<br/>panel and phone bottom sheet"]
        Api["api.js<br/>fetch + errors"]
        Status["status.js<br/>map messages"]
        Pwa["pwa.js + sw.js<br/>service worker, install button"]
        Page --> Main --> Search & Areas & Sheet
        Search --> Results & Markers & Api & Status & Sheet
        Areas --> Api
        Page --> Pwa
    end

    subgraph NginxContainer["nginx container (127.0.0.1:8000)"]
        Nginx["nginx/default.conf<br/>/static/ from the volume · everything else proxied<br/>security headers · hidden version"]
    end

    StaticVolume[("volume: studysmart_static_data<br/>written by collectstatic, read-only in nginx")]

    subgraph WebContainer["web container: Gunicorn / Django 5.2 / GeoDjango / DRF"]
        direction TB
        Urls["urls.py"]
        Home["views.home<br/>renders page, facility counts, campuses"]
        ViewSet["StudySpaceViewSet<br/>list · detail · create · update · delete<br/>nearby · nearest"]
        AreaViews["AreaBoundaryView · AreaCoverageView<br/>AreaIntersectionView"]
        Serializers["serializers.py<br/>fields, validation, query parameters"]
        Spatial["spatial.py<br/>Distance, ST_CoveredBy, ST_Covers,<br/>ST_Buffer, ST_Intersects, AsGeoJSON"]
        Models["models.py + validators.py<br/>StudySpace · AdministrativeArea"]
        Admin["Django admin<br/>GISModelAdmin"]
        Import["sync_sources + import_* commands<br/>importers/"]
        Social["social app<br/>accounts · friends · study sessions"]
        Urls --> Home & ViewSet & AreaViews & Social
        ViewSet --> Serializers & Spatial
        AreaViews --> Serializers & Spatial
        Serializers & Spatial & Home & Admin & Import --> Models
        Social --> Spatial
    end

    subgraph DbContainer["db container"]
        PostGIS[("PostgreSQL 17 + PostGIS 3.6<br/>volume: studysmart_postgres_data")]
    end

    PgAdmin["pgadmin container<br/>volume: studysmart_pgadmin_data"]
    Tiles["OpenStreetMap tile server"]
    Snapshots["data/raw snapshots<br/>+ source-manifest.json"]
    SourceApis["Source APIs<br/>Smart Dublin CKAN and WFS, Overpass"]

    Api -->|"JSON over HTTP"| Nginx
    Page -->|"JS, CSS, font, Leaflet, Bootstrap"| Nginx
    Nginx -->|"proxy_pass web:8000"| Urls
    Nginx -.-> StaticVolume
    WebContainer -.->|"collectstatic"| StaticVolume
    Home -->|"HTML page, through nginx"| Page
    Models -->|"SQL via psycopg"| PostGIS
    PgAdmin --> PostGIS
    Main -.->|"map tiles, Referer = origin only"| Tiles
    Snapshots -.->|"--snapshot"| Import
    Import -->|"live download"| SourceApis
```

## Request flow: a nearby search

```mermaid
sequenceDiagram
    actor User
    participant JS as search.js
    participant Nginx as Nginx
    participant API as StudySpaceViewSet.nearby<br/>(in Gunicorn)
    participant Ser as NearbyQuerySerializer
    participant Sp as spatial.py
    participant DB as PostGIS

    User->>JS: chooses a campus (or location / map point)
    JS->>JS: cancel any request in progress (AbortController)
    JS->>Nginx: GET /api/spaces/nearby/?lat&lng&radius&type&facilities
    Nginx->>API: proxied, with Host and X-Forwarded-* headers
    API->>Ser: validate lat, lng, radius
    API->>API: filter_study_spaces(): type and true/false/unknown facilities
    API->>Sp: spaces_within(queryset, point, radius)
    Sp->>DB: SELECT …, ST_DistanceSphere(location, point) AS distance<br/>WHERE … AND distance ≤ radius ORDER BY distance, id
    DB-->>API: rows ordered nearest first
    API-->>Nginx: JSON list with distance_m
    Nginx-->>JS: response with security headers
    JS->>JS: keep the first 10, draw numbered cards and markers
    JS-->>User: Showing 10 of N nearby study spaces
    JS->>Nginx: GET /api/areas/intersecting/?lat&lng&radius (separate request)
    Nginx->>Sp: through AreaIntersectionView, validated by NearbyQuerySerializer
    Sp->>DB: ST_Covers(boundary, point)
    Sp->>DB: ST_Intersects(boundary, ST_Buffer(point::geography, radius)::geometry)
    DB-->>Nginx: containing area and areas reached, as JSON
    Nginx-->>JS: response with security headers
    JS-->>User: You're in South East; this search also reaches Central.
```

The list, nearest and area endpoints work the same way. Each search is one database query. Area coverage is one query plus one count per area, and finding the areas around a point takes two queries. The area line is a separate request, so a failure there only hides that line.

## Frontend modules

The page is a Django template with native JavaScript ES modules: no framework, bundler or build step. Every page shares one header (`includes/app_header.html`) and, on phones, one tab bar (`includes/tab_bar.html`).

| Module | Responsibility |
| --- | --- |
| [map.js](../spaces/static/spaces/js/map.js) | Entry point: creates the Leaflet map and OpenStreetMap tile layer, starts the other modules |
| [search.js](../spaces/static/spaces/js/search.js) | Starting point (campus, geolocation, pick on map), filters, the three search modes, the line naming the areas a search reaches, cancelling superseded requests, card–marker selection |
| [results.js](../spaces/static/spaces/js/results.js) | Numbered result cards, facility summaries, category illustrations, loading placeholders |
| [markers.js](../spaces/static/spaces/js/markers.js) | Marker icons, highlighting and stacking order, popups, distance formatting |
| [sheet.js](../spaces/static/spaces/js/sheet.js) | The search and results panel: floating on tablets and desktops, a bottom sheet with three heights on phones (a 44 px handle button, and dragging from the handle or the search bar and chips), and padding so `fitBounds` never hides results under it |
| [areas.js](../spaces/static/spaces/js/areas.js) | Boundary overlay |
| [about.js](../spaces/static/spaces/js/about.js) | The per-area statistics table on the About page |
| [api.js](../spaces/static/spaces/js/api.js) | `fetchJson` with HTTP error handling |
| [status.js](../spaces/static/spaces/js/status.js) | Loading and error messages over the map |
| [hours.js](../spaces/static/spaces/js/hours.js) | The opening-hours line, such as "Open until 18:00", from the status the server works out |
| [freshness.js](../spaces/static/spaces/js/freshness.js) | The "Study spaces updated 3 hours ago" line, from `/api/sync-status/` |
| [last-search.js](../spaces/static/spaces/js/last-search.js) | Saves the last search with results in `localStorage`, so the map can show it offline |
| [pwa.js](../spaces/static/spaces/js/pwa.js) | Registers the service worker ([sw.js](../spaces/templates/spaces/sw.js)) and shows the *Install app* button |

API URLs reach the JavaScript through `data-` attributes rendered with `{% url %}`, so no path is hard-coded. All text from the API is inserted with `textContent` or as DOM elements, never parsed as HTML.

## Backend modules

| Module | Responsibility |
| --- | --- |
| [models.py](../spaces/models.py) | `StudySpace` and `AdministrativeArea`, which share an abstract `SourceRecord` with the provenance fields, plus the constraints (see [database.md](database.md)) |
| [validators.py](../spaces/validators.py) | Geometry validation used by the API, the admin and the imports |
| [serializers.py](../spaces/serializers.py) | API fields (`latitude`/`longitude` mapped to a PostGIS point), write validation through the model's `full_clean()`, protection of imported records, search-parameter validation |
| [views.py](../spaces/views.py) | The map and About pages, `StudySpaceViewSet` (CRUD plus `nearby` and `nearest`), the area views and the query-string filters |
| [spatial.py](../spaces/spatial.py) | Every spatial query: radius, nearest, coverage counts, buffer and intersection, and boundary GeoJSON |
| [opening_hours.py](../spaces/opening_hours.py) | Reads OpenStreetMap `opening_hours` text into weekly periods and works out open or closed in Dublin time |
| [pagination.py](../spaces/pagination.py), [throttling.py](../spaces/throttling.py) | Page size for the study-space list, and the rate limit on writes |
| [pwa.py](../spaces/pwa.py) | The files the service worker caches, and the cache version |
| [universities.py](../spaces/universities.py) | Campus starting points with their OpenStreetMap element IDs |
| [admin.py](../spaces/admin.py) | Admin with map widgets, facility-correction rules and read-only provenance |
| [importers/](../spaces/importers/), [management/commands/](../spaces/management/commands/) | Import commands that download from the source APIs (or read the committed snapshots with `--snapshot`), validate every record and insert or update it. `sync_sources` runs them in order and logs each run as a `SyncRun` |
| [sync.py](../spaces/sync.py) | The admin's *Refresh now* button, which runs `sync_sources` in a background thread, and the `/api/sync-status/` data |
| [social/views.py](../social/views.py), [social/forms.py](../social/forms.py) | **User accounts** (a separate `social` app under `/accounts/`): sign-up with Django's `UserCreationForm` (username and password only), login and logout with Django's own views, and an account page where users delete their account after typing their password again |
| [social/login_limit.py](../social/login_limit.py) | Blocks a username and IP address pair for 15 minutes after 5 failed logins, counted in Django's cache |
| [social/models.py](../social/models.py), [social/friends_api.py](../social/friends_api.py) | **Friends**: the `FriendRequest` table and the `/api/friends/` endpoints. Every query starts from the logged-in user. The page at `/accounts/friends/` uses [friends.js](../social/static/social/js/friends.js) |
| [social/meeting.py](../social/meeting.py), [social/sessions_api.py](../social/sessions_api.py) | **Study sessions**: the fairest-place search in PostGIS and the `/api/sessions/` endpoints. `clear_expired_sessions` deletes old sessions. The list page at `/accounts/sessions/` uses [sessions.js](../social/static/social/js/sessions.js). Each session's map page at `/accounts/sessions/{id}/` uses [session.js](../social/static/social/js/session.js), which reuses the map page's layout and bottom sheet and refreshes every 20 seconds while visible |
| [studysmart/settings.py](../studysmart/settings.py) | Settings come from environment variables, and it stops straight away if a secret is missing |

## Docker services

| Service | Image | Published port | Volume | Notes |
| --- | --- | --- | --- | --- |
| `nginx` | `nginx:1.30.6-alpine` with [nginx/default.conf](../nginx/default.conf) | `127.0.0.1:8000` | `studysmart_static_data` (read-only) | Only entry point to the site: serves `/static/`, proxies the rest to `web:8000`, sets security headers |
| `web` | Built from [Dockerfile](../Dockerfile) (Python 3.12, GDAL/GEOS/PROJ) | none | Source bind mount `.:/app` and `studysmart_static_data` | Runs `collectstatic`, then Gunicorn with 3 workers, as an unprivileged user. Waits for the database health check |
| `db` | `postgis/postgis:17-3.6` | none | `studysmart_postgres_data` | Health check with `pg_isready` |
| `pgadmin` | `dpage/pgadmin4:9.18.0` | `127.0.0.1:5050` | `studysmart_pgadmin_data` | Optional database browser |

All four share a dedicated bridge network (`studysmart_network`) with a configurable private subnet. Services reach each other by name (`web`, `db`). Gunicorn and the database have no host port, and the two published ports listen on the loopback interface only. On the Azure server, [docker-compose.prod.yml](../docker-compose.prod.yml) publishes Nginx on ports 80 and 443 instead, with the HTTPS configuration in [nginx/prod.conf](../nginx/prod.conf). pgAdmin still listens on the server's loopback interface only.

## External services

| When | Service | Use |
| --- | --- | --- |
| In the browser, at run time | OpenStreetMap tile server | Base map tiles. Both the main map and the admin's map widget send only the site origin as `Referer`, as the tile usage policy requires |
| Building the image | Docker Hub, PyPI, Debian | Base images and packages |
| Syncing data (nightly by cron and from the admin) | Smart Dublin CKAN API and WFS, Overpass API | Libraries, area boundaries and cafés, fetched by `sync_sources` into PostGIS. Tests and CI use the committed snapshots and make no network calls |
| Acquiring campus coordinates (done once) | Nominatim, Overpass API | The campus starting points in `spaces/universities.py` |

## Design decisions

| Decision | Reason | Trade-off |
| --- | --- | --- |
| Store all geometry in EPSG:4326 and measure with `ST_DistanceSphere` | It matches the sources and Leaflet. Distances come back in metres with less than 0.5% error at city scale, and nothing is transformed at query time | Radius searches can't use the index (a full scan of 657 rows takes a few milliseconds). With a lot more data I'd need a geography column or a projected index |
| Nginx in front of Gunicorn, sharing the collected static files through a named volume | The site runs with `DEBUG` off, static files never go through Python, Gunicorn isn't exposed directly, and Nginx never sees the source code or `.env` | Changed code or static files need `docker compose restart web`. File names have no content hash, so static files are sent with `Cache-Control: no-cache`, which means the browser checks for a newer file each time and gets a short `304` if nothing changed. The service worker installs its files with `cache: "reload"`, and an open page reloads once when a new version takes over |
| Build the search buffer from the point cast to `geography`, then cast it back to `geometry` | The radius is in real metres while the boundaries stay in EPSG:4326, without changing the schema | The buffer is a polygon close to a circle, up to about 0.5% short of the radius, so right at the edge it can differ slightly from `ST_DistanceSphere` |
| Keep every spatial calculation in `spatial.py` and PostGIS | There is one place to read and test the spatial logic, and the browser can never disagree with the database | Every search is an HTTP request |
| One `StudySpace` model for libraries and cafés, with an abstract `SourceRecord` | Both types use the same fields and queries, and they share the provenance fields without a third table | Anything specific to one type would need nullable fields |
| No foreign key from study spaces to areas | Which area a space is in is worked out with `ST_CoveredBy` when needed, so the counts can't go out of date after an import or an edit | Coverage costs one count query per area (six in total) |
| Three-state facilities (`true`, `false` or unknown), with an import lock and evidence notes | Missing data must never be shown or filtered as a "yes", and checked corrections survive later imports | The filters return few results until there is better data |
| Opening hours stored as the raw OSM text, plus one `OpeningPeriod` row per day and period, rebuilt on save | The open-now filter runs in PostgreSQL before `LIMIT 1`, so the nearest search finds the nearest place that isn't closed. The raw text stays the source of truth | Unknown or unreadable hours stay unknown, so the filter only hides places known to be closed |
| Sync from the live APIs into PostGIS (not from the browser, and not on every search), with a `SyncRun` record for each dataset | Searches stay fast and use PostGIS and its indexes, a slow or broken source never affects the map, and every sync can be traced | The data is only as fresh as the last sync (the map shows when that was) |
| Commit the source snapshots with checksums, and key the imports on `(source_dataset, source_id)` | Anyone can reproduce the exact data, running an import again never creates duplicates, and records are never quietly deleted | A snapshot is a copy from one date, not a live feed |
| Fields that come from the source are read-only on imported records, and imported records can't be deleted (409) | The next import would quietly undo those edits anyway | Fixes to names or positions have to be made in the source data |
| Session authentication with Django model permissions, and no Basic authentication | It keeps CSRF protection and avoids sending a password with every request | API writes need a browser session (through the admin login) |
| Native ES modules, `textContent` only, and requests cancelled with `AbortController` | There's no build tooling, text from outside can't inject HTML, and a slow older response can't overwrite a newer search | Very old browsers without module support aren't supported |
| Campuses as a fixed list in code, not a model | They are only starting points for a search, never study spaces or API data | Adding a campus means changing the code |
| CI runs the project's own Compose stack, and the browser tests use no npm packages | CI uses the same GDAL, GEOS and PostGIS versions as my machine, and there's no extra dependency tree to maintain | The CI job builds the image on every run (about a minute) |
| Self-hosted font, Leaflet and Bootstrap, and an origin-only `Referer` for tiles | The only third-party requests are the map tiles, so the service worker can cache everything else the app needs. Tile requests follow the tile policy while public pages keep the stricter referrer policy. Only `/admin/` pages send their origin to other sites, because their map widget can't set its own | Pinned versions have to be updated by hand |
| Service worker served by Django at `/sw.js`. Network first for pages, cache first for `/static/spaces/`, and `/api/`, `/admin/` and `/accounts/` never touched | The app opens offline, while online visitors always get the current pages and live search results. The cache name is a hash of the cached files, so any change replaces the cache | Offline, the map has no tiles and you can't run new searches |

The security configuration (environment-only secrets, host checks, security headers, permissions and the `check --deploy` review) is described in [deployment.md](deployment.md#security-review).

(This document was made with assistance from OpenAI Codex)
