/* AI assistance: this file was partly written with Claude. */
/* The friends page. Usernames are inserted with textContent, never as HTML. */

const app = document.getElementById("friends-app");
const csrfToken = app.querySelector("[name=csrfmiddlewaretoken]").value;
const message = document.getElementById("friend-message");
const result = document.getElementById("friend-result");
const friendsUrl = app.dataset.friendsUrl;
let searchNumber = 0;

const NOTES = {
    none: "Not friends yet",
    self: "This is you",
    friend: "Your friend",
    sent: "Request sent",
    received: "Wants to be your friend",
};

/* Sends one request. Throws an Error whose message can be shown to the user. */
async function api(url, method = "GET", body) {
    let response;
    try {
        response = await fetch(url, {
            method,
            headers: {Accept: "application/json", "Content-Type": "application/json", "X-CSRFToken": csrfToken},
            body: body && JSON.stringify(body),
        });
    } catch {
        throw new Error("You seem to be offline. Please try again when you are connected.");
    }
    if (response.ok) {
        return response.status === 204 ? null : response.json();
    }
    if (response.status === 429) {
        throw new Error("Too many tries. Please wait a minute and try again.");
    }
    if (response.status === 403) {
        throw new Error("Please reload the page and log in again.");
    }
    if (response.status === 404 && (method === "DELETE" || url.endsWith("/accept/"))) {
        throw new Error("That request is no longer there.");
    }
    const data = await response.json().catch(() => ({}));
    throw new Error(data.username?.[0] ?? data.detail ?? "Something went wrong. Please try again.");
}

function button(text, style, username, action) {
    const element = document.createElement("button");
    element.type = "button";
    element.className = `btn btn-sm ${style}`;
    element.textContent = text;
    element.setAttribute("aria-label", `${text}: ${username}`);
    element.addEventListener("click", () => act(element, action));
    return element;
}

/* Someone who already sent you a request can only be accepted or rejected, not requested. */
function buttonsFor({id, username, relationship}) {
    const remove = () => api(`${friendsUrl}${id}/`, "DELETE");
    switch (relationship) {
        case "none":
            return [button("Add friend", "btn-primary", username, () => api(friendsUrl, "POST", {username}))];
        case "received":
            return [
                button("Accept", "btn-primary", username, () => api(`${friendsUrl}${id}/accept/`, "POST")),
                button("Reject", "btn-outline-secondary", username, remove),
            ];
        case "sent":
            return [button("Cancel request", "btn-outline-secondary", username, remove)];
        case "friend":
            return [button("Remove", "btn-outline-secondary", username, () => (
                confirm(`Remove ${username} from your friends?`) ? remove() : null))];
        default:
            return [];
    }
}

function part(className, text) {
    const element = document.createElement("div");
    element.className = className;
    element.textContent = text;
    return element;
}

/* One person: a circle with their first letter, their username, and the buttons that apply. */
function card(person, tag) {
    const element = document.createElement(tag);
    element.className = "person";
    const initial = part("person-initial", [...person.username][0].toUpperCase());
    initial.setAttribute("aria-hidden", "true");
    const text = part("person-text", "");
    text.append(part("person-name", person.username), part("person-note", NOTES[person.relationship]));
    const buttons = part("person-buttons", "");
    buttons.append(...buttonsFor(person));
    element.append(initial, text, buttons);
    return element;
}

async function loadLists() {
    const data = await api(friendsUrl);
    for (const name of ["received", "friends", "sent"]) {
        const list = document.getElementById(`list-${name}`);
        if (data[name].length) {
            list.replaceChildren(...data[name].map((person) => card(person, "li")));
        } else {
            const empty = document.createElement("li");
            empty.className = "person-note";
            empty.textContent = list.dataset.empty;
            list.replaceChildren(empty);
        }
    }
}

/* Shows the profile card for one username, or a message if nobody has it. */
async function showPerson(username) {
    const number = ++searchNumber;
    try {
        const person = await api(`${app.dataset.searchUrl}?${new URLSearchParams({username})}`);
        if (number === searchNumber) { // Ignore this answer if a newer search has started.
            message.textContent = "";
            result.replaceChildren(card(person, "div"));
        }
    } catch (error) {
        if (number === searchNumber) {
            result.replaceChildren();
            message.textContent = error.message;
        }
    }
}

/* Runs a button's action, then shows the new state of the lists and the card. */
async function act(element, action) {
    const shown = result.querySelector(".person-name")?.textContent;
    const buttons = element.parentElement.querySelectorAll("button");
    buttons.forEach((item) => { item.disabled = true; });
    let problem = "";
    try {
        await action();
    } catch (error) {
        problem = error.message;
    }
    try {
        await loadLists();
    } catch (error) {
        problem ||= error.message;
    }
    if (shown) {
        await showPerson(shown);
    }
    buttons.forEach((item) => { item.disabled = false; });
    if (problem) {
        message.textContent = problem;
    }
}

document.getElementById("friend-search").addEventListener("submit", (event) => {
    event.preventDefault();
    const username = document.getElementById("friend-username").value.trim();
    if (username) {
        showPerson(username);
    }
});

loadLists().catch((error) => { message.textContent = error.message; });
