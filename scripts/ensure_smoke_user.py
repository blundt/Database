#!/usr/bin/env python3
from __future__ import annotations

import argparse
import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from app import crud, models
from app.config import settings
from app.db import SessionLocal
from app.security import hash_password


def main() -> int:
    parser = argparse.ArgumentParser(description="Crear o actualizar usuario tecnico para smoke tests")
    parser.add_argument("--username", required=True)
    parser.add_argument("--email", required=True)
    parser.add_argument("--password", required=True)
    parser.add_argument("--role-name", default=settings.bootstrap_admin_role)
    args = parser.parse_args()

    with SessionLocal() as db:
        crud.bootstrap_system(
            db,
            admin_username=settings.bootstrap_admin_username,
            admin_email=settings.bootstrap_admin_email,
            admin_password=settings.bootstrap_admin_password,
            admin_role_name=settings.bootstrap_admin_role,
            default_currency=settings.default_currency,
        )

        role = db.query(models.Role).filter(models.Role.name == args.role_name).first()
        if role is None:
            raise RuntimeError(f"Rol no encontrado: {args.role_name}")

        user = db.query(models.User).filter(models.User.username == args.username).first()
        action = "updated"
        if user is None:
            user = models.User(
                username=args.username,
                email=args.email,
                password_hash=hash_password(args.password),
                role_id=role.id,
                is_active=True,
                must_change_password=False,
            )
            db.add(user)
            db.flush()
            action = "created"
        else:
            user.email = args.email
            user.password_hash = hash_password(args.password)
            user.role_id = role.id
            user.is_active = True
            user.must_change_password = False

        db.add(
            models.AuditLog(
                user_id=None,
                action="create" if action == "created" else "update",
                entity="scheduled_smoke_user",
                entity_id=user.id,
                detail=f"{args.username} / role={role.name}",
            )
        )
        db.commit()
        print(f"SMOKE_SERVICE_USER_OK action={action} username={user.username} role={role.name} id={user.id}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())