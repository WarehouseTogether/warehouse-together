"""Non-interactive initial administrator provisioning for deployments."""

from __future__ import annotations

import argparse
import getpass
import os
from passlib.hash import pbkdf2_sha256
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path

from flask_security import hash_password

sys.path.insert(0, str(Path(__file__).resolve().parent))

from Web.database import db
from Web.models import APIKey, User
from Web.permissions import ensure_builtin_roles
from Web.services.secret_settings import encrypt_saved


def provision_scheduler():
    secret = os.getenv("SCHEDULER_API_KEY")
    if not secret or secret == "GENERATE_ME":
        raise RuntimeError("Configure SCHEDULER_API_KEY before installation")
    name = "Warehouse Together Scheduler"
    scopes = [
        "allocations:write",
        "inventory:read",
        "inventory:write",
        "waves:read",
        "waves:write",
        "waves:diagnose",
        "tasks:write",
    ]
    existing = db.session.query(APIKey).filter_by(name=name).first()
    if existing:
        if not existing.is_active or not pbkdf2_sha256.verify(secret, existing.key_hash):
            raise RuntimeError("Scheduler credential is disabled or does not match SCHEDULER_API_KEY")
        if existing.expires_at and existing.expires_at <= datetime.now(timezone.utc):
            raise RuntimeError("Scheduler credential has expired")
        if set(existing.scopes or []) != set(scopes):
            raise RuntimeError("Review scheduler credential permissions before proceeding")
        return
    db.session.add(APIKey(name=name, key_hash=pbkdf2_sha256.hash(secret), is_active=True, scopes=scopes))


def main() -> None:
    from app import app

    parser = argparse.ArgumentParser(description="Create the first Warehouse Together administrator")
    parser.add_argument("--email")
    parser.add_argument("--password-stdin", action="store_true")
    parser.add_argument("--scheduler-only", action="store_true")
    args = parser.parse_args()

    with app.app_context():
        provision_scheduler()
        encrypt_saved()  # Runs on every install and upgrade.
        if args.scheduler_only:
            db.session.commit()
            return
        if db.session.query(User.id).first() is not None:
            db.session.commit()
            print("Administrator provisioning skipped: at least one user already exists")
            return
        if not args.email:
            parser.error("--email is required when the database has no users")
        password = sys.stdin.readline().rstrip("\n") if args.password_stdin else getpass.getpass("Admin password: ")
        if len(password) < 12:
            parser.error("administrator password must contain at least 12 characters")

        datastore = app.security.datastore
        roles = ensure_builtin_roles(datastore)
        user = datastore.create_user(
            email=args.email.strip().lower(),
            password=hash_password(password),
            active=True,
            force_password_change=True,
            fs_uniquifier=str(uuid.uuid4()),
            confirmed_at=datetime.now(timezone.utc),
        )
        datastore.add_role_to_user(user, roles["admin"])
        db.session.commit()
        print(f"Created initial administrator {args.email}")


if __name__ == "__main__":
    main()
