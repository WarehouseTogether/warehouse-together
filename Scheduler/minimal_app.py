"""Minimal Flask application factory for the standalone scheduler.
Creates an app with config and database only – no blueprints/routes.
"""
from flask import Flask

from Web.database import init_app


def create_minimal_app() -> Flask:
    """Create a minimal Flask app for database operations.
    
    No app context or engine initialization happens until this function 
    is called with the returned app.
    """
    app = Flask(__name__)
    app.config.from_object("Web.config")  # Updated to use Web.config
    
    # Mark this as a daemon app
    app.config['SCHEDULER_STANDALONE'] = True
    # No background allocation threads in the daemon: a task that queues or
    # frees stock drains the opportunities itself (the queue manager does),
    # and the processor's sweep catches the rest.
    app.config['ALLOCATION_OPPORTUNITY_DISPATCH'] = 'off'
    
    # Initialize the app - this associates the db with the app
    init_app(app)
    
    # enable REST API
    app.config.setdefault("SCHEDULER_API_ENABLED", True)
    
    return app
