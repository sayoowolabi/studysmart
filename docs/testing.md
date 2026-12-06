# Testing and quality assurance

StudySmart has two automated suites, both run in continuous integration:

| Suite | Location | Size | Runs against |
| --- | --- | --- | --- |
| Django tests | [spaces/tests/](../spaces/tests/), [social/tests/](../social/tests/) | 101 tests | A separate PostGIS test database created and removed by Django |
| Browser tests | [frontend-tests/map-ui.test.mjs](../frontend-tests/map-ui.test.mjs), [frontend-tests/session-ui.test.mjs](../frontend-tests/session-ui.test.mjs) | 74 + 28 checks | The running site with the committed data imported, in headless Chrome or Edge |

## Running the tests

```powershell
# Django tests (inside the web container)
docker compose exec web /usr/local/bin/python manage.py test spaces social
docker compose exec web /usr/local/bin/python manage.py test spaces social --shuffle    # random order, as in CI

# System and migration checks
docker compose exec web /usr/local/bin/python manage.py check --database default
docker compose exec web /usr/local/bin/python manage.py makemigrations --check --dry-run

# Browser tests (on the host: Node 22+, and Chrome, Chromium or Edge; site running with data imported)
node frontend-tests/map-ui.test.mjs
node frontend-tests/session-ui.test.mjs
```

The Django test database is separate from the application database and is deleted afterwards. Import tests use small synthetic fixtures (fictional places) copied to a temporary folder, read with `--snapshot`. The live sync tests replace the network with faked API answers. No test makes a network call, and the download code refuses to run during tests unless it is faked.

## Django tests

| File | Tests | What is verified |
| --- | --- | --- |
| [test_models.py](../spaces/tests/test_models.py) | 5 | Space types and the three facility states; required fields and coordinates; duplicate sources and invalid types refused by the **database**; invalid boundaries; admin pages needing login and permission |
| [test_api.py](../spaces/tests/test_api.py) | 16 | List, detail and 404; latitude and longitude not swapped; unknown facilities returned as `null`; filters and invalid filters; **write permissions** (no anonymous writes, CSRF token needed, each operation needs its own permission); create, update and delete; missing fields and invalid coordinates; source details cannot be faked; imported records cannot be deleted; pagination; rate limit |
| [test_spatial.py](../spaces/tests/test_spatial.py) | 13 | Radius search with **known distances** and **walking times** (rounded up, at least 1 minute), filters, no matches, and missing or invalid parameters; nearest space and its 404; area counts, including an **L-shaped area** that excludes a point inside its bounding box; buffer and intersection measured in metres; boundary coordinates in `[longitude, latitude]` order |
| [test_imports.py](../spaces/tests/test_imports.py) | 7 | **Repeat imports create no duplicates**; missing, invalid and swapped coordinates; unknown facilities stay unknown; locked facilities survive a re-import; conflicting IDs undo the whole import; **ITM to EPSG:4326 transformation** |
| [test_facilities.py](../spaces/tests/test_facilities.py) | 2 | Missing OSM tags stay unknown; explicit yes and no |
| [test_environment.py](../spaces/tests/test_environment.py) | 6 | PostGIS is available; the map page loads; security headers; no script inserts API data as HTML; `DEBUG` is off by default; no deployment warnings with HTTPS on |
| [test_opening_hours.py](../spaces/tests/test_opening_hours.py) | 5 | Hours past midnight; unreadable hours stay **unknown**; Dublin summer time; `open_now` leaves out only spaces known to be closed; locked hours survive an import |
| [test_pwa.py](../spaces/tests/test_pwa.py) | 3 | The service worker never handles `/api/`, `/admin/` or `/accounts/`; it installs its files past the browser's HTTP cache; every file it caches exists |
| [test_sync.py](../spaces/tests/test_sync.py) | 5 | With faked API answers: a second sync changes nothing; a changed licence or an incomplete answer **keeps the old data**; tests cannot reach the internet; *Refresh now* needs a superuser, a POST and a CSRF token |
| [social/tests/test_accounts.py](../social/tests/test_accounts.py) | 14 | Sign-up, duplicate usernames and weak passwords; login; ordinary users cannot change the API; the **failed-login limit** blocks the attacker but not the owner elsewhere; account deletion needs login and the right password, and staff cannot delete themselves there; the map links to study sessions three times for everyone, and the sessions page sends visitors to log in and back |
| [social/tests/test_friends.py](../social/tests/test_friends.py) | 10 | **Friends**: login needed everywhere; search by whole username only; unknown names; sender and receiver see different options; repeat, reverse and self requests refused, also by the **database**; only the receiver can accept; rejecting deletes the request; other people cannot see or delete it; deleting an account deletes its friends and requests |
| [social/tests/test_sessions.py](../social/tests/test_sessions.py) | 15 | **Study sessions**: known answer on fixed points; one person; both tie rules; 2 km, 5 km and nothing found; open now; hidden and shown exact locations; taking a location back; invalid locations; friends only; 403 for outsiders; expiry and deletion. The session page needs a login, points its script at the right session with *exact spot* unticked, and a missing session still gets the page while its API answers 404 |

**Spatial tests run against real PostGIS.** The database engine is fixed to `django.contrib.gis.db.backends.postgis` in settings (there is no SQLite fallback); `test_postgis_is_available` queries `PostGIS_Version()`; and the spatial assertions would fail without PostGIS's distance and containment functions.

## Browser tests

[frontend-tests/map-ui.test.mjs](../frontend-tests/map-ui.test.mjs) drives a headless Chromium-based browser through the Chrome DevTools Protocol, using only Node's built-in `WebSocket` (no npm packages). Expected values are fetched from the running API, so the checks follow the imported data. The 74 checks cover:

- **Nginx** serving static files with `Cache-Control: no-cache`, each security header sent once, and the admin's referrer policy for map tiles;
- the all-spaces map, the self-hosted font, one `h1` and one live region;
- campus search: the top 10 cards in the **same order and with the same IDs as the API**, each showing the API's walking time, matching numbered markers, the starting-point pin;
- **card facility chips matching true/false/unknown in the API**; library cards and popups showing no facility list; a café filter keeping every library; 50 results matching the API;
- card click and marker click highlighting each other; overlapping markers stacked nearest on top;
- filters and *Reset filters*; the UCD empty state with *Show nearest match* and *Search a wider area*; no type selected;
- geolocation granted, denied and unavailable (emulated);
- the header link to the About page, its table of study spaces per area, and the Map tab back, with no sideways scrolling at phone width;
- *Pick on map* with a marker and with a map point;
- rapid campus changes (superseded requests cancelled; the last one wins);
- a simulated HTTP 500 and recovery;
- the line naming the areas a search reaches: inside and outside the council area, absent from the nearest view, and a failed request leaving the search working;
- desktop and tablet (768 px): the panel floating over the left of a full-width map, no tab bar, and no result marker hidden under the panel; phone (390 px): the bottom sheet starting low with the search bar on screen, the tab bar with its Sessions tab, results raising the sheet to half height, a result tap lowering it so the popup shows above it, the handle raising it again, and *Pick on map* lowering it; with touch events, a 44 px handle, a drag up from the top of the sheet raising it, a drag down on the handle lowering it, a drag starting on a chip raising the sheet without toggling the chip, a sideways swipe scrolling the chips without moving the sheet, and a tap still toggling a chip; *More filters* closed on load at every size;
- **Progressive Web App**: the browser's own installability check (`Page.getInstallabilityErrors`) reports no problems; a hidden install button is not shown; the service worker controls the page, and its first install does not reload it; pages and static files are cached but never `/api/` or `/admin/`;
- every result card showing an opening-hours line, and *Open now* running the search again with the same results as the API;
- the "Study spaces updated … ago" line matching `/api/sync-status/` (hidden when there has been no live sync), and a faked sync 3 hours ago reading "Study spaces updated 3 hours ago";
- **offline**, with both the page and the service worker switched offline: the map reopens from the cache with the last search's cards and markers and the "Offline: showing results from HH:MM" banner; a page never visited shows the offline page; `/admin/` is not served from the cache; back online, live results return with no banner;
- no JavaScript errors outside the deliberate failures.

The script exits with code 1 on any failure. Optional settings are `STUDYSMART_URL`, `BROWSER`, `BLOCK_MAP_TILES=1` and `SCREENSHOT_DIR` (see the file header).

[frontend-tests/session-ui.test.mjs](../frontend-tests/session-ui.test.mjs) tests the study session pages with the same kind of driver. It signs up two temporary accounts through the sign-up form and makes them friends. The browser is logged in as the first person. The script plays the second person through the API. Both accounts are deleted at the end, which also deletes the session. The 28 checks cover:

- starting a session from the sessions page with a friend ticked, which opens the session's page;
- *exact spot* unticked on load, and nothing on the map before anyone shares;
- *Share my location* with an emulated location; the friend gets no exact location unless it is ticked;
- the friend sharing, and the page **picking it up by itself within 20 seconds**, with the suggested place matching the API;
- a friend who hides their spot showing only a walking time, with no dot and no line, while your own row shows your distance and walking time;
- **no requests at all for 22 seconds while the tab is hidden** (simulated, as a headless browser has no real tab to switch away from), and an immediate refresh when it is visible again;
- *Stop sharing* taking the suggestion away, and *Pick on map* sharing a point tapped on the map;
- at phone width, the panel as a sheet above the tab bar, the Sessions tab marked as the current page, and the sheet handle's label;
- the session in the list on the sessions page, and a missing session saying it has ended, with no share buttons;
- no JavaScript errors.

## Continuous integration

[.github/workflows/tests.yml](../.github/workflows/tests.yml) runs on every push and pull request:

1. Write a test-only `.env` (throwaway values, `DJANGO_DEBUG=False`; no repository secrets).
2. Validate `docker-compose.yml` and build the Django image from the project's `Dockerfile`.
3. Start PostGIS and wait for its health check.
4. `manage.py check`, `makemigrations --check --dry-run`, then `manage.py test spaces social --shuffle`.
5. Start Nginx and Gunicorn with `DJANGO_DEBUG=False`, import the committed snapshots, and run both browser tests through Nginx in the runner's Chrome with OpenStreetMap tiles blocked.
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
| 2026-12-02 | Branch `feature/28-user-accounts` (#28), development environment | 276 tests passed in random order and 62 of 62 browser checks through Nginx. The Django suite was then cut to the 71 most important tests, which passed in random order. The figures in the older rows are from before the cut |
| 2026-12-02 | Branch `feature/29-friends` (#29), development environment | 81 tests passed in random order; 62 of 62 browser checks through Nginx. Friends page checked by script in headless Edge with two temporary accounts (search, unknown name, send, reject, send again, accept, remove), with no sideways scrolling at phone width |
| 2026-12-03 | Branch `feature/30-study-sessions` (#30, back end), development environment | 93 tests passed in random order (seed 8373200173). Removing the total-distance tie rule made its test fail, as it should. Browser checks not run, as there is no new page yet |
| 2026-12-05 | Branch `feature/41-app-redesign` (#41), development environment | 96 tests passed in random order (seed 4215159764); `makemigrations --check`: no changes. Browser checks: 65 of 66 in each of the last two runs, a different check failing each time (*rapid campus changes* once, *all-spaces view* once). Both waited past the test's 15-second limit for the API: on this machine that day, loading all 660 spaces took 6 to 20 seconds in the browser and 2 to 4 seconds with `curl`. A separate script that waited longer counted 660 of 660 markers every time. The API was not changed. To be re-run in CI before merging |
| 2026-12-06 | Branch `feature/30-session-screens` (#30, screens), development environment | 99 tests passed in random order (seed 6111842999); `check` clean. Session browser checks: 27 of 27 in four runs in a row, once with map tiles blocked. Two earlier runs failed at *Pick on map* because the test clicked outside the headless window, which was only 500 by 320 pixels; the test now sets the page size itself. Map browser checks after the shared bottom-sheet change: 66 of 66 in three of four runs; the first run, straight after restarting `web`, failed one check, which was not recorded. CI to confirm before merging |
| 2026-12-06 | Branch `fix/cache-and-sheet-drag`, cache fix, development environment | 100 tests passed in random order (seed 9765807297). Nginx sends static files with `Cache-Control: no-cache`, the security headers are still sent, and an unchanged file answers `304`. A throwaway script played a deploy with the map page open: after `map.css` changed and `web` restarted, the page reloaded once by itself, used the new stylesheet and did not reload again. Map browser checks: 67 of 67 in four of five runs. The other run, the first after a restart, failed *installable* because DevTools did not answer ("Unable to fetch errors for target"). Session browser checks: 27 of 27 |
| 2026-12-06 | Branch `fix/cache-and-sheet-drag`, with the easier sheet drag added | 100 tests passed in random order (seed 7893846861). Map browser checks: 73 of 73 in two runs started straight after restarting `web`, and the 6 new touch checks passed in one more run whose *installable* check failed again because DevTools did not answer. One other run hung with no output for over 10 minutes and was stopped. Its output had been filtered, so where it stopped is not known. Session browser checks: 27 of 27. CI on commit `06d4ab0` then failed *tapping a chip still toggles it*: the first tap starts a search whose results raise the sheet, so the second tap missed the chip. The test now waits for the search and measures the chip again before each tap. 73 of 73 in two local runs after that |
| 2026-12-06 | Branch `feature/31-walking-times`, development environment | 101 tests passed in random order (seed 6896180217). Map browser checks: 74 of 74 in the third run. The first run passed every check except *installable* (DevTools did not answer, as before). The second hung after 44 checks and was stopped. The new walking-time check passed in all three. Session browser checks: 28 of 28 |

## What is not automated

These need a person and a real browser: keyboard-only use with a screen reader, real phones and tablets (the Compose setup only listens on `localhost`, so use browser device emulation), the pgAdmin interface, and the Django admin's map widgets. The Django tests do cover admin login and permissions. The create, update and delete steps in the were walked through once by script on 2026-11-02, including a click on the map widget, but are not part of either suite. Blocked tiles need looking at: OpenStreetMap can return its "Access blocked" image with HTTP status 200, so a status check does not detect it.

(This document was made with assistance from OpenAI Codex)
