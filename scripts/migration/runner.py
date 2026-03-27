from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from .common import fetch_scalar, load_json, make_engine, utc_now_iso, write_json
from .manifest import DOMAIN_SPEC_BY_KEY, DomainSpec
from .settings import MigrationSettings


@dataclass(slots=True)
class DomainRunResult:
    domain: str
    mode: str
    dry_run: bool
    supported_for_load: bool
    matched_legacy_tables: list[dict]
    target_table_counts: dict[str, int]
    warnings: list[str]
    next_actions: list[str]


class DomainRunner:
    def __init__(self, spec: DomainSpec) -> None:
        self.spec = spec

    @property
    def supported_for_load(self) -> bool:
        return False

    def run(self, cfg: MigrationSettings) -> DomainRunResult:
        inventory = load_json(cfg.inventory_path)
        matched_tables = [row for row in inventory["tables"] if row.get("domain") == self.spec.key]
        target_engine = make_engine(cfg.target_database_url)
        target_counts: dict[str, int] = {}
        warnings: list[str] = []
        for table_name in self.spec.target_tables:
            try:
                target_counts[table_name] = int(fetch_scalar(target_engine, f'SELECT count(*) FROM "{table_name}"'))
            except Exception as exc:
                warnings.append(f"No fue posible contar target.{table_name}: {exc}")
        if not matched_tables:
            warnings.append("No se encontraron tablas legacy alineadas con este dominio en el inventario actual.")
        if self.spec.mode == "excluded":
            warnings.append("Dominio excluido del ETL principal por decision funcional.")
        elif not self.supported_for_load:
            warnings.append("Scaffolding listo, pero falta cerrar mapping columna a columna con el inventario legado real.")
        next_actions = [
            "Confirmar tablas origen exactas y llaves naturales con el inventario legado.",
            "Definir transformaciones columna a columna antes de habilitar carga real.",
            "Ejecutar dry run con muestreo y validacion de colisiones contra target.",
        ]
        return DomainRunResult(
            domain=self.spec.key,
            mode=self.spec.mode,
            dry_run=cfg.dry_run,
            supported_for_load=self.supported_for_load,
            matched_legacy_tables=matched_tables,
            target_table_counts=target_counts,
            warnings=warnings,
            next_actions=next_actions,
        )


def run_domain(cfg: MigrationSettings, domain_key: str) -> Path:
    spec = DOMAIN_SPEC_BY_KEY[domain_key]
    result = DomainRunner(spec).run(cfg)
    report_path = cfg.reports_dir / f"{domain_key}_preflight.json"
    write_json(report_path, {"generated_at": utc_now_iso(), "spec": spec, "result": result})
    return report_path
