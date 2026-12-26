import os
from datetime import timedelta
from pathlib import Path

from django.core.exceptions import ImproperlyConfigured

BASE_DIR = Path(__file__).resolve().parent.parent

SECRET_KEY = os.getenv("DJANGO_SECRET_KEY", "")
DEBUG = os.getenv("DJANGO_DEBUG", "0") == "1"
if not SECRET_KEY:
    if not DEBUG:
        raise ImproperlyConfigured(
            "DJANGO_SECRET_KEY must be set when DEBUG is disabled."
        )
    SECRET_KEY = "local-only-insecure-secret-key"

ALLOWED_HOSTS = [
    host.strip()
    for host in os.getenv("DJANGO_ALLOWED_HOSTS", "localhost,127.0.0.1").split(",")
    if host.strip()
]

INSTALLED_APPS = [
    "daphne",
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "rest_framework",
    "channels",
    "apps.core",
    "apps.users",
    "apps.accounts",
    "apps.market",
    "apps.trading",
    "apps.journal",
    "apps.advisors",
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

ROOT_URLCONF = "config.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.debug",
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]

WSGI_APPLICATION = "config.wsgi.application"
ASGI_APPLICATION = "config.asgi.application"

database_engine = os.getenv("DB_ENGINE", "django.db.backends.sqlite3")
if database_engine == "django.db.backends.sqlite3":
    DATABASES = {
        "default": {
            "ENGINE": database_engine,
            "NAME": os.getenv("SQLITE_NAME", str(BASE_DIR / "db.sqlite3")),
        }
    }
else:
    DATABASES = {
        "default": {
            "ENGINE": database_engine,
            "NAME": os.getenv("DB_NAME", "mtlink"),
            "USER": os.getenv("DB_USER", "mtlink"),
            "PASSWORD": os.getenv("DB_PASSWORD", ""),
            "HOST": os.getenv("DB_HOST", "localhost"),
            "PORT": os.getenv("DB_PORT", "5432"),
            "CONN_MAX_AGE": 60,
            "CONN_HEALTH_CHECKS": True,
        }
    }

AUTH_USER_MODEL = "users.User"
AUTH_PASSWORD_VALIDATORS = [
    {
        "NAME": (
            "django.contrib.auth.password_validation."
            "UserAttributeSimilarityValidator"
        )
    },
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

LANGUAGE_CODE = "ru-ru"
TIME_ZONE = "UTC"
USE_I18N = True
USE_TZ = True

STATIC_URL = "static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
MT5_ADAPTER_URL = os.getenv("MT5_ADAPTER_URL", "").rstrip("/")
MT5_ADAPTER_API_TOKEN = os.getenv("MT5_ADAPTER_API_TOKEN", "")
MT5_ADAPTER_TIMEOUT = float(os.getenv("MT5_ADAPTER_TIMEOUT", "20"))
MT5_CREDENTIAL_ENCRYPTION_KEY = os.getenv("MT5_CREDENTIAL_ENCRYPTION_KEY", "")
STRATEGY_RUNNER_TOKEN = os.getenv("STRATEGY_RUNNER_TOKEN", "")
STRATEGY_RUNNER_ALLOW_LIVE_TRADING = os.getenv(
    "STRATEGY_RUNNER_ALLOW_LIVE_TRADING",
    "false",
).strip().lower() in ("1", "true", "yes", "on")
STRATEGY_RUNNER_LEASE_SECONDS = int(
    os.getenv("STRATEGY_RUNNER_LEASE_SECONDS", "30")
)
if not 10 <= STRATEGY_RUNNER_LEASE_SECONDS <= 300:
    raise ImproperlyConfigured(
        "STRATEGY_RUNNER_LEASE_SECONDS must be between 10 and 300 seconds."
    )
if STRATEGY_RUNNER_TOKEN and len(STRATEGY_RUNNER_TOKEN) < 32:
    raise ImproperlyConfigured(
        "STRATEGY_RUNNER_TOKEN must contain at least 32 characters."
    )

# Лимит попыток входа и регистрации на один IP-адрес.
AUTH_ATTEMPT_THROTTLE_RATE = os.getenv("AUTH_ATTEMPT_THROTTLE_RATE", "20/min")

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": [
        "rest_framework.authentication.SessionAuthentication",
    ],
    "DEFAULT_PERMISSION_CLASSES": [
        "rest_framework.permissions.IsAuthenticated",
    ],
}

CSRF_TRUSTED_ORIGINS = [
    origin.strip()
    for origin in os.getenv(
        "CSRF_TRUSTED_ORIGINS",
        "http://localhost:5173,http://127.0.0.1:5173",
    ).split(",")
    if origin.strip()
]


CELERY_BROKER_URL = os.getenv(
    "CELERY_BROKER_URL",
    "redis://redis:6379/2",
)
CELERY_TASK_IGNORE_RESULT = True
CELERY_TASK_ACKS_LATE = True
CELERY_WORKER_PREFETCH_MULTIPLIER = 1
CELERY_TASK_SOFT_TIME_LIMIT = 210
CELERY_TASK_TIME_LIMIT = 240
CELERY_BROKER_CONNECTION_RETRY_ON_STARTUP = True
CELERY_TIMEZONE = "UTC"
CELERY_ENABLE_UTC = True
CELERY_BEAT_SCHEDULE = {
    "refresh-active-market-bars": {
        "task": "apps.market.tasks.refresh_active_market_bars",
        "schedule": timedelta(minutes=1),
    },
}
