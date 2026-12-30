"""AgroTrace — Django settings (prototype)."""
import os
import secrets
from pathlib import Path

from django.core.exceptions import ImproperlyConfigured
from django.urls import reverse_lazy
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")

DEBUG = os.environ.get("DEBUG", "0") == "1"

# Reject the example / previously committed placeholder keys.
PLACEHOLDER_SECRET_KEYS = {
    "buraya-rastgele-bir-anahtar",
    "prototip-uzunyayla-secret-key-degistir",
    "dev-only-insecure-secret-key",
    "change-me",
}
SECRET_KEY = os.environ.get("SECRET_KEY", "").strip()
if not SECRET_KEY or SECRET_KEY in PLACEHOLDER_SECRET_KEYS:
    if not DEBUG:
        raise ImproperlyConfigured(
            "SECRET_KEY must be set to a unique random value when DEBUG=0. "
            "Copy .env.example to .env and fill it in."
        )
    # Debug without a configured key: use an ephemeral random key instead of a
    # predictable placeholder (sessions reset when the process restarts).
    SECRET_KEY = secrets.token_urlsafe(50)

ALLOWED_HOSTS = [h.strip() for h in os.environ.get("ALLOWED_HOSTS", "localhost,127.0.0.1,[::1]").split(",") if h.strip()]

INSTALLED_APPS = [
    "unfold",
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "core.apps.CoreConfig",
    "admin_api_mcp",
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
    "admin_api_mcp.middleware.ApiRequestMiddleware",
]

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
                "core.context.nav",
            ],
        },
    },
]

WSGI_APPLICATION = "config.wsgi.application"

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": os.environ.get("DB_ADI", "agrotrace"),
        "USER": os.environ.get("DB_KULLANICI", "tate"),
        "PASSWORD": os.environ.get("DB_SIFRE", ""),
        "HOST": os.environ.get("DB_HOST", "/var/run/postgresql"),
        "PORT": os.environ.get("DB_PORT", ""),
    }
}

AUTH_USER_MODEL = "core.User"

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator", "OPTIONS": {"min_length": 8}},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

LANGUAGE_CODE = "tr"
TIME_ZONE = "Europe/Istanbul"
USE_I18N = True
USE_TZ = True

STATIC_URL = "/static/"
STATICFILES_DIRS = [BASE_DIR / "static"]
STATIC_ROOT = BASE_DIR / "staticfiles"

# Hash static URLs in production so a cached stylesheet can never be paired
# with newer HTML. In DEBUG there is no manifest on disk, so keep plain names.
STATICFILES_BACKEND = (
    "whitenoise.storage.CompressedStaticFilesStorage"
    if DEBUG
    else "whitenoise.storage.CompressedManifestStaticFilesStorage"
)

STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {"BACKEND": STATICFILES_BACKEND},
}

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

LOGIN_URL = "/login/"
CSRF_FAILURE_VIEW = "core.views.csrf_failure"
LOGIN_REDIRECT_URL = "/"
LOGOUT_REDIRECT_URL = "/login/"

SESSION_COOKIE_AGE = 60 * 60 * 24 * 30
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Lax"
CSRF_COOKIE_SAMESITE = "Lax"
SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_REFERRER_POLICY = "same-origin"
X_FRAME_OPTIONS = "DENY"

# Login throttling uses the default cache (5 failed attempts / 15 minutes).
CACHES = {
    "default": {
        "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
        "LOCATION": "agrotrace",
    }
}

# Reverse proxy / production (nginx + Cloudflare) — .env'den yonetilir
CSRF_TRUSTED_ORIGINS = [
    o.strip() for o in os.environ.get("CSRF_TRUSTED_ORIGINS", "").split(",") if o.strip()
]
BEHIND_PROXY = os.environ.get("BEHIND_PROXY", "0") == "1"
if BEHIND_PROXY:
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
if os.environ.get("COOKIE_SECURE", "0") == "1":
    SESSION_COOKIE_SECURE = True
    CSRF_COOKIE_SECURE = True


def _admin_perm(permission):
    """Show an admin sidebar item only when the user can view that model."""
    return lambda request: request.user.has_perm(permission)


UNFOLD = {
    "SITE_TITLE": "AgroTrace Yönetim",
    "SITE_HEADER": "AgroTrace",
    "SIDEBAR": {
        "show_search": True,
        "show_all_applications": False,
        "navigation": [
            {
                "title": "Kayıtlar",
                "items": [
                    {"title": "Kullanıcılar", "icon": "group", "link": reverse_lazy("admin:core_user_changelist"), "permission": _admin_perm("core.view_user")},
                    {"title": "Parseller", "icon": "landscape", "link": reverse_lazy("admin:core_parcel_changelist"), "permission": _admin_perm("core.view_parcel")},
                    {"title": "Ekimler", "icon": "grass", "link": reverse_lazy("admin:core_planting_changelist"), "permission": _admin_perm("core.view_planting")},
                    {"title": "Normlar", "icon": "calculate", "link": reverse_lazy("admin:core_norm_changelist"), "permission": _admin_perm("core.view_norm")},
                    {"title": "Uygulamalar", "icon": "vaccines", "link": reverse_lazy("admin:core_application_changelist"), "permission": _admin_perm("core.view_application")},
                    {"title": "Hasatlar", "icon": "agriculture", "link": reverse_lazy("admin:core_harvest_changelist"), "permission": _admin_perm("core.view_harvest")},
                    {"title": "Maliyetler", "icon": "payments", "link": reverse_lazy("admin:core_cost_changelist"), "permission": _admin_perm("core.view_cost")},
                    {"title": "Bloklar", "icon": "grid_view", "link": reverse_lazy("admin:core_block_changelist"), "permission": _admin_perm("core.view_block")},
                    {"title": "Ölçümler", "icon": "thermostat", "link": reverse_lazy("admin:core_measurement_changelist"), "permission": _admin_perm("core.view_measurement")},
                    {"title": "Belgeler", "icon": "description", "link": reverse_lazy("admin:core_document_changelist"), "permission": _admin_perm("core.view_document")},
                    {"title": "Günlük İklim", "icon": "cloud", "link": reverse_lazy("admin:core_dailyclimate_changelist"), "permission": _admin_perm("core.view_dailyclimate")},
                    {"title": "Toprak İklimi", "icon": "waves", "link": reverse_lazy("admin:core_hourlysoilclimate_changelist"), "permission": _admin_perm("core.view_hourlysoilclimate")},
                ],
            },
            {
                "title": "Tanımlar",
                "separator": True,
                "items": [
                    {"title": "Ürünler", "icon": "eco", "link": reverse_lazy("admin:core_crop_changelist"), "permission": _admin_perm("core.view_crop")},
                    {"title": "Girdiler", "icon": "inventory_2", "link": reverse_lazy("admin:core_inputitem_changelist"), "permission": _admin_perm("core.view_inputitem")},
                    {"title": "Bakı Yönleri", "icon": "explore", "link": reverse_lazy("admin:core_aspect_changelist"), "permission": _admin_perm("core.view_aspect")},
                    {"title": "Gübreler", "icon": "compost", "link": reverse_lazy("admin:core_fertilizer_changelist"), "permission": _admin_perm("core.view_fertilizer")},
                    {"title": "Mevkiler", "icon": "location_on", "link": reverse_lazy("admin:core_locality_changelist"), "permission": _admin_perm("core.view_locality")},
                    {"title": "Su Kaynakları", "icon": "water_drop", "link": reverse_lazy("admin:core_watersource_changelist"), "permission": _admin_perm("core.view_watersource")},
                ],
            },
        ],
    },
}

# django-admin-api-mcp: REST (/api/v1/) and MCP (/mcp/) over the Django admin.
# Custom User lives in app `core` (not `auth`), so exclude it explicitly here and
# with api_enabled/mcp_enabled on UserAdmin.
ADMIN_API_MODELS = {
    "exclude": ["auth", "admin", "sessions", "contenttypes", "admin_api_mcp", "core.user"],
}
ADMIN_API_MCP_ENABLED = os.environ.get("ADMIN_API_MCP_ENABLED", "1") == "1"
