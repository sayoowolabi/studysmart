/* AI assistance: this file was written with Claude. */
/*
 * The search and results panel.
 * On tablets and desktops it floats over the left of the map.
 * On phones it is a bottom sheet with three heights: peek, half and full.
 * Tapping the handle moves it up one height, and from full back down to peek.
 * The handle can also be dragged, and the sheet then settles at the nearest height.
 * The handle is a real button, so the sheet also works with a keyboard and a screen reader.
 */
const PHONE = window.matchMedia("(max-width: 767.98px)");
const HEIGHTS = ["peek", "half", "full"];
const DRAG_THRESHOLD_PX = 6; // Smaller movements still count as a tap.

let panel = null;
let handle = null;
let drag = null; // {startY, startHeight, moved} while the handle is held down

export function isPhone() {
    return PHONE.matches;
}

export function initSheet() {
    panel = document.getElementById("panel");
    handle = document.getElementById("sheet-handle");

    handle.addEventListener("click", () => {
        const next = HEIGHTS[(HEIGHTS.indexOf(panel.dataset.sheet) + 1) % HEIGHTS.length];
        setSheet(next);
    });
    handle.addEventListener("pointerdown", startDrag);
    handle.addEventListener("pointermove", moveDrag);
    handle.addEventListener("pointerup", endDrag);
    handle.addEventListener("pointercancel", endDrag);

    // Tabbing into the hidden part of the sheet raises it, so the focused control is on screen.
    panel.addEventListener("focusin", (event) => {
        if (event.target !== handle && !panel.querySelector(".panel-controls").contains(event.target)) {
            expandSheet();
        }
    });
    // "More filters" needs the room of the full sheet. The study session page has no filters.
    document.getElementById("filters-details")?.addEventListener("toggle", (event) => {
        if (event.target.open && isPhone()) {
            setSheet("full");
        }
    });
}

export function setSheet(height) {
    panel.dataset.sheet = height;
    handle.setAttribute("aria-expanded", String(height !== "peek"));
    // The page names what the sheet holds in data-contents, such as "the results".
    const contents = handle.dataset.contents ?? "the results";
    handle.firstElementChild.textContent = `${height === "full" ? "Show less" : "Show more"} of ${contents}`;
    if (height === "peek") {
        panel.scrollTop = 0; // The search bar stays in view.
    }
}

/* Raises the sheet to half height on phones, for example when new results arrive. */
export function expandSheet() {
    if (isPhone() && panel.dataset.sheet === "peek") {
        setSheet("half");
    }
}

/* Lowers the sheet on phones, so the map can be seen and tapped. */
export function collapseSheet() {
    if (isPhone()) {
        setSheet("peek");
    }
}

/*
 * Padding for map.fitBounds, so results never end up hidden under the panel.
 * On phones it allows for the sheet at half height, where it sits after a search.
 */
export function mapPadding() {
    if (isPhone()) {
        const [, halfSheet] = snapHeights();
        return {paddingTopLeft: [30, 60], paddingBottomRight: [30, halfSheet + 20]};
    }
    return {paddingTopLeft: [panel.getBoundingClientRect().right + 30, 40], paddingBottomRight: [70, 40]};
}

/* ---------- Dragging the handle (phones) ---------- */

function startDrag(event) {
    if (!isPhone()) {
        return;
    }
    drag = {startY: event.clientY, startHeight: panel.offsetHeight, moved: false};
    handle.setPointerCapture(event.pointerId);
}

function moveDrag(event) {
    if (!drag) {
        return;
    }
    const distance = drag.startY - event.clientY; // Upwards is positive.
    if (!drag.moved && Math.abs(distance) < DRAG_THRESHOLD_PX) {
        return;
    }
    drag.moved = true;
    panel.classList.add("is-dragging");
    const [lowest, , highest] = snapHeights();
    panel.style.height = `${Math.min(highest, Math.max(lowest, drag.startHeight + distance))}px`;
}

function endDrag() {
    if (!drag) {
        return;
    }
    const {moved} = drag;
    drag = null;
    if (!moved) {
        return; // A tap. The click handler moves the sheet.
    }
    // Settle at the nearest of the three heights.
    const current = panel.offsetHeight;
    const heights = snapHeights();
    const nearest = heights.indexOf(heights.reduce((best, height) => (
        Math.abs(height - current) < Math.abs(best - current) ? height : best)));
    panel.classList.remove("is-dragging");
    panel.style.height = "";
    setSheet(HEIGHTS[nearest]);
    // The browser still sends a click after the drag. This stops it moving the sheet again.
    handle.addEventListener("click", (event) => event.stopImmediatePropagation(), {capture: true, once: true});
}

/* The three heights in pixels. They match the --sheet-height values in map.css. */
function snapHeights() {
    const container = panel.parentElement.clientHeight;
    const rem = parseFloat(getComputedStyle(document.documentElement).fontSize);
    return [10.25 * rem, container * 0.52, container - 0.75 * rem];
}
