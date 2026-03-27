from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from app.config import settings as app_settings


@dataclass(slots=True)
class MigrationSettings:
    legacy_database_url: str | None
    target_database_url: str
    artifacts_dir: Path
    inventory_path: Path
    reports_dir: Path
    dry_run: bool


def load_migration_settings() -> MigrationSettings:
    artifacts_dir = Path(os.getenv("CONAVRE_MIGRATION_ARTIFACTS_DIR", app_settings.storage_dir / "migration"))
    reports_dir = artifacts_dir / "reports"
    inventory_path = Path(os.getenv("CONAVRE_MIGRATION_INVENTORY_PATH", artifacts_dir / "inventory" / "latest_inventory.json"))
    artifacts_dir.mkdir(parents=True, exist_ok=True)
    reports_dir.mkdir(parents=True, exist_ok=True)
    inventory_path.parent.mkdir(parents=True, exist_ok=True)
    return MigrationSettings(
        legacy_database_url=os.getenv("CONAVRE_LEGACY_DATABASE_URL"),
        target_database_url=os.getenv("CONAVRE_TARGET_DATABASE_URL", app_settings.database_url),
        artifacts_dir=artifacts_dir,
        inventory_path=inventory_path,
        reports_dir=reports_dir,
        dry_run=os.getenv("CONAVRE_MIGRATION_DRY_RUN", "1").strip().lower() not in {"0", "false", "no"},
    )
