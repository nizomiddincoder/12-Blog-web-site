"""Loyiha sozlamalari. Maxfiy qiymatlar .env faylidan o'qiladi (.env.example ga qarang)."""
import os
import shutil
from pathlib import Path

from django.core.exceptions import ImproperlyConfigured
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")


def clean_env(name, default=""):
    """Muhit o'zgaruvchisi qiymati. Railway'da placeholder qavslari (<...>) qolib ketsa, ularni olib tashlaydi."""
    return os.getenv(name, default).strip().strip("<>").strip()


def env_bool(name, default=False):
    value = os.getenv(name)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def env_list(name, default=""):
    return [item.strip() for item in os.getenv(name, default).split(",") if item.strip()]


ON_RAILWAY = bool(os.getenv("RAILWAY_ENVIRONMENT"))
DEBUG = env_bool("DEBUG", not ON_RAILWAY)
SECRET_KEY = clean_env("SECRET_KEY", "dev-insecure-change-me")
if not DEBUG and SECRET_KEY.startswith("dev-insecure"):
    raise ImproperlyConfigured("Production uchun .env faylida SECRET_KEY ni o'rnating.")

ALLOWED_HOSTS = env_list("ALLOWED_HOSTS", "localhost,127.0.0.1")
CSRF_TRUSTED_ORIGINS = env_list("CSRF_TRUSTED_ORIGINS")

# Railway o'zi beradigan domen (masalan, mysite.up.railway.app) — avtomatik qo'shiladi.
RAILWAY_PUBLIC_DOMAIN = os.getenv("RAILWAY_PUBLIC_DOMAIN", "").strip()
if RAILWAY_PUBLIC_DOMAIN:
    ALLOWED_HOSTS.append(RAILWAY_PUBLIC_DOMAIN)
    CSRF_TRUSTED_ORIGINS.append(f"https://{RAILWAY_PUBLIC_DOMAIN}")
ALLOWED_HOSTS += ["healthcheck.railway.app"]

# Ma'lumotlar (baza va yuklangan fayllar) papkasi. Railway'da Volume ulanadigan joy: /data
# Railway Volume ulangan bo'lsa, uning haqiqiy manzili (RAILWAY_VOLUME_MOUNT_PATH) ustun turadi —
# DATA_DIR boshqa papkani ko'rsatib qolsa ham baza doimiy diskka yoziladi va deployda o'chmaydi.
RAILWAY_VOLUME_MOUNT_PATH = clean_env("RAILWAY_VOLUME_MOUNT_PATH")
DATA_DIR = Path(RAILWAY_VOLUME_MOUNT_PATH or clean_env("DATA_DIR") or BASE_DIR)

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "django.contrib.sitemaps",
    "core",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]
if DEBUG:  # lokalda static fayllarni runserver o'zi beradi
    MIDDLEWARE.remove("whitenoise.middleware.WhiteNoiseMiddleware")

ROOT_URLCONF = "config.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                "core.context_processors.site",
            ],
        },
    },
]

WSGI_APPLICATION = "config.wsgi.application"

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": DATA_DIR / "db.sqlite3",
        "OPTIONS": {"timeout": 20},
    }
}

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

LANGUAGE_CODE = "uz"
# Django admin o'zbekcha tarjimasidagi kamchiliklar shu yerda to'ldirilgan (locale/uz/LC_MESSAGES)
LOCALE_PATHS = [BASE_DIR / "locale"]
TIME_ZONE = "Asia/Tashkent"
USE_I18N = True
USE_TZ = True

STATIC_URL = "static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
STATICFILES_DIRS = [BASE_DIR / "static"]

MEDIA_URL = "/media/"
MEDIA_ROOT = DATA_DIR / "media"
# Media fayllarni Django o'zi tarqatadimi (lokalda — ha; serverda odatda nginx tarqatadi).
SERVE_MEDIA = env_bool("SERVE_MEDIA", DEBUG or ON_RAILWAY)

STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {
        "BACKEND": (
            "django.contrib.staticfiles.storage.StaticFilesStorage"
            if DEBUG
            else "whitenoise.storage.CompressedManifestStaticFilesStorage"
        )
    },
}

# Yuklangan fayllar hech qanday qayta ishlanmaydi — asl holida saqlanadi.
FILE_UPLOAD_PERMISSIONS = 0o644
DATA_UPLOAD_MAX_NUMBER_FILES = 200

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# --- Sayt ---
SITE_URL = (clean_env("SITE_URL") or (f"https://{RAILWAY_PUBLIC_DOMAIN}" if RAILWAY_PUBLIC_DOMAIN else "")).rstrip("/")
if SITE_URL and "://" not in SITE_URL:
    SITE_URL = f"https://{SITE_URL}"
if SITE_URL:
    # Telegram webhook shu domenga keladi — ALLOWED_HOSTS da bo'lmasa Django 400 qaytaradi va bot jim qoladi.
    from urllib.parse import urlparse as _urlparse

    _site_host = _urlparse(SITE_URL).hostname
    if _site_host and _site_host not in ALLOWED_HOSTS:
        ALLOWED_HOSTS.append(_site_host)
        CSRF_TRUSTED_ORIGINS.append(f"https://{_site_host}")
_admin_raw = clean_env("ADMIN_URL", "admin/")
if "://" in _admin_raw:  # to'liq manzil berilsa (https://domen/boshqaruv/) — faqat yo'l qismini olamiz
    from urllib.parse import urlparse

    _admin_raw = urlparse(_admin_raw).path
ADMIN_URL = _admin_raw.strip("/") + "/"

# --- Telegram (faqat konkurs boti uchun) ---
TELEGRAM_BOT_TOKEN = clean_env("TELEGRAM_BOT_TOKEN")
TELEGRAM_CHANNEL_ID = clean_env("TELEGRAM_CHANNEL_ID")
TELEGRAM_API_BASE = os.getenv("TELEGRAM_API_BASE", "https://api.telegram.org").rstrip("/")
# Bot webhook'ini himoyalash uchun maxfiy satr (bo'sh bo'lsa, webhook o'chiq turadi)
TELEGRAM_WEBHOOK_SECRET = clean_env("TELEGRAM_WEBHOOK_SECRET")
# Video o'lchamlarini aniqlash uchun (ixtiyoriy). Topilmasa — video baribir ishlaydi.
FFPROBE_PATH = os.getenv("FFPROBE_PATH") or shutil.which("ffprobe")

if not DEBUG and env_bool("HTTPS", True):
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
    SESSION_COOKIE_SECURE = True
    CSRF_COOKIE_SECURE = True

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "handlers": {"console": {"class": "logging.StreamHandler"}},
    "loggers": {"core": {"handlers": ["console"], "level": "INFO"}},
}
