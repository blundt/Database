from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy import text

from .common import make_engine, require_legacy_url, utc_now_iso, write_json
from .manifest import match_domain
from .settings import MigrationSettings


@dataclass(slots=True)
class LegacyTableProfile:
    schema: str
    table: str
    row_count: int
    columns: list[str]
    domain: str | None
    classification: str
    notes: list[str]


def build_inventory(cfg: MigrationSettings) -> dict:
    legacy_engine = make_engine(require_legacy_url(cfg))
    profiles: list[LegacyTableProfile] = []
    with legacy_engine.connect() as conn:
        tables = conn.execute(
            text(
                """
                select table_schema, table_name
                from information_schema.tables
                where table_type = 'BASE TABLE'
                  and table_schema not in ('pg_catalog', 'information_schema')
                order by table_schema, table_name
                """
            )
        ).fetchall()
        for row in tables:
            schema = row.table_schema
            table = row.table_name
            columns = [
                item.column_name
                for item in conn.execute(
                    text(
                        """
                        select column_name
                        from information_schema.columns
                        where table_schema = :schema and table_name = :table
                        order by ordinal_position
                        """
                    ),
                    {"schema": schema, "table": table},
                ).fetchall()
            ]
            quoted_name = f'"{schema}"."{table}"'
            row_count = conn.execute(text(f"select count(*) from {quoted_name}")).scalar_one()
            matched = match_domain(table)
            notes: list[str] = []
            classification = "unclassified"
            if matched is not None:
                classification = matched.mode
                if matched.mode == "excluded":
                    notes.append("Exclusion funcional definida antes de la migracion.")
                elif matched.mode == "cleanup":
                    notes.append("Requiere homologacion/control antes del load.")
                else:
                    notes.append("Candidato a migracion directa con validaciones minimas.")
            profiles.append(
                LegacyTableProfile(
                    schema=schema,
                    table=table,
                    row_count=int(row_count),
                    columns=columns,
                    domain=matched.key if matched else None,
                    classification=classification,
                    notes=notes,
                )
            )
    summary = {
        "generated_at": utc_now_iso(),
        "legacy_database_url_present": True,
        "tables_total": len(profiles),
        "rows_total": sum(item.row_count for item in profiles),
        "classified_total": sum(1 for item in profiles if item.domain),
        "unclassified_total": sum(1 for item in profiles if not item.domain),
    }
    payload = {"summary": summary, "tables": profiles}
    write_json(cfg.inventory_path, payload)
    return payload
