from flask_sqlalchemy import SQLAlchemy
from flask import Flask
import os
from dotenv import load_dotenv
import psycopg2

from Web.audit import AuditSession, register_audit_session_events

# Load environment variables
load_dotenv()

db = SQLAlchemy(session_options={"class_": AuditSession}) # Initialize without an app


def _required_env(name):
    value = os.environ.get(name)
    if value is None or not str(value).strip():
        raise RuntimeError(
            f"Missing required environment variable {name}. "
            "Run `./warehouse-together install --generate-secrets` for production "
            "or create a local .env file from .env.example for development."
        )
    return value

def init_app(app_instance: Flask): # Renamed app to app_instance for clarity
    # Initialize app configuration and SQLAlchemy
    # The app instance passed here should already have its config loaded
    # For example, app.config.from_object('Web.config') should be called before init_app(app)
    db.init_app(app_instance)
    register_audit_session_events(db)

def init_db(app_instance: Flask): # init_db should also operate within an app context
    with app_instance.app_context():
        # Create schemas if they don't exist (for PostgreSQL)
        from sqlalchemy import text
        try:
            db.session.execute(text("CREATE SCHEMA IF NOT EXISTS engine"))
            db.session.execute(text("CREATE SCHEMA IF NOT EXISTS wms"))
            db.session.commit()
        except Exception as e:
            # Schema creation may fail on non-PostgreSQL databases
            db.session.rollback()
            print(f"Note: Could not create schemas (this is normal for non-PostgreSQL): {e}")
        
        # Create all tables (ensure all your models are imported before calling this)
        db.create_all()

def open_database_connection():
    # Construct connection parameters from environment variables
    user = _required_env('DATABASE_USER')
    password = os.environ.get('DATABASE_PASSWORD', '')
    host = _required_env('DATABASE_HOST')
    port = _required_env('DATABASE_PORT')
    dbname = _required_env('DATABASE_NAME')
    
    conn = psycopg2.connect(
        database=dbname,
        user=user,
        password=password,
        host=host,
        port=port,
        application_name="warehouse_together_web",
    )
    return conn
