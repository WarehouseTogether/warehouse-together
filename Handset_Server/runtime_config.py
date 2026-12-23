import os
from urllib.parse import urlparse

from bootstrap_env import load_project_env


load_project_env()


WEB_APP_PORT = int(os.getenv("WEB_APP_PORT", "5002"))
HANDSET_SERVER_PORT = int(os.getenv("HANDSET_SERVER_PORT", "8081"))
HANDSET_SERVER_HOST = os.getenv("HANDSET_SERVER_HOST", "127.0.0.1").strip() or "127.0.0.1"
APP_BASE_URL = os.getenv("WAREHOUSE_BASE_URL", f"http://127.0.0.1:{WEB_APP_PORT}").rstrip("/")
API_BASE_URL = f"{APP_BASE_URL}/api"


def _env_flag(name, default=True):
    value = os.getenv(name)
    if value is None:
        return default
    return value.strip().lower() not in {"0", "false", "no", "off"}


def _origin_from_url(value):
    value = (value or "").strip().rstrip("/")
    if not value:
        return None
    if value == "*":
        return value

    parsed = urlparse(value)
    if not parsed.scheme or not parsed.netloc:
        return None
    return f"{parsed.scheme}://{parsed.netloc}"


def _dedupe_origins(origins):
    seen = set()
    result = []
    for origin in origins:
        if origin and origin not in seen:
            seen.add(origin)
            result.append(origin)
    return result


def _default_handset_allowed_origins():
    candidates = [
        f"http://localhost:{WEB_APP_PORT}",
        f"http://127.0.0.1:{WEB_APP_PORT}",
        f"http://[::1]:{WEB_APP_PORT}",
        f"http://localhost:{HANDSET_SERVER_PORT}",
        f"http://127.0.0.1:{HANDSET_SERVER_PORT}",
        f"http://[::1]:{HANDSET_SERVER_PORT}",
        os.getenv("WEB_BASE_URL"),
        os.getenv("WAREHOUSE_BASE_URL"),
        os.getenv("APP_BASE_URL"),
    ]
    return _dedupe_origins(_origin_from_url(origin) for origin in candidates)


def _configured_handset_allowed_origins():
    raw_origins = os.getenv("HANDSET_ALLOWED_ORIGINS", "").strip()
    if raw_origins:
        origins = [_origin_from_url(origin) for origin in raw_origins.split(",")]
        if "*" in origins:
            return "*"
        return _dedupe_origins(origins)
    return _default_handset_allowed_origins()


HANDSET_ALLOWED_ORIGINS = _configured_handset_allowed_origins()
HANDSET_SOCKET_REQUIRE_TOKEN = _env_flag("HANDSET_SOCKET_REQUIRE_TOKEN", True)
