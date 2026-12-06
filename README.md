# StudySmart

[![Tests](https://github.com/sayoowolabi/studysmart/actions/workflows/tests.yml/badge.svg)](https://github.com/sayoowolabi/studysmart/actions/workflows/tests.yml)

StudySmart helps students find somewhere to study in Dublin. It shows public libraries and cafés on an interactive map, finds the nearest ones to a university campus, the user's location or a point on the map, and filters them by facilities that the source data actually confirms. Friends with accounts can start a study session, and PostGIS suggests a fair place to meet.

**Live site: [https://studysmart.duckdns.org](https://studysmart.duckdns.org)** (an Azure virtual machine, over HTTPS). It can be installed on a phone as an app.

It is an individual project for the Advanced Web Mapping / Location-Based Services module. Its objectives are to demonstrate a spatial database (PostgreSQL/PostGIS), a Django/GeoDjango REST API with spatial queries, an interactive Leaflet frontend, a reproducible Docker deployment, and sound software engineering practice: automated tests, continuous integration and documentation.

## Contents

- [Features](#features)
- [Using the live site](#using-the-live-site)
- [Screenshots](#screenshots)
- [Technology stack](#technology-stack)
- [Architecture](#architecture)
- [Repository structure](#repository-structure)
- [Quick start](#quick-start)
- [Environment variables](#environment-variables)
- [Tests and continuous integration](#tests-and-continuous-integration)
- [API](#api)
- [Data sources and licences](#data-sources-and-licences)
- [Known limitations and future improvements](#known-limitations-and-future-improvements)
- [Troubleshooting](#troubleshooting)
- [Deployment beyond local development](#deployment-beyond-local-development)
- [Development process](#development-process)
- [Attribution](#attribution)

## Features

**Map and search**

- Interactive Leaflet map of **24 libraries** (Dublin City Council open data) and **633 cafés** (OpenStreetMap) in the Dublin City Council area. Libraries and cafés have different marker shapes and colours.
- **Map-first layout**, like a phone map app: the map fills the screen. On tablets and desktops the search and results float in a panel on the left. On phones they sit in a **bottom sheet** that can be raised or lowered by tapping the handle or dragging the top of the sheet, with a **tab bar** for Map, Sessions, Friends and Account.
- Three ways to choose a starting point from one search bar: a **university campus** (eight campuses, coordinates taken from OpenStreetMap), **"Use my location"** (browser geolocation) or **"Pick on map"** (tap a point or a study-space marker).
- Automatic search: the **10 nearest matches** (or 25 or 50, chosen under *Results shown*) appear as numbered result cards linked to numbered map markers. Clicking a card or a marker highlights both. The summary states the total, for example "Showing 10 of 250 nearby study spaces (within 1.0 km)", and a line below names the areas involved, for example "You're in South East; this search also reaches Central."
- Filters: type (libraries, cafés), *Open now* and distance (500 m – 5 km) as a row of chips, and under *More filters* the number of results and **confirmed café facilities** (indoor seating, Wi-Fi). Café filters never remove libraries. A facility that no café confirms is shown disabled.
- **Opening hours and an Open now filter**: cards and popups say "Open until 18:00", "Closes soon", "Closed · opens Tue 09:00" or "Hours unknown", worked out in Dublin time. *Open now* hides places known to be closed and keeps places whose hours are unknown. Café hours come from OpenStreetMap. Library hours come from OpenStreetMap's own library records, matched to the council's libraries by PostGIS (22 of 24 matched, 14 with readable hours on 29 November 2026).
- Fallbacks when nothing is within the radius: *Search a wider area* and *Show nearest match*.
- Cards and popups show the distance and a rough walking time, for example "850 m · ~11 min walk" (straight line at 1.3 m/s, not along streets).
- Popups with address, distance and indoor seating, outdoor seating and Wi-Fi as Yes / No / **Unknown**, plus source and licence. Libraries show no facility list, because the library dataset records none.
- Optional administrative-area boundary overlay, and a table of **library and café counts per area** on the About page.
- An **About** page (linked from the header) explaining who StudySmart is for, how to use it and where its data comes from.
- **Installable Progressive Web App**: a web app manifest and icons, an *Install app* button (and iPhone instructions on the About page), and a service worker that caches the app shell. Offline, the map and About pages still open, and the map shows **the results of the last search** with a banner saying when they are from ([screenshot](docs/screenshots/offline-desktop.png)). Any page that was not saved shows an offline page.
- **User accounts** with a username and password only (no email or profile), using Django's own authentication. Searching the map needs no account. Users can delete their account from the account page, and repeated failed logins are blocked for 15 minutes.
- **Friends**: search for someone by their whole username, send a request, and accept or reject requests. There is no list of users.
- **Study sessions**: start a session with up to 7 friends from `/accounts/sessions/`. On the session's map page each person taps *Share my location* (or picks their spot on the map), and PostGIS suggests the place where the longest walk is shortest, with straight lines and rough walking times. Exact locations stay hidden unless their owner ticks *Let friends see my exact spot*. The page refreshes every 20 seconds while it is visible, and sessions end after 3 hours ([screenshot](docs/screenshots/session-desktop.png)). The map page links to them from a *Study with friends* button in the header, a card above the results and the Sessions tab on phones.
- Responsive layout (desktop, tablet, phone), keyboard-accessible controls, loading, empty and error states, and clear geolocation error messages.

**Spatial operations (PostGIS, via GeoDjango)**

- Radius search (`ST_DistanceSphere`), nearest neighbour (distance order with `LIMIT 1`), area containment with counts (`ST_CoveredBy`, `ST_Covers`), and **buffering and intersection**: a circle measured in metres (`ST_Buffer` on `geography`) tested against the area boundaries (`ST_Intersects`). The browser never calculates distances or containment.
- Points (study spaces), polygons (area boundaries) and lines: the nearest search returns the line from the starting point to the match, built by PostGIS (`ST_MakeLine`) and drawn on the map.

**Data management**

- REST API with public read access and permission-controlled create, update and delete.
- Django admin with map widgets. Administrators can correct facilities with evidence notes; corrections are protected from later imports.
- **Live data**: `sync_sources` fetches libraries (Smart Dublin CKAN API), area boundaries (Smart Dublin WFS) and cafés (OpenStreetMap Overpass API) into PostGIS through the same checks as before. It runs nightly by cron and on demand from the admin's *Refresh now* button. Each sync is recorded, a failed sync never removes stored data, and the map shows when the study spaces were last refreshed.
- Repeatable, idempotent imports. The source snapshots committed to the repository are kept for tests, CI and offline use (`--snapshot`).

**Data honesty**

- Facilities are `true`, `false` or **unknown**; unknown is never shown or filtered as confirmed. All 24 library records have unknown facilities because the source does not record them. No facility has been surveyed in person, and no demonstration data is included.

## Using the live site

Open **https://studysmart.duckdns.org**. Searching the map needs no account.

**Install it as an app**

| Device | How |
| --- | --- |
| Android (Chrome) or a computer (Chrome, Edge) | Tap *Install app* in the header, or *Install app* in the browser menu |
| iPhone or iPad | In Safari, tap *Share*, then *Add to Home Screen*. iPhone browsers never offer an install button, so the About page shows these steps |

The installed app opens full screen. Without a connection it still opens and shows the results of the last search.

**Accounts, friends and study sessions**

1. *Sign up* with a username and password ([/accounts/signup/](https://studysmart.duckdns.org/accounts/signup/)). No email is asked for.
2. On *Friends*, type a friend's whole username and send a request. They accept it on their own *Friends* page.
3. On *Sessions*, start a session and tick up to 7 friends.
4. On the session's map, each person taps *Share my location* or picks a spot on the map. Once two people have shared, the map shows the suggested study space and everyone's walking time to it.

**Live data**

Libraries, area boundaries and cafés are fetched from their source APIs every night at 03:00 UTC by `sync_sources`. The map shows when the study spaces were last updated, for example "Study spaces updated 3 hours ago". In the admin ([/admin/](https://studysmart.duckdns.org/admin/)), *Sync runs* lists every sync with its result and counts, and superusers can start one with *Refresh now*.

## Screenshots

| Desktop | Phone |
| --- | --- |
| ![StudySmart on a desktop browser: full-screen map with a floating search panel on the left and numbered results from Trinity College Dublin](docs/screenshots/desktop-map.png) | ![StudySmart on a phone: full-screen map with the search bar and filter chips in a bottom sheet, and the tab bar](docs/screenshots/phone-map.png) ![StudySmart on a phone after a search: the bottom sheet raised to half height above numbered results on the map](docs/screenshots/phone-results.png) |
| ![A study session on a desktop browser: two people's dots joined by dashed lines to the suggested café, with the walking time for each person in the panel](docs/screenshots/session-desktop.png) | ![A study session on a phone: the map with both people and the suggested café above the session sheet and the tab bar](docs/screenshots/session-phone.png) |

## Technology stack

| Layer | Technology |
| --- | --- |
| Database | PostgreSQL 17 with PostGIS 3.6 (`postgis/postgis:17-3.6` image) |
| Backend | Python 3.12, Django 5.2 LTS with GeoDjango, Django REST Framework 3.18, Psycopg 3 |
| Spatial libraries | GDAL, GEOS and PROJ (inside the Django container) |
| Frontend | Django template, Leaflet 1.9.4, OpenStreetMap tiles, Bootstrap 5.3 (CSS), native JavaScript ES modules (no build step), self-hosted Nunito font, Leaflet and Bootstrap; web app manifest and service worker (PWA) |
| Web serving | Nginx 1.30 (reverse proxy and static files) in front of Gunicorn 26 (WSGI server) |
| Deployment | Docker Compose: Nginx, Django, PostGIS and pgAdmin 4 services on a private network with named volumes |
| Quality | Django test runner against PostGIS, browser tests (Node 22 and headless Chrome/Edge, no npm packages), GitHub Actions |

Exact dependency versions are pinned in [requirements.txt](requirements.txt), [docker-compose.yml](docker-compose.yml), [Dockerfile](Dockerfile) and the self-hosted Leaflet and Bootstrap files in `spaces/static/spaces/vendor/` (identical to the published files, with their sources and hashes in [SOURCES.md](spaces/static/spaces/vendor/SOURCES.md)).

## Architecture

```mermaid
flowchart LR
    subgraph Client["Phone or computer"]
        UI["Installed app or browser<br/>Leaflet + ES modules<br/>service worker"]
    end
    subgraph VM["Azure virtual machine (Ubuntu 24.04)"]
        Certbot["Certbot<br/>Let's Encrypt certificate"]
        Cron["cron<br/>nightly sync · session clean-up"]
        subgraph Docker["Docker Compose (private network)"]
            Nginx["nginx: HTTPS, reverse proxy<br/>static files · security headers"]
            Web["web: Gunicorn + Django / GeoDjango<br/>pages · REST API · admin · sync"]
            Static[("static_data<br/>named volume")]
            DB[("db: PostgreSQL + PostGIS<br/>named volume")]
            PGA["pgadmin<br/>127.0.0.1 only, SSH tunnel"]
        end
    end
    subgraph Sources["Source APIs"]
        CKAN["Smart Dublin CKAN<br/>libraries CSV"]
        WFS["Smart Dublin WFS<br/>area boundaries"]
        Overpass["Overpass API<br/>cafés, library hours"]
    end
    UI -->|"HTTPS / JSON<br/>studysmart.duckdns.org"| Nginx
    Nginx -->|"proxied requests"| Web
    Web -.->|"collectstatic"| Static
    Static -.->|"/static/ (read-only)"| Nginx
    Web -->|"SQL with PostGIS functions"| DB
    PGA --> DB
    Certbot -.->|"certificate (read-only)"| Nginx
    Cron -->|"sync_sources<br/>clear_expired_sessions"| Web
    Web -->|"fetch nightly or on Refresh now"| CKAN & WFS & Overpass
    UI -.->|"map tiles"| OSM["OpenStreetMap tile server"]
```

Nginx is the only way in: it serves the JavaScript, CSS and font itself and passes everything else to Gunicorn. The browser asks the REST API for study spaces; Django turns each search into one PostGIS query; results return as JSON and are drawn on the map. Each night cron runs `sync_sources`, which downloads the source data and updates PostGIS. Searches never wait for a source API. Locally the same Compose stack runs without Certbot and cron, on `http://localhost:8000`.

Details, a request sequence diagram and the main design decisions are in **[docs/architecture.md](docs/architecture.md)**. The server setup is in **[docs/deployment.md](docs/deployment.md#cloud-deployment-on-azure)**.

### Database

The entity relationship diagram, with every table, column, index and constraint, is in **[docs/database.md](docs/database.md#schema)**. In short: `StudySpace` (points) and `AdministrativeArea` (multipolygons) hold the map data, `OpeningPeriod` holds opening hours as rows the open-now filter can query, `SyncRun` logs each import, and `FriendRequest`, `StudySession` and `SessionMember` hold friends and sessions, linked to Django's own `auth_user` table.

## Repository structure

```text
studysmart/              Django project: settings and root URLs
spaces/                  Django app for the map and its data
  models.py              StudySpace, AdministrativeArea, OpeningPeriod and SyncRun
  serializers.py         API representation and validation
  views.py               Map, About and offline pages, manifest, service worker, REST API views and filters
  pwa.py                 Files the service worker caches, and the cache version
  spatial.py             All spatial queries (radius, nearest, containment, buffer, GeoJSON) and walking times
  opening_hours.py       Reads OpenStreetMap opening hours and works out open or closed
  sync.py                The admin's Refresh now button and the data freshness report
  pagination.py, throttling.py   Page size and rate limits for the API
  universities.py        Campus starting points (OpenStreetMap-sourced)
  validators.py          Geometry validation shared by API, admin and imports
  admin.py               Django admin with map widgets and the sync log
  importers/, management/commands/   Live and snapshot import commands, and sync_sources
  templates/, static/    Pages, service worker, JavaScript modules, CSS, font, icons and vendored Leaflet/Bootstrap
  tests/                 Django tests and synthetic import fixtures
social/                  Django app for accounts, friends and study sessions
  views.py, forms.py, login_limit.py   Sign-up, login with a failed-login limit, account page
  models.py              FriendRequest, StudySession and SessionMember
  friends_api.py, sessions_api.py      /api/friends/ and /api/sessions/
  meeting.py             The fairest meeting place, worked out in PostGIS
  management/commands/   clear_expired_sessions
  templates/, static/, tests/
data/                    Source snapshots, checksums manifest and stable identity maps
nginx/                   default.conf (local) and prod.conf (HTTPS on the server)
frontend-tests/          Browser tests for the map and study session pages
docs/                    Architecture, database, API, testing, deployment and data-source documentation
.github/workflows/       Continuous integration
Dockerfile, docker-compose.yml, docker-compose.prod.yml, .env.example, .env.production.example, requirements.txt
```

## Quick start

Verified from a fresh clone on 2026-10-30, and rebuilt from empty volumes behind Nginx and Gunicorn on 2026-11-02 (see [docs/deployment.md](docs/deployment.md#clean-installation-verification)).

**Prerequisites:** Git; Docker Desktop (Linux containers; WSL 2 backend on Windows) or Docker Engine with Compose v2; free host ports 8000 and 5050; internet access for the first build. No local Python installation is needed. Commands are shown for PowerShell; they also work in Bash except `Copy-Item` (use `cp`).

1. **Clone and configure**

   ```powershell
   git clone https://github.com/sayoowolabi/studysmart.git
   cd studysmart
   Copy-Item .env.example .env
   ```

   Edit `.env` and replace the three `change-me` values with your own long random secrets (see [Environment variables](#environment-variables)). Django refuses to start with missing or placeholder secrets.

2. **Build, start the database and create the tables**

   ```powershell
   docker compose build web
   docker compose up -d db pgadmin
   docker compose run --rm web /usr/local/bin/python manage.py migrate
   docker compose up -d web nginx
   ```

   The database health check makes the other services wait until PostgreSQL is ready. The first build takes a few minutes. Each time `web` starts it runs `collectstatic`, then Gunicorn; the site can take a few seconds to answer after a start.

3. **Load the data** from the live source APIs (needs an internet connection; the café download can take a minute)

   ```powershell
   docker compose exec web /usr/local/bin/python manage.py sync_sources
   ```

   On an empty database this loads the area boundaries first, then the libraries and cafés (on 28 November 2026: 5 areas, 24 libraries and 629 cafés). Running it again reports everything `unchanged` unless a source has changed.

   **Without internet**, or to reproduce the exact recorded data, load the committed snapshots instead (5 areas, 24 libraries and 633 cafés):

   ```powershell
   docker compose exec web /usr/local/bin/python manage.py sync_sources --snapshot
   ```

   The four import commands can also run one at a time, in this order (`import_administrative_areas --repair-invalid`, `import_libraries`, `import_library_hours`, `import_cafes`), live by default or with `--snapshot`. Add `--dry-run` to preview an import without saving.

4. **Open the application**

   | Service | Address |
   | --- | --- |
   | StudySmart map | [http://localhost:8000/](http://localhost:8000/) |
   | REST API (browsable) | [http://localhost:8000/api/](http://localhost:8000/api/) |
   | Django admin | [http://localhost:8000/admin/](http://localhost:8000/admin/) |
   | pgAdmin | [http://localhost:5050/](http://localhost:5050/) |

5. **Optional: create an administrator** (needed for admin and API writes)

   ```powershell
   docker compose exec web /usr/local/bin/python manage.py createsuperuser
   ```

   To browse the database in pgAdmin, log in with your `PGADMIN_DEFAULT_*` values and register a server with host `db`, port `5432` and your `POSTGRES_*` database, user and password.

**Stopping and restarting:** `docker compose stop` / `docker compose start`, or `docker compose down` / `docker compose up -d` to recreate the containers. Data lives in the named volume `studysmart_postgres_data` and survives both. **Never add `-v`** to `docker compose down` unless you intend to delete the database.

## Environment variables

Compose passes these from `.env` to the services; Django reads them from its environment. `.env` is ignored by Git and excluded from the Docker image. `.env.example` contains placeholders only.

| Variable | Purpose |
| --- | --- |
| `DJANGO_SECRET_KEY` | Long random Django signing secret (required) |
| `DJANGO_DEBUG` | `True` or `False`; defaults to `False`, as in `.env.example`. Nginx serves the static files in both modes, so the site does not need debug mode |
| `DJANGO_ALLOWED_HOSTS` | Comma-separated host names; defaults to `localhost,127.0.0.1,[::1]` |
| `DJANGO_HTTPS` | `True` only when served over HTTPS: turns on HTTPS redirect, HSTS and secure-only cookies. Defaults to `False` for local `http://localhost` |
| `POSTGRES_DB`, `POSTGRES_USER`, `POSTGRES_PASSWORD` | Database name and account, created when the volume is first initialised |
| `PGADMIN_DEFAULT_EMAIL`, `PGADMIN_DEFAULT_PASSWORD` | pgAdmin login |
| `DOCKER_SUBNET` | Private subnet for the Compose network; defaults to `172.30.50.0/24` |

Generate each secret with a cryptographically secure generator, for example in Bash `openssl rand -hex 48`, or in Windows PowerShell 5.1:

```powershell
$generator = [System.Security.Cryptography.RandomNumberGenerator]::Create()
$secretBytes = New-Object byte[] 48
$generator.GetBytes($secretBytes)
[BitConverter]::ToString($secretBytes).Replace('-', '').ToLowerInvariant()
$generator.Dispose()
```

Single-quote values in `.env` that contain `$` or `#`. Do not share the generated values.

## Tests and continuous integration

| Suite | Size | Command |
| --- | --- | --- |
| Django tests (models, API, permissions, spatial queries, imports, live sync, opening hours, accounts, friends, study sessions, settings) against a separate PostGIS test database | 101 tests | `docker compose exec web /usr/local/bin/python manage.py test spaces social` |
| Browser tests of the map page (needs Node 22+ and Chrome, Chromium or Edge; the app running with data imported) | 74 checks | `node frontend-tests/map-ui.test.mjs` |
| Browser tests of the study session pages (same needs; makes two temporary accounts and deletes them) | 28 checks | `node frontend-tests/session-ui.test.mjs` |
| System and migration checks | | `docker compose exec web /usr/local/bin/python manage.py check` and `… makemigrations --check --dry-run` |

[GitHub Actions](.github/workflows/tests.yml) runs all of these on every push and pull request, using this repository's own `Dockerfile` and `docker-compose.yml` with throwaway test credentials. What each test covers, the verified results and how intermittent failures were diagnosed are in **[docs/testing.md](docs/testing.md)**.

## API

| Method | URL | Purpose | Access |
| --- | --- | --- | --- |
| GET | `/api/spaces/` | List study spaces, with `type`, facility and `open_now` filters | Public |
| GET | `/api/spaces/{id}/` | One study space | Public |
| POST | `/api/spaces/` | Create a study space | `add_studyspace` permission |
| PATCH | `/api/spaces/{id}/` | Update a study space | `change_studyspace` permission |
| DELETE | `/api/spaces/{id}/` | Delete a manually created study space | `delete_studyspace` permission |
| GET | `/api/spaces/nearby/?lat=&lng=&radius=` | Spaces within a radius, nearest first, with `distance_m` | Public |
| GET | `/api/spaces/nearest/?lat=&lng=` | The single nearest matching space | Public |
| GET | `/api/areas/` | Administrative-area boundaries as GeoJSON | Public |
| GET | `/api/areas/coverage/` | Library and café counts per area | Public |
| GET | `/api/areas/intersecting/?lat=&lng=&radius=` | The area containing a point and the areas a circle around it reaches | Public |
| GET | `/api/sync-status/` | When the data was last synced from the live source APIs | Public |

Parameters, example requests and responses, validation rules and every error status are documented in **[docs/api.md](docs/api.md)**.

## Data sources and licences

| Data | Source | Licence |
| --- | --- | --- |
| Libraries | Dublin City Council, [Libraries DCC](https://data.smartdublin.ie/dataset/dublin-city-libraries) (Smart Dublin) | CC BY |
| Administrative areas | Dublin City Council, [Administrative Areas DCC](https://data.smartdublin.ie/dataset/administrative-areas-dcc) | CC BY |
| Cafés, and café opening hours | © OpenStreetMap contributors, via the Overpass API | ODbL 1.0 |
| Library opening hours | © OpenStreetMap contributors (library records matched to the council's libraries), via the Overpass API | ODbL 1.0 |
| Campus starting points | © OpenStreetMap contributors (element IDs recorded in `spaces/universities.py`) | ODbL 1.0 |
| Map tiles | © OpenStreetMap contributors, OpenStreetMap tile server | Attribution required; [tile usage policy](https://operations.osmfoundation.org/policies/tiles/) |
| Nunito font | The Nunito Project Authors (`spaces/static/spaces/fonts/OFL.txt`) | SIL Open Font License 1.1 |
| Leaflet 1.9.4 (self-hosted) | Volodymyr Agafonkin and contributors (`spaces/static/spaces/vendor/leaflet/LICENSE`) | BSD 2-Clause |
| Bootstrap 5.3.3 CSS (self-hosted) | The Bootstrap Authors (`spaces/static/spaces/vendor/bootstrap/LICENSE`) | MIT |
| App icon | Drawn for StudySmart (`spaces/static/spaces/icons/icon.svg`) | Part of this project |

The data is synced from these sources' live APIs (`sync_sources`), and each record keeps its source, licence and retrieval time. The October 2026 snapshots are also committed in `data/raw/`, with SHA-256 checksums, retrieval times, licences and the live API settings in `data/source-manifest.json`. Source choices, facility-tag mapping, identity handling and data-quality limitations are documented in **[docs/data-sources.md](docs/data-sources.md)**.

## Known limitations and future improvements

**Data**

- Facility data is sparse and source-reported: in the October snapshot, of 633 cafés, 91 confirm indoor seating, 29 Wi-Fi and 1 power outlets; all library facilities are unknown. Seating values are not live availability.
- Power outlets and laptop permission are stored and available through the API, but the map page does not show them: almost no source records them, so nearly every record would read "Unknown".
- Coverage is the Dublin City Council area only. UCD Belfield is outside it, so the app shows a coverage note for that campus.
- The data is only as current as its sources: the council's library list was last reviewed in 2021, even though it is fetched nightly. Records that disappear from a source are not deleted automatically, so a café that closes stays until an administrator removes it. New library or area names need a reviewed entry in the identity maps in `data/` before they are imported. Some café positions are approximate centres of buildings (`location_method = osm_center`).
- There is no "quiet environment" information in any source, so there is no such filter.
- Opening hours are recorded for about a third of cafés and 14 of 24 libraries; the rest show "Hours unknown" and are never treated as closed. Public and school holidays are not taken into account, and hours that the parser cannot read fully (for example `sunrise-sunset` or `10:30+`) are treated as unknown. Results shown offline keep the open or closed status from when they were saved.

**Application**

- Facility counts on the filters reflect the moment the page loaded.
- Walking times are straight-line estimates at 1.3 m/s, so a walk around a river or a block takes longer. They do not update as you move: run the search again from your new location.
- Choosing an arbitrary map point needs a pointer or touch; keyboard users can choose a campus, their location or a marker.
- Accounts have no password change or reset, because no email address is stored. An administrator can set a new password in the admin.
- Geolocation needs a secure origin, so it works on `localhost` but not when the site is opened from another device over plain HTTP.
- Study sessions: nobody can leave or end a session early, or invite more people after it starts. Other members' changes appear within 20 seconds, not instantly. Walking times are straight-line estimates. In *Pick on map* mode, tapping a marker does nothing; tap the map beside it.
- Rate limits are counted per client address, so several people behind one shared network address (for example campus Wi-Fi) share one limit of 300 requests per minute.
- Offline, the map has no background: OpenStreetMap tiles are not cached, because the [tile usage policy](https://operations.osmfoundation.org/policies/tiles/) does not allow bulk or offline caching. New searches need a connection, because PostGIS on the server does the spatial work. Only the last search with results is kept, and it is kept in that browser only.
- The service worker and installing the app need HTTPS or `localhost`; from another device over plain HTTP the site works as a normal web page.
- The local setup is served over plain HTTP on `localhost`. The live site uses HTTPS; see [Deployment beyond local development](#deployment-beyond-local-development).
- The live site is one virtual machine with no automatic database backups and no monitoring.

**Possible improvements:** facility reports from users with moderation; walking times along streets instead of straight lines; wider coverage beyond Dublin City Council; a geography column or projected index for index-assisted radius searches at larger scale; and a larger production deployment as outlined in [docs/deployment.md](docs/deployment.md#production-and-cloud-deployment).

## Troubleshooting

| Problem | Solution |
| --- | --- |
| The map page loads but the map is blank and `map.js` returns 404 | Nginx serves files that `collectstatic` copied to the `static_data` volume when `web` started. Check that both services are up with `docker compose ps`, and look for errors with `docker compose logs web nginx`. Run `docker compose restart web` to collect the files again. |
| 502 Bad Gateway | Gunicorn is still starting or has stopped. Wait a few seconds, then check `docker compose logs web`. |
| Map tiles show "Access blocked" | The browser is not sending a `Referer` header. The main map requests one with `referrerPolicy`, and Nginx allows one on `/admin/` pages for the map widget. Hard-refresh (Ctrl+F5), because the browser may have cached the blocked tiles. |
| Changes to code are not picked up | Gunicorn does not reload changed code, and changed JavaScript and CSS must be collected again: run `docker compose restart web`. Browsers check for a newer static file each time, and an open map page reloads once when a new service worker takes over, so a hard refresh is not needed. |
| `Set DJANGO_SECRET_KEY …` or a similar error on start | `.env` is missing a value or still has a `change-me` placeholder. |
| Port 8000 or 5050 is in use | Stop the other service, or change the host side of the port mapping. |
| Network subnet overlaps | Set another private range in `DOCKER_SUBNET`, then `docker compose down` and `docker compose up -d` (data is kept). |
| Database password change has no effect | `POSTGRES_*` values are only applied when the volume is first created. |
| Import says areas are missing | Run `sync_sources` (it loads areas first on an empty database), or `import_administrative_areas --repair-invalid` before the library and café imports. |
| A live sync fails | See the error in the admin under *Sync runs*. The data already stored is unchanged. Public Overpass servers are often busy, so try again later, or use `--snapshot`. |
| Logs | `docker compose logs --tail 50 nginx web db pgadmin` (remove secrets before sharing). |

## Deployment beyond local development

Locally, the Compose setup uses **production-style serving**: Nginx in front of Gunicorn with `DJANGO_DEBUG=False`, over plain HTTP and listening only on `127.0.0.1`.

The live site at **https://studysmart.duckdns.org** runs the same stack on an Azure for Students virtual machine, with [docker-compose.prod.yml](docker-compose.prod.yml) layered on top. Nginx publishes ports 80 and 443, and port 80 only redirects to HTTPS. Certbot keeps a Let's Encrypt certificate renewed. `DJANGO_HTTPS=True` turns on secure cookies, HSTS and the HTTPS redirect. The database and Gunicorn have no public port, and pgAdmin is reached only through an SSH tunnel. Cron runs the nightly sync and deletes expired study sessions every 15 minutes.

The step-by-step server setup is in **[docs/deployment.md](docs/deployment.md#cloud-deployment-on-azure)**, together with the security review, the clean-install procedure, the persistence check and what a larger production deployment would still need (a restricted database role, managed secrets and backups).

## Development process

The work was planned as GitHub Issues and delivered one issue per feature branch, merged into `main` through pull requests:

| Issue | Delivered |
| --- | --- |
| #1 Django and Docker environment | Compose services, PostGIS connection, environment-based secrets |
| #2 PostGIS models and data import | Models, migrations, spatial indexes, repeatable imports |
| #3 CRUD REST API | Serializers, permissions, validation, filters |
| #4 Spatial search and area analysis | Radius, nearest and containment queries |
| #5 Interactive Leaflet map | Map page, popups, boundary overlay |
| #6 Search and filter interface | Searches, filters, facility handling |
| #7 Testing and security | Test coverage gaps, security review |
| #15 Frontend redesign | Three-step search flow, result cards, responsive layout |
| #8 Documentation and final verification | This documentation and the final checks |

The second part of the project (CA2) followed the same process:

| Issue | Delivered |
| --- | --- |
| #24 API hardening | Pagination of the study-space list, rate limits |
| #23 Progressive Web App | Manifest, icons, service worker, offline page and last search offline |
| #26 Live API sync | `sync_sources` from CKAN, WFS and Overpass, the sync log and *Refresh now* in the admin |
| #27 Opening hours | Opening hours from OpenStreetMap, the *Open now* filter |
| #25 Cloud deployment | Azure virtual machine, HTTPS with Let's Encrypt, nightly sync by cron |
| #28 User accounts | Sign-up and login with username and password, failed-login limit, account deletion |
| #29 Friends | Requests by whole username, accept, reject and remove |
| #30 Study sessions | Sessions with friends and the fairest meeting place in PostGIS |
| #41 App redesign | Full-screen map, floating panel, phone bottom sheet and tab bar |
| #31 Walking times | Walking times next to every distance (the planned walking-area buffer was replaced, see below) |
| #32 Documentation | This documentation, final deployment and demonstration |

#31 first planned a shaded walking-area buffer around the starting point. Around a single point a straight-line buffer is a circle, so it would have repeated the radius search. Walking times on every result were built instead.

Continuous integration, a verified clean installation and the engineering decisions are recorded in [docs/testing.md](docs/testing.md), [docs/deployment.md](docs/deployment.md) and [docs/architecture.md](docs/architecture.md#design-decisions). 

#### AI Contribution
AI coding agents were used in this project to assist the development of this project. For various tasks, I set the tasks and requirements, and the instructions file required my approval before substantial changes and before any commit, push or merge. I remain responsible for reviewing, understanding and being able to explain all of the submitted work.

**Here is a list detailing the use of AI in this project:**

OpenAI Codex

- Datasets: provided a list of candidate datasets for the project.
- Documentation: wrote the project documentation from my notes and the codebase. (api.md, architecture.md, data-sources.md, database.md, deployment.md, testing.md, README.md)
- Architecture diagram: helped create the architecture diagram.

Claude Code

- UI tests: created the automated browser tests for the map interface.
- Importers (/importers): wrote the OpenStreetMap importer and part of the shared import code in common.py.
- Management commands (/management/commands): helped write the commands that load the source data into the database.
- Validators: wrote the validation rules for geometry.
- Nginx and Gunicorn serving: Assisted setting up Nginx as a reverse proxy in front of Gunicorn, including static file serving and security headers, and updated the Docker and CI configuration to match.
- Buffer and intersection queries: wrote the PostGIS query and the /api/areas/intersecting/ endpoint that find the area containing a search point and the areas within its radius
- Area line on the map page: added the line under the search results that names the areas a search reaches.
- Tests and documentation: wrote the tests for this work and updated the README and docs/ to match, including th

## Attribution

Library and area data © Dublin City Council (CC BY). Café and campus data © OpenStreetMap contributors (ODbL). Map tiles © OpenStreetMap contributors. Leaflet, Bootstrap and Django are used under their respective open-source licences. Nunito is used under the SIL Open Font License.
