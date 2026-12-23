import os
from urllib.parse import urlparse
from sqlalchemy.engine import URL
from dotenv import load_dotenv

# Load local environment variables (from a .env file, for example)
load_dotenv()

def _env_bool(name, default=False):
    value = os.environ.get(name)
    if value is None:
        return default
    return str(value).strip().lower() in {"1", "true", "yes", "on"}


def _env_samesite(name, default='Lax'):
    value = str(os.environ.get(name, default)).strip().lower()
    options = {'lax': 'Lax', 'strict': 'Strict', 'none': 'None'}
    if value not in options:
        raise RuntimeError(f"{name} must be one of: Lax, Strict, None")
    return options[value]


def _required_env(name):
    value = os.environ.get(name)
    if value is None or not str(value).strip():
        raise RuntimeError(
            f"Missing required environment variable {name}. "
            "Run `./warehouse-together install --generate-secrets` for production "
            "or create a local .env file from .env.example for development."
        )
    return value


DEBUG = _env_bool('DEBUG', False)
SECRET_KEY = _required_env('SECRET_KEY')
SECURITY_PASSWORD_SALT = _required_env('SECURITY_PASSWORD_SALT')
SECURITY_EMAIL_VALIDATOR_ARGS = {'check_deliverability': False}
SECURITY_CHANGEABLE = True
SECURITY_RECOVERABLE = True
# Public demo only: anyone can enter without a password. Never set on a working warehouse.
DEMO_MODE = _env_bool('WT_DEMO_MODE', False)

# Browser session hardening. Local HTTP development remains supported, while a
# production WEB_BASE_URL using HTTPS automatically enables Secure cookies.
_public_web_url = os.environ.get('WEB_BASE_URL', '')
_public_web_scheme = urlparse(_public_web_url).scheme.lower()
# Canonical links must not inherit an arbitrary request Host. Internal service
# calls and local health checks remain valid; public aliases are explicit.
_public_url_parts = urlparse(_public_web_url)
if _public_web_url and (
    _public_web_scheme not in {'http', 'https'}
    or not _public_url_parts.hostname
    or _public_url_parts.username
    or _public_url_parts.password
    or _public_url_parts.path not in {'', '/'}
    or _public_url_parts.query
    or _public_url_parts.fragment
):
    raise RuntimeError('WEB_BASE_URL must be an HTTP(S) origin without credentials or a path')
SERVER_NAME = _public_url_parts.netloc or None
PREFERRED_URL_SCHEME = _public_web_scheme or 'http'
TRUSTED_HOSTS = list(dict.fromkeys(filter(None, [
    _public_url_parts.hostname, 'localhost', '127.0.0.1', '[::1]',
    urlparse(os.environ.get('WAREHOUSE_BASE_URL', '')).hostname,
    *[host.strip() for host in os.environ.get('WEB_TRUSTED_HOSTS', '').split(',') if host.strip()],
])))
# Enable only behind a proxy that overwrites forwarded headers and whose backend
# is unreachable to public clients. Never trust X-Forwarded-Host.
PROXY_HOPS = int(os.environ.get('PROXY_HOPS', '0'))
if PROXY_HOPS < 0:
    raise RuntimeError('PROXY_HOPS must be a non-negative integer')
SESSION_COOKIE_SECURE = _env_bool('SESSION_COOKIE_SECURE', _public_web_scheme == 'https')
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = _env_samesite('SESSION_COOKIE_SAMESITE')
REMEMBER_COOKIE_SECURE = SESSION_COOKIE_SECURE
REMEMBER_COOKIE_HTTPONLY = True
REMEMBER_COOKIE_SAMESITE = _env_samesite('REMEMBER_COOKIE_SAMESITE', SESSION_COOKIE_SAMESITE)

# Authentication throttling. A shared storage URI (for example Redis) can be
# configured for multi-host deployments; the supported single-host deployment
# uses an in-memory limiter in each web worker.
LOGIN_RATE_LIMIT_ACCOUNT = os.environ.get('LOGIN_RATE_LIMIT_ACCOUNT', '5 per minute; 20 per hour')
LOGIN_RATE_LIMIT_SOURCE = os.environ.get(
    'LOGIN_RATE_LIMIT_SOURCE', os.environ.get('LOGIN_RATE_LIMIT_GLOBAL', '100 per minute')
)
RATELIMIT_STORAGE_URI = os.environ.get('RATELIMIT_STORAGE_URI', 'memory://')
RATELIMIT_HEADERS_ENABLED = True

# Database configuration built entirely from environment variables
DATABASE_USER = _required_env('DATABASE_USER')
DATABASE_PASSWORD = os.environ.get('DATABASE_PASSWORD', '')
DATABASE_HOST = _required_env('DATABASE_HOST')
DATABASE_PORT = _required_env('DATABASE_PORT')
DATABASE_NAME = _required_env('DATABASE_NAME')

SQLALCHEMY_DATABASE_URI = URL.create(
    "postgresql", username=DATABASE_USER, password=DATABASE_PASSWORD,
    host=DATABASE_HOST, port=int(DATABASE_PORT), database=DATABASE_NAME,
    query={"options": "-csearch_path=public,wms,engine"},
).render_as_string(hide_password=False)
SQLALCHEMY_TRACK_MODIFICATIONS = False
SQLALCHEMY_ENGINE_OPTIONS = {
    "connect_args": {"application_name": "warehouse_together_web"},
    "pool_pre_ping": True,
    "pool_recycle": 1800,
}

# Trusted origin for server-side calls back into this application. Never derive
# this from an incoming Host header: action requests forward the authenticated
# Flask session to internal API routes.
INTERNAL_APPLICATION_URL = (
    os.environ.get('WAREHOUSE_BASE_URL')
    or os.environ.get('WEB_BASE_URL')
    or f"http://127.0.0.1:{os.environ.get('WEB_APP_PORT', '5002')}"
).rstrip('/')

# Flask-Security settings
SECURITY_REGISTERABLE = False
SECURITY_POST_LOGIN_VIEW = '/ui' # Redirect to React UI after login
SECURITY_POST_LOGOUT_VIEW = '/' # Redirect to main page after logout
SECURITY_UNAUTHORIZED_VIEW = None # Set to a route if you want a custom unauthorized page

# The mail server is set by an administrator on Admin → Global Settings → Email.
SECURITY_RESET_PASSWORD_WITHIN = '2 hours'
SECURITY_EMAIL_SUBJECT_PASSWORD_RESET = 'Reset your Warehouse Together password'
SECURITY_EMAIL_SUBJECT_PASSWORD_NOTICE = 'Your Warehouse Together password was changed'
# Give the same answer whether or not an address has an account.
SECURITY_RETURN_GENERIC_RESPONSES = True
SECURITY_MSG_PASSWORD_RESET_REQUEST = (
    "If %(email)s has an account, a link to reset its password is on the way.", "info"
)

# --------------- SCHEDULER DAEMON API LOCATION ------------------
# The URL where the standalone scheduler daemon exposes its control API
SCHEDULER_DAEMON_URL = os.environ.get('SCHEDULER_DAEMON_URL', 'http://localhost:5001/scheduler')

# --- API KEYS ---
# Header that clients must send to authenticate with a global API key
API_KEY_HEADER_NAME = 'X-API-Key'
