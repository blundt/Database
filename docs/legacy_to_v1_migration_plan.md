# Migracion controlada legado -> V1

## Diagnostico tecnico breve

- La V1 actual usa PostgreSQL con una sola `DATABASE_URL` operacional y esquema gestionado por Alembic.
- El legado disponible debe tratarse como fuente de lectura en una base temporal separada (`conavre_legacy`), nunca como restore encima de `conavre`.
- El esquema V1 ya separa dominios clave (`users`, `clients`, `projects`, `budgets`, `production`, `finance`, `attendance`, `docs`, `tools`) y tambien separa `materials` e `inventory`, lo que permite excluir materiales sin romper otros dominios.
- El dump `backup_conavre_OK.dump` no aparece dentro del workspace actual, por lo que el restore queda parametrizado por ruta real de archivo.

## Archivos creados / tocados

- [scripts/migration_cli.py](C:/prog/Database/scripts/migration_cli.py)
- [scripts/restore_legacy_dump.ps1](C:/prog/Database/scripts/restore_legacy_dump.ps1)
- [scripts/migration/settings.py](C:/prog/Database/scripts/migration/settings.py)
- [scripts/migration/common.py](C:/prog/Database/scripts/migration/common.py)
- [scripts/migration/manifest.py](C:/prog/Database/scripts/migration/manifest.py)
- [scripts/migration/inventory.py](C:/prog/Database/scripts/migration/inventory.py)
- [scripts/migration/runner.py](C:/prog/Database/scripts/migration/runner.py)
- [scripts/migration/domains/users_permissions.py](C:/prog/Database/scripts/migration/domains/users_permissions.py)
- [scripts/migration/domains/clients_projects.py](C:/prog/Database/scripts/migration/domains/clients_projects.py)
- [scripts/migration/domains/budgets.py](C:/prog/Database/scripts/migration/domains/budgets.py)
- [scripts/migration/domains/production.py](C:/prog/Database/scripts/migration/domains/production.py)
- [scripts/migration/domains/purchases_finance.py](C:/prog/Database/scripts/migration/domains/purchases_finance.py)
- [scripts/migration/domains/attendance.py](C:/prog/Database/scripts/migration/domains/attendance.py)
- [scripts/migration/domains/docs_tools_suppliers.py](C:/prog/Database/scripts/migration/domains/docs_tools_suppliers.py)
- [scripts/migration/domains/materials.py](C:/prog/Database/scripts/migration/domains/materials.py)
- [docs/legacy_to_v1_migration_plan.md](C:/prog/Database/docs/legacy_to_v1_migration_plan.md)

## Plan de restore temporal

1. Levantar solo el servicio `db` de Docker si aun no esta disponible.
2. Restaurar el dump en `conavre_legacy` con [scripts/restore_legacy_dump.ps1](C:/prog/Database/scripts/restore_legacy_dump.ps1).
3. Exportar `CONAVRE_LEGACY_DATABASE_URL` apuntando a `conavre_legacy`.
4. Ejecutar `python scripts/migration_cli.py inventory`.
5. Con el inventario generado en `storage/migration/inventory/latest_inventory.json`, correr preflight por dominio antes de cualquier ETL real.

Ejemplo:

```powershell
docker compose up -d db
.\scripts\restore_legacy_dump.ps1 -DumpPath C:\ruta\backup_conavre_OK.dump -Recreate
$env:CONAVRE_LEGACY_DATABASE_URL = "postgresql+psycopg2://conavre:conavre@localhost:5432/conavre_legacy"
python scripts\migration_cli.py inventory
python scripts\migration_cli.py preflight users_permissions
```

## Matriz origen -> destino

| Dominio | Tablas origen candidatas | Tablas destino V1 | Tratamiento |
| --- | --- | --- | --- |
| Usuarios / permisos | `users`, `roles`, `permissions`, `role_permissions`, `user_roles` | `roles`, `permissions`, `role_permissions`, `users` | Limpieza y homologacion |
| Clientes / proyectos | `clients`, `clientes`, `customers`, `projects`, `proyectos`, `obras` | `clients`, `projects` | Directo con validaciones |
| Presupuestos | `budgets`, `budget_chapters`, `chapters`, `budget_items`, `budget_snapshot` | `budgets`, `budget_snapshots`, `budget_chapters`, costos no-materiales | Limpieza con exclusion material |
| Produccion / planning / HH | `tasks`, `project_tasks`, `weekly_plans`, `work_plan_entries`, `time_entries`, `closures` | `task_templates`, `project_tasks`, `project_subtasks`, `time_entries`, `work_plan_entries`, `production_week_*` | Limpieza y separacion por subdominio |
| Compras / finanzas | `purchase_requests`, `purchase_request_items`, `finance_transactions`, `finance_categories`, `suppliers` | `finance_categories`, `finance_transactions`, `purchase_requests`, `purchase_request_items` | Limpieza sin inventario/materiales |
| Attendance / kiosk | `attendance`, `attendance_events`, `kiosk_logs`, `clockings` | `attendance_events`, `attendance_kiosk_log`, `attendance_month_closures` | Condicional segun consistencia |
| Docs / tools / suppliers | `docs`, `docs_files`, `docs_models`, `tools`, `suppliers` | `docs_models`, `docs_files`, `tools` | Limpieza con staging de suppliers |
| Materiales | `materials`, `inventory`, `inventory_movements`, `stocks` | `materials`, `inventory_movements`, `chapter_materials`, `purchase_receipts` | Excluido del ETL principal |

Nota:
Las tablas origen exactas deben confirmarse con el inventario real del restore temporal. El manifiesto inicial vive en [scripts/migration/manifest.py](C:/prog/Database/scripts/migration/manifest.py).

## Dominios a migrar / excluir

Migrar en esta fase:

- usuarios / roles / permisos
- clientes / proyectos
- presupuestos y capitulos no-materiales
- produccion / weekly / planning / work plan / HH
- compras / finanzas basicas
- attendance / kiosk si es consistente
- docs / tools / suppliers cuando el metadato sea confiable

Excluir de esta fase:

- materiales
- inventory movements
- chapter materials
- reconstruccion de stock
- ejecuciones historicas del assistant y tools hub

## Estrategia ETL

- `inventory`: perfilado real del legado, conteos y clasificacion por dominio.
- `plan`: manifiesto controlado de homologacion y exclusiones.
- `preflight`: compara inventario legado contra tablas target y deja reporte por dominio en `storage/migration/reports/`.
- La carga real queda intencionalmente bloqueada hasta cerrar mapping columna a columna despues del inventario. Esto evita una migracion semi-ciega.
- Cada dominio tiene archivo propio para evolucionar su ETL sin caer en un script monolitico.

## Materiales

- Quedan fuera del ETL principal por duplicidad y mala calidad del catalogo legado.
- No se cargan `materials`, `inventory_movements`, `chapter_materials` ni `purchase_receipts` dependientes de stock.
- Si mas adelante se aprueba una importacion curada, debe ir en un flujo separado con normalizacion de catalogo, deduplicacion, unidad base y validacion operativa.

## Checklist de dry run

1. Verificar que `conavre_legacy` existe y que `conavre` sigue intacta.
2. Ejecutar inventario y revisar tablas no clasificadas.
3. Correr `preflight` por cada dominio.
4. Revisar colisiones esperables por claves naturales en target.
5. Confirmar exclusiones de materiales e inventario.
6. Acordar transformaciones pendientes de password/PIN, estados y documentos binarios.
7. Solo despues habilitar loaders dominio por dominio.

## Riesgos de colision

- `users.username` y `users.email` ya existentes en V1.
- `roles.name` y `permissions.key` superpuestos con bootstrap V1.
- `clients.name` o `clients.rut` duplicados.
- `projects` repetidos por nombre dentro de un mismo cliente.
- `finance_categories.name` y transacciones con duplicacion documental.
- adjuntos `docs` y `finance` sin archivo fisico verificable.
- divergencia semantica entre planning legacy y `work_plan_entries` / `production_week_plans`.

## Validacion minima a ejecutar

- Conteos de entrada por tabla legacy.
- Conteos actuales por tabla target antes del ETL.
- Reporte de tablas no clasificadas.
- Reporte de dominios excluidos.
- Advertencias por tablas target inaccesibles o con colisiones.
- Dry run documentado antes de habilitar cualquier escritura real.
