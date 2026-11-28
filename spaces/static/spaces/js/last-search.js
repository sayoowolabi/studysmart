/*
 * Keeps the results of the last successful search in the browser's localStorage,
 * so the map can still show them when there is no connection.
 * Only one search is kept. Each new search replaces the one before.
 * Storage can be blocked or full (for example in private browsing). Then nothing is
 * saved and the map simply works without this feature.
 */
const STORAGE_KEY = "studysmart:last-search";

/*
 * Saves the results shown on the map. Empty results are not saved, so the last
 * search with something in it is what comes back offline.
 * origin is {lat, lng} of the starting point, or null for the all-spaces view.
 */
export function saveLastSearch({spaces, numbered, summary, origin}) {
    if (spaces.length === 0) {
        return;
    }
    const saved = {savedAt: new Date().toISOString(), spaces, numbered, summary, origin};
    try {
        localStorage.setItem(STORAGE_KEY, JSON.stringify(saved));
    } catch (error) {
        console.warn("The last search could not be saved for offline use.", error);
    }
}

/* Returns the saved search, or null if there is none or it cannot be read. */
export function loadLastSearch() {
    try {
        const saved = JSON.parse(localStorage.getItem(STORAGE_KEY));
        return Array.isArray(saved?.spaces) && saved.spaces.length > 0 ? saved : null;
    } catch {
        return null;
    }
}

/* "14:32" for a search saved today, or "14:32 on 27 Nov" for an older one. */
export function savedTimeText(savedAt) {
    const date = new Date(savedAt);
    const time = date.toLocaleTimeString("en-IE", {hour: "2-digit", minute: "2-digit"});
    if (date.toDateString() === new Date().toDateString()) {
        return time;
    }
    return `${time} on ${date.toLocaleDateString("en-IE", {day: "numeric", month: "short"})}`;
}
