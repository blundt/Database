from __future__ import annotations

import json
import os
import subprocess
from datetime import datetime

from fastapi import FastAPI
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import text
from starlette.middleware.sessions import SessionMiddleware

from app import crud
from app.config import settings
from app.db import SessionLocal, engine
from app.routers.web import router as web_router


app = FastAPI(
    title=settings.app_name,
    docs_url="/api/docs",
    redoc_url=None,
)
app.add_middleware(
    SessionMiddleware,
    secret_key=settings.secret_key,
    session_cookie=settings.session_cookie,
    same_site="lax",
    https_only=False,
)
app.mount("/static", StaticFiles(directory=settings.static_dir), name="static")
app.include_router(web_router)

SMOKE_STALE_HOURS = 36


@app.on_event("startup")
def on_startup() -> None:
    settings.ensure_storage_dirs()
    if settings.run_migrations_on_startup:
        subprocess.run(["alembic", "upgrade", "head"], cwd=str(settings.base_dir), check=True)
    with SessionLocal() as db:
        crud.bootstrap_system(
            db,
            admin_username=settings.bootstrap_admin_username,
            admin_email=settings.bootstrap_admin_email,
            admin_password=settings.bootstrap_admin_password,
            admin_role_name=settings.bootstrap_admin_role,
            default_currency=settings.default_currency,
        )


def _storage_probe(path: os.PathLike[str] | str) -> dict[str, object]:
    target = os.fspath(path)
    exists = os.path.isdir(target)
    return {
        "path": target,
        "exists": exists,
        "writable": exists and os.access(target, os.W_OK),
    }


def _load_smoke_status() -> dict[str, object]:
    payload: dict[str, object] = {
        "available": False,
        "status": "unknown",
        "is_stale": True,
        "checked_at": None,
        "age_seconds": None,
    }
    if not settings.smoke_status_file.exists():
        return payload

    try:
        raw = json.loads(settings.smoke_status_file.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        return {
            **payload,
            "error": f"No fue posible leer {settings.smoke_status_file.name}: {exc}",
        }

    checked_at_raw = raw.get("checked_at")
    checked_at = None
    age_seconds = None
    is_stale = True
    if checked_at_raw:
        try:
            checked_at = datetime.fromisoformat(str(checked_at_raw))
            age_seconds = max(0, int((datetime.now() - checked_at).total_seconds()))
            is_stale = age_seconds > SMOKE_STALE_HOURS * 3600
        except ValueError:
            checked_at = None

    return {
        **raw,
        "available": True,
        "status": str(raw.get("status") or "unknown").lower(),
        "checked_at": checked_at_raw,
        "age_seconds": age_seconds,
        "is_stale": is_stale,
    }


def _storage_status() -> dict[str, dict[str, object]]:
    return {
        "storage": _storage_probe(settings.storage_dir),
        "logs": _storage_probe(settings.logs_dir),
        "alerts": _storage_probe(settings.alerts_dir),
        "docs": _storage_probe(settings.docs_upload_dir),
        "finance": _storage_probe(settings.finance_upload_dir),
        "secure": _storage_probe(settings.secure_dir),
    }


@app.get("/health")
def health() -> JSONResponse:
    storage = _storage_status()
    smoke = _load_smoke_status()
    issues: list[str] = []

    for name, probe in storage.items():
        if not probe["exists"] or not probe["writable"]:
            issues.append(f"storage:{name}")

    if not smoke["available"]:
        issues.append("smoke:no_status")
    elif smoke["status"] == "error":
        issues.append("smoke:last_run_failed")
    elif smoke["is_stale"]:
        issues.append("smoke:stale")

    payload = {
        "status": "ok" if not issues else "degraded",
        "app": settings.app_name,
        "checked_at": datetime.now().isoformat(timespec="seconds"),
        "issues": issues,
        "smoke": {
            "available": smoke.get("available"),
            "status": smoke.get("status"),
            "checked_at": smoke.get("checked_at"),
            "age_seconds": smoke.get("age_seconds"),
            "is_stale": smoke.get("is_stale"),
            "failed_module": smoke.get("failed_module"),
            "failed_step": smoke.get("failed_step"),
            "failure_category": smoke.get("failure_category"),
            "log_path": smoke.get("log_path"),
        },
        "storage": storage,
    }
    return JSONResponse(payload, status_code=200)


@app.get("/ready")
def ready() -> JSONResponse:
    storage = _storage_status()
    smoke = _load_smoke_status()
    checks: dict[str, dict[str, object]] = {}
    not_ready_reasons: list[str] = []

    try:
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))
        checks["database"] = {"status": "ok"}
    except Exception as exc:
        checks["database"] = {"status": "error", "detail": str(exc)}
        not_ready_reasons.append("database")

    broken_storage = [name for name, probe in storage.items() if not probe["exists"] or not probe["writable"]]
    checks["storage"] = {
        "status": "ok" if not broken_storage else "error",
        "broken_paths": broken_storage,
    }
    if broken_storage:
        not_ready_reasons.append("storage")

    checks["smoke"] = {
        "status": smoke.get("status"),
        "available": smoke.get("available"),
        "is_stale": smoke.get("is_stale"),
        "checked_at": smoke.get("checked_at"),
    }

    payload = {
        "status": "ready" if not not_ready_reasons else "not_ready",
        "app": settings.app_name,
        "checked_at": datetime.now().isoformat(timespec="seconds"),
        "reasons": not_ready_reasons,
        "checks": checks,
    }
    return JSONResponse(payload, status_code=200 if not not_ready_reasons else 503)
