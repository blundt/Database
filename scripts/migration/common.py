from __future__ import annotations

import json
from dataclasses import asdict, is_dataclass
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any

from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine

from .settings import MigrationSettings


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def make_engine(url: str) -> Engine:
    return create_engine(url, future=True, pool_pre_ping=True)


def fetch_scalar(engine: Engine, sql: str, **params: Any) -> Any:
    with engine.connect() as conn:
        return conn.execute(text(sql), params).scalar()


def write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as handle:
        json.dump(_normalize(payload), handle, ensure_ascii=True, indent=2, sort_keys=True)
        handle.write("\n")


def load_json(path: Path) -> Any:
    with path.open("r", encoding="utf-8") as handle:
        return json.load(handle)


def _normalize(value: Any) -> Any:
    if is_dataclass(value):
        return _normalize(asdict(value))
    if isinstance(value, dict):
        return {str(key): _normalize(item) for key, item in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [_normalize(item) for item in value]
    if isinstance(value, Path):
        return str(value)
    if isinstance(value, Decimal):
        return str(value)
    return value


def require_legacy_url(cfg: MigrationSettings) -> str:
    if not cfg.legacy_database_url:
        raise SystemExit(
            "Falta CONAVRE_LEGACY_DATABASE_URL. "
            "Apunta este valor a la base temporal restaurada, por ejemplo: "
            "postgresql+psycopg2://conavre:conavre@localhost:5432/conavre_legacy"
        )
    return cfg.legacy_database_url
