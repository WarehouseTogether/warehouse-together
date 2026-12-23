"""Configuration utilities for the scheduler daemon."""

import os
from pathlib import Path
from typing import Optional

# Load environment variables from the root .env file
try:
    from dotenv import load_dotenv
    # Load from the project root .env file
    project_root = Path(__file__).resolve().parent.parent
    env_file = project_root / '.env'
    if env_file.exists():
        load_dotenv(env_file)
except ImportError:
    # python-dotenv not available, rely on system environment variables
    pass

def get_api_key() -> Optional[str]:
    """Get the scheduler daemon API key from environment variables."""
    return os.getenv('SCHEDULER_API_KEY')

def get_web_app_port() -> int:
    """Get the web application port from environment variables."""
    return int(os.getenv('WEB_APP_PORT', '5002'))

def get_scheduler_daemon_port() -> int:
    """Get the scheduler daemon port from environment variables.""" 
    return int(os.getenv('SCHEDULER_DAEMON_PORT', '5001'))

def get_scheduler_daemon_host() -> str:
    """Get the scheduler daemon bind host; default to loopback for safety."""
    return os.getenv('SCHEDULER_DAEMON_HOST', '127.0.0.1')

def get_handset_server_port() -> int:
    """Get the handset server port from environment variables.""" 
    return int(os.getenv('HANDSET_SERVER_PORT', '8081'))

def get_web_base_url() -> str:
    """Get the web application base URL from environment variables."""
    # First check if WEB_BASE_URL is explicitly set
    web_base_url = os.getenv('WEB_BASE_URL')
    if web_base_url:
        return web_base_url
    
    # Otherwise, build it from the port
    port = get_web_app_port()
    return f'http://localhost:{port}'

def get_api_headers() -> dict:
    """Get the headers needed for API authentication."""
    api_key = get_api_key()
    headers = {
        'User-Agent': 'Scheduler/1.0',
        'Accept': 'application/json',
        'Content-Type': 'application/json'
    }
    
    if api_key:
        headers['X-API-Key'] = api_key
    
    return headers
