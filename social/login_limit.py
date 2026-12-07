# AI assistance: this file was partly written with Claude.
"""
Slows down password guessing on the login page.

After MAX_FAILURES wrong attempts for one username from one IP address, that pair is
blocked for BLOCK_SECONDS. Each new failure starts the 15 minutes again. A correct login
clears the count. Counting the pair, not the username alone, means a stranger cannot lock
the real owner out by typing their username wrongly from somewhere else.

The counts live in Django's cache, which the Gunicorn workers share (see settings.CACHES).
"""
import hashlib

from django.core.cache import cache
from rest_framework.throttling import BaseThrottle

MAX_FAILURES = 5
BLOCK_SECONDS = 15 * 60


def _cache_key(request, username):
    # DRF's helper finds the visitor's real IP behind Nginx, the same way the API throttle does.
    ip_address = BaseThrottle().get_ident(request)
    # The username is typed by the visitor, so it is hashed to keep the key short and safe.
    username_hash = hashlib.sha256(username.strip().lower().encode()).hexdigest()
    return f"login-failures:{username_hash}:{ip_address}"


def is_blocked(request, username):
    return cache.get(_cache_key(request, username), 0) >= MAX_FAILURES


def record_failure(request, username):
    key = _cache_key(request, username)
    # get and set rather than incr, because incr in some cache backends resets the expiry time.
    cache.set(key, cache.get(key, 0) + 1, BLOCK_SECONDS)


def clear_failures(request, username):
    cache.delete(_cache_key(request, username))
