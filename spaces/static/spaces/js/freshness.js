/*
 * The "Study spaces updated 3 hours ago" line under the map legend.
 * It asks /api/sync-status/ when the libraries and cafés were last synced from their live
 * APIs. The line stays hidden when that is unknown (for example data imported only from
 * the saved snapshot) or when the request fails, such as when the device is offline.
 */
import {fetchJson} from "./api.js";

const relativeTime = new Intl.RelativeTimeFormat("en-IE", {numeric: "auto"});

/* "5 minutes ago", "3 hours ago" or "2 days ago". */
export function timeAgo(date, now = new Date()) {
    const minutes = Math.round((now - date) / 60000);
    if (minutes < 60) {
        return relativeTime.format(-Math.max(minutes, 1), "minute");
    }
    const hours = Math.round(minutes / 60);
    if (hours < 48) {
        return relativeTime.format(-hours, "hour");
    }
    return relativeTime.format(-Math.round(hours / 24), "day");
}

export async function showDataFreshness(statusUrl) {
    const line = document.getElementById("data-freshness");
    try {
        const status = await fetchJson(statusUrl);
        if (!status.data_refreshed_at) {
            return;
        }
        const refreshed = new Date(status.data_refreshed_at);
        line.textContent = `Study spaces updated ${timeAgo(refreshed)}`;
        line.title = `Last synced from the live sources on ${refreshed.toLocaleString("en-IE")}`;
        line.hidden = false;
    } catch (error) {
        console.warn("The data refresh time could not be loaded.", error);
    }
}
