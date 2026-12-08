/* AI assistance: this file was partly written with Claude. */
/* The About page. Fills the table of study spaces per area from /api/areas/coverage/, where PostGIS does the counting. */
import {fetchJson} from "./api.js";
import {appendElement} from "./markers.js";

async function loadAreaStatistics() {
    const status = document.getElementById("area-status");
    const table = document.getElementById("area-table");
    let areas;
    try {
        areas = await fetchJson(status.dataset.coverageUrl);
    } catch (error) {
        console.error(error);
        status.textContent = "Area counts could not be loaded. You may be offline.";
        return;
    }
    if (areas.length === 0) {
        status.textContent = "No administrative areas have been imported.";
        return;
    }

    const body = table.querySelector("tbody");
    for (const area of areas) {
        const row = appendElement(body, "tr");
        appendElement(row, "th", area.name).scope = "row";
        for (const count of [area.library_count, area.cafe_count, area.total_count]) {
            appendElement(row, "td", String(count)).className = "text-end";
        }
    }
    status.remove();
    table.hidden = false;
}

loadAreaStatistics();
