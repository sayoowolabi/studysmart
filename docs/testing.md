# Testing and quality assurance

StudySmart has two automated suites, both run in continuous integration:

| Suite | Location | Size | Runs against |
| --- | --- | --- | --- |
| Django tests | [spaces/tests/](../spaces/tests/) | 251 tests | A separate PostGIS test database created and removed by Django |
| Browser tests | [frontend-tests/map-ui.test.mjs](../frontend-tests/map-ui.test.mjs) | 62 checks | The running site with the committed data imported, in headless Chrome or Edge |

## Running the tests

```powershell
# Django tests (inside the web container)
docker compose exec web /usr/local/bin/python manage.py test spaces
docker compose exec web /usr/local/bin/python manage.py test spaces --shuffle    # random order, as in CI

# System and migration checks
docker compose exec web /usr/local/bin/python manage.py check --database default
docker compose exec web /usr/local/bin/python manage.py makemigrations --check --dry-run

# Browser tests (on the host: Node 22+, and Chrome, Chromium or Edge; site running with data imported)
node frontend-tests/map-ui.test.mjs
```

The Django test database is separate from the application database and is deleted afterwards. Import tests use small synthetic fixtures (fictional places) copied to a temporary folder, read with `--snapshot`. The live sync tests replace the network with faked API answers. No test makes a network call, and the download code refuses to run during tests unless it is faked.

## Django tests

| File | Tests | What is verified |
| --- | --- | --- |
| [test_models.py](../spaces/tests/test_models.py) | 12 | Both space types and the three facility states; required fields and coordinate validation; the unique-source and valid-type **database constraints**; OSM element types as distinct identities; facility locks require evidence; boundary validation; admin permissions, read-only provenance and the facility-correction workflow |
| [test_api.py](../spaces/tests/test_api.py) | 38 | Public list and detail; 404; latitude/longitude not swapped; unknown returned as `null`; type and `true`/`false`/`unknown` filters; `facilities_apply_to` limiting facility filters to one type; invalid filters (400); anonymous, unprivileged and CSRF-less writes refused (403); **each operation needs its own permission**; an anonymous write sweep of every endpoint (403/405, nothing changed); create, update and partial coordinate update; invalid values (400) leaving records unchanged; read-only provenance cannot be spoofed; imported-record protection (400, 409); PUT 405; malformed JSON 400; **pagination** (page order, default size 100, size cap, page past the end 404, filters before paging, search endpoints unpaginated); **rate limits** (429 with `Retry-After`, a separate limit per visitor behind the proxy, logged-in writes limited but reads not) |
| [test_spatial.py](../spaces/tests/test_spatial.py) | 35 | Radius search with **known distances** (0.005° and 0.01° of latitude ≈ 556 m and 1,112 m, ±1 m) and the radius edge; combined type and facility filters; unknown seating in a radius search; empty results; invalid and missing parameters; radius limits; nearest with distance and filters, 404; the PostGIS line from the search point to the nearest match; containment counts with a point **on a shared border** counted in both areas; an **L-shaped area** that excludes a point inside its bounding box and a point 0.7 m outside its edge; boundary GeoJSON in `[longitude, latitude]` order with 5-decimal rounding; **buffer and intersection** with fictional squares of known size: a buffer reaching or stopping short of a neighbouring area, a radius in metres and not degrees, a point outside every area, a shared border, an L-shaped area's notch, extreme valid coordinates and invalid parameters; read-only endpoints; number of SQL queries per request |
| [test_imports.py](../spaces/tests/test_imports.py) | 23 | **Repeat imports create no duplicates** (`unchanged`); library name aliases keep the same record; missing, invalid and swapped coordinates; changed source tags update records; **locked facilities survive re-import**; records missing from a newer snapshot are not deleted; conflicting duplicate IDs roll back the whole import; checksum mismatch and partial Overpass responses fail before any write; dry runs persist nothing; **ITM to EPSG:4326 transformation**; conflicting CRS rejected; Z values removed and recorded; invalid boundaries rejected unless explicitly repaired; incomplete area sets block location imports |
| [test_facilities.py](../spaces/tests/test_facilities.py) | 12 | OSM tag mapping: missing tags stay unknown; explicit yes/no; supported seating values; conflicting, conditional and unrecognised values stay unknown; Wi-Fi needs wireless evidence; socket counts and the `bs1363` socket key; Wi-Fi does not imply laptop permission |
| [test_environment.py](../spaces/tests/test_environment.py) | 41 | PostGIS is available (`PostGIS_Version()`); `DEBUG` defaults to off and accepts only `True`/`False`; `DJANGO_HTTPS` is off by default, accepts only `True`/`False` and, when on, leaves `check --deploy` with no warnings; missing or placeholder secrets and a missing database password stop Django; default allowed hosts are local only; unknown hosts get 400; **security headers** on pages and the API; the map page: API URLs from `{% url %}`, labelled controls, filter values matching API parameters, radius choices within the API limit, result-size choices, self-hosted Leaflet and Bootstrap with their licences and the stylesheet order, OSM attribution, **no module inserting HTML**, one `h1` and one live region, self-hosted font with its licence, café facility filters disabled when no café confirms them; the header link to the About page; the About page's single `h1`, link back to the map, data attribution and choices built from the map page's settings; **production serving**: `collectstatic` gathers the app, admin and API files, without HTTPS `check --deploy` warns only about the HTTPS settings, only Nginx publishes the site, and the Nginx configuration keeps the port for CSRF, sends each security header once and lets only admin pages send their origin to other sites |
| [test_opening_hours.py](../spaces/tests/test_opening_hours.py) | 34 | **Opening hours**, always with a fixed clock: reading day ranges, lists, several times a day, commas between rules, later rules replacing earlier ones, closed days, `24/7`, times past midnight, holiday rules left out, and unreadable text staying **unknown**; open until, closed until the next opening, closing time exclusive, closing after midnight, never closing, Dublin summer time; period rows built, replaced and left alone on save; a lock needing a source; the `open_now` filter leaving out only spaces known to be closed, combining with radius and type, and making `nearest` find the nearest space that is not closed; `opening_status` in Dublin time; café hours from the OSM tag; locked hours surviving imports; library hours from the matching OSM library (same name nearby, or the same spot) and not from a far or differently named one |
| [test_pwa.py](../spaces/tests/test_pwa.py) | 17 | **Progressive Web App**: the manifest's content type, start URL, standalone display and icons (192, 512 and maskable, each file present); `/sw.js` served from the root as JavaScript with `Cache-Control: no-cache`, its values filled in as JSON, `/api/`, `/admin/` and `/accounts/` never handled and old caches deleted; every app-shell file exists and every map module is cached; the cache version changes when a shell file changes; the offline page; both pages link the manifest and register the service worker; the install button starts hidden and stays hidden in CSS; the About page explains how to install; the header logo is the app icon on every page |
| [test_sync.py](../spaces/tests/test_sync.py) | 35 | **Live sync**, with every API answer faked so no test reaches the internet: libraries from the CSV that CKAN lists; areas from a WFS `GetFeature` request, and a WFS answer in an unexpected CRS rejected; a second live run reporting every record `unchanged`, including when only the OpenStreetMap timestamp changes; a changed licence, a missing CSV file, an incomplete Overpass answer and an oversized answer rejected **with the stored data kept**; retries for timeouts and 5xx but not 4xx; falling back to the second Overpass server; `SyncRun` records for live and snapshot runs but not dry runs; the download code refusing to run in tests unless faked; `sync_sources` filling an empty database alone, syncing areas only when missing or asked, carrying on after one source fails, and refusing to start while another sync holds the lock; `/api/sync-status/` reporting the oldest of the study-space syncs, ignoring areas and snapshot imports, keeping the last success after a failure, and allowing only GET; the background sync thread; the admin sync-run list being read-only, and *Refresh now* shown only to superusers and needing a POST with a CSRF token |
| [test_universities.py](../spaces/tests/test_universities.py) | 4 | Campus points are valid, in Dublin and traceable to an OSM element; only UCD has a coverage note; the selector renders each campus's coordinates; campuses are not study spaces |

**Spatial tests run against real PostGIS.** The database engine is fixed to `django.contrib.gis.db.backends.postgis` in settings (there is no SQLite fallback); `test_postgis_is_available` queries `PostGIS_Version()`; and the spatial assertions would fail without PostGIS's distance and containment functions.

## Browser tests

[frontend-tests/map-ui.test.mjs](../frontend-tests/map-ui.test.mjs) drives a headless Chromium-based browser through the Chrome DevTools Protocol, using only Node's built-in `WebSocket` (no npm packages). Expected values are fetched from the running API, so the checks follow the imported data. The 62 checks cover:

- **Nginx** serving static files with cache headers, each security header sent once, and the admin's referrer policy for map tiles;
- the all-spaces map, the self-hosted font, one `h1` and one live region;
- campus search: the top 10 cards in the **same order and with the same IDs as the API**, matching numbered markers, the starting-point pin;
- **card facility chips matching true/false/unknown in the API**; library cards and popups showing no facility list; a café filter keeping every library; 50 results matching the API;
- card click and marker click highlighting each other; overlapping markers stacked nearest on top;
- filters and *Reset filters*; the UCD empty state with *Show nearest match* and *Search a wider area*; no type selected;
- geolocation granted, denied and unavailable (emulated);
- the header link to the About page and back, with no sideways scrolling at phone width;
- *Pick on map* with a marker and with a map point;
- rapid campus changes (superseded requests cancelled; the last one wins);
- a simulated HTTP 500 and recovery;
- the line naming the areas a search reaches: inside and outside the council area, absent from the nearest view, and a failed request leaving the search working;
- desktop, tablet (768 px) and phone (390 px) layouts with no sideways scrolling, collapsed filters and the map on the first screen, and a card click scrolling the map into view;
- **Progressive Web App**: the browser's own installability check (`Page.getInstallabilityErrors`) reports no problems; a hidden install button is not shown; the service worker controls the page; pages and static files are cached but never `/api/` or `/admin/`;
- every result card showing an opening-hours line, and *Open now* running the search again with the same results as the API;
- the "Study spaces updated … ago" line matching `/api/sync-status/` (hidden when there has been no live sync), and a faked sync 3 hours ago reading "Study spaces updated 3 hours ago";
- **offline**, with both the page and the service worker switched offline: the map reopens from the cache with the last search's cards and markers and the "Offline: showing results from HH:MM" banner; a page never visited shows the offline page; `/admin/` is not served from the cache; back online, live results return with no banner;
- no JavaScript errors outside the deliberate failures.

The script exits with code 1 on any failure. Optional settings are `STUDYSMART_URL`, `BROWSER`, `BLOCK_MAP_TILES=1` and `SCREENSHOT_DIR` (see the file header).

## Continuous integration

[.github/workflows/tests.yml](../.github/workflows/tests.yml) runs on every push and pull request:

1. Write a test-only `.env` (throwaway values, `DJANGO_DEBUG=False`; no repository secrets).
2. Validate `docker-compose.yml` and build the Django image from the project's `Dockerfile`.
3. Start PostGIS and wait for its health check.
4. `manage.py check`, `makemigrations --check --dry-run`, then `manage.py test spaces --shuffle`.
5. Start Nginx and Gunicorn with `DJANGO_DEBUG=False`, import the committed snapshots, and run the browser tests through Nginx in the runner's Chrome with OpenStreetMap tiles blocked.
6. On failure, keep the browser screenshots and service logs. Always remove the CI containers.

Because CI uses the project's own Compose stack, it tests the same Python, GDAL, GEOS and PostGIS versions as local development.

### Intermittent failures found and fixed

Running the suites repeatedly in CI exposed three order- and timing-dependent problems. Each was reproduced or diagnosed before being fixed; none was in the application:

| Symptom | Cause | Fix |
| --- | --- | --- |
| `test_nearest_with_distance`: "2 queries executed, 1 expected", only in some random orders | The first `Distance` query in a process makes GeoDjango read EPSG:4326's units from `spatial_ref_sys` once. Reproduced locally with the failing CI seed (`--shuffle 2776660069`) | `setUpModule` in `test_spatial.py` loads that cache, so query counts no longer depend on test order |
| Browser test could not click a result marker in *Pick on map* mode | The test waited for a summary text that the previous step had already shown, and could act before the new search and map animation finished. Added diagnostics later showed the markers out of view | Wait for that search to finish, centre the map on result 1 through its card, and click only a marker that is visible and no longer moving |
| Browser did not start within 10 s on some runners | Slow Chrome start-up on shared runners | Allow 30 s; fail immediately with the browser's own output if it crashes |

One later failure has **no confirmed cause**. On 2026-11-02, "tablet: card click scrolls the map into view" failed in 2 of 6 local runs with real map tiles, when it checked the map's position once after a fixed 1.5 s wait. The check now waits up to 8 s for the map to come into view, reports how long that took, and requires it to still be there 1.5 s later. All 8 runs of the final check passed, half of them just after restarting `web`, with the map in view after 432–721 ms. This suggests an occasional slow scroll rather than a repeatable fault, but the failure was not reproduced, so that is not proven.

## Recent results

| Date | Check | Result |
| --- | --- | --- |
| 2026-10-29 | CI on the final pull request (#18), commit `e7b4e09`: push and PR runs plus four re-runs | **6 of 6 passed**: 129 Django tests in a different random order each time, 39 of 39 browser checks |
| 2026-10-29 | CI on `main` after merging, commit `4efc69c` | Passed |
| 2026-10-30 | Clean installation from a fresh clone of `main` (`4efc69c`) | `check` and `pip check` clean; 129 tests passed in random order; 39 of 39 browser checks; see [deployment.md](deployment.md#clean-installation-verification) |
| 2026-10-30 | Development environment | 129 tests passed; `makemigrations --check`: no changes |
| 2026-11-02 | Stack rebuilt from empty volumes behind Nginx and Gunicorn, `DJANGO_DEBUG=False` | 154 tests passed in random order; 49 of 49 browser checks through Nginx, 8 runs in a row with real map tiles; `check`, `pip check` and `makemigrations --check` clean; imports repeated with everything `unchanged`; see [deployment.md](deployment.md#nginx-and-gunicorn-verification) |
| 2026-11-02 | CI on `final-touches`, commit `334b6f9` | Passed, using the updated workflow through Nginx with `DEBUG` off |
| 2026-11-02 | Fresh clone of `final-touches` (`def6d3f`) merged with `main` (`aa8da23`), following the README in a separate Compose project | 5 areas, 24 libraries and 633 cafés imported; 155 tests passed in random order; 50 of 50 browser checks with map tiles blocked; `check` and `makemigrations --check` clean; `check --deploy` warned only about the HTTPS settings |
| 2026-11-25 | Branch `feature/api-hardening` (#24), development environment | 164 tests passed in random order; `makemigrations --check`: no changes; 50 of 50 browser checks through Nginx with map tiles blocked |
| 2026-11-27 | Branch `feature/23-pwa-shell` (#23, first part), development environment | 179 tests passed in random order; `makemigrations --check`: no changes; 50 of 50 browser checks through Nginx (Edge) with Leaflet and Bootstrap self-hosted. Manual offline check in headless Edge: the service worker installed and cached 21 files; with the Nginx container **stopped**, `/` opened from the cache with Leaflet loaded, `/about/` opened from the cache, and a page never visited showed the offline page |
| 2026-11-28 | Branch `feature/23-pwa-shell` (#23, second part), development environment | 182 tests passed in random order; 58 of 58 browser checks through Nginx (Edge), twice with map tiles blocked and once with real tiles. The browser's installability check reported no errors. Lighthouse 12 no longer has a PWA audit, so this check replaces the "Lighthouse PWA check" planned in the issue |
| 2026-11-28 | Branch `feature/26-live-sync` (#26), development environment | 217 tests passed in random order; `check` and `makemigrations --check` clean; 60 of 60 browser checks through Nginx (Edge), three runs in a row, including one straight after restarting `web`. Against the **real** APIs, in a throwaway database that was dropped afterwards: `sync_sources` filled an empty database with 5 areas, 24 libraries and 629 cafés, a second run reported everything `unchanged`, and the admin's background-sync code ran a full sync, refused a second one while it ran and recorded both datasets |
| 2026-11-29 | Branch `feature/27-opening-hours` (#27), development environment | 251 tests passed in random order; 62 of 62 browser checks through Nginx (Edge), with map tiles blocked and three runs in a row with real tiles. Live sync on the development database: 22 of 24 libraries matched to OpenStreetMap, 14 with readable hours; 204 cafés gained opening hours |

## What is not automated

These need a person and a real browser: keyboard-only use with a screen reader, real phones and tablets (the Compose setup only listens on `localhost`, so use browser device emulation), the pgAdmin interface, and the Django admin's map widgets. The Django tests do cover the admin's permissions and validation rules. The create, update and delete steps in the were walked through once by script on 2026-11-02, including a click on the map widget, but are not part of either suite. Blocked tiles need looking at: OpenStreetMap can return its "Access blocked" image with HTTP status 200, so a status check does not detect it.

(This document was made with assistance from OpenAI Codex)
