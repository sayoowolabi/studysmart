# Testing and quality assurance

StudySmart has two automated test suites, and continuous integration runs both:

| Suite | Location | Size | Runs against |
| --- | --- | --- | --- |
| Django tests | [spaces/tests/](../spaces/tests/), [social/tests/](../social/tests/) | 101 tests | A separate PostGIS test database that Django creates and removes |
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

The Django test database is separate from the app's database and gets deleted afterwards. The import tests use small made-up fixtures (fictional places), copied to a temporary folder and read with `--snapshot`. The live sync tests swap the network for fake API answers. No test ever uses the network, and the download code refuses to run during tests unless it has been faked.

## Django tests

| File | Tests | What is checked |
| --- | --- | --- |
| [test_models.py](../spaces/tests/test_models.py) | 5 | Space types and the three facility states. Required fields and coordinates. The **database** itself refusing duplicate sources and invalid types. Invalid boundaries. Admin pages needing a login and the right permission |
| [test_api.py](../spaces/tests/test_api.py) | 16 | List, detail and 404. Latitude and longitude not swapped. Unknown facilities returned as `null`. Filters, and invalid filters. **Write permissions**: no anonymous writes, a CSRF token is needed, and each operation needs its own permission. Create, update and delete. Missing fields and invalid coordinates. Source details can't be faked, and imported records can't be deleted. Pagination and the rate limit |
| [test_spatial.py](../spaces/tests/test_spatial.py) | 13 | Radius search with **known distances** and **walking times** (rounded up, at least 1 minute), filters, no matches, and missing or invalid parameters. The nearest space and its 404. Area counts, including an **L-shaped area** that leaves out a point inside its bounding box. Buffer and intersection measured in metres. Boundary coordinates in `[longitude, latitude]` order |
| [test_imports.py](../spaces/tests/test_imports.py) | 7 | **Running an import again creates no duplicates**. Missing, invalid and swapped coordinates. Unknown facilities stay unknown. Locked facilities survive a re-import. Conflicting IDs undo the whole import. The **ITM to EPSG:4326 transformation** |
| [test_facilities.py](../spaces/tests/test_facilities.py) | 2 | Missing OSM tags stay unknown, and explicit yes and no |
| [test_environment.py](../spaces/tests/test_environment.py) | 6 | PostGIS is there, the map page loads, the security headers are sent, no script inserts API data as HTML, `DEBUG` is off by default, and there are no deployment warnings with HTTPS on |
| [test_opening_hours.py](../spaces/tests/test_opening_hours.py) | 5 | Hours past midnight. Unreadable hours stay **unknown**. Irish summer time. `open_now` only leaves out places known to be closed. Locked hours survive an import |
| [test_pwa.py](../spaces/tests/test_pwa.py) | 3 | The service worker never handles `/api/`, `/admin/` or `/accounts/`, it installs its files without using the browser's HTTP cache, and every file it caches actually exists |
| [test_sync.py](../spaces/tests/test_sync.py) | 5 | With fake API answers: a second sync changes nothing, a changed licence or an incomplete answer **keeps the old data**, tests can't reach the internet, and *Refresh now* needs a superuser, a POST and a CSRF token |
| [social/tests/test_accounts.py](../social/tests/test_accounts.py) | 14 | Sign-up, taken usernames and weak passwords. Login. Ordinary users can't change data through the API. The **failed-login limit** blocks the attacker but not the real owner logging in from somewhere else. Deleting an account needs a login and the right password, and staff can't delete themselves there. The map links to study sessions in three places for everyone, and the sessions page sends visitors to log in and then back again |
| [social/tests/test_friends.py](../social/tests/test_friends.py) | 10 | **Friends**: a login is needed everywhere. Search only by whole username. Unknown names. The sender and receiver see different buttons. Repeat, reverse and self requests are refused, by the **database** as well. Only the receiver can accept. Rejecting deletes the request. Nobody else can see or delete it. Deleting an account deletes its friends and requests |
| [social/tests/test_sessions.py](../social/tests/test_sessions.py) | 15 | **Study sessions**: a known answer for fixed points. One person. Both tie rules. 2 km, 5 km and nothing found. Open now. Hidden and shown exact locations. Taking a location back. Invalid locations. Friends only, and 403 for outsiders. Expiry and deletion. The session page needs a login and points its script at the right session with *exact spot* unticked, and a missing session still gets the page while its API answers 404 |

**The spatial tests run against real PostGIS.** The database engine is fixed to `django.contrib.gis.db.backends.postgis` in the settings, with no SQLite fallback. `test_postgis_is_available` queries `PostGIS_Version()`, and the spatial tests would fail without PostGIS's distance and containment functions.

## Browser tests

[frontend-tests/map-ui.test.mjs](../frontend-tests/map-ui.test.mjs) drives a headless Chromium-based browser through the Chrome DevTools Protocol, using only Node's built-in `WebSocket`, so it needs no npm packages. The expected values come from the running API, so the checks follow whatever data is imported. The 74 checks cover:

- **Nginx** serving static files with `Cache-Control: no-cache`, sending each security header once, and using the admin's referrer policy for map tiles.
- The map of all spaces, the self-hosted font, one `h1` and one live region.
- Campus search: the top 10 cards in the **same order and with the same IDs as the API**, each with the API's walking time, plus matching numbered markers and the starting-point pin.
- **Facility chips on cards matching true, false or unknown in the API**. Library cards and popups showing no facility list. A café filter keeping every library. 50 results matching the API.
- Clicking a card or a marker highlighting the other, and overlapping markers stacked with the nearest on top.
- Filters and *Reset filters*. The UCD empty state with *Show nearest match* and *Search a wider area*. No type selected.
- Geolocation allowed, denied and unavailable (emulated).
- The header link to the About page, its table of study spaces per area, and the Map tab back, with no sideways scrolling at phone width.
- *Pick on map* with a marker and with a point on the map.
- Changing campus quickly, where older requests are cancelled and the last one wins.
- A simulated HTTP 500, and recovering from it.
- The line naming the areas a search reaches, inside and outside the council area, missing from the nearest view, and a failed request still leaving the search working.
- Desktop and tablet (768 px): the panel floating over the left of a full-width map, no tab bar, and no result marker hidden under the panel.
- Phone (390 px): the bottom sheet starting low with the search bar on screen, the tab bar with its Sessions tab, results raising the sheet to half height, tapping a result lowering it so the popup shows above it, the handle raising it again, and *Pick on map* lowering it.
- With touch events: a 44 px handle, dragging up from the top of the sheet raising it, dragging down on the handle lowering it, a drag starting on a chip raising the sheet without toggling the chip, a sideways swipe scrolling the chips without moving the sheet, and a normal tap still toggling a chip. *More filters* is closed when the page loads at every size.
- **Progressive Web App**: the browser's own installability check (`Page.getInstallabilityErrors`) finds no problems, a hidden install button isn't shown, the service worker controls the page, its first install doesn't reload the page, and pages and static files are cached but `/api/` and `/admin/` never are.
- Every result card showing an opening-hours line, and *Open now* running the search again with the same results as the API.
- The "Study spaces updated … ago" line matching `/api/sync-status/` (and hidden when there's been no live sync), and a fake sync 3 hours ago reading "Study spaces updated 3 hours ago".
- **Offline**, with both the page and the service worker cut off: the map reopens from the cache with the last search's cards and markers and the "Offline: showing results from HH:MM" banner. A page that was never visited shows the offline page. `/admin/` isn't served from the cache. Back online, live results come back and the banner goes.
- No JavaScript errors, apart from the failures the test causes on purpose.

The script exits with code 1 if anything fails. The optional settings are `STUDYSMART_URL`, `BROWSER`, `BLOCK_MAP_TILES=1` and `SCREENSHOT_DIR` (see the top of the file).

[frontend-tests/session-ui.test.mjs](../frontend-tests/session-ui.test.mjs) tests the study session pages with the same kind of driver. It signs up two temporary accounts through the sign-up form and makes them friends. The browser is logged in as the first person, and the script plays the second person through the API. Both accounts are deleted at the end, which deletes the session too. The 28 checks cover:

- Starting a session from the sessions page with a friend ticked, which opens the session's page.
- *Exact spot* unticked when the page loads, and nothing on the map before anyone shares.
- *Share my location* with an emulated location, and the friend not getting an exact location unless it's ticked.
- The friend sharing, and the page **picking it up by itself within 20 seconds**, with the suggested place matching the API.
- A friend who hides their spot showing only a walking time, with no dot and no line, while your own row shows your distance and walking time.
- **No requests at all for 22 seconds while the tab is hidden** (simulated, because a headless browser has no real tab to switch away from), and a refresh straight away when it's visible again.
- *Stop sharing* taking the suggestion away, and *Pick on map* sharing a point tapped on the map.
- At phone width, the panel as a sheet above the tab bar, the Sessions tab marked as the current page, and the sheet handle's label.
- The session showing in the list on the sessions page, and a missing session saying it has ended, with no share buttons.
- No JavaScript errors.

## Continuous integration

[.github/workflows/tests.yml](../.github/workflows/tests.yml) runs on every push and pull request:

1. Write a test-only `.env` with throwaway values and `DJANGO_DEBUG=False`. No repository secrets are used.
2. Validate `docker-compose.yml` and build the Django image from the project's `Dockerfile`.
3. Start PostGIS and wait for its health check.
4. Run `manage.py check`, `makemigrations --check --dry-run`, and then `manage.py test spaces social --shuffle`.
5. Start Nginx and Gunicorn with `DJANGO_DEBUG=False`, import the committed snapshots, and run both browser tests through Nginx in the runner's Chrome, with OpenStreetMap tiles blocked.
6. If something fails, keep the browser screenshots and the service logs. The CI containers are always removed at the end.

Because CI uses the project's own Compose stack, it tests with the same Python, GDAL, GEOS and PostGIS versions I use locally.

### Flaky failures found and fixed

Running the suites over and over in CI showed up three problems that depended on test order or timing. I reproduced or tracked down each one before fixing it, and none of them were bugs in the app itself:

| Symptom | Cause | Fix |
| --- | --- | --- |
| `test_nearest_with_distance`: "2 queries executed, 1 expected", only in some random orders | The first `Distance` query in a process makes GeoDjango read EPSG:4326's units from `spatial_ref_sys` once. I reproduced it locally with the failing CI seed (`--shuffle 2776660069`) | `setUpModule` in `test_spatial.py` loads that cache first, so the query counts no longer depend on the order of the tests |
| The browser test couldn't click a result marker in *Pick on map* mode | The test waited for a summary text that the previous step had already shown, so it could act before the new search and map animation had finished. Extra diagnostics later showed the markers were out of view | Wait for that search to finish, centre the map on result 1 through its card, and only click a marker that is visible and has stopped moving |
| The browser didn't start within 10 s on some runners | Chrome started slowly on the shared runners | Allow 30 s, and fail straight away with the browser's own output if it crashes |

One later failure has **no confirmed cause**. On 2026-11-02, "tablet: card click scrolls the map into view" failed in 2 of 6 local runs with real map tiles. At the time it checked the map's position once after a fixed 1.5 s wait. The check now waits up to 8 s for the map to come into view, reports how long that took, and makes sure it's still there 1.5 s later. All 8 runs of the new check passed, half of them just after restarting `web`, with the map in view after 432 to 721 ms. That points to an occasional slow scroll rather than a real fault, but I couldn't reproduce the failure, so I can't prove it.

## Results so far

| Date | Check | Result |
| --- | --- | --- |
| 2026-10-29 | CI on the final pull request (#18), commit `e7b4e09`: push and PR runs plus four re-runs | **6 of 6 passed**, with the 129 Django tests in a different random order each time and 39 of 39 browser checks |
| 2026-10-29 | CI on `main` after merging, commit `4efc69c` | Passed |
| 2026-10-30 | Clean install from a fresh clone of `main` (`4efc69c`) | `check` and `pip check` clean, 129 tests passed in random order, 39 of 39 browser checks (see [deployment.md](deployment.md#clean-installation-verification)) |
| 2026-10-30 | Development environment | 129 tests passed, and `makemigrations --check` found no changes |
| 2026-11-02 | Stack rebuilt from empty volumes behind Nginx and Gunicorn, `DJANGO_DEBUG=False` | 154 tests passed in random order. 49 of 49 browser checks through Nginx, 8 runs in a row with real map tiles. `check`, `pip check` and `makemigrations --check` clean. Imports repeated with everything `unchanged` (see [deployment.md](deployment.md#nginx-and-gunicorn-verification)) |
| 2026-11-02 | CI on `final-touches`, commit `334b6f9` | Passed, using the updated workflow through Nginx with `DEBUG` off |
| 2026-11-02 | Fresh clone of `final-touches` (`def6d3f`) merged with `main` (`aa8da23`), following the README in a separate Compose project | 5 areas, 24 libraries and 633 cafés imported. 155 tests passed in random order. 50 of 50 browser checks with map tiles blocked. `check` and `makemigrations --check` clean, and `check --deploy` only warned about the HTTPS settings |
| 2026-11-25 | Branch `feature/api-hardening` (#24), development environment | 164 tests passed in random order, `makemigrations --check` found no changes, and 50 of 50 browser checks passed through Nginx with map tiles blocked |
| 2026-11-27 | Branch `feature/23-pwa-shell` (#23, first part), development environment | 179 tests passed in random order, `makemigrations --check` found no changes, and 50 of 50 browser checks passed through Nginx (Edge) with Leaflet and Bootstrap self-hosted. In a manual offline check in headless Edge, the service worker installed and cached 21 files. With the Nginx container **stopped**, `/` opened from the cache with Leaflet loaded, `/about/` opened from the cache, and a page never visited showed the offline page |
| 2026-11-28 | Branch `feature/23-pwa-shell` (#23, second part), development environment | 182 tests passed in random order. 58 of 58 browser checks through Nginx (Edge), twice with map tiles blocked and once with real tiles. The browser's installability check found no errors. Lighthouse 12 doesn't have a PWA audit any more, so this check replaced the "Lighthouse PWA check" planned in the issue |
| 2026-11-28 | Branch `feature/26-live-sync` (#26), development environment | 217 tests passed in random order, `check` and `makemigrations --check` clean, and 60 of 60 browser checks through Nginx (Edge), three runs in a row, one of them straight after restarting `web`. Against the **real** APIs, in a throwaway database that I dropped afterwards, `sync_sources` filled an empty database with 5 areas, 24 libraries and 629 cafés. A second run reported everything `unchanged`, and the admin's background-sync code ran a full sync, refused to start a second one while it was running, and recorded both datasets |
| 2026-11-29 | Branch `feature/27-opening-hours` (#27), development environment | 251 tests passed in random order. 62 of 62 browser checks through Nginx (Edge), with map tiles blocked and then three runs in a row with real tiles. The live sync on the development database matched 22 of 24 libraries to OpenStreetMap, 14 of them with readable hours, and 204 cafés got opening hours |
| 2026-12-02 | Branch `feature/28-user-accounts` (#28), development environment | 276 tests passed in random order and 62 of 62 browser checks through Nginx. I then cut the Django suite down to the 71 most important tests, which passed in random order. The numbers in the older rows are from before the cut |
| 2026-12-02 | Branch `feature/29-friends` (#29), development environment | 81 tests passed in random order, and 62 of 62 browser checks through Nginx. I also checked the Friends page by script in headless Edge with two temporary accounts (search, unknown name, send, reject, send again, accept, remove), with no sideways scrolling at phone width |
| 2026-12-03 | Branch `feature/30-study-sessions` (#30, back end), development environment | 93 tests passed in random order (seed 8373200173). Taking out the total-distance tie rule made its test fail, as it should. Browser checks weren't run, because there was no new page yet |
| 2026-12-05 | Branch `feature/41-app-redesign` (#41), development environment | 96 tests passed in random order (seed 4215159764), and `makemigrations --check` found no changes. Browser checks: 65 of 66 in each of the last two runs, with a different check failing each time (*rapid campus changes* once, *all-spaces view* once). Both had waited past the test's 15-second limit for the API. On my machine that day, loading all 660 spaces took 6 to 20 seconds in the browser and 2 to 4 seconds with `curl`. A separate script that waited longer counted 660 of 660 markers every time. The API wasn't changed. Left to be re-run in CI before merging |
| 2026-12-06 | Branch `feature/30-session-screens` (#30, screens), development environment | 99 tests passed in random order (seed 6111842999), and `check` was clean. Session browser checks: 27 of 27 in four runs in a row, once with map tiles blocked. Two earlier runs failed at *Pick on map* because the test clicked outside the headless window, which was only 500 by 320 pixels, so the test now sets the page size itself. Map browser checks after the shared bottom-sheet change: 66 of 66 in three of four runs. The first run, straight after restarting `web`, failed one check, which I didn't record. Left for CI to confirm before merging |
| 2026-12-06 | Branch `fix/cache-and-sheet-drag`, cache fix, development environment | 100 tests passed in random order (seed 9765807297). Nginx sends static files with `Cache-Control: no-cache`, the security headers are still sent, and an unchanged file answers `304`. A throwaway script acted out a deploy with the map page open: after `map.css` changed and `web` restarted, the page reloaded once by itself, used the new stylesheet and didn't reload again. Map browser checks: 67 of 67 in four of five runs. The other run, the first after a restart, failed *installable* because DevTools didn't answer ("Unable to fetch errors for target"). Session browser checks: 27 of 27 |
| 2026-12-06 | Branch `fix/cache-and-sheet-drag`, with the easier sheet drag added | 100 tests passed in random order (seed 7893846861). Map browser checks: 73 of 73 in two runs started straight after restarting `web`, and the 6 new touch checks passed in one more run whose *installable* check failed again because DevTools didn't answer. One other run hung with no output for over 10 minutes and I stopped it. Its output had been filtered, so I don't know where it stopped. Session browser checks: 27 of 27. CI on commit `06d4ab0` then failed *tapping a chip still toggles it*. The first tap starts a search whose results raise the sheet, so the second tap missed the chip. The test now waits for the search and measures the chip again before each tap, and it passed 73 of 73 in two local runs after that |
| 2026-12-06 | Branch `feature/31-walking-times`, development environment | 101 tests passed in random order (seed 6896180217). Map browser checks: 74 of 74 in the third run. The first run passed every check except *installable* (DevTools didn't answer, as before), and the second hung after 44 checks and I stopped it. The new walking-time check passed in all three. Session browser checks: 28 of 28 |
| 2026-12-06 | Branch `docs/32-final-documentation`, development environment | 101 tests passed in random order (seed 3319186271). Every relative link in the README and `docs/` points at a file and heading that exist. Browser checks weren't run, because only documentation and two docstrings changed |
| 2026-12-07 | The live site on an iPhone, installed to the home screen | The app opened full screen. Logging in, the Friends page (two friends and a sent request) and the Study sessions page all worked (see [deployment.md](deployment.md#cloud-deployment-on-azure) and the README screenshots) |

## What isn't automated

Some things still need a person and a real browser: keyboard-only use with a screen reader, real phones and tablets, the pgAdmin interface, and the Django admin's map widgets. Locally the Compose setup only listens on `localhost`, so for phone layouts I used the browser's device emulation, and I tried the live site on my own iPhone. The Django tests do cover the admin login and permissions. The create, update and delete steps in the admin were walked through once by script on 2026-11-02, including a click on the map widget, but they aren't part of either suite. Blocked tiles have to be checked by eye, because OpenStreetMap can return its "Access blocked" image with HTTP status 200, so checking the status code won't catch it.

(This document was made with assistance from OpenAI Codex)
