from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parent.parent
_ENV_LOADED = False


def load_project_env():
    global _ENV_LOADED

    if _ENV_LOADED:
        return

    _ENV_LOADED = True

    try:
        from dotenv import load_dotenv
    except ImportError:
        return

    env_file = PROJECT_ROOT / ".env"
    if env_file.exists():
        load_dotenv(env_file, override=False)
