from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class DomainSpec:
    key: str
    title: str
    mode: str
    legacy_aliases: tuple[str, ...]
    target_tables: tuple[str, ...]
    natural_keys: dict[str, tuple[str, ...]]
    transformations: tuple[str, ...] = ()
    exclusions: tuple[str, ...] = ()
    dependencies: tuple[str, ...] = ()
    notes: tuple[str, ...] = ()


DOMAIN_SPECS: tuple[DomainSpec, ...] = (
    DomainSpec(
        key="users_permissions",
        title="Usuarios / roles / permisos",
        mode="cleanup",
        legacy_aliases=("users", "user", "roles", "role", "permissions", "role_permissions", "user_roles"),
        target_tables=("roles", "permissions", "role_permissions", "users"),
        natural_keys={"roles": ("name",), "permissions": ("key",), "users": ("username", "email")},
        transformations=(
            "Normalizar nombres de rol y claves de permiso contra el catalogo BASE_PERMISSIONS de V1.",
            "Migrar hashes de password solo si son compatibles con PBKDF2 V1; de lo contrario marcar must_change_password.",
            "PIN de kiosk solo si el legado provee un valor verificable; en caso contrario dejar kiosk_enabled=false o PIN vacio.",
        ),
        notes=(
            "No se deben duplicar permisos bootstrap ya existentes en V1.",
            "Resolver colisiones username/email antes del load final.",
        ),
    ),
    DomainSpec(
        key="clients_projects",
        title="Clientes / proyectos",
        mode="direct",
        legacy_aliases=("clients", "clientes", "customers", "projects", "proyectos", "obras"),
        target_tables=("clients", "projects"),
        natural_keys={"clients": ("name", "rut"), "projects": ("client_id", "name")},
        transformations=(
            "Normalizar RUT, telefono y campos de contacto.",
            "Archivar proyectos historicos en vez de eliminarlos si el legado marca inactividad.",
        ),
        dependencies=("users_permissions",),
    ),
    DomainSpec(
        key="budgets",
        title="Presupuestos / capitulos",
        mode="cleanup",
        legacy_aliases=("budgets", "budget", "presupuestos", "budget_chapters", "chapters", "capitulos", "budget_items", "budget_snapshot"),
        target_tables=("budgets", "budget_snapshots", "budget_chapters", "chapter_labor", "chapter_services", "chapter_subcontracts", "chapter_logistics", "chapter_other_costs"),
        natural_keys={"budgets": ("project_id", "title"), "budget_chapters": ("budget_id", "name", "order_no")},
        transformations=(
            "Excluir componentes materializados en tablas de materiales del legado.",
            "Homologar estados a draft/sent/accepted/archived.",
            "Recalcular porcentajes vacios a 0 y preservar snapshots solo si el JSON es parseable.",
        ),
        exclusions=("chapter_materials", "materials"),
        dependencies=("clients_projects",),
    ),
    DomainSpec(
        key="production",
        title="Produccion / planning / HH",
        mode="cleanup",
        legacy_aliases=("task_templates", "tasks", "project_tasks", "weekly_plans", "production_week_plans", "work_plan_entries", "time_entries", "timesheets", "closures"),
        target_tables=("task_templates", "project_tasks", "project_subtasks", "time_entries", "work_plan_entries", "work_plan_entry_subtasks", "production_operational_comments", "production_week_plans", "production_week_closures", "production_week_deviation_causes"),
        natural_keys={"task_templates": ("name",), "project_tasks": ("project_id", "title"), "time_entries": ("project_id", "user_id", "date", "project_task_id")},
        transformations=(
            "Homologar estados de tarea y HH a catalogos V1.",
            "Separar planning semanal y work plan operativo si el legado los mezcla en una misma tabla.",
            "Imputar created_by_user_id con usuario tecnico de migracion cuando el legado no lo provea.",
        ),
        dependencies=("users_permissions", "clients_projects", "budgets"),
    ),
    DomainSpec(
        key="purchases_finance",
        title="Compras / finanzas basicas",
        mode="cleanup",
        legacy_aliases=("purchase_requests", "purchase_request_items", "purchase_receipts", "finance_transactions", "finance_categories", "payments", "expenses", "suppliers"),
        target_tables=("finance_categories", "finance_transactions", "finance_attachments", "purchase_requests", "purchase_request_items"),
        natural_keys={"finance_categories": ("name",), "finance_transactions": ("date", "amount", "vendor_name", "description"), "purchase_requests": ("project_id", "title", "requested_by_user_id")},
        transformations=(
            "No enlazar purchase_request_items a material_id durante esta migracion.",
            "Mantener supplier_suggested como texto si no existe tabla de proveedores consistente.",
            "Migrar adjuntos solo si el binario/origen de storage esta disponible y verificable.",
        ),
        exclusions=("purchase_receipts", "inventory_movements", "materials"),
        dependencies=("users_permissions", "clients_projects"),
    ),
    DomainSpec(
        key="attendance",
        title="Attendance / kiosk",
        mode="cleanup",
        legacy_aliases=("attendance", "attendance_events", "kiosk_log", "kiosk_logs", "clockings"),
        target_tables=("attendance_events", "attendance_kiosk_log", "attendance_month_closures"),
        natural_keys={"attendance_events": ("user_id", "ts", "event_type", "source"), "attendance_month_closures": ("year", "month")},
        transformations=(
            "Solo migrar si el usuario destino existe y la marca temporal es valida.",
            "Descartar eventos huerfanos o imposibles de atribuir a un usuario V1.",
        ),
        dependencies=("users_permissions",),
    ),
    DomainSpec(
        key="docs_tools_suppliers",
        title="Docs / tools / suppliers",
        mode="cleanup",
        legacy_aliases=("docs", "documents", "docs_files", "docs_models", "tools", "suppliers", "providers"),
        target_tables=("docs_models", "docs_files", "tools"),
        natural_keys={"docs_models": ("name",), "docs_files": ("project_id", "title", "original_filename"), "tools": ("key",)},
        transformations=(
            "Migrar documentos solo si el archivo fisico existe y el metadato minimo es consistente.",
            "Proveedores del legado quedan como staging o texto en compras hasta definir modelo V1 estable.",
            "Tools solo si representan catalogo funcional reutilizable; ejecuciones historicas no son prioridad.",
        ),
        exclusions=("tool_executions", "assistant_conversations", "assistant_messages", "assistant_action_runs"),
        dependencies=("users_permissions", "clients_projects"),
    ),
    DomainSpec(
        key="materials",
        title="Materiales",
        mode="excluded",
        legacy_aliases=("materials", "materiales", "inventory", "inventory_movements", "stocks"),
        target_tables=("materials", "inventory_movements", "chapter_materials", "purchase_receipts"),
        natural_keys={"materials": ("name", "unit")},
        exclusions=(
            "Exclusion explicita por duplicidad y mala calidad del catalogo legado.",
            "Solo se permite una importacion curada posterior, fuera del ETL principal.",
        ),
        notes=("No crear ni actualizar materiales desde legado en V1.", "No reconstruir stock historico durante esta fase."),
    ),
)


DOMAIN_SPEC_BY_KEY = {spec.key: spec for spec in DOMAIN_SPECS}


def normalize_name(value: str) -> str:
    return value.strip().lower().replace(" ", "_")


def match_domain(table_name: str) -> DomainSpec | None:
    normalized = normalize_name(table_name)
    for spec in DOMAIN_SPECS:
        normalized_aliases = {normalize_name(item) for item in spec.legacy_aliases}
        if normalized in normalized_aliases:
            return spec
    return None
