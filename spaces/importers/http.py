"""Downloads from the source APIs, using only Python's standard library (urllib)."""
import time
import urllib.error
import urllib.parse
import urllib.request

from django.conf import settings

# A plain name for the app, with no personal details, as the source APIs ask for.
USER_AGENT = "StudySmart/1.0 (open-data study space map)"
# Overpass took 35 to 42 s to answer on a busy evening (28 Nov 2026), so 60 s would be too close.
TIMEOUT_S = 120
RETRIES = 2            # So each address is tried up to three times.
BACKOFF_S = 2          # Waits 2 s before the first retry and 4 s before the second.
MAX_BYTES = 50_000_000  # Far larger than any source (the café data is about 0.5 MB).


class FetchError(Exception):
    """A download failed. The message says which address and why."""


def _open(request):
    """The only place that touches the network. Tests replace this function with a fake."""
    if getattr(settings, "TESTING", False):
        raise FetchError(f"Tests must not use the network. Mock spaces.importers.http._open for {request.full_url}")
    return urllib.request.urlopen(request, timeout=TIMEOUT_S)


def fetch(url, form=None):
    """
    Downloads url and returns the body as bytes. With form (a dict), it sends a POST
    with those fields, which is how Overpass takes its query.
    Network errors, timeouts, 429 and 5xx answers are retried. Other errors, such as
    404, are not, because asking again would give the same answer.
    """
    data = urllib.parse.urlencode(form).encode() if form else None
    request = urllib.request.Request(url, data=data, headers={"User-Agent": USER_AGENT})
    for attempt in range(RETRIES + 1):
        try:
            with _open(request) as response:
                body = response.read(MAX_BYTES + 1)
            if len(body) > MAX_BYTES:
                raise FetchError(f"{url} sent more than {MAX_BYTES} bytes, so it was refused.")
            return body
        except urllib.error.HTTPError as error:
            if error.code != 429 and error.code < 500:
                raise FetchError(f"{url} answered HTTP {error.code}.") from error
            problem = f"HTTP {error.code}"
        except (urllib.error.URLError, TimeoutError, ConnectionError) as error:
            problem = str(getattr(error, "reason", error))
        if attempt < RETRIES:
            time.sleep(BACKOFF_S * 2 ** attempt)
    raise FetchError(f"{url} failed after {RETRIES + 1} attempts. Last problem: {problem}.")
