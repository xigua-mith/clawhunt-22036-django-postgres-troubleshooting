"""Django settings for the inventory service (production-hardened).

All secrets and deployment-specific values come from environment variables.
See ../.env.example for the full list. No real credentials live in code.

Key fixes vs. the broken deployment (see ../REPORT.md):
* Database settings read DB_* variables -- the names the deployment
  actually provides -- not the postgres image's POSTGRES_* names.
* Persistent connections are bounded (CONN_MAX_AGE + health checks) and
  the per-process connection budget is explicit, so workers x threads
  stays well under PostgreSQL max_connections.
* Static/media files are served by Nginx from shared volumes; Django
  only collects them.
* Structured JSON logging to stdout; optional error-aggregation hook
  (SENTRY_DSN) is a placeholder that stays off unless configured.
"""

import json
import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent


def env(name, default=""):
    return os.environ.get(name, default)


def env_int(name, default):
    try:
        return int(os.environ.get(name, default))
    except (TypeError, ValueError):
        return default


SECRET_KEY = env("DJANGO_SECRET_KEY", "dev-only-insecure-secret-key-change-me")
DEBUG = env("DJANGO_DEBUG", "0") == "1"
ALLOWED_HOSTS = [h for h in env("DJANGO_ALLOWED_HOSTS", "*").split(",") if h]
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
USE_X_FORWARDED_HOST = True

INSTALLED_APPS = [
    "django.contrib.contenttypes",
    "django.contrib.auth",
    "django.contrib.staticfiles",
    "inventory",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"
WSGI_APPLICATION = "config.wsgi.application"
ASGI_APPLICATION = "config.asgi.application"

# --- Database -------------------------------------------------------------
# Connection budget (REPORT.md section 2): gunicorn workers
# (WEB_CONCURRENCY, default 3) x threads (2); each thread holds at most
# 1 persistent connection => ~6 app connections worst case, far below
# PostgreSQL default max_connections=100, leaving room for admin
# sessions, migrations and a second replica.
# CONN_MAX_AGE recycles connections every 60s; CONN_HEALTH_CHECKS
# validates a reused connection before each request, removing the
# classic post-DB-restart "server closed the connection" 502s.
DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": env("DB_NAME", "inventory"),
        "USER": env("DB_USER", "inventory_app"),
        "PASSWORD": env("DB_PASSWORD", ""),
        "HOST": env("DB_HOST", "db"),
        "PORT": env("DB_PORT", "5432"),
        "CONN_MAX_AGE": env_int("DB_CONN_MAX_AGE", 60),
        "CONN_HEALTH_CHECKS": True,
        "OPTIONS": {
            "connect_timeout": env_int("DB_CONNECT_TIMEOUT", 5),
            "options": (
                "-c statement_timeout=30000 "
                "-c idle_in_transaction_session_timeout=60000 "
                "-c application_name=inventory-web"
            ),
        },
    }
}

STATIC_URL = "/static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
MEDIA_URL = "/media/"
MEDIA_ROOT = BASE_DIR / "media"

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
USE_TZ = True


class JsonFormatter:
    """Minimal JSON log formatter (no extra dependency)."""

    def __init__(self, *args, **kwargs):
        pass

    def format(self, record):
        payload = {
            "ts": record.created,
            "level": record.levelname,
            "logger": record.name,
            "msg": record.getMessage(),
        }
        if record.exc_info:
            import traceback

            payload["exc"] = "".join(
                traceback.format_exception(*record.exc_info)
            )
        return json.dumps(payload, ensure_ascii=False)


LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {"json": {"()": "config.settings.JsonFormatter"}},
    "handlers": {
        "console": {"class": "logging.StreamHandler", "formatter": "json"}
    },
    "root": {"handlers": ["console"], "level": env("LOG_LEVEL", "INFO")},
    "loggers": {
        "django.request": {
            "handlers": ["console"],
            "level": "WARNING",
            "propagate": False,
        },
        "django.db.backends": {
            "handlers": ["console"],
            "level": "WARNING",
            "propagate": False,
        },
    },
}

# Error aggregation placeholder: set SENTRY_DSN and add sentry-sdk to
# requirements to enable; intentionally not a hard dependency.
SENTRY_DSN = env("SENTRY_DSN", "")
if SENTRY_DSN:
    try:
        import sentry_sdk

        sentry_sdk.init(dsn=SENTRY_DSN, traces_sample_rate=0.1)
    except ImportError:
        pass
