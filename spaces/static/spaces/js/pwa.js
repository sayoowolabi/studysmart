/*
 * Progressive Web App features used by every page.
 * 1. Registers the service worker (spaces/templates/spaces/sw.js) that lets StudySmart open offline.
 *    Browsers only allow service workers on HTTPS or on localhost. Anywhere else the site
 *    still works as a normal web page.
 * 2. Shows the "Install app" button when the browser says StudySmart can be installed.
 *    Chrome and Edge announce this with a beforeinstallprompt event. Safari on iPhone never
 *    does, so the About page explains how to add StudySmart to the home screen there.
 */
const serviceWorkerUrl = document.body.dataset.swUrl;

if ("serviceWorker" in navigator && serviceWorkerUrl) {
    // After the page has loaded, so caching the app shell never slows the first visit.
    window.addEventListener("load", () => {
        navigator.serviceWorker.register(serviceWorkerUrl).catch((error) => {
            console.warn("The service worker could not be registered. Offline use is unavailable.", error);
        });
    });
}

const installButton = document.getElementById("install-button");
let installPrompt = null; // The browser's saved install offer, kept until the button is pressed.

window.addEventListener("beforeinstallprompt", (event) => {
    event.preventDefault(); // Show our own button instead of the browser's banner.
    installPrompt = event;
    if (installButton) {
        installButton.hidden = false;
    }
});

installButton?.addEventListener("click", () => {
    if (!installPrompt) {
        return;
    }
    installButton.hidden = true;
    installPrompt.prompt(); // Opens the browser's own install dialog.
    installPrompt = null; // An offer can only be used once. If cancelled, the browser offers it again later.
});

// Installed (by the button or the browser menu), so the button is no longer needed.
window.addEventListener("appinstalled", () => {
    installPrompt = null;
    if (installButton) {
        installButton.hidden = true;
    }
});
