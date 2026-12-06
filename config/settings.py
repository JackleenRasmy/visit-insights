"""Django settings for Visit Insights (visit notes + AI summary reports)."""
from pathlib import Path

import environ

BASE_DIR = Path(__file__).resolve().parent.parent

env = environ.Env()
environ.Env.read_env(BASE_DIR / ".env")

SECRET_KEY = env("DJANGO_SECRET_KEY", default="dev-only-change-me")
DEBUG = env.bool("DJANGO_DEBUG", default=True)
ALLOWED_HOSTS = env.list("DJANGO_ALLOWED_HOSTS", default=["localhost", "127.0.0.1"])

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "rest_framework",
    "visit_reports",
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
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                "visit_reports.access.context",
            ],
        },
    },
]

WSGI_APPLICATION = "config.wsgi.application"

# ---------------------------------------------------------------------------
# Database: one database holds everything (users, doctors, visits, notes,
# uploaded-file records and AI reports). Defaults to SQLite; set APP_DATABASE_URL
# (e.g. postgres://user:pass@host:5432/visit_insights) for production.
# ---------------------------------------------------------------------------
DATABASES = {
    "default": env.db("APP_DATABASE_URL", default=f"sqlite:///{BASE_DIR / 'app.sqlite3'}"),
}


# LLM (Ollama)
OLLAMA_HOST = env("OLLAMA_HOST", default="http://localhost:11434")
OLLAMA_MODEL = env("OLLAMA_MODEL", default="llama3.2")

OLLAMA_NUM_CTX = env.int("OLLAMA_NUM_CTX", default=16384)

OLLAMA_TIMEOUT = env.int("OLLAMA_TIMEOUT", default=900)

OLLAMA_MAX_OUTPUT_TOKENS = env.int("OLLAMA_MAX_OUTPUT_TOKENS", default=2048)
OLLAMA_MAX_ATTEMPTS = env.int("OLLAMA_MAX_ATTEMPTS", default=2)

REPORT_LANGUAGE = env("REPORT_LANGUAGE", default="English")

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
]
LOGIN_URL = "visit_reports:login"
LOGIN_REDIRECT_URL = "visit_reports:visit_list"
LOGOUT_REDIRECT_URL = "visit_reports:login"
SESSION_COOKIE_AGE = 60 * 60 * 10  # 10 hours ("remember me" unticked = until browser closes)
SESSION_COOKIE_HTTPONLY = True
APP_BRAND_NAME = env("APP_BRAND_NAME", default="Visit Insights")
COMMENT_MIN_CHARS = 10
# Notes have no maximum length. Very long notes are summarised in parts (agent/chunking.py).
# Largest form submission accepted (a note's text): 25 MB.
DATA_UPLOAD_MAX_MEMORY_SIZE = 25 * 1024 * 1024


MEDIA_ROOT = Path(env("MEDIA_ROOT", default=str(BASE_DIR / "media")))
DOCUMENT_MAX_MB = env.int("DOCUMENT_MAX_MB", default=15)
AUDIO_MAX_MB = env.int("AUDIO_MAX_MB", default=25)
AUDIO_MAX_MINUTES = env.int("AUDIO_MAX_MINUTES", default=15)
FILE_UPLOAD_MAX_MEMORY_SIZE = 5 * 1024 * 1024  # bigger uploads are spooled to a temp file


WHISPER_MODEL = env("WHISPER_MODEL", default="small")
WHISPER_DEVICE = env("WHISPER_DEVICE", default="cpu")          # "cuda" if a GPU is available
WHISPER_COMPUTE_TYPE = env("WHISPER_COMPUTE_TYPE", default="int8")
WHISPER_MODEL_DIR = env("WHISPER_MODEL_DIR", default=str(BASE_DIR / "models" / "whisper"))
WHISPER_LANGUAGE = env("WHISPER_LANGUAGE", default="") or None  # None = auto-detect (ar / en)
# Words the recogniser should expect - product and molecule names improve accuracy a lot.
WHISPER_VOCABULARY = env(
    "WHISPER_VOCABULARY",
    default="Medical visit notes. Doctor, prescription, samples, follow-up, Cardiorex, Glucobalance XR, metformin.",
)

REST_FRAMEWORK = {
    "DEFAULT_PERMISSION_CLASSES": ["rest_framework.permissions.IsAuthenticated"],
    "DEFAULT_AUTHENTICATION_CLASSES": [
        "rest_framework.authentication.SessionAuthentication",
        "rest_framework.authentication.BasicAuthentication",
    ],
}

LANGUAGE_CODE = "en-us"
TIME_ZONE = env("TIME_ZONE", default="Africa/Cairo")
USE_I18N = True
USE_TZ = True
STATIC_URL = "static/"
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "handlers": {"console": {"class": "logging.StreamHandler"}},
    "loggers": {"visit_reports": {"handlers": ["console"], "level": "INFO"}},
}
