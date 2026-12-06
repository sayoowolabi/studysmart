/*
 * Entry point for the StudySmart map. It creates the Leaflet map and starts the other modules.
 *   api.js      sends requests to the Django REST API
 *   markers.js  draws the study-space markers and popups
 *   search.js   runs the search panel (location, radius, filters and results)
 *   sheet.js    moves the panel up and down as a bottom sheet on phones
 *   areas.js    shows the area boundary overlay
 *   status.js   shows loading, empty and error messages over the map
 *   freshness.js shows when the data was last synced from the live sources
 */
import {loadAreaBoundaries} from "./areas.js";
import {showDataFreshness} from "./freshness.js";
import {createSpaceLayers} from "./markers.js";
import {initSearch} from "./search.js";
import {initSheet} from "./sheet.js";
import {showWarning} from "./status.js";

const DUBLIN_CENTRE = [53.3498, -6.2603]; // Leaflet uses [latitude, longitude].
const DEFAULT_ZOOM = 13;

function createMap(mapElement) {
    // The panel covers the top left of the map, so the zoom buttons go top right, above the layer button.
    const map = L.map(mapElement, {zoomControl: false}).setView(DUBLIN_CENTRE, DEFAULT_ZOOM);
    L.control.zoom({position: "topright"}).addTo(map);
    L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
        maxZoom: 19,
        // OSM's tile policy blocks browser requests without a Referer. Django's default
        // "same-origin" policy sends none to other sites, so tiles send just our origin.
        referrerPolicy: "strict-origin-when-cross-origin",
        attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors',
    }).addTo(map);
    return map;
}

function start() {
    if (typeof L === "undefined") {
        showWarning("The map library could not be loaded. Check your connection and refresh.", "danger");
        return;
    }
    const mapElement = document.getElementById("map");
    // API URLs come from Django's {% url %} tags as data- attributes.
    const urls = mapElement.dataset;
    const map = createMap(mapElement);
    initSheet();
    initSearch(map, createSpaceLayers(map), urls);
    loadAreaBoundaries(map, urls.areasUrl);
    showDataFreshness(urls.syncStatusUrl);
}

start();
