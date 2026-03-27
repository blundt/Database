from __future__ import annotations

import argparse
import json

from migration.inventory import build_inventory
from migration.manifest import DOMAIN_SPECS
from migration.runner import run_domain
from migration.settings import load_migration_settings


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Scaffolding de migracion legado -> V1")
    subparsers = parser.add_subparsers(dest="command", required=True)

    subparsers.add_parser("inventory", help="Perfila tablas legacy y genera inventario JSON")

    plan_parser = subparsers.add_parser("plan", help="Muestra el manifiesto de dominios y exclusiones")
    plan_parser.add_argument("--domain", choices=[spec.key for spec in DOMAIN_SPECS])

    preflight_parser = subparsers.add_parser("preflight", help="Preflight por dominio usando inventario + target")
    preflight_parser.add_argument("domain", choices=[spec.key for spec in DOMAIN_SPECS])

    return parser


def main() -> None:
    parser = build_parser()
    args = parser.parse_args()
    cfg = load_migration_settings()

    if args.command == "inventory":
        payload = build_inventory(cfg)
        print(json.dumps(payload["summary"], indent=2, ensure_ascii=True))
        print(f"Inventario escrito en: {cfg.inventory_path}")
        return

    if args.command == "plan":
        selected = DOMAIN_SPECS
        if args.domain:
            selected = tuple(spec for spec in DOMAIN_SPECS if spec.key == args.domain)
        print(
            json.dumps(
                [
                    {
                        "domain": spec.key,
                        "title": spec.title,
                        "mode": spec.mode,
                        "legacy_aliases": spec.legacy_aliases,
                        "target_tables": spec.target_tables,
                        "transformations": spec.transformations,
                        "exclusions": spec.exclusions,
                        "dependencies": spec.dependencies,
                    }
                    for spec in selected
                ],
                indent=2,
                ensure_ascii=True,
            )
        )
        return

    if args.command == "preflight":
        report_path = run_domain(cfg, args.domain)
        print(f"Reporte preflight escrito en: {report_path}")
        return


if __name__ == "__main__":
    main()
