"""
Django settings for the PagarBook Analytics api project.
Shared by django-ingest (urls_ingest.py) and django-query (urls_query.py).
"""
import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent

# DEBUG defaults to False — production-safe. Local dev sets DJANGO_DEBUG=True
# in .env (.env.example carries that line).
DEBUG = os.environ.get("DJANGO_DEBUG", "False").lower() in ("true", "1", "yes")

# SECRET_KEY: required when DEBUG is False. We deliberately don't ship a
# default for non-DEBUG mode — a forgotten env var must fail loudly at
# startup, not silently sign cookies with "insecure-dev-key".
_secret_key = os.environ.get("DJANGO_SECRET_KEY")
if not _secret_key:
    if DEBUG:
        # Acceptable only because DEBUG explicitly opted in to dev mode.
        _secret_key = "insecure-dev-key-only-when-debug-is-true"
    else:
        from django.core.exceptions import ImproperlyConfigured
        raise ImproperlyConfigured(
            "DJANGO_SECRET_KEY must be set when DJANGO_DEBUG is False. "
            "Generate one with: python -c \"import secrets; print(secrets.token_urlsafe(64))\""
        )
SECRET_KEY = _secret_key

ALLOWED_HOSTS = os.environ.get(
    "DJANGO_ALLOWED_HOSTS", "localhost,127.0.0.1"
).split(",")

INSTALLED_APPS = [
    "django.contrib.contenttypes",
    "django.contrib.auth",
    "django.contrib.staticfiles",
    "rest_framework",
    "analytics",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

# Defense-in-depth security headers. Only enforced in non-DEBUG mode so
# local HTTP development isn't disrupted.
SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_REFERRER_POLICY = "same-origin"
X_FRAME_OPTIONS = "DENY"
if not DEBUG:
    # 1-year HSTS once we have TLS in front (ALB / Caddy). Until then this
    # is harmless because clients hit plaintext anyway, but ready to flip on.
    SECURE_HSTS_SECONDS = 31536000
    SECURE_HSTS_INCLUDE_SUBDOMAINS = True
    SECURE_HSTS_PRELOAD = False  # opt in once production hostname is stable

# ROOT_URLCONF is set per-process by asgi_ingest.py / asgi_query.py
ROOT_URLCONF = "api.urls_query"  # default fallback

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {"context_processors": []},
    },
]

WSGI_APPLICATION = "api.wsgi.application"

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": os.environ.get("POSTGRES_DB", "pb_analytics"),
        "USER": os.environ.get("POSTGRES_USER", "pb_user"),
        "PASSWORD": os.environ.get("POSTGRES_PASSWORD", ""),
        "HOST": os.environ.get("POSTGRES_HOST", "localhost"),
        "PORT": os.environ.get("POSTGRES_PORT", "5432"),
        # Persistent connections so 8 uvicorn workers don't open/close a
        # fresh Postgres socket for every auth lookup. 300s idle reuse —
        # long enough to cover bursty traffic without leaving sockets open
        # indefinitely.
        "CONN_MAX_AGE": 300,
        "CONN_HEALTH_CHECKS": True,
    }
}

# Body size cap. Default 2.5 MB is too permissive for event envelopes —
# we expect envelopes under a few KB. 64 KB is generous + prevents abuse.
DATA_UPLOAD_MAX_MEMORY_SIZE = 65536

CACHES = {
    "default": {
        "BACKEND": "django_redis.cache.RedisCache",
        "LOCATION": (
            f"redis://{os.environ.get('REDIS_HOST', 'localhost')}:"
            f"{os.environ.get('REDIS_PORT', '6379')}/"
            f"{os.environ.get('REDIS_DB', '0')}"
        ),
        "OPTIONS": {"CLIENT_CLASS": "django_redis.client.DefaultClient"},
    }
}

# Kafka + ClickHouse config (read by analytics.views.healthz)
KAFKA_BOOTSTRAP_SERVERS = os.environ.get("KAFKA_BOOTSTRAP_SERVERS", "kafka:9092")
KAFKA_TOPIC_RAW = os.environ.get("KAFKA_TOPIC_RAW", "events.raw")
KAFKA_TOPIC_DLQ = os.environ.get("KAFKA_TOPIC_DLQ", "events.dlq")

CLICKHOUSE_HOST = os.environ.get("CLICKHOUSE_HOST", "clickhouse")
CLICKHOUSE_PORT = int(os.environ.get("CLICKHOUSE_PORT", "8123"))
CLICKHOUSE_USER = os.environ.get("CLICKHOUSE_USER", "default")
CLICKHOUSE_PASSWORD = os.environ.get("CLICKHOUSE_PASSWORD", "")
CLICKHOUSE_DATABASE = os.environ.get("CLICKHOUSE_DATABASE", "pb_analytics")

LANGUAGE_CODE = "en-us"
TIME_ZONE = "UTC"
USE_I18N = True
USE_TZ = True

STATIC_URL = "/static/"
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

REST_FRAMEWORK = {
    "DEFAULT_RENDERER_CLASSES": ["rest_framework.renderers.JSONRenderer"],
}


# ── Logging: scrub bearer tokens from every emitted record ──────────
# Prevents credential leaks in log files / log shippers.
import re as _re


class _SecretScrubber:
    """Logging filter that masks bearer tokens and Authorization headers."""

    _token_re = _re.compile(r"Bearer\s+[\w\-\._~+/=]+", _re.IGNORECASE)
    _auth_re = _re.compile(r"(Authorization['\"]?\s*[:=]\s*['\"]?)[^'\"\s,}]+", _re.IGNORECASE)

    def filter(self, record):
        try:
            if record.msg and isinstance(record.msg, str):
                record.msg = self._token_re.sub("Bearer ***", record.msg)
                record.msg = self._auth_re.sub(r"\1***", record.msg)
            if record.args:
                scrubbed = []
                for a in record.args if isinstance(record.args, tuple) else (record.args,):
                    if isinstance(a, str):
                        a = self._token_re.sub("Bearer ***", a)
                        a = self._auth_re.sub(r"\1***", a)
                    scrubbed.append(a)
                record.args = tuple(scrubbed)
        except Exception:
            pass
        return True


LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "filters": {
        "scrub_secrets": {"()": _SecretScrubber},
    },
    "handlers": {
        "console": {
            "class": "logging.StreamHandler",
            "filters": ["scrub_secrets"],
        },
    },
    "root": {"handlers": ["console"], "level": "INFO"},
    "loggers": {
        "django": {"handlers": ["console"], "level": "WARNING", "propagate": False},
        "analytics": {"handlers": ["console"], "level": "INFO", "propagate": False},
    },
}
