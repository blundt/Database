from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


@dataclass(slots=True)
class Settings:
    app_name: str
    base_dir: Path
    static_dir: Path
    templates_dir: Path
    storage_dir: Path
    logs_dir: Path
    docs_upload_dir: Path
    finance_upload_dir: Path
    alerts_dir: Path
    secure_dir: Path
    smoke_status_file: Path
    secret_key: str
    session_cookie: str
    database_url: str
    bootstrap_admin_username: str
    bootstrap_admin_password: str
    bootstrap_admin_email: str
    bootstrap_admin_role: str
    default_currency: str
    finance_max_upload_size: int
    docs_max_upload_size: int
    n8n_base_url: str
    n8n_automation_key: str
    run_migrations_on_startup: bool

    def ensure_storage_dirs(self) -> None:
        self.storage_dir.mkdir(parents=True, exist_ok=True)
        self.logs_dir.mkdir(parents=True, exist_ok=True)
        self.docs_upload_dir.mkdir(parents=True, exist_ok=True)
        self.finance_upload_dir.mkdir(parents=True, exist_ok=True)
        self.alerts_dir.mkdir(parents=True, exist_ok=True)
        self.secure_dir.mkdir(parents=True, exist_ok=True)


def _env_bool(name: str, default: bool) -> bool:
    raw_value = os.getenv(name)
    if raw_value is None:
        return default
    return raw_value.strip().lower() in {"1", "true", "yes", "on"}


def load_settings() -> Settings:
    base_dir = Path(__file__).resolve().parent.parent
    storage_dir = base_dir / "storage"
    logs_dir = storage_dir / "logs"
    alerts_dir = storage_dir / "alerts"
    secure_dir = storage_dir / "secure"
    return Settings(
        app_name="CONAVRE DB",
        base_dir=base_dir,
        static_dir=base_dir / "app" / "static",
        templates_dir=base_dir / "app" / "templates",
        storage_dir=storage_dir,
        logs_dir=logs_dir,
        docs_upload_dir=Path(os.getenv("DOCS_UPLOAD_DIR", storage_dir / "docs")),
        finance_upload_dir=Path(os.getenv("FINANCE_UPLOAD_DIR", storage_dir / "finance")),
        alerts_dir=alerts_dir,
        secure_dir=secure_dir,
        smoke_status_file=alerts_dir / "last-smoke-status.json",
        secret_key=os.getenv("SECRET_KEY", "conavre-dev-secret-key"),
        session_cookie=os.getenv("SESSION_COOKIE", "conavre_session"),
        database_url=os.getenv(
            "DATABASE_URL",
            "postgresql+psycopg2://conavre:conavre@db:5432/conavre",
        ),
        bootstrap_admin_username=os.getenv("BOOTSTRAP_ADMIN_USERNAME", "admin"),
        bootstrap_admin_password=os.getenv("BOOTSTRAP_ADMIN_PASSWORD", "admin123"),
        bootstrap_admin_email=os.getenv("BOOTSTRAP_ADMIN_EMAIL", "admin@conavre.local"),
        bootstrap_admin_role=os.getenv("BOOTSTRAP_ADMIN_ROLE", "Admin"),
        default_currency=os.getenv("DEFAULT_CURRENCY", "CLP"),
        finance_max_upload_size=int(os.getenv("FINANCE_MAX_UPLOAD_SIZE", str(10 * 1024 * 1024))),
        docs_max_upload_size=int(os.getenv("DOCS_MAX_UPLOAD_SIZE", str(20 * 1024 * 1024))),
        n8n_base_url=os.getenv("N8N_BASE_URL", "http://n8n:5678"),
        n8n_automation_key=os.getenv("N8N_AUTOMATION_KEY", "conavre-dev-key"),
        run_migrations_on_startup=_env_bool("RUN_MIGRATIONS_ON_STARTUP", True),
    )


settings = load_settings()
settings.ensure_storage_dirs()
