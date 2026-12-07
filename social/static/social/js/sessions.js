/* AI assistance: this file was partly written with Claude. */
/* The study sessions page: current sessions, and a form to start one with friends. Names use textContent, never HTML. */
import {api, timeLeft} from "./session-api.js";

const MAX_INVITES = 7; // The same limit as the API.

const app = document.getElementById("sessions-app");
const {sessionsUrl, friendsUrl, pageUrl, username} = app.dataset;
const sessionList = document.getElementById("session-list");
const choices = document.getElementById("friend-choices");
const form = document.getElementById("new-session");
const startButton = document.getElementById("start-session");
const message = document.getElementById("sessions-message");

function element(tag, className, text) {
    const item = document.createElement(tag);
    item.className = className;
    if (text !== undefined) {
        item.textContent = text;
    }
    return item;
}

function sessionRow(session, username) {
    const row = element("li", "person");
    row.append(element("span", "person-initial", session.host[0].toUpperCase()));
    const text = element("div", "person-text");
    const hosting = session.host === username;
    text.append(
        element("div", "person-name", hosting ? "You are hosting" : `Hosted by ${session.host}`),
        element("div", "person-note", `${timeLeft(session.expires_at)}${session.open_now ? " · open places only" : ""}`),
    );
    const link = element("a", "btn btn-sm btn-primary", "Open");
    link.href = `${pageUrl}${session.id}/`;
    link.setAttribute("aria-label", hosting ? "Open the session you are hosting" : `Open the session hosted by ${session.host}`);
    row.append(text, link);
    return row;
}

function friendChoice(friend) {
    const item = element("li", "form-check");
    const box = element("input", "form-check-input");
    box.type = "checkbox";
    box.name = "usernames";
    box.value = friend.username;
    box.id = `invite-${friend.id}`;
    const label = element("label", "form-check-label", friend.username);
    label.htmlFor = box.id;
    item.append(box, label);
    return item;
}

function showMessage(text) {
    message.textContent = text;
}

async function load() {
    try {
        const [sessions, friends] = await Promise.all([api(sessionsUrl), api(friendsUrl)]);
        sessionList.replaceChildren(...sessions.map((session) => sessionRow(session, username)));
        if (!sessions.length) {
            sessionList.append(element("li", "person-note", sessionList.dataset.empty));
        }
        choices.replaceChildren(...friends.friends.map(friendChoice));
        document.getElementById("no-friends").hidden = friends.friends.length > 0;
        startButton.disabled = friends.friends.length === 0;
    } catch (error) {
        showMessage(error.message);
    } finally {
        sessionList.setAttribute("aria-busy", "false");
    }
}

form.addEventListener("submit", async (event) => {
    event.preventDefault();
    const usernames = [...form.querySelectorAll("[name=usernames]:checked")].map((box) => box.value);
    if (!usernames.length) {
        showMessage("Choose at least one friend.");
        return;
    }
    if (usernames.length > MAX_INVITES) {
        showMessage(`You can invite up to ${MAX_INVITES} friends.`);
        return;
    }
    startButton.disabled = true;
    showMessage("Starting the session…");
    try {
        const session = await api(sessionsUrl, "POST", {
            usernames, open_now: document.getElementById("session-open-now").checked,
        });
        window.location.assign(`${pageUrl}${session.id}/`);
    } catch (error) {
        showMessage(error.message);
        startButton.disabled = false;
    }
});

load();
