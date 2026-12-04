"""
Django settings — RISKENG (logiciel de visite de risques).
Clean Architecture : chaque app = un contexte métier (domain / application / infrastructure / interfaces).
"""
import os
import sys
from datetime import timedelta
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / '.env')


def _bool(name: str, default: str = 'False') -> bool:
    return os.getenv(name, default).lower() in ('true', '1', 'yes')


def _list(name: str, default: str = '') -> list[str]:
    return [v.strip() for v in os.getenv(name, default).split(',') if v.strip()]


TESTING = 'test' in sys.argv

DEBUG = _bool('DEBUG', 'True')
SECRET_KEY = os.getenv('SECRET_KEY', 'django-insecure-default-change-me-in-production')
if not DEBUG and SECRET_KEY.startswith('django-insecure'):
    raise RuntimeError('SECRET_KEY doit être défini en production.')
ALLOWED_HOSTS = _list('ALLOWED_HOSTS', 'localhost,127.0.0.1')

AUTH_USER_MODEL = 'accounts.User'

INSTALLED_APPS = [
    'django.contrib.admin',
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'django.contrib.sessions',
    'django.contrib.messages',
    'django.contrib.staticfiles',
    # Tiers
    'corsheaders',
    'rest_framework',
    'rest_framework_simplejwt.token_blacklist',
    'drf_spectacular',
    # Contextes métier
    'apps.common',
    'apps.accounts',
    'apps.directory',
    'apps.missions',
    'apps.questionnaires',
    'apps.inspections',
    'apps.evidence',
    'apps.actions',
    'apps.valuation',
    'apps.business_interruption',
    'apps.protection',
    'apps.reporting',
    'apps.quality',
    'apps.imports',
    'apps.formulas',
    'apps.ops',
    'apps.portal',
    'apps.hr',
]

MIDDLEWARE = [
    'corsheaders.middleware.CorsMiddleware',
    'django.middleware.security.SecurityMiddleware',
    'django.contrib.sessions.middleware.SessionMiddleware',
    'django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
]
if not DEBUG:
    MIDDLEWARE.insert(2, 'whitenoise.middleware.WhiteNoiseMiddleware')

ROOT_URLCONF = 'config.urls'
TEMPLATES = [{
    'BACKEND': 'django.template.backends.django.DjangoTemplates',
    'DIRS': [BASE_DIR / 'templates'],
    'APP_DIRS': True,
    'OPTIONS': {'context_processors': [
        'django.template.context_processors.request',
        'django.contrib.auth.context_processors.auth',
        'django.contrib.messages.context_processors.messages',
    ]},
}]
WSGI_APPLICATION = 'config.wsgi.application'
ASGI_APPLICATION = 'config.asgi.application'

# Base de données : PostgreSQL (SQLite possible pour un essai rapide : DB_ENGINE=django.db.backends.sqlite3)
DB_ENGINE = os.getenv('DB_ENGINE', 'django.db.backends.postgresql')
if DB_ENGINE == 'django.db.backends.sqlite3':
    DATABASES = {'default': {'ENGINE': DB_ENGINE, 'NAME': BASE_DIR / 'db.sqlite3'}}
else:
    DATABASES = {'default': {
        'ENGINE': DB_ENGINE,
        'NAME': os.getenv('DB_NAME', 'risqueing_db'),
        'USER': os.getenv('DB_USER', 'postgres'),
        'PASSWORD': os.getenv('DB_PASSWORD', 'postgres'),
        'HOST': os.getenv('DB_HOST', 'localhost'),
        'PORT': os.getenv('DB_PORT', '5432'),
        'CONN_MAX_AGE': 60,
    }}

CACHES = {'default': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache'}}

AUTH_PASSWORD_VALIDATORS = [
    {'NAME': 'django.contrib.auth.password_validation.UserAttributeSimilarityValidator'},
    {'NAME': 'django.contrib.auth.password_validation.MinimumLengthValidator', 'OPTIONS': {'min_length': 10}},
    {'NAME': 'django.contrib.auth.password_validation.CommonPasswordValidator'},
    {'NAME': 'django.contrib.auth.password_validation.NumericPasswordValidator'},
]
if TESTING:
    PASSWORD_HASHERS = ['django.contrib.auth.hashers.MD5PasswordHasher']

LANGUAGE_CODE = 'fr-fr'
TIME_ZONE = 'Africa/Abidjan'
USE_I18N = True
USE_TZ = True

STATIC_URL = '/static/'
STATIC_ROOT = BASE_DIR / 'staticfiles'
# Pièces : stockage PRIVÉ, jamais servi directement (téléchargement via vue authentifiée).
PRIVATE_MEDIA_ROOT = Path(os.getenv('PRIVATE_MEDIA_ROOT') or BASE_DIR / 'private_media')
MEDIA_URL = '/media/'
MEDIA_ROOT = BASE_DIR / 'media'
if TESTING:
    import tempfile
    MEDIA_ROOT = Path(tempfile.mkdtemp(prefix='risqueing-test-media-'))
    PRIVATE_MEDIA_ROOT = Path(tempfile.mkdtemp(prefix='risqueing-test-private-'))
# Outils PostgreSQL (pg_dump, pg_restore, createdb, dropdb) : dossier des binaires dont la version est >= celle du serveur (vide = PATH)
PG_BIN_DIR = os.getenv('PG_BIN_DIR', '')
UPLOAD_MAX_BYTES = int(os.getenv('UPLOAD_MAX_BYTES', str(15 * 1024 * 1024)))  # limite configurable des pièces

DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'

REST_FRAMEWORK = {
    'DEFAULT_SCHEMA_CLASS': 'drf_spectacular.openapi.AutoSchema',
    'DEFAULT_PAGINATION_CLASS': 'apps.common.pagination.StandardPagination',
    'PAGE_SIZE': 20,
    'DEFAULT_AUTHENTICATION_CLASSES': ('apps.accounts.interfaces.authentication.EpochJWTAuthentication',),
    'DEFAULT_PERMISSION_CLASSES': ('apps.common.permissions.IsActiveStaff',),
    'DEFAULT_RENDERER_CLASSES': ['apps.common.renderers.DecimalSafeJSONRenderer'],
    'EXCEPTION_HANDLER': 'apps.common.exceptions.api_exception_handler',
    'DEFAULT_THROTTLE_CLASSES': [
        'rest_framework.throttling.ScopedRateThrottle',
        'rest_framework.throttling.AnonRateThrottle',
        'rest_framework.throttling.UserRateThrottle',
    ],
    'DEFAULT_THROTTLE_RATES': {
        'anon': '100/min', 'user': '600/min',
        'login': '10/min', 'password_reset': '5/hour', 'token_refresh': '30/min', 'upload': '60/hour', 'sensitive': '120/min', 'portal': '30/min',
    },
}
if TESTING:
    REST_FRAMEWORK['DEFAULT_THROTTLE_RATES'] = {k: '100000/min' for k in REST_FRAMEWORK['DEFAULT_THROTTLE_RATES']}
if DEBUG:
    REST_FRAMEWORK['DEFAULT_RENDERER_CLASSES'].append('rest_framework.renderers.BrowsableAPIRenderer')

SIMPLE_JWT = {
    'ACCESS_TOKEN_LIFETIME': timedelta(hours=1),
    'REFRESH_TOKEN_LIFETIME': timedelta(days=14),
    'ROTATE_REFRESH_TOKENS': True,
    'BLACKLIST_AFTER_ROTATION': True,
    'UPDATE_LAST_LOGIN': True,
    'AUTH_HEADER_TYPES': ('Bearer',),
}

API_DOCS_ENABLED = _bool('API_DOCS_ENABLED', str(DEBUG))

SPECTACULAR_SETTINGS = {
    'TITLE': "RISKENG API",
    'DESCRIPTION': (
        "API du logiciel de visite de risques RISKENG Consulting.\n\n"
        "**Démarrage en 3 étapes**\n"
        "1. `POST /api/v1/auth/login/` avec `{email, password}` → `access` et `refresh`.\n"
        "2. Bouton **Authorize** ci-dessus, collez le jeton `access` (sans le mot « Bearer »).\n"
        "3. Essayez `GET /api/v1/missions/`.\n\n"
        "**Conventions** : JSON partout · listes paginées `{count, next, previous, results}` (`?page=`, `?page_size=`) · "
        "recherche `?search=` · erreurs `{detail, code}` (le `code` est stable) · montants en chaînes décimales · "
        "dates ISO 8601 · écritures rejouables avec l'en-tête `X-Client-Mutation` · modification concurrente → 409 (champ `version`)."
    ),
    'VERSION': '0.1.0',
    'SERVE_INCLUDE_SCHEMA': False,
    'COMPONENT_SPLIT_REQUEST': True,
    'SWAGGER_UI_SETTINGS': {'persistAuthorization': True, 'displayRequestDuration': True, 'docExpansion': 'none', 'filter': True, 'tryItOutEnabled': True},
}

from corsheaders.defaults import default_headers  # noqa: E402

CORS_ALLOW_HEADERS = (*default_headers, 'x-client-mutation')   # rejeu sans doublon des envois terrain
CORS_EXPOSE_HEADERS = ['X-Replayed']
CORS_ALLOWED_ORIGINS = _list('CORS_ALLOWED_ORIGINS', 'http://localhost:5173,http://localhost:4173')
FRONTEND_URL = os.getenv('FRONTEND_URL', 'http://localhost:5173').rstrip('/')

# Verrouillage de compte
LOGIN_MAX_FAILURES = int(os.getenv('LOGIN_MAX_FAILURES', '5'))
LOGIN_LOCKOUT_SECONDS = int(os.getenv('LOGIN_LOCKOUT_SECONDS', '900'))

EMAIL_BACKEND = os.getenv('EMAIL_BACKEND', 'django.core.mail.backends.console.EmailBackend')
DEFAULT_FROM_EMAIL = os.getenv('DEFAULT_FROM_EMAIL', "RISKENG <no-reply@riseing.local>")

DATA_UPLOAD_MAX_MEMORY_SIZE = 5 * 1024 * 1024
SECURE_CONTENT_TYPE_NOSNIFF = True
X_FRAME_OPTIONS = 'DENY'
SESSION_COOKIE_HTTPONLY = True

USE_X_FORWARDED_HOST = _bool('USE_X_FORWARDED_HOST', 'False')    # derrière le proxy Apache : l'hôte public vient de X-Forwarded-Host

if not DEBUG:
    SECURE_SSL_REDIRECT = _bool('SECURE_SSL_REDIRECT', 'True')
    SESSION_COOKIE_SECURE = True
    CSRF_COOKIE_SECURE = True
    SECURE_PROXY_SSL_HEADER = ('HTTP_X_FORWARDED_PROTO', 'https')
    SECURE_HSTS_SECONDS = 31536000
    CSRF_TRUSTED_ORIGINS = _list('CSRF_TRUSTED_ORIGINS')
PASSWORD_RESET_TIMEOUT = 3600
