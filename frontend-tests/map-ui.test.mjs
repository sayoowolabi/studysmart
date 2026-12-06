// AI assistance (Claude): added the headless browser driver and the checks of search, filters, markers, layouts and error states.
// Browser tests for the StudySmart map page.
//
// Drives a headless Chromium-based browser (Chrome, Chromium or Edge) through the
// Chrome DevTools Protocol using Node's built-in WebSocket, so no npm packages are
// needed. Expected values are read from the running API, so the checks follow the
// imported data rather than hard-coded counts.
//
// You need Node 22 or later, Chrome, Chromium or Edge, and StudySmart running with the
// source snapshots imported (see the README). Run it from the repository root with
//   node frontend-tests/map-ui.test.mjs
//
// Optional environment variables:
//   STUDYSMART_URL   app address (default http://localhost:8000)
//   BROWSER          path to the browser executable (found automatically if not set)
//   BLOCK_MAP_TILES  "1" to block OpenStreetMap tile downloads (used in CI)
//   SCREENSHOT_DIR   folder for desktop/tablet/phone screenshots
import {spawn} from "node:child_process";
import {existsSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync} from "node:fs";
import {tmpdir} from "node:os";
import {join} from "node:path";

const BASE = (process.env.STUDYSMART_URL || "http://localhost:8000").replace(/\/$/, "");
const SCREENSHOT_DIR = process.env.SCREENSHOT_DIR || "";
const TCD = {lat: 53.34371, lng: -6.25443};
const UCD = {lat: 53.30685, lng: -6.22463};
const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

if (typeof WebSocket === "undefined") {
    console.error("Node 22 or later is required (it provides the built-in WebSocket).");
    process.exit(2);
}

/* ---------- Browser and DevTools connection ---------- */

function findBrowser() {
    if (process.env.BROWSER) {
        return process.env.BROWSER;
    }
    const candidates = [
        "/usr/bin/google-chrome", "/usr/bin/chromium", "/usr/bin/chromium-browser",
        "C:\\Program Files (x86)\\Microsoft\\Edge\\Application\\msedge.exe",
        "C:\\Program Files\\Microsoft\\Edge\\Application\\msedge.exe",
        "C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe",
        "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    ];
    const found = candidates.find((path) => existsSync(path));
    if (!found) {
        throw new Error("No Chrome, Chromium or Edge found; set BROWSER to its path.");
    }
    return found;
}

const profileDir = mkdtempSync(join(tmpdir(), "studysmart-browser-test-"));
const browserArgs = [
    "--headless=new", "--disable-gpu", "--no-first-run", "--no-default-browser-check",
    "--remote-debugging-port=0", `--user-data-dir=${profileDir}`, "--window-size=1366,900", "about:blank",
];
if (process.platform === "linux" && process.env.CI) {
    // GitHub's Ubuntu runners restrict the user namespaces Chrome's sandbox needs.
    browserArgs.unshift("--no-sandbox");
}
const browser = spawn(findBrowser(), browserArgs, {stdio: ["ignore", "ignore", "pipe"]});
let browserErrors = "";
browser.stderr.on("data", (chunk) => {
    browserErrors = (browserErrors + chunk).slice(-2000); // Kept to explain a failed start.
});

let socket;
let nextId = 0;
const pending = new Map();
const consoleErrors = [];
const serviceWorkerSessions = new Set(); // DevTools sessions attached to StudySmart's service worker.
let fakeSyncStatus = null; // When set, intercepted /api/sync-status/ requests get this answer.

// sessionId sends the command to an attached target, such as the service worker, instead of the page.
function send(method, params = {}, sessionId = undefined) {
    return new Promise((resolve, reject) => {
        const id = ++nextId;
        pending.set(id, {resolve, reject});
        socket.send(JSON.stringify({id, method, params, ...(sessionId ? {sessionId} : {})}));
    });
}

async function connect() {
    // With port 0 the browser picks a free port and writes it to DevToolsActivePort.
    // Shared CI runners can take a while to start Chrome, so allow up to 30 seconds.
    const portFile = join(profileDir, "DevToolsActivePort");
    const deadline = Date.now() + 30000;
    while (!existsSync(portFile)) {
        // Exit code 0 is not a failure. On Windows, msedge.exe hands over to a child process and exits.
        const crashed = browser.exitCode !== null && browser.exitCode !== 0;
        if (crashed || Date.now() > deadline) {
            const reason = crashed ? `exited with code ${browser.exitCode}` : "did not start within 30 s";
            throw new Error(`The browser ${reason}. Its last output:\n${browserErrors.trim() || "(none)"}`);
        }
        await sleep(100);
    }
    await sleep(100); // The browser writes the file in one go. Give it a moment to finish.
    const port = readFileSync(portFile, "utf8").split("\n")[0].trim();
    let page;
    for (let attempt = 0; attempt < 50 && !page; attempt++) {
        try {
            page = (await (await fetch(`http://127.0.0.1:${port}/json`)).json()).find((target) => target.type === "page");
        } catch { /* not ready yet */ }
        if (!page) await sleep(100);
    }
    socket = new WebSocket(page.webSocketDebuggerUrl);
    await new Promise((resolve, reject) => {
        socket.addEventListener("open", resolve);
        socket.addEventListener("error", reject);
    });
    socket.addEventListener("message", (event) => {
        const message = JSON.parse(event.data);
        if (message.id && pending.has(message.id)) {
            const {resolve, reject} = pending.get(message.id);
            pending.delete(message.id);
            message.error ? reject(new Error(message.error.message)) : resolve(message.result);
        } else if (message.method === "Runtime.exceptionThrown") {
            const details = message.params.exceptionDetails;
            consoleErrors.push(details.exception?.description || details.text);
        } else if (message.method === "Runtime.consoleAPICalled" && message.params.type === "error") {
            consoleErrors.push(message.params.args.map((arg) => arg.value ?? arg.description).join(" ").slice(0, 200));
        } else if (message.method === "Fetch.requestPaused") {
            // Used by the failure checks, which answer intercepted requests with HTTP 500,
            // and by the freshness check, which answers with a prepared sync status.
            const {requestId, request} = message.params;
            const fake = request.url.includes("/api/sync-status/") ? fakeSyncStatus : null;
            send("Fetch.fulfillRequest", fake
                ? {requestId, responseCode: 200, responseHeaders: [{name: "Content-Type", value: "application/json"}],
                    body: btoa(JSON.stringify(fake))}
                : {requestId, responseCode: 500, body: btoa("{}")});
        } else if (message.method === "Target.attachedToTarget" && message.params.targetInfo.type === "service_worker") {
            serviceWorkerSessions.add(message.params.sessionId);
        } else if (message.method === "Target.detachedFromTarget") {
            serviceWorkerSessions.delete(message.params.sessionId);
        }
    });
}

async function shutDown() {
    const exited = new Promise((resolve) => browser.once("exit", resolve));
    try {
        await Promise.race([send("Browser.close"), sleep(3000)]);
    } catch { /* already closed */ }
    socket?.close();
    await Promise.race([exited, sleep(5000)]);
    browser.kill();
    try {
        // The browser may still be releasing files, especially on Windows. Cleanup must not fail the tests.
        rmSync(profileDir, {recursive: true, force: true, maxRetries: 10, retryDelay: 200});
    } catch (error) {
        console.warn(`Could not remove the temporary browser profile ${profileDir}: ${error.code}`);
    }
}

/* ---------- Page helpers ---------- */

async function evaluate(expression) {
    const result = await send("Runtime.evaluate", {expression, awaitPromise: true, returnByValue: true});
    if (result.exceptionDetails) {
        throw new Error(JSON.stringify(result.exceptionDetails).slice(0, 400));
    }
    return result.result.value;
}

async function waitFor(expression, timeout = 15000) {
    const end = Date.now() + timeout;
    while (Date.now() < end) {
        try {
            if (await evaluate(expression)) return true;
        } catch { /* page still loading */ }
        await sleep(100);
    }
    return false;
}

const api = async (path) => (await fetch(BASE + path)).json();
const text = (id) => evaluate(`document.getElementById("${id}").textContent.trim()`);
const summary = () => text("results-summary");
const summaryStartsWith = (start) => `document.getElementById("results-summary").textContent.trim().startsWith(${JSON.stringify(start)})`;
const summaryIncludes = (part) => `document.getElementById("results-summary").textContent.includes(${JSON.stringify(part)})`;
const searchDone = `!document.getElementById("results-summary").textContent.includes("…")`;
const click = (id) => evaluate(`document.getElementById("${id}").click()`);
const setChecked = (id, checked) => evaluate(`(() => {
    const input = document.getElementById("${id}");
    input.checked = ${checked};
    input.dispatchEvent(new Event("change", {bubbles: true}));
})()`);
// Choosing a campus starts its search straight away, and "…" appears in the summary at once.
// So waiting for the "…" to disappear waits for this search, not an earlier one with the same text.
async function chooseCampus(slug, {wait = true} = {}) {
    await evaluate(`(() => {
        const select = document.getElementById("campus-select");
        select.value = "${slug}";
        select.dispatchEvent(new Event("change", {bubbles: true}));
    })()`);
    if (wait) {
        await waitFor(searchDone);
        await sleep(500); // Leaflet animates the map to the new results.
    }
}
const cards = () => evaluate(`[...document.querySelectorAll(".result-card")].map((card) => ({
    id: Number(card.dataset.spaceId),
    number: card.querySelector(".result-number").textContent,
    name: card.querySelector(".result-title span:last-child").textContent,
    active: card.getAttribute("aria-current") === "true",
    meta: card.querySelector(".result-meta").textContent,
    hasFacilities: !!card.querySelector(".facility-list"),
    yes: card.querySelectorAll(".facility--yes").length,
    no: card.querySelectorAll(".facility:not(.facility--yes):not(.facility--unknown)").length,
    unknownText: card.querySelector(".facility--unknown")?.textContent ?? "",
}))`);
const markers = () => evaluate(`[...document.querySelectorAll(".leaflet-marker-pane .space-marker")].map((marker) => ({
    label: marker.textContent, title: marker.title, highlighted: marker.classList.contains("space-marker--highlight"),
}))`);
const markerCentre = (label) => evaluate(`(() => {
    const marker = [...document.querySelectorAll(".leaflet-marker-pane .space-marker")].find((m) => m.textContent === "${label}");
    if (!marker) return null;
    const box = marker.getBoundingClientRect();
    return {x: box.left + box.width / 2, y: box.top + box.height / 2};
})()`);
// Finds a numbered result marker that a user could really click. Its centre must not be covered
// by the pick-mode banner, a control or another marker, and it must have stopped moving.
async function clickableResultMarker() {
    let previous = "";
    for (let attempt = 0; attempt < 30; attempt++) {
        const found = await evaluate(`(() => {
            for (const marker of document.querySelectorAll(".leaflet-marker-pane .space-marker")) {
                const box = marker.getBoundingClientRect();
                const x = box.left + box.width / 2, y = box.top + box.height / 2;
                if (/^\\d+$/.test(marker.textContent) && document.elementFromPoint(x, y) === marker) {
                    return {label: marker.textContent, x, y};
                }
            }
            return null;
        })()`);
        const position = JSON.stringify(found);
        if (found && position === previous) {
            return found;
        }
        previous = position;
        await sleep(150);
    }
    // Explains the failure by showing where each numbered marker is and what covers its centre.
    const report = await evaluate(`[...document.querySelectorAll(".leaflet-marker-pane .space-marker")].map((marker) => {
        const box = marker.getBoundingClientRect();
        const x = Math.round(box.left + box.width / 2), y = Math.round(box.top + box.height / 2);
        const top = document.elementFromPoint(x, y);
        return marker.textContent + "@" + x + "," + y + " under " + (top ? (top.id || String(top.className).slice(0, 40)) : "nothing");
    }).join("; ") + " | viewport " + innerWidth + "x" + innerHeight
        + " | map box " + JSON.stringify(document.getElementById("map").getBoundingClientRect())
        + " | map scroll " + document.getElementById("map").scrollLeft + "," + document.getElementById("map").scrollTop
        + " | page scroll " + scrollX + "," + scrollY`);
    console.log(`DIAG  no clickable result marker: ${report}`);
    return null;
}

// Turns "Pick on map" on. The button toggles, so only press it when the mode is off.
const startPicking = () => evaluate(`(() => {
    const button = document.getElementById("choose-location");
    if (button.getAttribute("aria-pressed") === "false") button.click();
})()`);

// A point on the map, near its centre, with no marker, popup or control on it.
// Tiles may be blocked, so any bare part of the map counts.
const emptyMapPoint = () => evaluate(`(() => {
    const box = document.getElementById("map").getBoundingClientRect();
    const cx = box.left + box.width / 2, cy = box.top + box.height / 2;
    const blocked = ".leaflet-marker-icon, .leaflet-popup, .leaflet-control, .map-legend, .map-messages";
    for (let d = 0; d < 300; d += 4) {
        for (const [ox, oy] of [[d, 0], [-d, 0], [0, d], [0, -d], [d, d], [-d, -d]]) {
            const element = document.elementFromPoint(cx + ox, cy + oy);
            if (element?.closest("#map") && !element.closest(blocked)) {
                return {x: cx + ox, y: cy + oy};
            }
        }
    }
    return {x: cx, y: cy};
})()`);

async function clickAt({x, y}) {
    for (const type of ["mousePressed", "mouseReleased"]) {
        await send("Input.dispatchMouseEvent", {type, x, y, button: "left", clickCount: 1});
    }
}

/* A finger moving from one point to another in small steps, as on a phone. */
async function touchDrag(from, to, steps = 10) {
    await send("Input.dispatchTouchEvent", {type: "touchStart", touchPoints: [from]});
    for (let step = 1; step <= steps; step++) {
        const point = {x: from.x + ((to.x - from.x) * step) / steps, y: from.y + ((to.y - from.y) * step) / steps};
        await send("Input.dispatchTouchEvent", {type: "touchMove", touchPoints: [point]});
        await sleep(16);
    }
    await send("Input.dispatchTouchEvent", {type: "touchEnd", touchPoints: []});
    await sleep(400); // The sheet's height transition.
}

async function touchTap(point) {
    await send("Input.dispatchTouchEvent", {type: "touchStart", touchPoints: [point]});
    await send("Input.dispatchTouchEvent", {type: "touchEnd", touchPoints: []});
    await sleep(100);
}

/*
 * Turns the network off or on for the page and for the service worker. Switching only the
 * page is not enough. The service worker makes its own requests, and those would still
 * reach the server, so pages would never come from the cache.
 */
async function setOffline(offline) {
    const conditions = {offline, latency: 0, downloadThroughput: -1, uploadThroughput: -1};
    for (const sessionId of [undefined, ...serviceWorkerSessions]) {
        await send("Network.enable", {}, sessionId);
        await send("Network.emulateNetworkConditions", conditions, sessionId);
    }
}

async function screenshot(name) {
    if (!SCREENSHOT_DIR) return;
    mkdirSync(SCREENSHOT_DIR, {recursive: true});
    const shot = await send("Page.captureScreenshot", {format: "png"});
    writeFileSync(join(SCREENSHOT_DIR, `${name}.png`), Buffer.from(shot.data, "base64"));
}

function facilityCounts(space) {
    // The facilities the page displays (FACILITY_LABELS in markers.js).
    const fields = ["indoor_seating", "outdoor_seating", "has_wifi"];
    return {
        yes: fields.filter((field) => space[field] === true).length,
        no: fields.filter((field) => space[field] === false).length,
        unknown: fields.filter((field) => space[field] === null).length,
    };
}

/* ---------- Checks ---------- */

let failures = 0;
function check(name, ok, detail = "") {
    if (!ok) failures += 1;
    console.log(`${ok ? "PASS" : "FAIL"}  ${name}${detail ? `  (${detail})` : ""}`);
}

async function run() {
    // Nginx serves the static files and adds the security headers. Django sends the same headers
    // for proxied pages, so a duplicate would appear here as "DENY, DENY".
    const staticHeaders = (await fetch(`${BASE}/static/spaces/js/map.js`)).headers;
    // no-cache makes browsers check for a newer file every time, so an update never leaves an old stylesheet behind.
    check("Nginx serves static files that browsers must check before reusing", staticHeaders.get("server") === "nginx"
        && staticHeaders.get("cache-control") === "no-cache", staticHeaders.get("cache-control") ?? "no cache header");
    const pageHeaders = (await fetch(`${BASE}/`)).headers;
    check("pages and static files send each security header once", [staticHeaders, pageHeaders].every((headers) => headers.get("x-frame-options") === "DENY"
        && headers.get("x-content-type-options") === "nosniff" && headers.get("referrer-policy") === "same-origin"));
    // OSM blocks tiles requested without a Referer, and the admin's map widget cannot ask for one itself.
    const adminPolicy = (await fetch(`${BASE}/admin/login/`)).headers.get("referrer-policy");
    check("admin pages send only their origin to the tile server", adminPolicy === "strict-origin-when-cross-origin", adminPolicy ?? "no header");

    await connect();
    await send("Page.enable");
    await send("Runtime.enable");
    // Attach to the service worker as soon as it starts, so the offline checks can control its network too.
    await send("Target.setAutoAttach", {autoAttach: true, waitForDebuggerOnStart: false, flatten: true});
    if (process.env.BLOCK_MAP_TILES === "1") {
        // Saves load on OpenStreetMap's volunteer-run tile servers. The checks do not need tiles.
        await send("Network.enable");
        await send("Network.setBlockedURLs", {urls: ["*tile.openstreetmap.org*"]});
    }
    await send("Emulation.setDeviceMetricsOverride", {width: 1366, height: 900, deviceScaleFactor: 1, mobile: false});
    await send("Page.navigate", {url: `${BASE}/`});

    // Before a starting point is chosen, the map shows every matching space and no result cards.
    await waitFor(summaryIncludes("match your filters"));
    const all = await api("/api/spaces/");  // The list is paginated, so "count" is the total across all pages.
    check("all-spaces view before a starting point", (await markers()).length === all.count && (await cards()).length === 0,
        `${(await markers()).length} markers, API ${all.count}`);

    // The first service worker install takes control of this page. That must not reload it,
    // because pwa.js only reloads when a newer version replaces an older one.
    await evaluate("window.firstVisitMarker = true");
    const controlled = await waitFor("!!navigator.serviceWorker.controller", 10000);
    await sleep(1000);
    check("the first service worker install does not reload the page",
        controlled && await evaluate("window.firstVisitMarker === true"));

    await evaluate("document.fonts.ready.then(() => true)");
    check("self-hosted Nunito font loaded", await evaluate(`document.fonts.check('16px "Nunito"')
        && getComputedStyle(document.body).fontFamily.split(",")[0].replaceAll('"', "").trim() === "Nunito"`));
    check("one h1 and one polite live region", await evaluate(`document.querySelectorAll("h1").length === 1
        && document.querySelectorAll('[aria-live="polite"]').length === 1`));

    // The browser's own check of the manifest, icons and service worker. This replaces
    // Lighthouse's PWA audit, which Lighthouse removed in version 12.
    // Chrome answers "Unable to fetch errors" while it is still reading the manifest, so first
    // wait until it has the manifest, then ask, trying again for up to 20 seconds.
    let installabilityErrors = null;
    let lastProblem = "";
    for (let attempt = 0; attempt < 20 && !installabilityErrors; attempt++) {
        try {
            await send("Page.getAppManifest");
            ({installabilityErrors} = await send("Page.getInstallabilityErrors"));
        } catch (error) {
            lastProblem = error.message;
            await sleep(1000);
        }
    }
    installabilityErrors ??= [{errorId: `Chrome did not report installability within 20 s (${lastProblem})`}];
    check("the browser reports StudySmart as installable", installabilityErrors.length === 0,
        installabilityErrors.map((error) => error.errorId).join(", "));
    // The "Study spaces updated …" line follows the sync-status API. It is hidden until the
    // libraries and cafés have been synced live (CI only imports the saved snapshot).
    const freshness = `(() => { const line = document.getElementById("data-freshness"); return line.hidden ? null : line.textContent; })()`;
    const syncStatus = await api("/api/sync-status/");
    await waitFor(syncStatus.data_refreshed_at ? `${freshness} !== null` : "true", 5000);
    check("the data freshness line matches the sync-status API", (await evaluate(freshness) === null) === !syncStatus.data_refreshed_at,
        `${await evaluate(freshness)}; API ${syncStatus.data_refreshed_at}`);
    fakeSyncStatus = {data_refreshed_at: new Date(Date.now() - 3 * 3600 * 1000).toISOString(), datasets: []};
    await send("Fetch.enable", {patterns: [{urlPattern: "*/api/sync-status/*"}]});
    await send("Page.reload");
    await waitFor(`${freshness} !== null`, 10000);
    check("a sync 3 hours ago reads as \"Study spaces updated 3 hours ago\"", await evaluate(freshness) === "Study spaces updated 3 hours ago",
        await evaluate(freshness));
    await send("Fetch.disable");
    fakeSyncStatus = null;
    await waitFor(summaryIncludes("match your filters"));

    // Headless browsers may or may not offer to install, so only check that hiding really hides it.
    check("a hidden install button is not shown", await evaluate(`(() => {
        const button = document.getElementById("install-button");
        return !button.hidden || getComputedStyle(button).display === "none";
    })()`));

    // A campus starting point runs the search automatically.
    await chooseCampus("tcd");
    await waitFor(summaryStartsWith("Showing"));
    const nearbyTcd = await api(`/api/spaces/nearby/?lat=${TCD.lat}&lng=${TCD.lng}&radius=1000`);
    const tcdCards = await cards();
    check("summary shows top 10 of the API total", (await summary()).startsWith(`Showing 10 of ${nearbyTcd.length} nearby study spaces`), await summary());
    check("10 cards in API distance order", tcdCards.length === 10
        && tcdCards.every((card, i) => card.id === nearbyTcd[i].id && card.number === String(i + 1)));
    check("cards show the API's walking time after the distance", tcdCards.every((card, i) =>
        card.meta.endsWith(` · ~${nearbyTcd[i].walking_minutes} min walk`)), tcdCards[0]?.meta);
    const resultMarkers = await markers();
    check("10 numbered markers match the cards", resultMarkers.length === 10
        && tcdCards.every((card) => resultMarkers.some((m) => m.label === card.number && m.title === card.name)));
    check("starting point text and pin", (await text("location-text")).includes("Trinity College Dublin")
        && await evaluate(`!!document.querySelector('.leaflet-marker-icon[title^="Starting point"]')`));

    // The line under the summary names the areas PostGIS says this radius search reaches.
    const areaLine = () => evaluate(`document.getElementById("results-areas").hidden ? "" : document.getElementById("results-areas").textContent`);
    const areaLineShown = `!document.getElementById("results-areas").hidden`;
    await waitFor(areaLineShown, 5000);
    const areasTcd = await api(`/api/areas/intersecting/?lat=${TCD.lat}&lng=${TCD.lng}&radius=1000`);
    const titleCase = (name) => name.toLowerCase().replace(/\b\w/g, (letter) => letter.toUpperCase());
    const tcdLine = await areaLine();
    check("area line names the containing area and the others reached",
        tcdLine.startsWith(`You're in ${titleCase(areasTcd.containing_area?.name ?? "")}`)
        && areasTcd.intersecting_areas.every((area) => tcdLine.includes(titleCase(area.name))), tcdLine);

    // Facility summaries show confirmed, confirmed absent and unknown values exactly as the API does.
    // A library with no known facility shows no facility list at all.
    check("card facility chips match true/false/unknown in the API", tcdCards.every((card, i) => {
        const expected = facilityCounts(nearbyTcd[i]);
        if (nearbyTcd[i].space_type === "library" && expected.unknown === 3) {
            return !card.hasFacilities;
        }
        const unknownText = expected.unknown === 3 ? "Facilities not recorded"
            : expected.unknown === 0 ? "" : `${expected.unknown} not recorded`;
        return card.yes === expected.yes && card.no === expected.no && card.unknownText === unknownText;
    }));

    // Card click highlights the card and marker and opens the popup.
    await evaluate(`document.querySelectorAll(".result-card")[2].click()`);
    await sleep(600);
    check("card click highlights its card and marker and opens the popup", (await cards())[2].active
        && (await markers()).filter((m) => m.highlighted).map((m) => m.label).join() === "3"
        && await evaluate(`document.querySelector(".leaflet-popup h2")?.textContent`) === tcdCards[2].name);

    // Overlapping result markers stack with the nearest on top. Clicking a marker highlights its card.
    await evaluate(`document.querySelector(".leaflet-popup-close-button")?.click()`);
    await waitFor(`!document.querySelector(".leaflet-popup")`, 3000); // Leaflet fades popups out.
    const stacking = await evaluate(`(() => {
        const icons = [...document.querySelectorAll(".leaflet-marker-pane .space-marker:not(.space-marker--highlight)")];
        let wrong = 0;
        for (const a of icons) for (const b of icons) {
            const ra = a.getBoundingClientRect(), rb = b.getBoundingClientRect();
            const overlap = Math.abs(ra.left - rb.left) < 20 && Math.abs(ra.top - rb.top) < 20;
            if (a !== b && overlap && Number(a.textContent) < Number(b.textContent)
                && Number(a.style.zIndex) <= Number(b.style.zIndex)) wrong += 1;
        }
        return wrong;
    })()`);
    check("overlapping result markers stack nearest on top", stacking === 0);
    const marker5 = await markerCentre("5");
    const onTop = await evaluate(`document.elementFromPoint(${marker5.x}, ${marker5.y})?.textContent`);
    await clickAt(marker5);
    await sleep(500);
    const afterMarkerClick = await cards();
    check("marker click highlights only its card and marker", onTop === "5" && afterMarkerClick[4].active
        && afterMarkerClick.filter((card) => card.active).length === 1
        && (await markers()).filter((m) => m.highlighted).map((m) => m.label).join() === "5");

    // Changing a filter runs the search again. Reset restores the page defaults.
    await setChecked("facility-indoor_seating", true);
    await waitFor(searchDone);
    await sleep(300);
    const seatedApi = await api(`/api/spaces/nearby/?lat=${TCD.lat}&lng=${TCD.lng}&radius=1000&indoor_seating=true&facilities_apply_to=cafe`);
    const seatedCards = await cards();
    check("café filter re-runs the search and matches the API", seatedCards.length === Math.min(10, seatedApi.length)
        && seatedCards.every((card, i) => card.id === seatedApi[i].id));

    // A larger result size lists more of the same API results. The café filter keeps every library.
    await setChecked("result-size-50", true);
    await waitFor(searchDone);
    await sleep(300);
    const seatedCards50 = await cards();
    const librariesNearTcd = nearbyTcd.filter((space) => space.space_type === "library").map((space) => space.id);
    check("50 results shown, matching the API, with every nearby library kept", seatedCards50.length === Math.min(50, seatedApi.length)
        && seatedCards50.every((card, i) => card.id === seatedApi[i].id)
        && librariesNearTcd.length > 0 && librariesNearTcd.every((id) => seatedCards50.some((card) => card.id === id))
        && (await summary()).startsWith(`Showing ${seatedCards50.length} of ${seatedApi.length}`), await summary());

    // Libraries record no facilities, so their cards and popups show none rather than "Unknown".
    await setChecked("facility-indoor_seating", false);
    await waitFor(searchDone);
    await setChecked("type-cafe", false);
    await waitFor(searchDone);
    await sleep(300);
    const libraryCards = await cards();
    await evaluate(`document.querySelector(".result-card")?.click()`);
    await sleep(600);
    check("library cards and popups show no facility list", libraryCards.length > 0
        && libraryCards.every((card) => !card.hasFacilities)
        && await evaluate(`!!document.querySelector(".leaflet-popup h2") && !document.querySelector(".leaflet-popup dl")`),
        `${libraryCards.length} library cards`);
    await evaluate(`document.querySelector(".leaflet-popup-close-button")?.click()`);

    await setChecked("radius-5000", true);
    await waitFor(summaryIncludes("within 5.0 km"));
    await click("reset-filters");
    await waitFor(summaryStartsWith(`Showing 10 of ${nearbyTcd.length}`));
    check("reset restores 1 km, 10 results, both types and no facilities", await evaluate(`document.getElementById("radius-1000").checked
        && document.getElementById("result-size-10").checked
        && !document.querySelector('input[name="facility"]:checked')`) && await text("filter-summary") === "");

    // Open now runs the search again with open_now=true, and every card shows an opening-hours line.
    check("every card shows an opening-hours line", await evaluate(`[...document.querySelectorAll(".result-card")].every((card) =>
        /^(Open until|Open 24 hours|Closes soon|Closed|Hours unknown)/.test(card.querySelector(".result-hours")?.textContent ?? ""))`));
    await setChecked("open-now", true);
    await waitFor(searchDone);
    await sleep(300);
    const openApi = await api(`/api/spaces/nearby/?lat=${TCD.lat}&lng=${TCD.lng}&radius=1000&open_now=true`);
    const openCards = await cards();
    check("open now runs the search again and matches the API", openCards.length === Math.min(10, openApi.length)
        && openCards.every((card, i) => card.id === openApi[i].id) && await evaluate(`document.getElementById("open-now").checked`),
        `${openCards.length} cards, API ${openApi.length}`);
    await click("reset-filters");
    await waitFor(summaryStartsWith(`Showing 10 of ${nearbyTcd.length}`));

    // UCD shows the coverage note, the empty state, the nearest match and a wider radius.
    await chooseCampus("ucd-belfield");
    await waitFor(summaryStartsWith("No study spaces"));
    check("UCD shows its coverage note and an empty state with actions", await evaluate(`!document.getElementById("campus-note").hidden
        && !document.getElementById("results-actions").hidden`) && (await cards()).length === 0, await summary());
    await waitFor(areaLineShown, 5000);
    check("area line says when the starting point is outside the council area",
        (await areaLine()).startsWith("This starting point is outside the Dublin City Council area"), await areaLine());
    await click("show-nearest");
    await waitFor(summaryIncludes("nearest match is"));
    check("the nearest view has no area line", await areaLine() === "");
    const nearestUcd = await api(`/api/spaces/nearest/?lat=${UCD.lat}&lng=${UCD.lng}`);
    const nearestCards = await cards();
    check("show nearest match uses the nearest API and draws its PostGIS line", nearestCards.length === 1
        && nearestCards[0].id === nearestUcd.id && nearestUcd.line?.type === "LineString"
        && await evaluate(`document.querySelectorAll("path.nearest-line").length === 1`));
    await click("widen-radius");
    await waitFor(summaryStartsWith("Showing"));
    const ucd2km = await api(`/api/spaces/nearby/?lat=${UCD.lat}&lng=${UCD.lng}&radius=2000`);
    check("wider area moves to 2 km and matches the API", await evaluate(`document.getElementById("radius-2000").checked`)
        && (await cards()).length === Math.min(10, ucd2km.length));

    await setChecked("type-library", false);
    await setChecked("type-cafe", false);
    await sleep(500);
    check("no type selected shows a message and no markers", (await summary()).startsWith("Select at least one type")
        && (await markers()).length === 0);
    await click("reset-filters");
    await waitFor(searchDone);

    // Geolocation when it is allowed, denied and unavailable.
    await send("Browser.grantPermissions", {permissions: ["geolocation"], origin: BASE});
    await send("Emulation.setGeolocationOverride", {latitude: TCD.lat, longitude: TCD.lng, accuracy: 25});
    await click("locate-button");
    await waitFor(`document.getElementById("location-text").textContent.includes("your location")`);
    await waitFor(summaryStartsWith("Showing"));
    check("use my location searches from that point", (await text("location-text")).includes("within about 25 m")
        && (await summary()).startsWith(`Showing 10 of ${nearbyTcd.length}`));
    await send("Browser.setPermission", {permission: {name: "geolocation"}, setting: "denied", origin: BASE});
    await click("locate-button");
    await waitFor(`!document.getElementById("location-error").hidden`, 5000);
    check("denied geolocation shows a helpful message", (await text("location-error")).startsWith("Location access was denied"));
    await send("Browser.setPermission", {permission: {name: "geolocation"}, setting: "granted", origin: BASE});
    await send("Emulation.setGeolocationOverride", {}); // No position means "unavailable".
    await click("locate-button");
    await waitFor(`document.getElementById("location-error").textContent.startsWith("Your location could not be found")`, 12000);
    check("unavailable geolocation shows a helpful message", (await text("location-error")).startsWith("Your location could not be found")
        && await evaluate(`!document.getElementById("locate-button").disabled`));

    // Pick on map. First click a result marker while Trinity's 10 results are still shown.
    // That sets the space as the start without opening its popup. Then click a bare map point.
    await chooseCampus("tcd");
    check("Trinity results shown before picking", (await cards()).length === 10, await summary());
    // Centre the map on result 1 by clicking its card, as a user would, so the marker is in view.
    await evaluate(`document.querySelectorAll(".result-card")[0].click()`);
    await sleep(800);
    await startPicking();
    check("pick-on-map mode is visible", await evaluate(`document.getElementById("map").classList.contains("map--choosing")
        && !document.getElementById("choose-banner").hidden`));
    const target = await clickableResultMarker();
    const pickedCard = target && (await cards())[Number(target.label) - 1];
    if (target) await clickAt(target);
    await waitFor(`document.getElementById("location-text").textContent.includes(${JSON.stringify(pickedCard?.name ?? "")})`, 5000);
    await waitFor(searchDone);
    check("marker click in pick mode starts from that study space", Boolean(target)
        && (await text("location-text")).includes(pickedCard.name)
        && !await evaluate(`!!document.querySelector(".leaflet-popup")`), target ? `result ${target.label}` : "no clickable result marker");
    await sleep(500); // Leaflet animates the map to the new results.
    await startPicking();
    await clickAt(await emptyMapPoint());
    await waitFor(`document.getElementById("location-text").textContent.includes("map point")`, 5000);
    await waitFor(searchDone);
    check("map click sets a map-point start and ends the mode", (await text("location-text")).includes("map point")
        && !await evaluate(`document.getElementById("map").classList.contains("map--choosing")`));

    // With rapid changes, older requests are cancelled and the last campus wins.
    for (const slug of ["dcu-glasnevin", "ncad", "rcsi", "griffith", "tcd"]) {
        await chooseCampus(slug, {wait: false});
    }
    await waitFor(searchDone); // Earlier requests were cancelled. Only the last one updates the page.
    check("rapid campus changes end on the last campus", (await text("location-text")).includes("Trinity")
        && (await cards())[0]?.id === nearbyTcd[0].id, await summary());

    // API failure and recovery. Console errors during this deliberate failure are expected.
    const errorsBeforeFailure = consoleErrors.length;
    await send("Fetch.enable", {patterns: [{urlPattern: "*/api/spaces/nearby/*"}]});
    await chooseCampus("ncad");
    await waitFor(summaryStartsWith("Study spaces could not be loaded"));
    check("API failure shows an error", (await summary()).startsWith("Study spaces could not be loaded")
        && await evaluate(`!!document.querySelector("#map-messages .alert-danger")`));
    await send("Fetch.disable");
    await chooseCampus("tcd");
    await waitFor(summaryStartsWith("Showing"));
    consoleErrors.splice(errorsBeforeFailure);
    check("search recovers and clears the error", !await evaluate(`!!document.querySelector("#map-messages .alert-danger")`));

    // The area line only adds context, so its failure must not affect the search.
    await send("Fetch.enable", {patterns: [{urlPattern: "*/api/areas/intersecting/*"}]});
    await chooseCampus("ncad");
    await waitFor(summaryStartsWith("Showing"));
    await sleep(500);
    check("a failed area request only hides the area line", (await cards()).length > 0 && await areaLine() === ""
        && !await evaluate(`!!document.querySelector("#map-messages .alert-danger")`), await summary());
    await send("Fetch.disable");

    await click("clear-location");
    await waitFor(summaryIncludes("match your filters"));
    const clearedMarkers = (await markers()).length;
    const clearedCards = (await cards()).length;
    check("clear returns to all spaces", clearedMarkers === all.count && clearedCards === 0,
        `${clearedMarkers} markers, API ${all.count}, ${clearedCards} cards; ${await summary()}`);

    // Responsive layouts. From 768px wide the panel floats over the left of the map.
    // Below that it is a bottom sheet over the map, with a tab bar underneath.
    for (const [name, width, height, mobile] of [["desktop", 1366, 900, false], ["tablet", 768, 1024, true], ["phone", 390, 844, true]]) {
        await send("Emulation.setDeviceMetricsOverride", {width, height, deviceScaleFactor: 1, mobile});
        await send("Page.reload");
        await waitFor(`document.getElementById("results-summary")?.textContent.includes("match your filters")`);
        check(`${name}: more filters closed on load`, !await evaluate(`document.getElementById("filters-details").open`));
        const box = (selector) => `JSON.parse(JSON.stringify(document.querySelector("${selector}").getBoundingClientRect()))`;
        if (width >= 768) {
            await chooseCampus("tcd");
            await waitFor(summaryStartsWith("Showing"));
            await sleep(800);
            const [panel, map] = [await evaluate(box("#panel")), await evaluate(box("#map"))];
            check(`${name}: panel floats over the left of a full-width map, no sideways scrolling`,
                map.left === 0 && map.width === width && panel.left > 0 && panel.right < width / 2 + 100
                && !await evaluate(`getComputedStyle(document.querySelector(".tab-bar")).display !== "none"`)
                && await evaluate("document.documentElement.scrollWidth <= innerWidth"));
            // fitBounds is padded, so no numbered marker ends up hidden under the panel.
            const hidden = await evaluate(`[...document.querySelectorAll(".space-marker")].filter((marker) => {
                const b = marker.getBoundingClientRect();
                return b.right < ${Math.round(panel.right)};
            }).length`);
            check(`${name}: no result marker is hidden under the panel`, hidden === 0, `${hidden} hidden`);
        } else {
            const sheet = () => evaluate(`document.getElementById("panel").dataset.sheet`);
            const searchbar = await evaluate(box(".searchbar"));
            const tabs = await evaluate(box(".tab-bar"));
            check("phone: sheet starts low with the search bar on screen, tab bar at the bottom",
                await sheet() === "peek" && searchbar.top > height / 2 && searchbar.bottom < tabs.top
                && Math.round(tabs.bottom) === height && await evaluate("document.documentElement.scrollWidth <= innerWidth"));
            check("phone: the Sessions tab is there", await evaluate(`[...document.querySelectorAll(".tab")].some((tab) => tab.textContent.trim() === "Sessions" && tab.pathname === "/accounts/sessions/")`));
            await chooseCampus("tcd");
            await waitFor(summaryStartsWith("Showing"));
            await sleep(800);
            check("phone: results raise the sheet to half height", await sheet() === "half");
            await screenshot(name);
            // Tapping a result lowers the sheet, so the marker and its popup are in view above it.
            await evaluate(`document.querySelectorAll(".result-card")[1].click()`);
            await sleep(900);
            const popup = await evaluate(`(() => {
                const popup = document.querySelector(".leaflet-popup");
                const panel = document.getElementById("panel").getBoundingClientRect();
                return popup ? popup.getBoundingClientRect().bottom <= panel.top + 1 && popup.getBoundingClientRect().top >= 0 : false;
            })()`);
            check("phone: tapping a result lowers the sheet and shows its popup above it", await sheet() === "peek" && popup);
            await click("sheet-handle");
            check("phone: the handle raises the sheet and says so", await sheet() === "half"
                && await evaluate(`document.getElementById("sheet-handle").getAttribute("aria-expanded")`) === "true");
            await click("choose-location");
            check("phone: pick on map lowers the sheet", await sheet() === "peek");
            await click("choose-location");

            // Dragging with a finger. The handle is a 44 px touch target, and the top of the sheet can be dragged too.
            await send("Emulation.setTouchEmulationEnabled", {enabled: true, maxTouchPoints: 1});
            const handleHeight = (await evaluate(box("#sheet-handle"))).height;
            check("phone: the sheet handle is at least 44 px tall", handleHeight >= 44, `${handleHeight} px`);
            const controls = await evaluate(box(".panel-controls"));
            const bar = await evaluate(box(".searchbar"));
            // The padding beside the search bar: part of the sheet's top, but not a control.
            const blank = {x: Math.round(controls.left + 6), y: Math.round(bar.top + bar.height / 2)};
            await touchDrag(blank, {x: blank.x, y: blank.y - 300});
            check("phone: dragging up from the top of the sheet raises it", await sheet() !== "peek", await sheet());
            const handleBox = await evaluate(box("#sheet-handle"));
            const handleMiddle = {x: Math.round(handleBox.left + handleBox.width / 2), y: Math.round(handleBox.top + handleBox.height / 2)};
            await touchDrag(handleMiddle, {x: handleMiddle.x, y: height - 20});
            check("phone: dragging the handle down lowers the sheet", await sheet() === "peek", await sheet());
            const chip = await evaluate(box("label[for=type-library]"));
            const chipMiddle = {x: Math.round(chip.left + chip.width / 2), y: Math.round(chip.top + chip.height / 2)};
            await touchDrag(chipMiddle, {x: chipMiddle.x, y: chipMiddle.y - 300});
            check("phone: a drag that starts on a chip raises the sheet without toggling the chip",
                await sheet() !== "peek" && await evaluate(`document.getElementById("type-library").checked`), await sheet());
            const handleNow = await evaluate(box("#sheet-handle"));
            await touchDrag({x: handleMiddle.x, y: Math.round(handleNow.top + handleNow.height / 2)}, {x: handleMiddle.x, y: height - 20});
            await touchDrag({x: chipMiddle.x + 40, y: chipMiddle.y}, {x: chipMiddle.x - 120, y: chipMiddle.y});
            const scrolled = await evaluate(`document.querySelector(".chip-scroller").scrollLeft`);
            check("phone: a sideways swipe scrolls the chips and does not move the sheet", await sheet() === "peek" && scrolled > 0,
                `${await sheet()}, chips scrolled ${scrolled} px`);
            await evaluate(`document.querySelector(".chip-scroller").scrollLeft = 0`);
            // A chip tap runs a new search, and its results raise the sheet. So the chip is measured again before each tap.
            const chipNow = async () => {
                const rect = await evaluate(box("label[for=type-library]"));
                return {x: Math.round(rect.left + rect.width / 2), y: Math.round(rect.top + rect.height / 2)};
            };
            await touchTap(await chipNow());
            const untickedByTap = await waitFor(`!document.getElementById("type-library").checked`, 3000);
            await waitFor(searchDone);
            await sleep(400); // The sheet's height transition.
            await touchTap(await chipNow());
            const tickedAgain = await waitFor(`document.getElementById("type-library").checked`, 3000);
            check("phone: tapping a chip still toggles it", untickedByTap && tickedAgain,
                `first tap ${untickedByTap ? "unticked" : "missed"}, second tap ${tickedAgain ? "ticked" : "missed"}`);
            await waitFor(searchDone);
            await send("Emulation.setTouchEmulationEnabled", {enabled: false});
            continue; // The phone screenshot was taken above, with the sheet at half height.
        }
        await screenshot(name);
    }

    // The About page, still at phone width. It opens from the header and links back to the map.
    await evaluate(`document.querySelector('.app-nav a[href="/about/"]').click()`);
    await waitFor(`document.querySelector("h1")?.textContent === "About StudySmart"`);
    check("phone: header link opens the About page with no sideways scrolling",
        await evaluate("location.pathname === '/about/' && document.documentElement.scrollWidth <= innerWidth"));
    const areaRows = await waitFor(`document.querySelectorAll("#area-table tbody tr").length > 0`);
    check("About page lists study spaces per area from PostGIS", areaRows && !await evaluate(`document.getElementById("area-table").hidden`));
    await screenshot("about-phone");
    await evaluate(`document.querySelector('.tab[href="/"]').click()`);
    await waitFor(`document.getElementById("results-summary")?.textContent.includes("match your filters")`);
    check("the Map tab links back to the map", await evaluate("location.pathname === '/'"));

    // Offline. The service worker has been installed by the earlier visits. Search from Trinity,
    // go offline, then reload. The map must open from the cache and show those saved results.
    await send("Emulation.setDeviceMetricsOverride", {width: 1366, height: 900, deviceScaleFactor: 1, mobile: false});
    check("the service worker controls the page", await waitFor("!!navigator.serviceWorker.controller", 10000));
    const cachedUrls = await evaluate(`caches.keys().then(async (names) => (await Promise.all(
        names.map(async (name) => (await (await caches.open(name)).keys()).map((request) => new URL(request.url).pathname))
    )).flat())`);
    check("pages and static files are cached, but never the API or admin", cachedUrls.includes("/")
        && cachedUrls.includes("/static/spaces/js/search.js")
        && !cachedUrls.some((path) => path.startsWith("/api/") || path.startsWith("/admin/")), `${cachedUrls.length} cached`);
    await chooseCampus("tcd");
    await waitFor(summaryStartsWith("Showing"));
    const onlineCards = (await cards()).map((card) => card.id);

    const errorsBeforeOffline = consoleErrors.length;
    await setOffline(true);
    await send("Page.reload");
    await waitFor(summaryStartsWith("You're offline"));
    // The boundary overlay also shows a warning offline, so find the banner by its text.
    const offlineBannerText = `[...document.querySelectorAll("#map-messages .alert")].map((alert) => alert.textContent)
        .find((text) => text.startsWith("Offline:")) ?? ""`;
    const offlineBanner = await evaluate(offlineBannerText);
    check("offline: the map opens from the cache with the last results and a banner",
        offlineBanner.startsWith("Offline: showing results from")
        && JSON.stringify((await cards()).map((card) => card.id)) === JSON.stringify(onlineCards)
        && (await markers()).length === onlineCards.length, `${offlineBanner}; ${await summary()}`);
    await screenshot("offline");
    await send("Page.navigate", {url: `${BASE}/some-page-never-visited/`});
    await waitFor(`document.title === "Offline · StudySmart"`, 8000);
    check("offline: a page that was never saved shows the offline page", await evaluate("document.title") === "Offline · StudySmart");
    await send("Page.navigate", {url: `${BASE}/admin/login/`});
    await sleep(1500);
    check("offline: admin pages are never served from the cache",
        !await evaluate(`document.title.includes("Django") || document.title.includes("Log in")`).catch(() => false));

    await setOffline(false);
    await send("Page.navigate", {url: `${BASE}/`});
    await waitFor(summaryIncludes("match your filters"));
    // Visible alerts only. The hidden "Pick on map" banner always sits in the message area.
    const alertsOnline = await evaluate(`[...document.querySelectorAll("#map-messages .alert:not([hidden])")]
        .map((alert) => alert.textContent.trim()).join(" | ")`);
    check("back online: live results and no offline banner", alertsOnline === "" && (await markers()).length === all.count,
        `${(await markers()).length} markers; alerts: ${alertsOnline || "none"}; ${await summary()}`);
    consoleErrors.splice(errorsBeforeOffline); // Failed requests while offline are expected.

    check("no JavaScript errors outside the deliberate API failure", consoleErrors.length === 0, consoleErrors.join(" | ").slice(0, 300));
}

try {
    await run();
} catch (error) {
    failures += 1;
    console.log(`ERROR  ${error.stack}`);
} finally {
    await shutDown();
}
console.log(failures === 0 ? "All browser checks passed." : `${failures} browser check(s) failed.`);
process.exit(failures === 0 ? 0 : 1);
