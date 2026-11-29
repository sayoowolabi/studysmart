/*
 * The opening-hours line on result cards and popups, such as "Open until 18:00".
 * The server works out whether a space is open (opening_status in the API, in Dublin time).
 * This module only turns that into words. Unknown hours always say "Hours unknown" and
 * are never shown as closed.
 */
const SOON_MS = 60 * 60 * 1000; // "Closes soon" in the last hour.
const DUBLIN = "Europe/Dublin";

function clockTime(iso) {
    return new Date(iso).toLocaleTimeString("en-IE", {hour: "2-digit", minute: "2-digit", timeZone: DUBLIN});
}

function sameDublinDay(first, second) {
    const day = (date) => date.toLocaleDateString("en-IE", {timeZone: DUBLIN});
    return day(first) === day(second);
}

/* {text, state} where state is "open", "closing", "closed" or "unknown" (used for the colour). */
export function openingText(space, now = new Date()) {
    const status = space.opening_status;
    if (!status || status.open === null) {
        return {text: "Hours unknown", state: "unknown"};
    }
    if (status.open) {
        if (!status.closes_at) {
            return {text: "Open 24 hours", state: "open"};
        }
        const closes = new Date(status.closes_at);
        if (closes - now <= SOON_MS) {
            return {text: `Closes soon (${clockTime(status.closes_at)})`, state: "closing"};
        }
        return {text: `Open until ${clockTime(status.closes_at)}`, state: "open"};
    }
    if (!status.opens_at) {
        return {text: "Closed", state: "closed"};
    }
    const opens = new Date(status.opens_at);
    const day = sameDublinDay(opens, now) ? "" : `${opens.toLocaleDateString("en-IE", {weekday: "short", timeZone: DUBLIN})} `;
    return {text: `Closed · opens ${day}${clockTime(status.opens_at)}`, state: "closed"};
}
