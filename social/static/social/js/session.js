/* AI assistance: this file was partly written with Claude. */
/*
 * One study session: a map of the people who shared, the suggested place and the lines to it,
 * with a panel to share or take back your own location.
 * The server does all the spatial work. This page only draws what the API returns, so a friend's
 * exact spot is never in the data unless they chose to show it.
 * Names are inserted with textContent, never as HTML.
 */
import {initSheet, expandSheet, collapseSheet, mapPadding} from "../../spaces/js/sheet.js";
import {formatTrip} from "../../spaces/js/markers.js";
import {api, timeLeft} from "./session-api.js";

const REFRESH_MS = 20000; // How often the page asks for changes while it is visible.
const DUBLIN_CENTRE = [53.3498, -6.2603];
const GEOLOCATION_OPTIONS = {enableHighAccuracy: true, timeout: 15000, maximumAge: 30000};
const GEOLOCATION_ERRORS = {
    1: "Location access was denied. You can pick your spot on the map instead.",
    2: "Your location could not be found. You can pick your spot on the map instead.",
    3: "Finding your location took too long. Try again, or pick your spot on the map.",
};

const app = document.getElementById("session-app");
const {sessionUrl, locationUrl} = app.dataset;
const byId = (id) => document.getElementById(id);

const state = {
    map: null,
    layer: null,
    timer: null,
    ended: false,
    choosing: false,
    latest: 0, // Number of the newest request. Older answers are ignored, so they never overwrite newer ones.
    fittedTo: null, // What the map was last zoomed to, so a refresh does not move the map for no reason.
};

function element(tag, className, text) {
    const item = document.createElement(tag);
    item.className = className;
    if (text !== undefined) {
        item.textContent = text;
    }
    return item;
}

/* ---------- Loading and refreshing ---------- */

/* Sends one request, then draws the answer if no newer request has started since. */
async function request(method = "GET", body = undefined) {
    const number = ++state.latest;
    const url = method === "GET" ? sessionUrl : locationUrl;
    const session = await api(url, method, body);
    if (number === state.latest && !state.ended) {
        show(session);
    }
}

async function refresh() {
    try {
        await request();
    } catch (error) {
        if (error.status === 403 || error.status === 404) {
            end(error.message);
            return;
        }
        // Offline or a server error: say so, and keep trying.
        byId("session-status").textContent = error.message;
    }
    scheduleRefresh();
}

/* Refreshes every 20 seconds, but only while the tab is visible. */
function scheduleRefresh() {
    clearTimeout(state.timer);
    if (!state.ended && !document.hidden) {
        state.timer = setTimeout(refresh, REFRESH_MS);
    }
}

document.addEventListener("visibilitychange", () => {
    if (document.hidden) {
        clearTimeout(state.timer); // Paused. Nothing is fetched while nobody is looking.
    } else if (!state.ended) {
        refresh(); // Catch up straight away when the tab comes back.
    }
});

function end(message) {
    state.ended = true;
    clearTimeout(state.timer);
    stopChoosing();
    byId("session-status").textContent = message;
    byId("share-controls").hidden = true;
}

/* ---------- The panel ---------- */

function statusText(session) {
    const shared = session.members.filter((person) => person.has_shared).length;
    if (session.state === "suggested") {
        const minutes = session.members.map((person) => person.walking_minutes ?? 0);
        return `Meet at ${session.suggested_space.name}. The longest walk is about ${Math.max(...minutes)} min.`;
    }
    if (session.state === "no_space_found") {
        return `No ${session.open_now ? "open " : ""}study space within 5 km of the middle of the group.`;
    }
    return `Waiting for at least 2 people to share where they are. ${shared} of ${session.members.length} have shared.`;
}

function memberNote(person) {
    if (!person.has_shared) {
        return "Has not shared yet";
    }
    // The distance only comes with your own trip, or a friend who shows their exact spot.
    let trip = "Shared";
    if (person.walking_minutes !== null) {
        trip = person.distance_m === null ? `~${person.walking_minutes} min walk` : formatTrip(person);
    }
    const parts = [trip];
    if (person.is_you) {
        parts.push(person.show_exact ? "friends see your exact spot" : "friends only see your walking time");
    } else if (!person.show_exact) {
        parts.push("exact spot hidden");
    }
    return parts.join(" · ");
}

function memberRow(person) {
    const row = element("li", "person");
    row.append(element("span", `person-initial${person.is_you ? " person-initial--you" : ""}`,
        person.username[0].toUpperCase()));
    const text = element("div", "person-text");
    text.append(
        element("div", "person-name", person.is_you ? `${person.username} (you)` : person.username),
        element("div", "person-note", memberNote(person)),
    );
    row.append(text);
    return row;
}

function show(session) {
    if (new Date(session.expires_at) <= Date.now()) {
        end("This study session has ended.");
        return;
    }
    const host = session.members.find((person) => person.username === session.host);
    byId("session-meta").textContent = [
        host?.is_you ? "You are hosting" : `Hosted by ${session.host}`,
        timeLeft(session.expires_at),
        session.open_now ? "open places only" : "",
    ].filter(Boolean).join(" · ");
    byId("session-status").textContent = statusText(session);

    const space = session.suggested_space;
    byId("suggestion").hidden = !space;
    if (space) {
        byId("suggestion-name").textContent = `${space.name} (${space.space_type === "cafe" ? "café" : "library"})`;
        byId("suggestion-address").textContent = space.address || "";
    }
    byId("member-list").replaceChildren(...session.members.map(memberRow));

    const you = session.members.find((person) => person.is_you);
    byId("share-controls").hidden = false;
    byId("stop-sharing").hidden = !you?.has_shared;
    byId("share-location").lastChild.textContent = you?.has_shared ? " Update my location" : " Share my location";
    draw(session);
}

/* ---------- The map ---------- */

function createMap() {
    const map = L.map("map", {zoomControl: false}).setView(DUBLIN_CENTRE, 13);
    L.control.zoom({position: "topright"}).addTo(map);
    L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
        maxZoom: 19,
        referrerPolicy: "strict-origin-when-cross-origin", // See map.js: OSM needs a Referer.
        attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors',
    }).addTo(map);
    map.on("click", (event) => {
        if (state.choosing) {
            stopChoosing();
            share(event.latlng.lat, event.latlng.lng);
        }
    });
    return map;
}

function draw(session) {
    state.layer.clearLayers();
    const points = [];
    const space = session.suggested_space;
    if (space) {
        const kind = space.space_type === "cafe" ? "cafe" : "library";
        const icon = element("span", `space-marker space-marker--${kind} space-marker--highlight`, kind === "cafe" ? "C" : "L");
        const popup = element("div", "space-popup");
        popup.append(element("h2", "", space.name), element("p", "", space.address || ""));
        const point = [space.latitude, space.longitude];
        L.marker(point, {icon: L.divIcon({html: icon, className: "", iconSize: [30, 30]}),
            title: `Suggested place: ${space.name}`, zIndexOffset: 1000}).bindPopup(popup).addTo(state.layer);
        points.push(point);
    }
    for (const person of session.members) {
        if (!person.location) {
            continue; // Not shared, or shared without the exact spot.
        }
        if (person.line) {
            // The straight line from this person to the suggested place, worked out by PostGIS (ST_MakeLine).
            L.geoJSON(person.line, {
                interactive: false,
                style: {color: person.is_you ? "#5a54d6" : "#302b85", weight: 3, dashArray: "6 6"},
            }).addTo(state.layer);
        }
        const point = [person.location.lat, person.location.lng];
        const icon = element("span", `member-marker${person.is_you ? " member-marker--you" : ""}`, person.username[0].toUpperCase());
        const name = person.is_you ? "You" : person.username;
        L.marker(point, {icon: L.divIcon({html: icon, className: "", iconSize: [28, 28]}), title: name})
            .bindTooltip(element("span", "", name), {direction: "top", offset: [0, -14]})
            .addTo(state.layer);
        points.push(point);
    }
    fitMap(points, `${space?.id}|${points.length}`);
}

/* Zooms to everyone on the map, but only when what is on it has changed. */
function fitMap(points, key) {
    if (!points.length || key === state.fittedTo) {
        return;
    }
    state.fittedTo = key;
    if (points.length === 1) {
        state.map.setView(points[0], 15);
    } else {
        state.map.fitBounds(points, {...mapPadding(), maxZoom: 16});
    }
}

/* ---------- Sharing ---------- */

function showShareError(message) {
    const box = byId("share-error");
    box.textContent = message;
    box.hidden = !message;
}

function setBusy(busy) {
    for (const id of ["share-location", "choose-location", "stop-sharing"]) {
        byId(id).disabled = busy;
    }
}

/* Sends the location only after a tap. "Exact spot" is sent every time, so it is never on by accident. */
async function share(lat, lng) {
    showShareError("");
    setBusy(true);
    try {
        await request("POST", {lat, lng, show_exact: byId("show-exact").checked});
        expandSheet();
    } catch (error) {
        showShareError(error.message);
    } finally {
        setBusy(false);
    }
}

function shareMyLocation() {
    showShareError("");
    if (!("geolocation" in navigator)) {
        showShareError("This browser cannot share your location. Pick your spot on the map instead.");
        return;
    }
    if (!window.isSecureContext) {
        showShareError("Your location can only be used over a secure (HTTPS) connection. Pick your spot on the map instead.");
        return;
    }
    setBusy(true);
    navigator.geolocation.getCurrentPosition(
        (position) => share(position.coords.latitude, position.coords.longitude),
        (error) => {
            setBusy(false);
            showShareError(GEOLOCATION_ERRORS[error.code] || GEOLOCATION_ERRORS[2]);
        },
        GEOLOCATION_OPTIONS,
    );
}

async function stopSharing() {
    showShareError("");
    setBusy(true);
    try {
        await request("DELETE");
    } catch (error) {
        showShareError(error.message);
    } finally {
        setBusy(false);
    }
}

function startChoosing() {
    state.choosing = true;
    state.map.getContainer().classList.add("map--choosing");
    byId("choose-banner").hidden = false;
    byId("choose-label").textContent = "Cancel picking";
    byId("choose-location").setAttribute("aria-pressed", "true");
    collapseSheet(); // On phones the sheet moves down, so the map can be tapped.
}

function stopChoosing() {
    if (!state.choosing) {
        return;
    }
    state.choosing = false;
    state.map.getContainer().classList.remove("map--choosing");
    byId("choose-banner").hidden = true;
    byId("choose-label").textContent = "Pick on map";
    byId("choose-location").setAttribute("aria-pressed", "false");
}

/* ---------- Start ---------- */

function start() {
    if (typeof L === "undefined") {
        byId("session-status").textContent = "The map could not be loaded. Check your connection and refresh.";
        return;
    }
    state.map = createMap();
    state.layer = L.layerGroup().addTo(state.map);
    initSheet();
    byId("share-location").addEventListener("click", shareMyLocation);
    byId("choose-location").addEventListener("click", () => (state.choosing ? stopChoosing() : startChoosing()));
    byId("cancel-choosing").addEventListener("click", stopChoosing);
    byId("stop-sharing").addEventListener("click", stopSharing);
    document.addEventListener("keydown", (event) => {
        if (event.key === "Escape") {
            stopChoosing();
        }
    });
    refresh();
}

start();
