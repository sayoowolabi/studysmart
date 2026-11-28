/* Requests to the StudySmart REST API. */

/* The server answered, but with an error status such as 404 or 500. */
export class ApiError extends Error {
    constructor(url, status) {
        super(`${url} returned HTTP ${status}`);
        this.status = status;
    }
}

/* The request never reached the server, for example because the device is offline. */
export class NetworkError extends Error {
    constructor(url) {
        super(`${url} could not be reached`);
        this.name = "NetworkError";
    }
}

export async function fetchJson(url, signal) {
    let response;
    try {
        response = await fetch(url, {headers: {Accept: "application/json"}, signal});
    } catch (error) {
        if (isAbortError(error)) {
            throw error;
        }
        throw new NetworkError(url); // fetch() only fails like this when there is no connection.
    }
    if (!response.ok) {
        throw new ApiError(url, response.status);
    }
    return response.json();
}

export function isAbortError(error) {
    return error.name === "AbortError";
}
