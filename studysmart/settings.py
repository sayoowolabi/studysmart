"""Environment-based settings for StudySmart."""
import os
import sys
import tempfile
from pathlib import Path

from django.core.exceptions import ImproperlyConfigured

BASE_DIR = Path(__file__).resolve().parent.parent


def required_environment(name):
    value = os.environ.get(name, "")
    if not value.strip() or value.startswith("change-me"):
        raise ImproperlyConfigured(f"Set {name} to a non-placeholder value.")
    return value


SECRET_KEY = required_environment("DJANGO_SECRET_KEY")
debug_value = os.environ.get("DJANGO_DEBUG", "False").strip().lower()
if debug_value not in {"true", "false"}:
    raise ImproperlyConfigured("DJANGO_DEBUG must be True or False.")
DEBUG = debug_value == "true"
ALLOWED_HOSTS = [
    host.strip()
    for host in os.environ.get("DJANGO_ALLOWED_HOSTS", "localhost,127.0.0.1,[::1]").split(",")
    if host.strip()
]

# Extra security for a deployment served over HTTPS, behind Nginx or a load balancer that
# sets X-Forwarded-Proto. It is off by default because the local stack uses plain http://localhost.
https_value = os.environ.get("DJANGO_HTTPS", "False").strip().lower()
if https_value not in {"true", "false"}:
    raise ImproperlyConfigured("DJANGO_HTTPS must be True or False.")
if https_value == "true":
    SECURE_SSL_REDIRECT = True
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
    SESSION_COOKIE_SECURE = True
    CSRF_COOKIE_SECURE = True
    SECURE_HSTS_SECONDS = 31_536_000  # One year.
    SECURE_HSTS_INCLUDE_SUBDOMAINS = True
    # HSTS preload puts the domain on a list built into browsers and is hard to undo, so it
    # is left to the domain owner to opt into rather than enabled by default.
    SILENCED_SYSTEM_CHECKS = ["security.W021"]
    CSRF_TRUSTED_ORIGINS = [f"https://{host}" for host in ALLOWED_HOSTS]

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "django.contrib.gis",
    "rest_framework",
    "spaces.apps.SpacesConfig",
    "social.apps.SocialConfig",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "studysmart.urls"
TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    }
]
WSGI_APPLICATION = "studysmart.wsgi.application"
ASGI_APPLICATION = "studysmart.asgi.application"

DATABASES = {
    "default": {
        "ENGINE": "django.contrib.gis.db.backends.postgis",
        "NAME": required_environment("POSTGRES_DB"),
        "USER": required_environment("POSTGRES_USER"),
        "PASSWORD": required_environment("POSTGRES_PASSWORD"),
        "HOST": os.environ.get("POSTGRES_HOST", "db"),
        "PORT": os.environ.get("POSTGRES_PORT", "5432"),
    }
}

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

# User accounts (the social app). The map stays public. Only account pages need a login.
LOGIN_URL = "social:login"
LOGIN_REDIRECT_URL = "spaces:home"
LOGOUT_REDIRECT_URL = "spaces:home"

LANGUAGE_CODE = "en-gb"
TIME_ZONE = "Europe/Dublin"
USE_I18N = True
USE_TZ = True
STATIC_URL = "static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# Session login (through /admin/) keeps Django's CSRF protection. Basic auth would send
# passwords with every request over the local stack's plain HTTP.
REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": ["rest_framework.authentication.SessionAuthentication"],
    "DEFAULT_PERMISSION_CLASSES": ["rest_framework.permissions.DjangoModelPermissionsOrAnonReadOnly"],
    # Visitors are limited on every request. Logged-in users are limited on writes only (see spaces/throttling.py).
    "DEFAULT_THROTTLE_CLASSES": [
        "rest_framework.throttling.AnonRateThrottle",
        "spaces.throttling.WriteRateThrottle",
    ],
    # Generous enough for normal map use (a few requests per search) and the browser tests.
    "DEFAULT_THROTTLE_RATES": {"anon": "300/min", "write": "60/min", "friend_search": "30/min"},
    # Nginx is the one proxy in front of Django, so the client's own address is the last
    # entry it adds to X-Forwarded-For. Without this, every visitor would share Nginx's address.
    "NUM_PROXIES": 1,
}

# Throttle counters live in Django's cache. Gunicorn runs three worker processes, and a
# per-process memory cache would count each visitor's requests separately in each one, so
# the counters use a file cache inside the container that all workers share.
# Tests use a dummy cache that stores nothing, so nothing is throttled and tests stay
# independent of each other. The throttling tests switch to a memory cache themselves.
TESTING = len(sys.argv) > 1 and sys.argv[1] == "test"
CACHES = {
    "default": {"BACKEND": "django.core.cache.backends.dummy.DummyCache"} if TESTING else {
        "BACKEND": "django.core.cache.backends.filebased.FileBasedCache",
        "LOCATION": os.path.join(tempfile.gettempdir(), "studysmart-cache"),
    },
}
