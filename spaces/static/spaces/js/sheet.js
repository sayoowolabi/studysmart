/* AI assistance: this file was partly written with Claude. */
/*
 * The search and results panel.
 * On tablets and desktops it floats over the left of the map.
 * On phones it is a bottom sheet with three heights: peek, half and full.
 * Tapping the handle moves it up one height, and from full back down to peek.
 * The handle and the top of the sheet (the search bar and filter chips) can also be dragged
 * up or down, and the sheet then settles at the nearest height.
 * The handle is a real button, so the sheet also works with a keyboard and a screen reader.
 */
const PHONE = window.matchMedia("(max-width: 767.98px)");
const HEIGHTS = ["peek", "half", "full"];
const DRAG_THRESHOLD_PX = 6; // Smaller movements still count as a tap.

let panel = null;
let handle = null;
let drag = null; // {pointerId, startX, startY, startHeight, moved} while a finger is down on the drag area

// Starting a drag on these would get in the way of typing or choosing, so they are left out.
const NO_DRAG = "select, textarea, input:not([type=checkbox]):not([type=radio])";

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
    // The drag area is the handle plus the top of the sheet. Buttons and chips there still work with a tap.
    const dragArea = [handle, panel.querySelector(".panel-controls")];
    for (const area of dragArea) {
        area.addEventListener("pointerdown", startDrag);
        area.addEventListener("pointermove", moveDrag);
        area.addEventListener("pointerup", endDrag);
        area.addEventListener("pointercancel", cancelDrag);
    }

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

/* ---------- Dragging (phones) ---------- */

function startDrag(event) {
    if (!isPhone() || drag || event.target.closest(NO_DRAG)) {
        return;
    }
    drag = {pointerId: event.pointerId, startX: event.clientX, startY: event.clientY,
        startHeight: panel.offsetHeight, moved: false};
}

function moveDrag(event) {
    if (!drag || event.pointerId !== drag.pointerId) {
        return;
    }
    const distance = drag.startY - event.clientY; // Upwards is positive.
    if (!drag.moved) {
        const sideways = Math.abs(event.clientX - drag.startX);
        if (Math.max(sideways, Math.abs(distance)) < DRAG_THRESHOLD_PX) {
            return; // Still a tap.
        }
        if (sideways > Math.abs(distance)) {
            drag = null; // A sideways swipe, such as scrolling the chip row. Left to the browser.
            return;
        }
        drag.moved = true;
        // Keeps the moves coming here even when the finger leaves the element it started on.
        event.currentTarget.setPointerCapture(event.pointerId);
        panel.classList.add("is-dragging");
    }
    const [lowest, , highest] = snapHeights();
    panel.style.height = `${Math.min(highest, Math.max(lowest, drag.startHeight + distance))}px`;
}

function endDrag(event) {
    if (!drag || event.pointerId !== drag.pointerId) {
        return;
    }
    const {moved} = drag;
    drag = null;
    if (!moved) {
        return; // A tap. The handle's or the control's own click handler runs as usual.
    }
    // Settle at the nearest of the three heights.
    const current = panel.offsetHeight;
    const heights = snapHeights();
    const nearest = heights.indexOf(heights.reduce((best, height) => (
        Math.abs(height - current) < Math.abs(best - current) ? height : best)));
    panel.classList.remove("is-dragging");
    panel.style.height = "";
    setSheet(HEIGHTS[nearest]);
    ignoreNextClick();
}

/* The browser took over the gesture (for example to scroll the chip row), so the drag stops where it is. */
function cancelDrag(event) {
    if (drag?.moved && event.pointerId === drag.pointerId) {
        endDrag(event);
    }
    drag = null;
}

/*
 * A drag that ends on the element where it started is followed by a click, which would move the
 * sheet again or toggle a chip. That one click is ignored. A drag that ends elsewhere sends no
 * click, so the guard is removed after a moment and can never swallow a later, real tap.
 */
function ignoreNextClick() {
    const swallow = (event) => {
        event.stopImmediatePropagation();
        event.preventDefault();
    };
    window.addEventListener("click", swallow, {capture: true, once: true});
    setTimeout(() => window.removeEventListener("click", swallow, {capture: true}), 400);
}

/* The three heights in pixels. They match the --sheet-height values in map.css. */
function snapHeights() {
    const container = panel.parentElement.clientHeight;
    const rem = parseFloat(getComputedStyle(document.documentElement).fontSize);
    return [11.5 * rem, container * 0.52, container - 0.75 * rem];
}
