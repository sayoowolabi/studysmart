// AI assistance: this file was partly written with Claude.
// Browser tests for the study session pages (issue #30).
//
// Two temporary accounts are made through the sign-up form. "A" uses the page in a headless
// browser. "B" is played by this script through the API. Both accounts are deleted at the end,
// which also deletes their friendship and the session.
//
// Same requirements as map-ui.test.mjs: Node 22 or later, Chrome, Chromium or Edge, and
// StudySmart running with the source snapshots imported. Run it from the repository root with
//   node frontend-tests/session-ui.test.mjs
//
// Optional environment variables: STUDYSMART_URL (default http://localhost:8000), BROWSER,
// BLOCK_MAP_TILES ("1" blocks OpenStreetMap tile downloads, used in CI) and SCREENSHOT_DIR
// for desktop and phone screenshots of the session page.
import {spawn} from "node:child_process";
import {randomBytes} from "node:crypto";
import {existsSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync} from "node:fs";
import {tmpdir} from "node:os";
import {join} from "node:path";

const BASE = (process.env.STUDYSMART_URL || "http://localhost:8000").replace(/\/$/, "");
const SCREENSHOT_DIR = process.env.SCREENSHOT_DIR || "";
const A_SPOT = {latitude: 53.34371, longitude: -6.25443}; // Trinity College.
const B_SPOT = {lat: 53.3438, lng: -6.2700}; // About 1 km west, near Christ Church.
const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

/* ---------- Browser and DevTools connection (a smaller copy of map-ui.test.mjs) ---------- */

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

const profileDir = mkdtempSync(join(tmpdir(), "studysmart-session-test-"));
const browserArgs = [
    "--headless=new", "--disable-gpu", "--no-first-run", "--no-default-browser-check",
    "--remote-debugging-port=0", `--user-data-dir=${profileDir}`, "--window-size=1366,900", "about:blank",
];
if (process.platform === "linux" && process.env.CI) {
    browserArgs.unshift("--no-sandbox");
}
const browser = spawn(findBrowser(), browserArgs, {stdio: ["ignore", "ignore", "ignore"]});

let socket;
let nextId = 0;
const pending = new Map();
const consoleErrors = [];

function send(method, params = {}) {
    return new Promise((resolve, reject) => {
        const id = ++nextId;
        pending.set(id, {resolve, reject});
        socket.send(JSON.stringify({id, method, params}));
    });
}

async function connect() {
    const portFile = join(profileDir, "DevToolsActivePort");
    const deadline = Date.now() + 30000;
    while (!existsSync(portFile)) {
        if (Date.now() > deadline) {
            throw new Error("The browser did not start within 30 s.");
        }
        await sleep(100);
    }
    await sleep(100);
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
        rmSync(profileDir, {recursive: true, force: true, maxRetries: 10, retryDelay: 200});
    } catch (error) {
        console.warn(`Could not remove the temporary browser profile ${profileDir}: ${error.code}`);
    }
}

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

async function open(path) {
    await send("Page.navigate", {url: BASE + path});
    await waitFor(`document.readyState === "complete"`);
}

const text = (id) => evaluate(`document.getElementById("${id}").textContent.trim()`);
const click = (id) => evaluate(`document.getElementById("${id}").click()`);
const status = () => text("session-status");
const statusStartsWith = (start) => `document.getElementById("session-status").textContent.trim().startsWith(${JSON.stringify(start)})`;
const memberMarkers = () => evaluate(`document.querySelectorAll(".leaflet-marker-pane .member-marker").length`);
const lines = () => evaluate(`document.querySelectorAll(".leaflet-overlay-pane path").length`);
const memberNotes = () => evaluate(`[...document.querySelectorAll("#member-list .person")].map((row) => row.textContent.trim().replace(/\\s+/g, " "))`);

async function clickAt({x, y}) {
    for (const type of ["mousePressed", "mouseReleased"]) {
        await send("Input.dispatchMouseEvent", {type, x, y, button: "left", clickCount: 1});
    }
}

async function screenshot(name) {
    if (SCREENSHOT_DIR) {
        await sleep(1500); // Lets map tiles load.
        mkdirSync(SCREENSHOT_DIR, {recursive: true});
        const {data} = await send("Page.captureScreenshot", {format: "png"});
        writeFileSync(join(SCREENSHOT_DIR, `${name}.png`), Buffer.from(data, "base64"));
    }
}

/* Pretends the tab is hidden or visible. A headless browser has no real tab to switch away from. */
const setHidden = (hidden) => evaluate(`(() => {
    Object.defineProperty(document, "hidden", {configurable: true, get: () => ${hidden}});
    document.dispatchEvent(new Event("visibilitychange"));
    return true;
})()`);

/* ---------- Accounts, played by this script ---------- */

/* One person's cookies, kept between requests like a browser would. */
class Person {
    constructor(username) {
        this.username = username;
        this.password = randomBytes(18).toString("base64url");
        this.cookies = {};
    }

    async request(path, {method = "GET", form, json} = {}) {
        const headers = {Cookie: Object.entries(this.cookies).map(([name, value]) => `${name}=${value}`).join("; ")};
        let body;
        if (form) {
            headers["Content-Type"] = "application/x-www-form-urlencoded";
            body = new URLSearchParams({csrfmiddlewaretoken: this.cookies.csrftoken, ...form});
        } else if (json) {
            headers["Content-Type"] = "application/json";
            body = JSON.stringify(json);
        }
        if (method !== "GET") {
            headers["X-CSRFToken"] = this.cookies.csrftoken;
        }
        const response = await fetch(BASE + path, {method, headers, body, redirect: "manual"});
        for (const cookie of response.headers.getSetCookie()) {
            const [pair] = cookie.split(";");
            const [name, value] = pair.split("=");
            this.cookies[name] = value;
        }
        return response;
    }

    async api(path, method = "GET", json = undefined) {
        const response = await this.request(path, {method, json});
        if (!response.ok) {
            throw new Error(`${method} ${path} answered ${response.status}: ${(await response.text()).slice(0, 200)}`);
        }
        return response.status === 204 ? null : response.json();
    }

    async signUp() {
        await this.request("/accounts/signup/"); // Sets the CSRF cookie.
        const response = await this.request("/accounts/signup/", {
            method: "POST", form: {username: this.username, password1: this.password, password2: this.password},
        });
        if (response.status !== 302 || !this.cookies.sessionid) {
            throw new Error(`Sign-up for ${this.username} answered ${response.status}.`);
        }
        this.created = true;
    }

    async deleteAccount() {
        if (this.created) {
            const response = await this.request("/accounts/delete/", {method: "POST", form: {password: this.password}});
            if (response.status !== 302) {
                console.warn(`Could not delete the test account ${this.username} (HTTP ${response.status}).`);
            }
        }
    }
}

/* ---------- Checks ---------- */

let failures = 0;
function check(name, ok, detail = "") {
    console.log(`${ok ? "PASS" : "FAIL"}  ${name}${ok ? "" : `  ${detail}`}`);
    if (!ok) failures += 1;
}

const suffix = randomBytes(3).toString("hex");
const a = new Person(`ss_test_a_${suffix}`);
const b = new Person(`ss_test_b_${suffix}`);

async function run() {
    await a.signUp();
    await b.signUp();
    const request = await a.api("/api/friends/", "POST", {username: b.username});
    await b.api(`/api/friends/${request.id}/accept/`, "POST");

    await connect();
    await send("Runtime.enable");
    await send("Page.enable");
    // The window size flag is not always honoured in headless mode, so the page size is set here.
    await send("Emulation.setDeviceMetricsOverride", {width: 1366, height: 900, deviceScaleFactor: 1, mobile: false});
    if (process.env.BLOCK_MAP_TILES === "1") {
        await send("Network.enable");
        await send("Network.setBlockedURLs", {urls: ["*tile.openstreetmap.org*"]});
    }
    // The browser is logged in as A, and its location is set to Trinity College.
    await send("Network.setCookie", {name: "sessionid", value: a.cookies.sessionid, url: BASE});
    await send("Browser.grantPermissions", {origin: BASE, permissions: ["geolocation"]});
    await send("Emulation.setGeolocationOverride", {...A_SPOT, accuracy: 20});

    // 1. Start a session from the sessions page.
    await open("/accounts/sessions/");
    const listed = await waitFor(`document.querySelector('#friend-choices input[value="${b.username}"]')`);
    check("sessions page lists the friend to invite", listed);
    await evaluate(`document.querySelector('#friend-choices input[value="${b.username}"]').click()`);
    await click("start-session");
    const opened = await waitFor(`/\\/accounts\\/sessions\\/\\d+\\/$/.test(location.pathname) && document.readyState === "complete"`);
    check("starting a session opens its page", opened, await evaluate("location.pathname"));
    const sessionId = (await evaluate("location.pathname")).match(/(\d+)\/$/)[1];
    await waitFor(statusStartsWith("Waiting"));
    check("nobody has shared yet", (await status()).includes("0 of 2"), await status());
    check("exact spot starts unticked", !(await evaluate(`document.getElementById("show-exact").checked`)));
    check("nothing is drawn before anyone shares", (await memberMarkers()) === 0);

    // 2. A shares with the Share button (the browser's location).
    await click("share-location");
    await waitFor(statusStartsWith("Waiting") + ` && document.getElementById("session-status").textContent.includes("1 of 2")`);
    check("sharing updates the status", (await status()).includes("1 of 2"), await status());
    check("your own dot is on the map", (await memberMarkers()) === 1);
    check("Stop sharing appears once you have shared", !(await evaluate(`document.getElementById("stop-sharing").hidden`)));
    const aShared = await b.api(`/api/sessions/${sessionId}/`);
    check("friends do not get your exact spot unless you tick it",
        aShared.members.find((person) => person.username === a.username).location === null);

    // 3. B shares without the exact spot. The page picks it up on its own within 20 s.
    await b.api(`/api/sessions/${sessionId}/location/`, "POST", B_SPOT);
    const refreshed = await waitFor(statusStartsWith("Meet at"), 25000);
    check("the page refreshes by itself and shows the suggestion", refreshed, await status());
    const expected = (await b.api(`/api/sessions/${sessionId}/`)).suggested_space;
    check("the suggested place matches the API", (await text("suggestion-name")).startsWith(expected?.name ?? "?"),
        `${await text("suggestion-name")} vs ${expected?.name}`);
    const notes = await memberNotes();
    const bNote = notes.find((note) => note.includes(b.username)) ?? "";
    check("a friend who hides their spot shows walking time only", /~\d+ min walk · exact spot hidden/.test(bNote)
        && !/\d k?m · /.test(bNote), bNote);
    const aNote = notes.find((note) => note.includes(a.username)) ?? "";
    check("your own row shows distance and walking time", /\d+(\.\d)? k?m · ~\d+ min walk/.test(aNote), aNote);
    check("a hidden friend has no dot and no line", (await memberMarkers()) === 1 && (await lines()) === 1,
        `${await memberMarkers()} dots, ${await lines()} lines`);

    // 4. No requests while the tab is hidden, and one straight away when it comes back.
    await evaluate(`(() => {
        window.sessionRequests = 0;
        const realFetch = window.fetch;
        window.fetch = (url, ...rest) => {
            if (String(url).includes("/api/sessions/")) window.sessionRequests += 1;
            return realFetch(url, ...rest);
        };
        return true;
    })()`);
    await setHidden(true);
    await b.api(`/api/sessions/${sessionId}/location/`, "POST", {...B_SPOT, show_exact: true});
    await sleep(22000);
    check("no refresh while the tab is hidden", (await evaluate("window.sessionRequests")) === 0,
        `${await evaluate("window.sessionRequests")} requests`);
    await setHidden(false);
    const caughtUp = await waitFor(`window.sessionRequests >= 1 && document.querySelectorAll(".leaflet-marker-pane .member-marker").length === 2`, 5000);
    check("coming back refreshes at once and shows the friend who now shows their spot", caughtUp,
        `${await evaluate("window.sessionRequests")} requests, ${await memberMarkers()} dots`);
    check("each person who shows their spot has a line", (await lines()) === 2, `${await lines()} lines`);

    // 5. Stop sharing, then share again by picking a point on the map.
    await click("stop-sharing");
    await waitFor(`document.getElementById("session-status").textContent.includes("1 of 2")`);
    check("stopping sharing takes the suggestion away", (await status()).includes("1 of 2"), await status());
    check("Stop sharing hides again", await evaluate(`document.getElementById("stop-sharing").hidden`));
    await click("choose-location");
    check("Pick on map shows the banner", !(await evaluate(`document.getElementById("choose-banner").hidden`)));
    const point = await evaluate(`(() => {
        const map = document.getElementById("map").getBoundingClientRect();
        const panel = document.getElementById("panel").getBoundingClientRect();
        return {x: Math.round((panel.right + map.right) / 2), y: Math.round(map.top + map.height / 2)};
    })()`);
    await clickAt(point);
    const picked = await waitFor(statusStartsWith("Meet at"), 10000);
    check("picking a point on the map shares it", picked, await status());

    await screenshot("session-desktop");

    // 6. Phone layout: the panel is a bottom sheet and the Sessions tab is marked.
    await send("Emulation.setDeviceMetricsOverride", {width: 390, height: 844, deviceScaleFactor: 2, mobile: true});
    await open(`/accounts/sessions/${sessionId}/`);
    await waitFor(statusStartsWith("Meet at"));
    const phone = await evaluate(`(() => {
        const panel = document.getElementById("panel").getBoundingClientRect();
        const tabs = document.querySelector(".tab-bar").getBoundingClientRect();
        return {sheetLeft: panel.left, sheetWidth: panel.width, gap: Math.abs(tabs.top - panel.bottom),
            tab: document.querySelector('.tab[aria-current="page"]')?.textContent.trim(),
            handle: document.getElementById("sheet-handle").textContent.trim()};
    })()`);
    check("on phones the panel is a sheet above the tab bar", phone.sheetLeft === 0 && phone.sheetWidth === 390 && phone.gap < 2,
        JSON.stringify(phone));
    check("the Sessions tab is marked as the current page", phone.tab === "Sessions", phone.tab);
    await screenshot("session-phone");
    check("the sheet handle names the session", phone.handle === "Show more of the session", phone.handle);
    await send("Emulation.setDeviceMetricsOverride", {width: 1366, height: 900, deviceScaleFactor: 1, mobile: false});

    // 7. The list shows the session, and a missing session says so.
    await open("/accounts/sessions/");
    await waitFor(`document.querySelector("#session-list a")`);
    check("the sessions list shows the session you host", (await text("session-list")).includes("You are hosting"));
    await open("/accounts/sessions/999999999/");
    await waitFor(statusStartsWith("This study session"));
    check("a missing session says it has ended", (await status()).includes("ended or does not exist"), await status());
    check("a missing session has no share buttons", await evaluate(`document.getElementById("share-controls").hidden`));

    check("no JavaScript errors", consoleErrors.length === 0, consoleErrors.join(" | ").slice(0, 300));
}

try {
    await run();
} catch (error) {
    failures += 1;
    console.log(`ERROR  ${error.stack}`);
} finally {
    if (socket) await shutDown();
    else browser.kill();
    await a.deleteAccount();
    await b.deleteAccount();
}
console.log(failures === 0 ? "All session browser checks passed." : `${failures} session browser check(s) failed.`);
process.exit(failures === 0 ? 0 : 1);
