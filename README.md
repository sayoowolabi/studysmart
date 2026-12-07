# StudySmart

[![Tests](https://github.com/sayoowolabi/studysmart/actions/workflows/tests.yml/badge.svg)](https://github.com/sayoowolabi/studysmart/actions/workflows/tests.yml)

StudySmart is a map that helps students find somewhere to study in Dublin. It shows public libraries and cafés, finds the closest ones to a university campus, your own location or any point you tap on the map, and lets you filter by facilities, but only the ones the source data actually confirms. If you have an account you can also start a study session with friends, and PostGIS suggests a place that is fair for everyone to get to.

**Live site: [https://studysmart.duckdns.org](https://studysmart.duckdns.org)**. It runs on an Azure virtual machine over HTTPS, and you can install it on your phone like an app.

I built it as my individual project for the Advanced Web Mapping / Location-Based Services module. The aim was to show a spatial database (PostgreSQL with PostGIS), a Django/GeoDjango REST API with real spatial queries, an interactive Leaflet frontend, a Docker setup anyone can rebuild, and good engineering habits like automated tests, continuous integration and documentation.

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

- A Leaflet map of the **24 libraries** from Dublin City Council's open data and **about 630 cafés** from OpenStreetMap (629 on the live site on 7 December 2026, 633 in the saved October snapshot), all inside the Dublin City Council area. Libraries and cafés have different marker shapes and colours.
- **The map comes first**, like a map app on your phone. On a laptop or tablet the search and results float in a panel on the left. On a phone they sit in a **bottom sheet** that you can pull up or down, either by tapping the handle or by dragging the top of the sheet, and a **tab bar** at the bottom switches between Map, Sessions, Friends and Account.
- One search bar gives three ways to pick a starting point: a **university campus** (eight campuses, with coordinates from OpenStreetMap), **Use my location** (the browser's geolocation), or **Pick on map** (tap anywhere, or tap a study-space marker).
- The search runs straight away. The **10 nearest matches** (or 25 or 50, under *Results shown*) appear as numbered cards that match numbered markers on the map, and clicking either one highlights both. A summary line gives the total, for example "Showing 10 of 250 nearby study spaces (within 1.0 km)", and the line under it says which council areas the search covers, for example "You're in South East; this search also reaches Central."
- Filters sit in a row of chips: type (libraries, cafés), *Open now*, and distance from 500 m to 5 km. Under *More filters* you can change the number of results and filter by **confirmed café facilities** (indoor seating, Wi-Fi). The café filters never hide libraries, and a facility that no café confirms is greyed out.
- **Opening hours and an Open now filter.** Cards and popups say things like "Open until 18:00", "Closes soon", "Closed · opens Tue 09:00" or "Hours unknown", all worked out in Dublin time. *Open now* hides places that are known to be closed but keeps places whose hours are unknown. Café hours come from OpenStreetMap. The council's library list has no hours, so library hours come from OpenStreetMap's own library records, which PostGIS matches to the council libraries (22 of 24 matched and 14 had readable hours on 29 November 2026).
- If nothing is inside the radius you get two options: *Search a wider area* or *Show nearest match*.
- Cards and popups show the distance and a rough walking time, like "850 m · ~11 min walk". This is a straight line at 1.3 m/s, so it does not follow the streets.
- Popups show the address, distance, and indoor seating, outdoor seating and Wi-Fi as Yes, No or **Unknown**, plus where the data came from and its licence. Libraries have no facility list because the library dataset does not record any.
- You can switch on the council area boundaries, and the About page has a table of **library and café counts per area**.
- The **About** page (linked from the header) explains who the app is for, how to use it and where the data comes from.
- **It installs as an app (a Progressive Web App).** It has a web app manifest and icons, an *Install app* button (with iPhone instructions on the About page), and a service worker that saves the app's own files. With no connection, the map and About pages still open, and the map shows **the results of your last search** with a banner saying when they are from ([screenshot](docs/screenshots/offline-desktop.png)). Any page that was never saved shows an offline page instead.
- **User accounts** only need a username and password, with no email or profile, using Django's own login system. You do not need an account to search the map. You can delete your account from the account page, and after 5 failed logins that username is blocked from the same IP address for 15 minutes.
- **Friends.** You find someone by typing their whole username, send a request, and they accept or reject it. There is no list of users to browse.
- **Study sessions.** Start a session with up to 7 friends from the Sessions page. On the session's map, each person taps *Share my location* (or picks their spot on the map), and PostGIS suggests the place where the longest walk is as short as possible. The map draws straight lines and rough walking times to it. Nobody sees your exact spot unless you tick *Let friends see my exact spot*. The page refreshes every 20 seconds while it is open, and a session ends after 3 hours ([screenshot](docs/screenshots/session-desktop.png)). You get to sessions from the *Study with friends* button, a card above the results, or the Sessions tab on a phone.
- It works on desktop, tablet and phone, every control works with a keyboard, and there are proper loading, empty and error states, including clear messages when geolocation fails.

**Spatial operations (PostGIS, through GeoDjango)**

- Radius search (`ST_DistanceSphere`), nearest neighbour (ordered by distance with `LIMIT 1`), which area a point is in and counts per area (`ST_CoveredBy`, `ST_Covers`), and **buffer and intersection**: a circle measured in metres (`ST_Buffer` on `geography`) checked against the area boundaries (`ST_Intersects`). The browser never works out distances or containment itself.
- All three geometry types are used: points (study spaces), polygons (area boundaries) and lines. The nearest search returns a line from the starting point to the match, built by PostGIS (`ST_MakeLine`) and drawn on the map.

**Data management**

- A REST API that anyone can read, while creating, editing and deleting need the right permissions.
- A Django admin with map widgets. Administrators can correct facilities if they add notes on the evidence, and later imports will not overwrite those corrections.
- **Live data.** `sync_sources` downloads the libraries (Smart Dublin's CKAN API), the area boundaries (Smart Dublin's WFS) and the cafés (OpenStreetMap's Overpass API) into PostGIS, through the same checks as the original imports. Cron runs it every night, and it can also be started from the *Refresh now* button in the admin. Every sync is logged, a failed sync never deletes data that is already stored, and the map says when the study spaces were last updated.
- The imports can be run again safely and give the same result. The October snapshots are still in the repository for the tests, CI and offline setup (`--snapshot`).

**Being honest about the data**

- Every facility is `true`, `false` or **unknown**, and unknown is never shown or filtered as a yes. All 24 libraries have unknown facilities because the source does not record them. I have not checked any facility in person, and there is no made-up demo data.

## Using the live site

Go to **https://studysmart.duckdns.org**. You don't need an account to search the map.

**Installing it as an app**

| Device | How |
| --- | --- |
| Android (Chrome) or a computer (Chrome, Edge) | Tap *Install app* in the header, or *Install app* in the browser menu |
| iPhone or iPad | In Safari, tap *Share* and then *Add to Home Screen*. iPhones never show an install button, so the About page has these steps |

Once installed, it opens full screen like a normal app. Without a connection it still opens and shows your last search.

**Accounts, friends and study sessions**

1. *Sign up* with a username and password at [/accounts/signup/](https://studysmart.duckdns.org/accounts/signup/). It doesn't ask for an email.
2. On *Friends*, type your friend's whole username and send a request. They accept it on their own *Friends* page.
3. On *Sessions*, tick up to 7 friends and start a session.
4. On the session's map, everyone taps *Share my location* or picks a spot on the map. As soon as two people have shared, the map shows the suggested study space and how long each person's walk is.

**Live data**

Every night at 03:00 UTC, `sync_sources` downloads the libraries, area boundaries and cafés from their source APIs. The map shows how fresh the data is, for example "Study spaces updated 3 hours ago". In the admin at [/admin/](https://studysmart.duckdns.org/admin/), *Sync runs* lists every sync with its result and counts, and superusers can start a new one with *Refresh now*.

## Screenshots

| Desktop | Phone |
| --- | --- |
| ![StudySmart on a desktop browser: full-screen map with a floating search panel on the left and numbered results from Trinity College Dublin](docs/screenshots/desktop-map.png) | ![StudySmart on a phone: full-screen map with the search bar and filter chips in a bottom sheet, and the tab bar](docs/screenshots/phone-map.png) ![StudySmart on a phone after a search: the bottom sheet raised to half height above numbered results on the map](docs/screenshots/phone-results.png) |
| ![A study session on a desktop browser: two people's dots joined by dashed lines to the suggested café, with the walking time for each person in the panel](docs/screenshots/session-desktop.png) | ![A study session on a phone: the map with both people and the suggested café above the session sheet and the tab bar](docs/screenshots/session-phone.png) |

**Installed on an iPhone.** These are from the live site, added to the home screen, so it opens full screen without Safari's address bar.

<p>
  <img src="docs/screenshots/phone-app-map.png" width="170" alt="The installed app on an iPhone: the map of Dublin with 24 library and 629 café markers, the bottom sheet lowered and the tab bar">
  <img src="docs/screenshots/phone-app-sheet.png" width="170" alt="The bottom sheet pulled up: the campus picker, filter chips, the Study with friends button and 653 study spaces matching the filters">
  <img src="docs/screenshots/phone-app-sessions.png" width="170" alt="The Study sessions page: no current sessions, and a form to start one by ticking friends, with an option to only suggest places open now">
  <img src="docs/screenshots/phone-app-friends.png" width="170" alt="The Friends page: a search by whole username, no requests waiting, two friends and one request sent">
  <img src="docs/screenshots/phone-app-account.png" width="170" alt="The account page: logged in, with links to study sessions and friends, log out, and deleting the account after typing the password">
</p>

## Technology stack

| Layer | Technology |
| --- | --- |
| Database | PostgreSQL 17 with PostGIS 3.6 (`postgis/postgis:17-3.6` image) |
| Backend | Python 3.12, Django 5.2 LTS with GeoDjango, Django REST Framework 3.18, Psycopg 3 |
| Spatial libraries | GDAL, GEOS and PROJ (inside the Django container) |
| Frontend | A Django template, Leaflet 1.9.4, OpenStreetMap tiles, Bootstrap 5.3 (CSS only), plain JavaScript ES modules with no build step, and a self-hosted Nunito font, Leaflet and Bootstrap. A web app manifest and service worker make it a PWA |
| Web serving | Nginx 1.30 (reverse proxy and static files) in front of Gunicorn 26 (the WSGI server that runs Django) |
| Deployment | Docker Compose with Nginx, Django, PostGIS and pgAdmin 4 services on a private network with named volumes. On the live server, an Azure VM with Let's Encrypt for HTTPS |
| Quality | Django's test runner against PostGIS, browser tests (Node 22 and headless Chrome or Edge, no npm packages), GitHub Actions |

The exact versions are pinned in [requirements.txt](requirements.txt), [docker-compose.yml](docker-compose.yml), the [Dockerfile](Dockerfile) and the self-hosted Leaflet and Bootstrap files in `spaces/static/spaces/vendor/`. Those files are identical to the published ones, and their sources and hashes are listed in [SOURCES.md](spaces/static/spaces/vendor/SOURCES.md).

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

Nginx is the only way into the app. It serves the JavaScript, CSS and font files itself and passes everything else on to Gunicorn. The browser asks the REST API for study spaces, Django turns each search into a single PostGIS query, and the results come back as JSON to be drawn on the map. Every night cron runs `sync_sources`, which downloads the source data and updates PostGIS, so a search never has to wait for an outside API. Locally it is the same Compose stack, just without Certbot and cron, on `http://localhost:8000`.

There is more detail, a request sequence diagram and the main design decisions in **[docs/architecture.md](docs/architecture.md)**. The server setup is in **[docs/deployment.md](docs/deployment.md#cloud-deployment-on-azure)**.

### Database

The entity relationship diagram, with every table, column, index and constraint, is in **[docs/database.md](docs/database.md#schema)**. Briefly: `StudySpace` (points) and `AdministrativeArea` (multipolygons) hold the map data, `OpeningPeriod` stores opening hours as rows so the open-now filter can query them, `SyncRun` logs every import, and `FriendRequest`, `StudySession` and `SessionMember` hold friends and sessions. These last three link to Django's own `auth_user` table.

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
  universities.py        Campus starting points (from OpenStreetMap)
  validators.py          Geometry validation shared by the API, admin and imports
  admin.py               Django admin with map widgets and the sync log
  importers/, management/commands/   Live and snapshot import commands, and sync_sources
  templates/, static/    Pages, service worker, JavaScript modules, CSS, font, icons and vendored Leaflet/Bootstrap
  tests/                 Django tests and made-up import fixtures
social/                  Django app for accounts, friends and study sessions
  views.py, forms.py, login_limit.py   Sign-up, login with a failed-login limit, account page
  models.py              FriendRequest, StudySession and SessionMember
  friends_api.py, sessions_api.py      /api/friends/ and /api/sessions/
  meeting.py             The fairest meeting place, worked out in PostGIS
  management/commands/   clear_expired_sessions
  templates/, static/, tests/
data/                    Source snapshots, checksum manifest and stable identity maps
nginx/                   default.conf (local) and prod.conf (HTTPS on the server)
frontend-tests/          Browser tests for the map and study session pages
docs/                    Architecture, database, API, testing, deployment and data-source documentation
.github/workflows/       Continuous integration
Dockerfile, docker-compose.yml, docker-compose.prod.yml, .env.example, .env.production.example, requirements.txt
```

## Quick start

I tested these steps from a fresh clone on 2026-10-30, and rebuilt everything from empty volumes behind Nginx and Gunicorn on 2026-11-02 (see [docs/deployment.md](docs/deployment.md#clean-installation-verification)).

**You need:** Git, Docker Desktop (Linux containers, with the WSL 2 backend on Windows) or Docker Engine with Compose v2, ports 8000 and 5050 free, and internet access for the first build. You don't need Python installed. The commands below are for PowerShell, and they also work in Bash apart from `Copy-Item` (use `cp`).

1. **Clone and configure**

   ```powershell
   git clone https://github.com/sayoowolabi/studysmart.git
   cd studysmart
   Copy-Item .env.example .env
   ```

   Open `.env` and replace the three `change-me` values with your own long random secrets (see [Environment variables](#environment-variables)). Django won't start if a secret is missing or still a placeholder.

2. **Build, start the database and create the tables**

   ```powershell
   docker compose build web
   docker compose up -d db pgadmin
   docker compose run --rm web /usr/local/bin/python manage.py migrate
   docker compose up -d web nginx
   ```

   The database health check makes the other services wait until PostgreSQL is ready. The first build takes a few minutes. Every time `web` starts it runs `collectstatic` and then Gunicorn, so the site can take a few seconds to respond after a start.

3. **Load the data** from the live source APIs. This needs internet, and the café download can take a minute.

   ```powershell
   docker compose exec web /usr/local/bin/python manage.py sync_sources
   ```

   On an empty database this loads the area boundaries first, then the libraries and cafés (on 28 November 2026 that was 5 areas, 24 libraries and 629 cafés). If you run it again it reports everything as `unchanged`, unless a source has changed in the meantime.

   **With no internet**, or to get exactly the data I recorded, load the committed snapshots instead (5 areas, 24 libraries and 633 cafés):

   ```powershell
   docker compose exec web /usr/local/bin/python manage.py sync_sources --snapshot
   ```

   You can also run the four import commands one at a time, in this order: `import_administrative_areas --repair-invalid`, `import_libraries`, `import_library_hours`, `import_cafes`. They use the live APIs by default, or the snapshots with `--snapshot`. Add `--dry-run` to preview an import without saving anything.

4. **Open the application**

   | Service | Address |
   | --- | --- |
   | StudySmart map | [http://localhost:8000/](http://localhost:8000/) |
   | REST API (browsable) | [http://localhost:8000/api/](http://localhost:8000/api/) |
   | Django admin | [http://localhost:8000/admin/](http://localhost:8000/admin/) |
   | pgAdmin | [http://localhost:5050/](http://localhost:5050/) |

5. **Optional: create an administrator** (you need one for the admin and for API writes)

   ```powershell
   docker compose exec web /usr/local/bin/python manage.py createsuperuser
   ```

   To look at the database in pgAdmin, log in with your `PGADMIN_DEFAULT_*` values and add a server with host `db`, port `5432`, and your `POSTGRES_*` database, user and password.

**Stopping and restarting:** use `docker compose stop` and `docker compose start`, or `docker compose down` and `docker compose up -d` to recreate the containers. The data lives in the named volume `studysmart_postgres_data`, so it survives both. **Never add `-v`** to `docker compose down` unless you actually want to delete the database.

## Environment variables

Compose passes these from `.env` to the services, and Django reads them from its environment. `.env` is ignored by Git and left out of the Docker image. `.env.example` only has placeholders.

| Variable | Purpose |
| --- | --- |
| `DJANGO_SECRET_KEY` | A long random secret Django uses for signing (required) |
| `DJANGO_DEBUG` | `True` or `False`. Defaults to `False`, as in `.env.example`. Nginx serves the static files either way, so the site doesn't need debug mode |
| `DJANGO_ALLOWED_HOSTS` | Host names separated by commas. Defaults to `localhost,127.0.0.1,[::1]` |
| `DJANGO_HTTPS` | `True` only when the site is served over HTTPS. It turns on the HTTPS redirect, HSTS and secure-only cookies. Defaults to `False` for local `http://localhost` |
| `POSTGRES_DB`, `POSTGRES_USER`, `POSTGRES_PASSWORD` | The database name and account, created the first time the volume starts |
| `PGADMIN_DEFAULT_EMAIL`, `PGADMIN_DEFAULT_PASSWORD` | The pgAdmin login |
| `DOCKER_SUBNET` | The private subnet for the Compose network. Defaults to `172.30.50.0/24` |

Make each secret with a secure random generator, for example `openssl rand -hex 48` in Bash, or this in Windows PowerShell 5.1:

```powershell
$generator = [System.Security.Cryptography.RandomNumberGenerator]::Create()
$secretBytes = New-Object byte[] 48
$generator.GetBytes($secretBytes)
[BitConverter]::ToString($secretBytes).Replace('-', '').ToLowerInvariant()
$generator.Dispose()
```

Put single quotes around any value in `.env` that contains `$` or `#`, and don't share the values you generate.

## Tests and continuous integration

| Suite | Size | Command |
| --- | --- | --- |
| Django tests (models, API, permissions, spatial queries, imports, live sync, opening hours, accounts, friends, study sessions, settings), run against a separate PostGIS test database | 101 tests | `docker compose exec web /usr/local/bin/python manage.py test spaces social` |
| Browser tests of the map page (needs Node 22+ and Chrome, Chromium or Edge, with the app running and data loaded) | 74 checks | `node frontend-tests/map-ui.test.mjs` |
| Browser tests of the study session pages (same needs, and it creates two temporary accounts and deletes them after) | 28 checks | `node frontend-tests/session-ui.test.mjs` |
| System and migration checks | | `docker compose exec web /usr/local/bin/python manage.py check` and `… makemigrations --check --dry-run` |

[GitHub Actions](.github/workflows/tests.yml) runs all of these on every push and pull request, using this repository's own `Dockerfile` and `docker-compose.yml` with throwaway test credentials. What each test covers, the results, and how I tracked down the occasional flaky failure are in **[docs/testing.md](docs/testing.md)**.

## API

| Method | URL | Purpose | Access |
| --- | --- | --- | --- |
| GET | `/api/spaces/` | List study spaces, with `type`, facility and `open_now` filters | Public |
| GET | `/api/spaces/{id}/` | One study space | Public |
| POST | `/api/spaces/` | Create a study space | `add_studyspace` permission |
| PATCH | `/api/spaces/{id}/` | Update a study space | `change_studyspace` permission |
| DELETE | `/api/spaces/{id}/` | Delete a manually created study space | `delete_studyspace` permission |
| GET | `/api/spaces/nearby/?lat=&lng=&radius=` | Spaces within a radius, nearest first, with `distance_m` and `walking_minutes` | Public |
| GET | `/api/spaces/nearest/?lat=&lng=` | The single nearest matching space | Public |
| GET | `/api/areas/` | Council area boundaries as GeoJSON | Public |
| GET | `/api/areas/coverage/` | Library and café counts per area | Public |
| GET | `/api/areas/intersecting/?lat=&lng=&radius=` | The area a point is in, and the areas a circle around it reaches | Public |
| GET | `/api/sync-status/` | When the data was last synced from the live source APIs | Public |
| GET, POST, DELETE | `/api/friends/…` | Your friends and requests, searching by username, accepting and removing | Logged-in users |
| GET, POST, DELETE | `/api/sessions/…` | Your study sessions, starting one, and sharing or taking back your location | Logged-in users, members only |

The parameters, example requests and responses, validation rules and every error status are in **[docs/api.md](docs/api.md)**.

## Data sources and licences

| Data | Source | Licence |
| --- | --- | --- |
| Libraries | Dublin City Council, [Libraries DCC](https://data.smartdublin.ie/dataset/dublin-city-libraries) (Smart Dublin) | CC BY |
| Administrative areas | Dublin City Council, [Administrative Areas DCC](https://data.smartdublin.ie/dataset/administrative-areas-dcc) | CC BY |
| Cafés, and café opening hours | © OpenStreetMap contributors, through the Overpass API | ODbL 1.0 |
| Library opening hours | © OpenStreetMap contributors (library records matched to the council's libraries), through the Overpass API | ODbL 1.0 |
| Campus starting points | © OpenStreetMap contributors (element IDs recorded in `spaces/universities.py`) | ODbL 1.0 |
| Map tiles | © OpenStreetMap contributors, OpenStreetMap tile server | Attribution required, [tile usage policy](https://operations.osmfoundation.org/policies/tiles/) |
| Nunito font | The Nunito Project Authors (`spaces/static/spaces/fonts/OFL.txt`) | SIL Open Font License 1.1 |
| Leaflet 1.9.4 (self-hosted) | Volodymyr Agafonkin and contributors (`spaces/static/spaces/vendor/leaflet/LICENSE`) | BSD 2-Clause |
| Bootstrap 5.3.3 CSS (self-hosted) | The Bootstrap Authors (`spaces/static/spaces/vendor/bootstrap/LICENSE`) | MIT |
| App icon | Drawn for StudySmart (`spaces/static/spaces/icons/icon.svg`) | Part of this project |

The data is synced from these sources' live APIs with `sync_sources`, and every record keeps its source, licence and the time it was downloaded. The October 2026 snapshots are also committed in `data/raw/`, and `data/source-manifest.json` holds their SHA-256 checksums, download times, licences and the live API settings. How I chose the sources, how the facility tags are mapped, how records keep the same ID, and the data quality problems are all written up in **[docs/data-sources.md](docs/data-sources.md)**.

## Known limitations and future improvements

**Data**

- Facility data is thin and comes from the sources themselves. In the October snapshot, out of 633 cafés, 91 confirm indoor seating, 29 confirm Wi-Fi and only 1 confirms power outlets, and every library facility is unknown. Seating also doesn't mean a seat is free right now.
- Power outlets and laptop permission are stored and can be filtered through the API, but the map page doesn't show them. Almost no source records them, so nearly every place would just say "Unknown".
- It only covers the Dublin City Council area. UCD Belfield is outside it, so the app shows a coverage note when you pick that campus.
- The data is only as up to date as its sources. The council's library list was last reviewed in 2021, even though it is downloaded every night. Records that disappear from a source aren't deleted automatically, so a café that closes stays on the map until an administrator removes it. A new library or area name needs a reviewed entry in the identity maps in `data/` before it can be imported. Some café positions are the centre of a building rather than the door (`location_method = osm_center`).
- None of the sources say anything about how quiet a place is, so there is no "quiet" filter.
- Opening hours are recorded for about a third of the cafés and 14 of the 24 libraries. The rest say "Hours unknown" and are never treated as closed. Public and school holidays aren't taken into account, and hours the parser can't fully read (for example `sunrise-sunset` or `10:30+`) count as unknown. Results shown offline keep whatever open or closed status they had when they were saved.

**Application**

- The facility counts on the filters are from when the page loaded.
- Walking times are straight-line estimates at 1.3 m/s, so if you have to go around a river or a block it will take longer. They also don't update as you walk, so you need to search again from your new location.
- Picking any point on the map needs a mouse or touch. Keyboard users can still pick a campus, their location or a marker.
- You can't change or reset your password, because no email address is stored. An administrator can set a new one in the admin.
- Geolocation only works on a secure origin. It works on the live site and on `localhost`, but not if you open a local copy from another device over plain HTTP.
- Study sessions: you can't leave or end a session early, or invite more people once it has started. Other people's changes show up within 20 seconds rather than instantly. Walking times are straight-line estimates. In *Pick on map* mode, tapping a marker does nothing, so you have to tap the map beside it.
- Rate limits are counted per IP address, so a group of people on one shared connection (like campus Wi-Fi) share a single limit of 300 requests per minute.
- Offline, the map has no background. OpenStreetMap tiles aren't cached because the [tile usage policy](https://operations.osmfoundation.org/policies/tiles/) doesn't allow bulk or offline caching. New searches also need a connection, because PostGIS on the server does the spatial work. Only the last search with results is kept, and only in that browser.
- The service worker and installing the app need HTTPS or `localhost`. If you open a local copy from another device over plain HTTP, it still works as a normal web page.
- The local setup uses plain HTTP on `localhost`. The live site uses HTTPS (see [Deployment beyond local development](#deployment-beyond-local-development)).
- The live site is a single virtual machine, with no automatic database backups and no monitoring.

**Things I would add next**

- Facility reports from users, with moderation.
- Walking times along real streets instead of straight lines.
- Coverage beyond Dublin City Council.
- A geography column or projected index, so radius searches can use an index if the data gets much bigger.
- A bigger production setup, like the one outlined in [docs/deployment.md](docs/deployment.md#production-and-cloud-deployment).

## Troubleshooting

| Problem | Solution |
| --- | --- |
| The map page loads but the map is blank and `map.js` returns 404 | Nginx serves the files that `collectstatic` copied to the `static_data` volume when `web` started. Check both services are up with `docker compose ps`, and look for errors with `docker compose logs web nginx`. Running `docker compose restart web` collects the files again. |
| 502 Bad Gateway | Gunicorn is still starting or has stopped. Wait a few seconds, then check `docker compose logs web`. |
| Map tiles say "Access blocked" | The browser isn't sending a `Referer` header. The main map asks for one with `referrerPolicy`, and Nginx allows one on `/admin/` pages for the map widget. Do a hard refresh (Ctrl+F5), because the browser may have cached the blocked tiles. |
| Code changes don't show up | Gunicorn doesn't reload changed code, and changed JavaScript and CSS have to be collected again, so run `docker compose restart web`. Browsers check for a newer static file every time, and an open map page reloads once when a new service worker takes over, so you don't need a hard refresh. |
| `Set DJANGO_SECRET_KEY …` or a similar error on start | `.env` is missing a value or still has a `change-me` placeholder. |
| Port 8000 or 5050 is already in use | Stop the other program, or change the host side of the port mapping. |
| Network subnet overlaps | Set a different private range in `DOCKER_SUBNET`, then run `docker compose down` and `docker compose up -d` (your data is kept). |
| Changing the database password does nothing | The `POSTGRES_*` values are only used the first time the volume is created. |
| An import says areas are missing | Run `sync_sources` (it loads the areas first on an empty database), or run `import_administrative_areas --repair-invalid` before the library and café imports. |
| A live sync fails | The error is in the admin under *Sync runs*, and the data already stored isn't touched. The public Overpass servers are often busy, so try again later or use `--snapshot`. |
| Logs | `docker compose logs --tail 50 nginx web db pgadmin` (remove any secrets before sharing them). |

## Deployment beyond local development

Locally, the Compose setup already serves the app the way production would: Nginx in front of Gunicorn with `DJANGO_DEBUG=False`. It just uses plain HTTP and only listens on `127.0.0.1`.

The live site at **https://studysmart.duckdns.org** runs the same stack on an Azure for Students virtual machine, with [docker-compose.prod.yml](docker-compose.prod.yml) added on top. Nginx opens ports 80 and 443, and port 80 only redirects to HTTPS. Certbot keeps a free Let's Encrypt certificate renewed. `DJANGO_HTTPS=True` turns on secure cookies, HSTS and the HTTPS redirect. The database and Gunicorn aren't reachable from outside, and pgAdmin can only be reached through an SSH tunnel. Cron runs the nightly sync and deletes expired study sessions every 15 minutes.

The full server setup, step by step, is in **[docs/deployment.md](docs/deployment.md#cloud-deployment-on-azure)**, along with the security review, the clean install test, the data persistence check, and what a bigger production deployment would still need (a restricted database role, managed secrets and backups).

## Development process

I planned the work as GitHub Issues and did each one on its own feature branch, merged into `main` with a pull request:

| Issue | Delivered |
| --- | --- |
| #1 Django and Docker environment | Compose services, PostGIS connection, secrets from environment variables |
| #2 PostGIS models and data import | Models, migrations, spatial indexes, imports that can be re-run |
| #3 CRUD REST API | Serializers, permissions, validation, filters |
| #4 Spatial search and area analysis | Radius, nearest and containment queries |
| #5 Interactive Leaflet map | Map page, popups, boundary overlay |
| #6 Search and filter interface | Searches, filters, facility handling |
| #7 Testing and security | Filling gaps in the tests, security review |
| #15 Frontend redesign | Three-step search, result cards, responsive layout |
| #8 Documentation and final verification | The documentation and final checks |

The second part of the project (CA2) followed the same process:

| Issue | Delivered |
| --- | --- |
| #24 API hardening | Pagination of the study-space list, rate limits |
| #23 Progressive Web App | Manifest, icons, service worker, offline page and the last search offline |
| #26 Live API sync | `sync_sources` from CKAN, WFS and Overpass, the sync log and *Refresh now* in the admin |
| #27 Opening hours | Opening hours from OpenStreetMap and the *Open now* filter |
| #25 Cloud deployment | Azure virtual machine, HTTPS with Let's Encrypt, nightly sync with cron |
| #28 User accounts | Sign-up and login with a username and password, failed-login limit, deleting your account |
| #29 Friends | Requests by whole username, accept, reject and remove |
| #30 Study sessions | Sessions with friends and the fairest meeting place in PostGIS |
| #41 App redesign | Full-screen map, floating panel, phone bottom sheet and tab bar |
| #31 Walking times | Walking times next to every distance (this replaced the planned walking-area buffer, see below) |
| #32 Documentation | This documentation, the final deployment and the demo |

For #31 I first planned to shade a walking-area buffer around the starting point. But a straight-line buffer around a single point is just a circle, so it would have been the radius search again under a different name. I added walking times to every result instead, which is more useful.

The CI setup, the clean install test and the main engineering decisions are written up in [docs/testing.md](docs/testing.md), [docs/deployment.md](docs/deployment.md) and [docs/architecture.md](docs/architecture.md#design-decisions).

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

#### How I used AI in CA2

For CA2 I used Claude Code as a coding assistant, one GitHub Issue at a time. For each issue it helped me come up with a plan based on what I wanted to do, and it didn't change anything until I approved that plan. I made every decision in regards to the code, reviewed each change, ran the tests, and committed, pushed and merged everything myself.


## Attribution

Library and area data © Dublin City Council (CC BY). Café and campus data © OpenStreetMap contributors (ODbL). Map tiles © OpenStreetMap contributors. Leaflet, Bootstrap and Django are used under their own open-source licences. Nunito is used under the SIL Open Font License.
