/* AI assistance: this file was partly written with Claude. */
/* Sends requests to the study sessions API for both session pages. */

const csrfToken = document.querySelector("[name=csrfmiddlewaretoken]").value;

/* An error the page can show. status is the HTTP status, or 0 when the request never reached the server. */
export class ApiError extends Error {
    constructor(message, status) {
        super(message);
        this.status = status;
    }
}

/* The first message in a DRF error body, such as {"usernames": ["..."]} or {"detail": "..."}. */
function firstMessage(data) {
    if (typeof data?.detail === "string") {
        return data.detail;
    }
    const first = Object.values(data ?? {})[0];
    return Array.isArray(first) && typeof first[0] === "string" ? first[0] : null;
}

export async function api(url, method = "GET", body = undefined) {
    let response;
    try {
        response = await fetch(url, {
            method,
            headers: {Accept: "application/json", "Content-Type": "application/json", "X-CSRFToken": csrfToken},
            body: body && JSON.stringify(body),
        });
    } catch {
        throw new ApiError("You seem to be offline. Please try again when you are connected.", 0);
    }
    if (response.ok) {
        return response.status === 204 ? null : response.json();
    }
    if (response.status === 429) {
        throw new ApiError("Too many tries. Please wait a minute and try again.", 429);
    }
    if (response.status === 404) {
        throw new ApiError("This study session has ended or does not exist.", 404);
    }
    const data = await response.json().catch(() => null);
    throw new ApiError(firstMessage(data) ?? "Something went wrong. Please try again.", response.status);
}

/* "2 h 5 min left", or "Ended" once the time has passed. */
export function timeLeft(expiresAt) {
    const minutes = Math.ceil((new Date(expiresAt) - Date.now()) / 60000);
    if (minutes <= 0) {
        return "Ended";
    }
    const hours = Math.floor(minutes / 60);
    const parts = [hours && `${hours} h`, minutes % 60 && `${minutes % 60} min`].filter(Boolean);
    return `${parts.join(" ")} left`;
}
