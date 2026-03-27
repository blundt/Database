from __future__ import annotations



import json
import re

from datetime import date, datetime, timedelta, timezone

from decimal import Decimal

from pathlib import Path

from uuid import uuid4



import httpx

from sqlalchemy import func, or_
from sqlalchemy.exc import IntegrityError

from sqlalchemy.orm import Session, joinedload, selectinload



from app import models

from .shared import ONE_HUNDRED, ZERO, as_float, decimalize

from app.config import settings

from app.security import hash_password, verify_password






MIN_ADMIN_PASSWORD_LENGTH = 8
KIOSK_PIN_LENGTH = 6
ADMIN_MANAGE_PERMISSION_KEYS = frozenset({"admin.users.manage", "admin.roles.manage"})
ADMIN_ALL_PERMISSION_KEYS = frozenset({
    "admin.users.manage", "admin.roles.manage", "admin.audit.view", "admin.settings.manage"
})



BASE_PERMISSIONS: list[tuple[str, str]] = [

    ("dashboard.view", "Ver dashboard operativo"),

    ("admin.users.manage", "Gestionar usuarios"),

    ("admin.roles.manage", "Gestionar roles y permisos"),

    ("admin.audit.view", "Ver auditoria"),

    ("admin.settings.manage", "Gestionar parametros"),

    ("clients.manage", "Gestionar clientes"),

    ("projects.manage", "Gestionar proyectos"),

    ("budgets.manage", "Gestionar presupuestos"),

    ("materials.manage", "Gestionar materiales"),

    ("production.manage", "Gestionar produccion"),

    ("time.approve", "Aprobar HH"),

    ("planning.manage", "Gestionar planificacion"),

    ("purchases.manage", "Gestionar compras"),

    ("purchases.approve", "Aprobar compras"),

    ("finance.manage", "Gestionar finanzas"),

    ("attendance.manage", "Gestionar asistencia"),

    ("attendance.kiosk", "Usar kiosk de asistencia"),

    ("docs.manage", "Gestionar documentos"),

    ("tools.use", "Usar tools hub"),

    ("tools.manage", "Administrar tools hub"),

    ("assistant.use", "Usar asistente interno IA / n8n"),

    ("assistant.execute", "Ejecutar acciones controladas del asistente"),

    ("maintenance.manage", "Gestionar mantenimiento correctivo"),

]



FINANCE_ALLOWED_MIME_TYPES = {

    "application/pdf",

    "image/jpeg",

    "image/png",

}


BUDGET_STATUSES = ["draft", "sent", "accepted", "archived"]

TASK_STATUSES = ["open", "in_progress", "done", "cancelled"]

SUBTASK_STATUSES = ["planned", "active", "done", "blocked", "cancelled"]
WORK_PLAN_ENTRY_SUBTASK_CATEGORIES = [
    "Fabricacion",
    "Adaptacion",
    "Preparacion de superficie",
    "Pintura / recubrimiento",
    "Ensamblaje",
    "Laminado / fibra",
    "Reparacion estructural",
    "Montaje / instalacion",
    "Terminacion",
    "Inspeccion / diagnostico",
    "Mantencion",
    "Logistica / apoyo",
    "Otros",
]

TIME_ENTRY_STATUSES = ["draft", "submitted", "approved", "rejected"]

PRELIMINARY_PLAN_NOTE = "Distribucion preliminar automatica"

def _business_days_inclusive(start_date: date, end_date: date) -> list[date]:
    days: list[date] = []
    cursor = start_date
    while cursor <= end_date:
        if cursor.weekday() < 5:
            days.append(cursor)
        cursor += timedelta(days=1)
    return days


def _split_hours_evenly(total_hours: Decimal, day_count: int) -> list[Decimal]:
    if day_count <= 0:
        return []
    total_cents = int((decimalize(total_hours) * 100).quantize(Decimal("1")))
    base_cents, remainder = divmod(total_cents, day_count)
    values: list[Decimal] = []
    for index in range(day_count):
        cents = base_cents + (1 if index < remainder else 0)
        values.append((Decimal(cents) / Decimal("100")).quantize(Decimal("0.01")))
    return values


def sync_preliminary_task_distribution(db: Session, task: models.ProjectTask, acting_user_id: int) -> dict[str, object]:
    entries = list_task_work_plan_entries(db, task.id)
    generated_entries = [entry for entry in entries if entry.user_id is None and (entry.notes or "").strip() == PRELIMINARY_PLAN_NOTE]
    manual_entries = [
        entry
        for entry in entries
        if entry.user_id is not None or ((entry.notes or "").strip() not in {"", PRELIMINARY_PLAN_NOTE})
    ]

    planned_hours = decimalize(task.planned_hours) if task.planned_hours is not None else ZERO
    has_schedule_basis = bool(task.start_date and task.end_date and task.start_date <= task.end_date and planned_hours > ZERO)

    if not has_schedule_basis:
        if generated_entries and not manual_entries:
            for entry in generated_entries:
                db.delete(entry)
            db.commit()
            return {"applied": True, "generated_count": 0, "cleared": True, "skipped_manual": False}
        return {"applied": False, "generated_count": len(generated_entries), "cleared": False, "skipped_manual": bool(manual_entries)}

    workdays = _business_days_inclusive(task.start_date, task.end_date)
    if not workdays:
        if generated_entries and not manual_entries:
            for entry in generated_entries:
                db.delete(entry)
            db.commit()
            return {"applied": True, "generated_count": 0, "cleared": True, "skipped_manual": False}
        return {"applied": False, "generated_count": len(generated_entries), "cleared": False, "skipped_manual": bool(manual_entries)}

    if manual_entries:
        return {"applied": False, "generated_count": len(generated_entries), "cleared": False, "skipped_manual": True}

    distributed_hours = _split_hours_evenly(planned_hours, len(workdays))
    generated_by_date = {entry.date: entry for entry in generated_entries}
    target_dates = set(workdays)

    for entry in generated_entries:
        if entry.date not in target_dates:
            db.delete(entry)

    for work_date, hours in zip(workdays, distributed_hours):
        existing = generated_by_date.get(work_date)
        if existing:
            existing.project_id = task.project_id
            existing.project_task_id = task.id
            existing.user_id = None
            existing.planned_hours = hours
            existing.notes = PRELIMINARY_PLAN_NOTE
        else:
            db.add(models.WorkPlanEntry(
                project_id=task.project_id,
                project_task_id=task.id,
                user_id=None,
                date=work_date,
                planned_hours=hours,
                notes=PRELIMINARY_PLAN_NOTE,
                created_by_user_id=acting_user_id,
            ))

    db.commit()
    return {"applied": True, "generated_count": len(workdays), "cleared": False, "skipped_manual": False}

PURCHASE_STATUSES = ["draft", "submitted", "approved", "rejected", "converted"]

FINANCE_STATUSES = ["draft", "posted", "void"]

FINANCE_TYPES = ["expense", "income"]

PAYMENT_STATUSES = ["unpaid", "paid"]


DEVIATION_CAUSE_CODES = [

    "scope_shift",

    "material_delay",

    "weather",

    "rework",

    "supplier_issue",

    "crew_gap",

    "client_change",

]


























# === Admin / Security ===


class AdminValidationError(ValueError):
    pass


def _clean_admin_text(value: str | None, field_label: str) -> str:
    cleaned = (value or "").strip()
    if not cleaned:
        raise AdminValidationError(f"{field_label} no puede estar vacio.")
    return cleaned


def _admin_permission_keys_for_role(role: models.Role | None) -> set[str]:
    if role is None:
        return set()
    return {
        role_permission.permission.key
        for role_permission in role.role_permissions
        if role_permission.permission is not None and role_permission.permission.key in ADMIN_ALL_PERMISSION_KEYS
    }


def _role_keeps_admin_manage_access(role: models.Role | None) -> bool:
    return bool(_admin_permission_keys_for_role(role) & ADMIN_MANAGE_PERMISSION_KEYS)


def _get_role_for_assignment(db: Session, role_id: int) -> models.Role:
    role = (
        db.query(models.Role)
        .options(selectinload(models.Role.role_permissions).selectinload(models.RolePermission.permission))
        .filter(models.Role.id == role_id)
        .first()
    )
    if role is None:
        raise AdminValidationError("El rol seleccionado no existe.")
    if not role.is_active:
        raise AdminValidationError("No se puede asignar un rol inactivo.")
    return role


def _ensure_unique_role_name(db: Session, name: str, current_role_id: int | None = None) -> None:
    query = db.query(models.Role).filter(func.lower(models.Role.name) == name.lower())
    if current_role_id is not None:
        query = query.filter(models.Role.id != current_role_id)
    if query.first() is not None:
        raise AdminValidationError("Ya existe un rol con ese nombre.")


def _ensure_unique_username(db: Session, username: str, current_user_id: int | None = None) -> None:
    query = db.query(models.User).filter(func.lower(models.User.username) == username.lower())
    if current_user_id is not None:
        query = query.filter(models.User.id != current_user_id)
    if query.first() is not None:
        raise AdminValidationError("Ya existe un usuario con ese nombre.")


def _ensure_unique_email(db: Session, email: str, current_user_id: int | None = None) -> None:
    query = db.query(models.User).filter(func.lower(models.User.email) == email.lower())
    if current_user_id is not None:
        query = query.filter(models.User.id != current_user_id)
    if query.first() is not None:
        raise AdminValidationError("Ya existe un usuario con ese email.")


def _validate_admin_password(password: str, *, required: bool) -> str | None:
    cleaned = (password or "").strip()
    if not cleaned:
        if required:
            raise AdminValidationError("La clave es obligatoria.")
        return None
    if len(cleaned) < MIN_ADMIN_PASSWORD_LENGTH:
        raise AdminValidationError(f"La clave debe tener al menos {MIN_ADMIN_PASSWORD_LENGTH} caracteres.")
    return cleaned


def _validate_kiosk_pin(pin: str, *, required: bool) -> str | None:
    cleaned = (pin or "").strip()
    if not cleaned:
        if required:
            raise AdminValidationError(f"El PIN kiosk debe tener exactamente {KIOSK_PIN_LENGTH} digitos.")
        return None
    if not re.fullmatch(rf"\d{{{KIOSK_PIN_LENGTH}}}", cleaned):
        raise AdminValidationError(f"El PIN kiosk debe tener exactamente {KIOSK_PIN_LENGTH} digitos.")
    return cleaned


def _validated_permission_ids(db: Session, permission_ids: list[int]) -> list[int]:
    unique_ids = sorted({int(permission_id) for permission_id in permission_ids})
    if not unique_ids:
        return []
    existing_ids = {
        permission_id
        for permission_id, in db.query(models.Permission.id).filter(models.Permission.id.in_(unique_ids)).all()
    }
    invalid_ids = [permission_id for permission_id in unique_ids if permission_id not in existing_ids]
    if invalid_ids:
        raise AdminValidationError("Se enviaron permisos invalidos.")
    return unique_ids


def _persist_admin_entity(db: Session, entity: object, *, duplicate_message: str) -> None:
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise AdminValidationError(duplicate_message) from exc
    if hasattr(entity, "__mapper__"):
        db.refresh(entity)


def count_active_users_for_role(db: Session, role_id: int, *, exclude_user_id: int | None = None) -> int:
    query = db.query(models.User).filter(models.User.role_id == role_id, models.User.is_active.is_(True))
    if exclude_user_id is not None:
        query = query.filter(models.User.id != exclude_user_id)
    return query.count()


def validate_settings_values(hh_base_rate: Decimal | float | int | str | None, currency_default: str) -> tuple[Decimal, str]:
    rate = decimalize(hh_base_rate)
    if rate < ZERO:
        raise AdminValidationError("HH base rate no puede ser negativo.")
    currency = _clean_admin_text(currency_default, "Moneda por defecto").upper()
    if not re.fullmatch(r"[A-Z]{3,10}", currency):
        raise AdminValidationError("Moneda por defecto debe usar solo letras y tener entre 3 y 10 caracteres.")
    return rate, currency


def get_settings_row(db: Session) -> models.Settings:

    setting = db.query(models.Settings).first()

    if setting is None:

        setting = models.Settings(hh_base_rate=ZERO, currency_default=settings.default_currency)

        db.add(setting)

        db.commit()

        db.refresh(setting)

    return setting



def bootstrap_system(

    db: Session,

    admin_username: str,

    admin_email: str,

    admin_password: str,

    admin_role_name: str,

    default_currency: str,

) -> None:

    setting = db.query(models.Settings).first()

    if setting is None:

        db.add(models.Settings(hh_base_rate=ZERO, currency_default=default_currency))

        db.commit()



    existing_permissions = {p.key: p for p in db.query(models.Permission).all()}

    for key, description in BASE_PERMISSIONS:

        if key not in existing_permissions:

            db.add(models.Permission(key=key, description=description))

    db.commit()



    admin_role = db.query(models.Role).filter(models.Role.name == admin_role_name).first()

    if admin_role is None:

        admin_role = models.Role(name=admin_role_name, description="Rol administrador bootstrap", is_active=True)

        db.add(admin_role)

        db.commit()

        db.refresh(admin_role)

    elif not admin_role.is_active:

        admin_role.is_active = True

        db.commit()



    all_permissions = db.query(models.Permission).all()

    assigned_ids = {rp.permission_id for rp in admin_role.role_permissions}

    for permission in all_permissions:

        if permission.id not in assigned_ids:

            db.add(models.RolePermission(role_id=admin_role.id, permission_id=permission.id))

    db.commit()



    admin_user = db.query(models.User).filter(models.User.username == admin_username).first()

    if admin_user is None:

        admin_user = models.User(

            username=admin_username,

            email=admin_email,

            password_hash=hash_password(admin_password),

            role_id=admin_role.id,

            is_active=True,

            must_change_password=False,

        )

        db.add(admin_user)

        db.commit()

    else:

        changed = False

        if admin_user.role_id != admin_role.id:

            admin_user.role_id = admin_role.id

            changed = True

        if not admin_user.is_active:

            admin_user.is_active = True

            changed = True

        if changed:

            db.commit()



    if db.query(models.FinanceCategory).count() == 0:

        for name in ["Compras", "Servicios", "Operacion", "Administracion"]:

            db.add(models.FinanceCategory(name=name, is_active=True, created_by_user_id=None))

        db.commit()



    if db.query(models.DocsModel).count() == 0:

        db.add(models.DocsModel(name="Planos", description="Repositorio inicial de documentos tecnicos"))

        db.commit()



def authenticate_user(db: Session, username: str, password: str) -> models.User | None:

    user = (

        db.query(models.User)

        .options(

            joinedload(models.User.role)

            .joinedload(models.Role.role_permissions)

            .joinedload(models.RolePermission.permission)

        )

        .filter(func.lower(models.User.username) == username.lower())

        .first()

    )

    if user is None or not user.is_active:

        return None

    if not verify_password(password, user.password_hash):

        return None

    return user



def authenticate_kiosk_user(db: Session, user_id: int, pin: str) -> models.User | None:

    user = (

        db.query(models.User)

        .options(

            joinedload(models.User.role)

            .joinedload(models.Role.role_permissions)

            .joinedload(models.RolePermission.permission)

        )

        .filter(models.User.id == user_id)

        .first()

    )

    if user is None or not user.is_active or not user.kiosk_enabled or not user.kiosk_pin_hash:

        return None

    if not verify_password(pin, user.kiosk_pin_hash):

        return None

    return user


def change_user_password(db: Session, user: models.User, new_password: str, must_change_password: bool = False) -> models.User:

    user.password_hash = hash_password(new_password)

    user.must_change_password = must_change_password

    db.commit()

    db.refresh(user)

    return user



def list_permissions(db: Session) -> list[models.Permission]:

    return db.query(models.Permission).order_by(models.Permission.key).all()



def _apply_user_admin_filters(query, search: str | None = None, status: str = "all"):

    clean_search = (search or "").strip()
    if clean_search:
        like = f"%{clean_search.lower()}%"
        query = query.filter(
            or_(
                func.lower(models.User.username).like(like),
                func.lower(models.User.email).like(like),
            )
        )

    if status == "active":
        query = query.filter(models.User.is_active.is_(True))
    elif status == "inactive":
        query = query.filter(models.User.is_active.is_(False))

    return query



def users_admin_summary(db: Session, search: str | None = None) -> dict[str, int]:

    base_query = _apply_user_admin_filters(db.query(models.User), search=search, status="all")
    active_query = _apply_user_admin_filters(db.query(models.User), search=search, status="active")
    inactive_query = _apply_user_admin_filters(db.query(models.User), search=search, status="inactive")
    return {
        "total": base_query.count(),
        "active": active_query.count(),
        "inactive": inactive_query.count(),
    }



def list_roles(db: Session, search: str | None = None, status: str = "all") -> list[models.Role]:

    query = db.query(models.Role).options(
        selectinload(models.Role.role_permissions).selectinload(models.RolePermission.permission),
        selectinload(models.Role.users),
    )
    clean_search = (search or "").strip()
    if clean_search:
        like = f"%{clean_search.lower()}%"
        query = query.filter(
            or_(
                func.lower(models.Role.name).like(like),
                func.lower(func.coalesce(models.Role.description, "")).like(like),
            )
        )
    if status == "active":
        query = query.filter(models.Role.is_active.is_(True))
    elif status == "inactive":
        query = query.filter(models.Role.is_active.is_(False))

    return query.order_by(models.Role.name).all()



def roles_admin_summary(db: Session, search: str | None = None) -> dict[str, int]:

    clean_search = (search or "").strip()

    def _count(status: str) -> int:
        query = db.query(models.Role)
        if clean_search:
            like = f"%{clean_search.lower()}%"
            query = query.filter(
                or_(
                    func.lower(models.Role.name).like(like),
                    func.lower(func.coalesce(models.Role.description, "")).like(like),
                )
            )
        if status == "active":
            query = query.filter(models.Role.is_active.is_(True))
        elif status == "inactive":
            query = query.filter(models.Role.is_active.is_(False))
        return query.count()

    return {"total": _count("all"), "active": _count("active"), "inactive": _count("inactive")}



def role_usage_summary(role: models.Role | None) -> dict[str, int]:

    users = list(role.users) if role and role.users else []
    return {
        "users_total": len(users),
        "users_active": sum(1 for row in users if row.is_active),
        "permissions_total": len(role.role_permissions) if role else 0,
    }



def grouped_permissions_for_admin(permissions: list[models.Permission]) -> list[dict[str, object]]:

    groups: dict[str, list[models.Permission]] = {}
    for permission in permissions:
        prefix = permission.key.split(".", 1)[0] if "." in permission.key else "general"
        groups.setdefault(prefix, []).append(permission)
    ordered_keys = sorted(groups.keys())
    return [
        {"key": key, "label": key.upper(), "permissions": sorted(groups[key], key=lambda row: row.key)}
        for key in ordered_keys
    ]



def admin_recent_audit_logs(db: Session, limit: int = 8) -> list[models.AuditLog]:

    admin_entities = ("user", "role", "role_permissions", "settings", "user_password")
    return (
        db.query(models.AuditLog)
        .options(joinedload(models.AuditLog.user))
        .filter(models.AuditLog.entity.in_(admin_entities))
        .order_by(models.AuditLog.created_at.desc())
        .limit(limit)
        .all()
    )



def admin_overview_context(db: Session) -> dict[str, object]:

    roles = list_roles(db)
    inactive_roles_in_use = [role for role in roles if not role.is_active and role.users]
    roles_in_use = [role for role in roles if role.users]
    users_pending_password_change = db.query(models.User).filter(
        models.User.is_active.is_(True),
        models.User.must_change_password.is_(True),
    ).count()
    return {
        "users_summary": users_admin_summary(db),
        "roles_summary": roles_admin_summary(db),
        "recent_logs": admin_recent_audit_logs(db),
        "signals": {
            "inactive_roles_in_use": inactive_roles_in_use,
            "roles_in_use_count": len(roles_in_use),
            "users_pending_password_change": users_pending_password_change,
        },
    }



def list_users(db: Session, search: str | None = None, status: str = "all") -> list[models.User]:

    query = db.query(models.User).options(joinedload(models.User.role))
    query = _apply_user_admin_filters(query, search=search, status=status)
    return query.order_by(models.User.username).all()



def list_kiosk_users(db: Session) -> list[models.User]:

    return (
        db.query(models.User)
        .options(joinedload(models.User.role))
        .filter(
            models.User.is_active.is_(True),
            models.User.kiosk_enabled.is_(True),
        )
        .order_by(models.User.username)
        .all()
    )


def create_role(db: Session, name: str, description: str | None) -> models.Role:

    clean_name = _clean_admin_text(name, "Nombre del rol")
    _ensure_unique_role_name(db, clean_name)
    role = models.Role(name=clean_name, description=(description or "").strip() or None, is_active=True)

    db.add(role)

    _persist_admin_entity(db, role, duplicate_message="Ya existe un rol con ese nombre.")

    return role



def update_role(db: Session, role: models.Role, name: str, description: str | None) -> models.Role:

    clean_name = _clean_admin_text(name, "Nombre del rol")
    _ensure_unique_role_name(db, clean_name, current_role_id=role.id)
    role.name = clean_name

    role.description = (description or "").strip() or None

    _persist_admin_entity(db, role, duplicate_message="Ya existe un rol con ese nombre.")

    return role



def toggle_role(db: Session, role: models.Role) -> models.Role:

    if role.is_active and count_active_users_for_role(db, role.id) > 0:
        raise AdminValidationError("No se puede desactivar un rol con usuarios activos asignados.")
    role.is_active = not role.is_active

    _persist_admin_entity(db, role, duplicate_message="No fue posible actualizar el rol.")

    return role



def assign_permissions_to_role(
    db: Session,
    role: models.Role,
    permission_ids: list[int],
    *,
    protect_manage_access: bool = False,
) -> models.Role:

    valid_permission_ids = _validated_permission_ids(db, permission_ids)
    if protect_manage_access:
        selected_permission_keys = {
            key
            for key, in db.query(models.Permission.key).filter(models.Permission.id.in_(valid_permission_ids)).all()
        }
        if not (selected_permission_keys & ADMIN_MANAGE_PERMISSION_KEYS):
            raise AdminValidationError("Tu rol actual debe conservar al menos un permiso de gestion ADMIN.")

    db.query(models.RolePermission).filter(models.RolePermission.role_id == role.id).delete()

    for permission_id in valid_permission_ids:

        db.add(models.RolePermission(role_id=role.id, permission_id=permission_id))

    _persist_admin_entity(db, role, duplicate_message="No fue posible actualizar los permisos del rol.")

    return role



def create_user(

    db: Session,

    username: str,

    email: str,

    password: str,

    role_id: int,

    is_active: bool,

    must_change_password: bool,

    kiosk_enabled: bool = False,

    kiosk_pin: str | None = None,

) -> models.User:

    clean_username = _clean_admin_text(username, "Usuario")
    clean_email = _clean_admin_text(email, "Email")
    clean_password = _validate_admin_password(password, required=True)
    clean_kiosk_pin = _validate_kiosk_pin(kiosk_pin or "", required=kiosk_enabled)
    _ensure_unique_username(db, clean_username)
    _ensure_unique_email(db, clean_email)
    role = _get_role_for_assignment(db, role_id)

    user = models.User(

        username=clean_username,

        email=clean_email,

        password_hash=hash_password(clean_password or ""),

        role_id=role.id,

        is_active=is_active,

        must_change_password=must_change_password,

        kiosk_pin_hash=hash_password(clean_kiosk_pin) if clean_kiosk_pin else None,

        kiosk_enabled=kiosk_enabled,

    )

    db.add(user)

    _persist_admin_entity(db, user, duplicate_message="No fue posible crear el usuario. Revisa usuario y email.")

    return user



def update_user(

    db: Session,

    user: models.User,

    username: str,

    email: str,

    role_id: int,

    is_active: bool,

    must_change_password: bool,

    password: str | None = None,

    kiosk_enabled: bool = False,

    kiosk_pin: str | None = None,

    acting_user: models.User | None = None,

) -> models.User:

    clean_username = _clean_admin_text(username, "Usuario")
    clean_email = _clean_admin_text(email, "Email")
    clean_password = _validate_admin_password(password or "", required=False)
    clean_kiosk_pin = _validate_kiosk_pin(kiosk_pin or "", required=False)
    role = _get_role_for_assignment(db, role_id)
    _ensure_unique_username(db, clean_username, current_user_id=user.id)
    _ensure_unique_email(db, clean_email, current_user_id=user.id)

    if acting_user is not None and acting_user.id == user.id and not is_active:
        raise AdminValidationError("No puedes desactivarte a ti mismo.")
    if acting_user is not None and acting_user.id == user.id and not _role_keeps_admin_manage_access(role):
        raise AdminValidationError("No puedes asignarte un rol sin permisos de gestion ADMIN.")

    user.username = clean_username

    user.email = clean_email

    user.role_id = role.id

    user.is_active = is_active

    user.must_change_password = must_change_password

    user.kiosk_enabled = kiosk_enabled

    if kiosk_enabled and not (clean_kiosk_pin or user.kiosk_pin_hash):
        raise AdminValidationError(f"Debes definir un PIN kiosk de {KIOSK_PIN_LENGTH} digitos antes de habilitar este usuario.")

    if clean_password:

        user.password_hash = hash_password(clean_password)

    if clean_kiosk_pin:

        user.kiosk_pin_hash = hash_password(clean_kiosk_pin)

    _persist_admin_entity(db, user, duplicate_message="No fue posible actualizar el usuario. Revisa usuario y email.")

    return user



def toggle_user(db: Session, user: models.User, *, acting_user: models.User | None = None) -> models.User:

    if acting_user is not None and acting_user.id == user.id and user.is_active:
        raise AdminValidationError("No puedes desactivarte a ti mismo.")

    user.is_active = not user.is_active

    _persist_admin_entity(db, user, duplicate_message="No fue posible actualizar el usuario.")

    return user



def audit_filter_options(db: Session) -> dict[str, list[str]]:

    actions = [row[0] for row in db.query(models.AuditLog.action).distinct().order_by(models.AuditLog.action).all() if row[0]]
    entities = [row[0] for row in db.query(models.AuditLog.entity).distinct().order_by(models.AuditLog.entity).all() if row[0]]
    return {"actions": actions, "entities": entities}



def list_audit_logs(
    db: Session,
    limit: int = 200,
    actor: str | None = None,
    action: str | None = None,
    entity: str | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
) -> list[models.AuditLog]:

    query = db.query(models.AuditLog).options(joinedload(models.AuditLog.user)).outerjoin(models.User, models.AuditLog.user_id == models.User.id)

    clean_actor = (actor or "").strip()
    if clean_actor:
        like = f"%{clean_actor.lower()}%"
        query = query.filter(func.lower(func.coalesce(models.User.username, "")).like(like))

    clean_action = (action or "").strip()
    if clean_action:
        query = query.filter(models.AuditLog.action == clean_action)

    clean_entity = (entity or "").strip()
    if clean_entity:
        query = query.filter(models.AuditLog.entity == clean_entity)

    if date_from is not None:
        query = query.filter(func.date(models.AuditLog.created_at) >= date_from)
    if date_to is not None:
        query = query.filter(func.date(models.AuditLog.created_at) <= date_to)

    return query.order_by(models.AuditLog.created_at.desc()).limit(limit).all()


def load_daily_smoke_status() -> dict[str, object]:

    default_status = {

        "status": "unknown",

        "label": "Sin datos",

        "checked_at": None,

        "checked_at_display": "Sin ejecuciones registradas",

        "message": "Todavia no hay un resultado persistido del smoke diario.",

        "log_path": None,

        "alert_path": None,

        "base_url": None,

        "smoke_username": None,

        "credential_source": None,

        "webhook_enabled": False,

        "webhook_delivered": False,

        "webhook_event": None,

        "is_ok": False,

        "has_failure": False,

    }

    if not settings.smoke_status_file.exists():

        return default_status



    try:

        payload = json.loads(settings.smoke_status_file.read_text(encoding="utf-8"))

    except (OSError, json.JSONDecodeError):

        return {

            **default_status,

            "message": f"No fue posible leer {settings.smoke_status_file.name}.",

        }



    status = str(payload.get("status") or "unknown").lower()

    checked_at = payload.get("checked_at")

    checked_at_display = "Sin marca de tiempo"

    if checked_at:

        checked_at_display = str(checked_at)

        try:

            checked_at_display = datetime.fromisoformat(str(checked_at)).strftime("%Y-%m-%d %H:%M:%S")

        except ValueError:

            pass



    webhook_info = payload.get("webhook") or {}

    label_map = {"ok": "OK", "error": "Falla", "unknown": "Sin datos"}

    return {

        "status": status,

        "label": label_map.get(status, status.upper()),

        "checked_at": checked_at,

        "checked_at_display": checked_at_display,

        "message": payload.get("message") or default_status["message"],

        "log_path": payload.get("log_path"),

        "alert_path": payload.get("alert_path"),

        "base_url": payload.get("base_url"),

        "smoke_username": payload.get("smoke_username"),

        "credential_source": payload.get("credential_source"),

        "webhook_enabled": bool(webhook_info.get("enabled")),

        "webhook_delivered": bool(webhook_info.get("delivered")),

        "webhook_event": webhook_info.get("event"),

        "is_ok": status == "ok",

        "has_failure": status == "error",

    }





# === Shell / Dashboard ===



def dashboard_summary(db: Session) -> dict[str, object]:

    active_clients_count = db.query(models.Client).filter(models.Client.is_active.is_(True)).count()

    active_projects_count = db.query(models.Project).filter(models.Project.archived_at.is_(None)).count()

    open_budgets_count = db.query(models.Budget).filter(models.Budget.status.in_(["draft", "sent"])).count()

    pending_purchase_requests = db.query(models.PurchaseRequest).filter(models.PurchaseRequest.status == "submitted").count()

    pending_hh_approvals = db.query(models.TimeEntry).filter(models.TimeEntry.status == "submitted").count()

    unpaid_finance_transactions = db.query(models.FinanceTransaction).filter(

        models.FinanceTransaction.payment_status == "unpaid",

        models.FinanceTransaction.status != "void",

    ).count()

    # Import local deliberado: attendance ya fue extraido y evitamos acoplar core.py al modulo completo en import time.
    from .attendance import attendance_anomalies

    open_attendance_anomalies = len(attendance_anomalies(db))

    return {

        "active_clients": active_clients_count,

        "active_projects": active_projects_count,

        "open_budgets": open_budgets_count,

        "pending_purchase_requests": pending_purchase_requests,

        "pending_hh_approvals": pending_hh_approvals,

        "unpaid_finance_transactions": unpaid_finance_transactions,

        "open_attendance_anomalies": open_attendance_anomalies,

        "recent_finance_transactions": (

            db.query(models.FinanceTransaction)

            .order_by(models.FinanceTransaction.created_at.desc())

            .limit(8)

            .all()

        ),

        "recent_audit_logs": list_audit_logs(db, limit=8),

        "daily_smoke": load_daily_smoke_status(),

    }





# === Clients / Projects / Materials ===










































def list_materials(db: Session, include_inactive: bool = True) -> list[models.Material]:

    query = db.query(models.Material).order_by(models.Material.name)

    if not include_inactive:

        query = query.filter(models.Material.is_active.is_(True))

    return query.all()





def create_material(db: Session, data: dict[str, object]) -> models.Material:

    material = models.Material(**data)

    db.add(material)

    db.commit()

    db.refresh(material)

    return material





def update_material(db: Session, material: models.Material, data: dict[str, object]) -> models.Material:

    for key, value in data.items():

        setattr(material, key, value)

    db.commit()

    db.refresh(material)

    return material





def toggle_material(db: Session, material: models.Material) -> models.Material:

    material.is_active = not material.is_active

    db.commit()

    db.refresh(material)

    return material






















# === Budgets ===









































































































# === Production setup ===



def list_task_templates(db: Session, include_inactive: bool = True) -> list[models.TaskTemplate]:

    query = db.query(models.TaskTemplate).order_by(models.TaskTemplate.name)

    if not include_inactive:

        query = query.filter(models.TaskTemplate.is_active.is_(True))

    return query.all()





def create_task_template(db: Session, data: dict[str, object]) -> models.TaskTemplate:

    template = models.TaskTemplate(**data)

    db.add(template)

    db.commit()

    db.refresh(template)

    return template





def update_task_template(db: Session, template: models.TaskTemplate, data: dict[str, object]) -> models.TaskTemplate:

    for key, value in data.items():

        setattr(template, key, value)

    db.commit()

    db.refresh(template)

    return template





def toggle_task_template(db: Session, template: models.TaskTemplate) -> models.TaskTemplate:

    template.is_active = not template.is_active

    db.commit()

    db.refresh(template)

    return template





# === Production ===



def list_project_tasks(db: Session) -> list[models.ProjectTask]:

    return (

        db.query(models.ProjectTask)

        .options(

            joinedload(models.ProjectTask.project).joinedload(models.Project.client),

            joinedload(models.ProjectTask.task_template),

            joinedload(models.ProjectTask.assigned_to_user),

            selectinload(models.ProjectTask.operative_users),

            selectinload(models.ProjectTask.subtasks),

            joinedload(models.ProjectTask.budget_chapter),

            selectinload(models.ProjectTask.time_entries),

        )

        .order_by(models.ProjectTask.created_at.desc())

        .all()

    )





def get_project_task(db: Session, task_id: int) -> models.ProjectTask | None:

    return (

        db.query(models.ProjectTask)

        .options(

            joinedload(models.ProjectTask.project).joinedload(models.Project.client),

            joinedload(models.ProjectTask.task_template),

            joinedload(models.ProjectTask.created_by_user),

            joinedload(models.ProjectTask.assigned_to_user),

            selectinload(models.ProjectTask.operative_users),

            selectinload(models.ProjectTask.subtasks),

            joinedload(models.ProjectTask.budget_chapter),

            selectinload(models.ProjectTask.time_entries).joinedload(models.TimeEntry.user),

            selectinload(models.ProjectTask.time_entries).joinedload(models.TimeEntry.approved_by_user),

        )

        .filter(models.ProjectTask.id == task_id)

        .first()

    )





def create_project_task(db: Session, data: dict[str, object]) -> models.ProjectTask:

    operative_user_ids = [int(value) for value in data.pop("operative_user_ids", []) if value]
    task = models.ProjectTask(**data)
    if operative_user_ids:
        task.operative_users = db.query(models.User).filter(models.User.id.in_(operative_user_ids)).all()

    db.add(task)

    db.commit()

    db.refresh(task)

    return task





def update_project_task(db: Session, task: models.ProjectTask, data: dict[str, object]) -> models.ProjectTask:

    operative_user_ids = data.pop("operative_user_ids", None)
    for key, value in data.items():

        setattr(task, key, value)

    if operative_user_ids is not None:
        user_ids = [int(value) for value in operative_user_ids if value]
        task.operative_users = db.query(models.User).filter(models.User.id.in_(user_ids)).all() if user_ids else []

    db.commit()

    db.refresh(task)

    return task





def list_project_subtasks(db: Session, task_id: int | None = None, active_only: bool = False) -> list[models.ProjectSubtask]:

    query = db.query(models.ProjectSubtask).options(
        joinedload(models.ProjectSubtask.project_task).joinedload(models.ProjectTask.project),
    )
    if task_id is not None:
        query = query.filter(models.ProjectSubtask.project_task_id == task_id)
    if active_only:
        query = query.filter(models.ProjectSubtask.is_active.is_(True))
    return query.order_by(models.ProjectSubtask.project_task_id, models.ProjectSubtask.sequence_order, models.ProjectSubtask.id).all()



def get_project_subtask(db: Session, subtask_id: int) -> models.ProjectSubtask | None:

    return (
        db.query(models.ProjectSubtask)
        .options(joinedload(models.ProjectSubtask.project_task).joinedload(models.ProjectTask.project))
        .filter(models.ProjectSubtask.id == subtask_id)
        .first()
    )



def create_project_subtask(db: Session, data: dict[str, object]) -> models.ProjectSubtask:

    item = models.ProjectSubtask(**data)
    db.add(item)
    db.commit()
    db.refresh(item)
    return item



def update_project_subtask(db: Session, item: models.ProjectSubtask, data: dict[str, object]) -> models.ProjectSubtask:

    for key, value in data.items():
        setattr(item, key, value)
    db.commit()
    db.refresh(item)
    return item



def list_work_plan_entry_subtasks(db: Session, work_plan_entry_id: int) -> list[models.WorkPlanEntrySubtask]:

    return (
        db.query(models.WorkPlanEntrySubtask)
        .filter(models.WorkPlanEntrySubtask.work_plan_entry_id == work_plan_entry_id)
        .order_by(models.WorkPlanEntrySubtask.sequence_order, models.WorkPlanEntrySubtask.id)
        .all()
    )



def get_work_plan_entry_subtask(db: Session, subtask_id: int) -> models.WorkPlanEntrySubtask | None:

    return (
        db.query(models.WorkPlanEntrySubtask)
        .options(joinedload(models.WorkPlanEntrySubtask.work_plan_entry))
        .filter(models.WorkPlanEntrySubtask.id == subtask_id)
        .first()
    )



def create_work_plan_entry_subtask(db: Session, data: dict[str, object]) -> models.WorkPlanEntrySubtask:

    item = models.WorkPlanEntrySubtask(**data)
    db.add(item)
    db.commit()
    db.refresh(item)
    return item



def update_work_plan_entry_subtask(db: Session, item: models.WorkPlanEntrySubtask, data: dict[str, object]) -> models.WorkPlanEntrySubtask:

    for key, value in data.items():
        setattr(item, key, value)
    db.commit()
    db.refresh(item)
    return item



def delete_work_plan_entry_subtask(db: Session, item: models.WorkPlanEntrySubtask) -> None:

    db.delete(item)
    db.commit()



def list_time_entries(db: Session, user_id: int | None = None, pending_only: bool = False) -> list[models.TimeEntry]:

    query = db.query(models.TimeEntry).options(

        joinedload(models.TimeEntry.project),

        joinedload(models.TimeEntry.project_task),

        joinedload(models.TimeEntry.user),

        joinedload(models.TimeEntry.approved_by_user),

    )

    if user_id:

        query = query.filter(models.TimeEntry.user_id == user_id)

    if pending_only:

        query = query.filter(models.TimeEntry.status == "submitted")

    return query.order_by(models.TimeEntry.date.desc(), models.TimeEntry.created_at.desc()).all()





def create_time_entry(db: Session, data: dict[str, object]) -> models.TimeEntry:

    entry = models.TimeEntry(**data)

    db.add(entry)

    db.commit()

    db.refresh(entry)

    return entry





def update_time_entry(db: Session, entry: models.TimeEntry, data: dict[str, object]) -> models.TimeEntry:

    for key, value in data.items():

        setattr(entry, key, value)

    entry.status = "draft"

    entry.submitted_at = None

    entry.approved_at = None

    entry.rejected_at = None

    entry.decision_note = None

    db.commit()

    db.refresh(entry)

    return entry





def submit_time_entry(db: Session, entry: models.TimeEntry) -> models.TimeEntry:

    entry.status = "submitted"

    entry.submitted_at = datetime.now(timezone.utc)

    entry.rejected_at = None

    entry.decision_note = None

    db.commit()

    db.refresh(entry)

    return entry





def approve_time_entry(db: Session, entry: models.TimeEntry, approver: models.User, note: str | None) -> models.TimeEntry:

    entry.status = "approved"

    entry.approved_at = datetime.now(timezone.utc)

    entry.approved_by_user_id = approver.id

    entry.rejected_at = None

    entry.rejected_by_user_id = None

    entry.decision_note = (note or "").strip() or None

    db.commit()

    db.refresh(entry)

    return entry





def reject_time_entry(db: Session, entry: models.TimeEntry, approver: models.User, note: str | None) -> models.TimeEntry:

    entry.status = "rejected"

    entry.rejected_at = datetime.now(timezone.utc)

    entry.rejected_by_user_id = approver.id

    entry.approved_at = None

    entry.approved_by_user_id = None

    entry.decision_note = (note or "").strip() or None

    db.commit()

    db.refresh(entry)

    return entry





def create_work_plan_entry(db: Session, data: dict[str, object]) -> models.WorkPlanEntry:

    entry = models.WorkPlanEntry(**data)

    db.add(entry)

    db.commit()

    db.refresh(entry)

    return entry





def list_work_plan_entries(db: Session, start_date: date | None = None, end_date: date | None = None) -> list[models.WorkPlanEntry]:

    query = db.query(models.WorkPlanEntry).options(

        joinedload(models.WorkPlanEntry.project),

        joinedload(models.WorkPlanEntry.project_task).joinedload(models.ProjectTask.assigned_to_user),

        joinedload(models.WorkPlanEntry.project_task).selectinload(models.ProjectTask.subtasks),

        joinedload(models.WorkPlanEntry.project_subtask),

        selectinload(models.WorkPlanEntry.operational_subtasks),

        joinedload(models.WorkPlanEntry.user),

    )

    if start_date:

        query = query.filter(models.WorkPlanEntry.date >= start_date)

    if end_date:

        query = query.filter(models.WorkPlanEntry.date <= end_date)

    return query.order_by(models.WorkPlanEntry.date, models.WorkPlanEntry.project_id).all()



def get_work_plan_entry(db: Session, entry_id: int) -> models.WorkPlanEntry | None:

    return (
        db.query(models.WorkPlanEntry)
        .options(
            joinedload(models.WorkPlanEntry.project),
            joinedload(models.WorkPlanEntry.project_task).selectinload(models.ProjectTask.subtasks),
            joinedload(models.WorkPlanEntry.project_subtask),
            selectinload(models.WorkPlanEntry.operational_subtasks),
            joinedload(models.WorkPlanEntry.user),
        )
        .filter(models.WorkPlanEntry.id == entry_id)
        .first()
    )



def list_task_work_plan_entries(
    db: Session,
    task_id: int,
    start_date: date | None = None,
    end_date: date | None = None,
) -> list[models.WorkPlanEntry]:

    query = db.query(models.WorkPlanEntry).options(
        joinedload(models.WorkPlanEntry.project),
        joinedload(models.WorkPlanEntry.project_task).selectinload(models.ProjectTask.subtasks),
        joinedload(models.WorkPlanEntry.project_subtask),
        selectinload(models.WorkPlanEntry.operational_subtasks),
        joinedload(models.WorkPlanEntry.user),
    ).filter(models.WorkPlanEntry.project_task_id == task_id)

    if start_date:
        query = query.filter(models.WorkPlanEntry.date >= start_date)
    if end_date:
        query = query.filter(models.WorkPlanEntry.date <= end_date)

    return query.order_by(models.WorkPlanEntry.date, models.WorkPlanEntry.id).all()



def update_work_plan_entry(db: Session, entry: models.WorkPlanEntry, data: dict[str, object]) -> models.WorkPlanEntry:

    for key, value in data.items():
        setattr(entry, key, value)

    db.commit()
    db.refresh(entry)
    return entry



def delete_work_plan_entry(db: Session, entry: models.WorkPlanEntry) -> None:

    db.delete(entry)
    db.commit()



def list_operational_comments(
    db: Session,
    task_id: int | None = None,
    work_date: date | None = None,
) -> list[models.ProductionOperationalComment]:

    query = db.query(models.ProductionOperationalComment).options(
        joinedload(models.ProductionOperationalComment.project_task).joinedload(models.ProjectTask.assigned_to_user),
        joinedload(models.ProductionOperationalComment.user),
        joinedload(models.ProductionOperationalComment.created_by_user),
    )
    if task_id:
        query = query.filter(models.ProductionOperationalComment.project_task_id == task_id)
    if work_date:
        query = query.filter(models.ProductionOperationalComment.work_date == work_date)
    return query.order_by(models.ProductionOperationalComment.work_date.desc(), models.ProductionOperationalComment.updated_at.desc()).all()



def get_operational_comment(db: Session, comment_id: int) -> models.ProductionOperationalComment | None:

    return (
        db.query(models.ProductionOperationalComment)
        .options(
            joinedload(models.ProductionOperationalComment.project_task).joinedload(models.ProjectTask.assigned_to_user),
            joinedload(models.ProductionOperationalComment.user),
            joinedload(models.ProductionOperationalComment.created_by_user),
        )
        .filter(models.ProductionOperationalComment.id == comment_id)
        .first()
    )



def get_operational_comment_for_scope(
    db: Session, task_id: int, user_id: int, work_date: date
) -> models.ProductionOperationalComment | None:

    return (
        db.query(models.ProductionOperationalComment)
        .filter(
            models.ProductionOperationalComment.project_task_id == task_id,
            models.ProductionOperationalComment.user_id == user_id,
            models.ProductionOperationalComment.work_date == work_date,
        )
        .first()
    )



def create_operational_comment(db: Session, data: dict[str, object]) -> models.ProductionOperationalComment:

    item = models.ProductionOperationalComment(**data)
    db.add(item)
    db.commit()
    db.refresh(item)
    return item



def update_operational_comment(db: Session, item: models.ProductionOperationalComment, data: dict[str, object]) -> models.ProductionOperationalComment:

    for key, value in data.items():
        setattr(item, key, value)
    db.commit()
    db.refresh(item)
    return item



def delete_operational_comment(db: Session, item: models.ProductionOperationalComment) -> None:

    db.delete(item)
    db.commit()



def has_approved_time_entry_for_scope(db: Session, task_id: int, user_id: int, work_date: date) -> bool:

    return db.query(models.TimeEntry.id).filter(
        models.TimeEntry.project_task_id == task_id,
        models.TimeEntry.user_id == user_id,
        models.TimeEntry.date == work_date,
        models.TimeEntry.status == "approved",
    ).first() is not None



def operational_comment_for_time_entry(db: Session, entry: models.TimeEntry) -> models.ProductionOperationalComment | None:

    if entry.project_task_id is None:
        return None
    return get_operational_comment_for_scope(db, entry.project_task_id, entry.user_id, entry.date)



def create_week_plan_entry(db: Session, data: dict[str, object]) -> models.ProductionWeekPlan:

    entry = models.ProductionWeekPlan(**data)

    db.add(entry)

    db.commit()

    db.refresh(entry)

    return entry





def list_week_plan_entries(db: Session, week_start: date | None = None) -> list[models.ProductionWeekPlan]:

    query = db.query(models.ProductionWeekPlan).options(

        joinedload(models.ProductionWeekPlan.project),

        joinedload(models.ProductionWeekPlan.project_task),

        joinedload(models.ProductionWeekPlan.user),

    )

    if week_start:

        query = query.filter(models.ProductionWeekPlan.week_start == week_start)

    return query.order_by(models.ProductionWeekPlan.week_start.desc(), models.ProductionWeekPlan.day_date).all()





def close_week(db: Session, project: models.Project, week_start: date, closed_by_user_id: int, note: str | None) -> models.ProductionWeekClosure:

    existing = db.query(models.ProductionWeekClosure).filter(

        models.ProductionWeekClosure.project_id == project.id,

        models.ProductionWeekClosure.week_start == week_start,

    ).first()

    if existing:

        existing.reopened_at = None

        existing.reopened_by_user_id = None

        existing.reopened_note = None

        existing.note = (note or "").strip() or existing.note

        db.commit()

        db.refresh(existing)

        return existing

    closure = models.ProductionWeekClosure(

        project_id=project.id,

        week_start=week_start,

        week_end=week_start + timedelta(days=6),

        closed_by_user_id=closed_by_user_id,

        note=(note or "").strip() or None,

    )

    db.add(closure)

    db.commit()

    db.refresh(closure)

    return closure





def reopen_week(db: Session, closure: models.ProductionWeekClosure, reopened_by_user_id: int, note: str | None) -> models.ProductionWeekClosure:

    closure.reopened_at = datetime.now(timezone.utc)

    closure.reopened_by_user_id = reopened_by_user_id

    closure.reopened_note = (note or "").strip() or None

    db.commit()

    db.refresh(closure)

    return closure





def list_week_closures(db: Session) -> list[models.ProductionWeekClosure]:

    return (

        db.query(models.ProductionWeekClosure)

        .options(joinedload(models.ProductionWeekClosure.project), joinedload(models.ProductionWeekClosure.closed_by_user))

        .order_by(models.ProductionWeekClosure.week_start.desc())

        .all()

    )





def get_week_closure_detail(db: Session, closure_id: int) -> models.ProductionWeekClosure | None:

    return (

        db.query(models.ProductionWeekClosure)

        .options(joinedload(models.ProductionWeekClosure.project), joinedload(models.ProductionWeekClosure.closed_by_user))

        .filter(models.ProductionWeekClosure.id == closure_id)

        .first()

    )





def week_operational_metrics(db: Session, project_id: int, week_start: date, hh_rate: Decimal) -> dict[str, Decimal]:

    week_end = week_start + timedelta(days=6)

    plan_hours = sum(

        (decimalize(item.planned_hours) for item in db.query(models.ProductionWeekPlan).filter(

            models.ProductionWeekPlan.project_id == project_id,

            models.ProductionWeekPlan.day_date >= week_start,

            models.ProductionWeekPlan.day_date <= week_end,

        ).all()),

        ZERO,

    )

    real_hours = sum(

        (decimalize(item.hours) for item in db.query(models.TimeEntry).filter(

            models.TimeEntry.project_id == project_id,

            models.TimeEntry.date >= week_start,

            models.TimeEntry.date <= week_end,

            models.TimeEntry.status == "approved",

        ).all()),

        ZERO,

    )

    diff_hours = real_hours - plan_hours

    percent = (diff_hours / plan_hours * ONE_HUNDRED) if plan_hours else ZERO

    plan_cost = plan_hours * decimalize(hh_rate)

    real_cost = real_hours * decimalize(hh_rate)

    diff_cost = real_cost - plan_cost

    return {

        "plan_hours": plan_hours.quantize(Decimal("0.01")),

        "real_hours": real_hours.quantize(Decimal("0.01")),

        "diff_hours": diff_hours.quantize(Decimal("0.01")),

        "percent": percent.quantize(Decimal("0.01")),

        "plan_cost": plan_cost.quantize(Decimal("0.01")),

        "real_cost": real_cost.quantize(Decimal("0.01")),

        "diff_cost": diff_cost.quantize(Decimal("0.01")),

    }





def create_deviation_cause(

    db: Session,

    project: models.Project,

    week_start: date,

    cause_code: str,

    note: str,

    created_by_user_id: int,

    plan_hours: Decimal,

    real_hours: Decimal,

    hh_rate: Decimal,

    currency: str,

) -> models.ProductionWeekDeviationCause:

    diff_hours = decimalize(real_hours) - decimalize(plan_hours)

    percent = (diff_hours / decimalize(plan_hours) * ONE_HUNDRED) if decimalize(plan_hours) else ZERO

    plan_cost = decimalize(plan_hours) * decimalize(hh_rate)

    real_cost = decimalize(real_hours) * decimalize(hh_rate)

    deviation = models.ProductionWeekDeviationCause(

        project_id=project.id,

        week_start=week_start,

        cause_code=cause_code,

        note=(note or "").strip() or None,

        plan_hours=decimalize(plan_hours),

        real_hours=decimalize(real_hours),

        diff_hours=diff_hours,

        percent=percent,

        hh_rate=decimalize(hh_rate),

        plan_cost=plan_cost,

        real_cost=real_cost,

        diff_cost=real_cost - plan_cost,

        currency=currency,

        created_by_user_id=created_by_user_id,

    )

    db.add(deviation)

    db.commit()

    db.refresh(deviation)

    return deviation





def list_deviation_causes(db: Session, project_id: int, week_start: date) -> list[models.ProductionWeekDeviationCause]:

    return db.query(models.ProductionWeekDeviationCause).filter(

        models.ProductionWeekDeviationCause.project_id == project_id,

        models.ProductionWeekDeviationCause.week_start == week_start,

    ).order_by(models.ProductionWeekDeviationCause.created_at.desc()).all()





def store_upload(upload_dir: Path, original_filename: str, data: bytes) -> str:

    suffix = Path(original_filename).suffix

    storage_filename = f"{uuid4().hex}{suffix}"

    upload_dir.mkdir(parents=True, exist_ok=True)

    (upload_dir / storage_filename).write_bytes(data)

    return storage_filename



# === Attendance ===



















































# === Docs and Tools ===













































































# === Shared lookups ===



def active_clients(db: Session) -> list[models.Client]:

    return (
        db.query(models.Client)
        .filter(models.Client.is_active.is_(True))
        .order_by(models.Client.name)
        .all()
    )





def active_projects(db: Session) -> list[models.Project]:

    return (
        db.query(models.Project)
        .options(joinedload(models.Project.client))
        .filter(models.Project.archived_at.is_(None))
        .order_by(models.Project.name)
        .all()
    )





def active_materials(db: Session) -> list[models.Material]:

    return list_materials(db, include_inactive=False)





def active_users(db: Session) -> list[models.User]:

    return db.query(models.User).filter(models.User.is_active.is_(True)).order_by(models.User.username).all()





def active_task_templates(db: Session) -> list[models.TaskTemplate]:

    return list_task_templates(db, include_inactive=False)





def active_finance_categories(db: Session) -> list[models.FinanceCategory]:

    return db.query(models.FinanceCategory).filter(models.FinanceCategory.is_active.is_(True)).order_by(models.FinanceCategory.name).all()





def get_project(db: Session, project_id: int) -> models.Project | None:

    return db.query(models.Project).options(joinedload(models.Project.client)).filter(models.Project.id == project_id).first()





def get_client(db: Session, client_id: int) -> models.Client | None:

    return db.query(models.Client).filter(models.Client.id == client_id).first()





def get_material(db: Session, material_id: int) -> models.Material | None:

    return db.query(models.Material).filter(models.Material.id == material_id).first()





def get_role(db: Session, role_id: int) -> models.Role | None:

    return db.query(models.Role).options(selectinload(models.Role.role_permissions).selectinload(models.RolePermission.permission), selectinload(models.Role.users)).filter(models.Role.id == role_id).first()





def get_user(db: Session, user_id: int) -> models.User | None:

    return db.query(models.User).options(joinedload(models.User.role)).filter(models.User.id == user_id).first()





def get_chapter(db: Session, chapter_id: int) -> models.BudgetChapter | None:

    return db.query(models.BudgetChapter).options(

        joinedload(models.BudgetChapter.budget).joinedload(models.Budget.project).joinedload(models.Project.client),

        selectinload(models.BudgetChapter.materials),

        selectinload(models.BudgetChapter.labor_items),

        selectinload(models.BudgetChapter.services),

        selectinload(models.BudgetChapter.subcontracts),

        selectinload(models.BudgetChapter.logistics_items),

        selectinload(models.BudgetChapter.other_costs),

    ).filter(models.BudgetChapter.id == chapter_id).first()





def get_task_template(db: Session, template_id: int) -> models.TaskTemplate | None:

    return db.query(models.TaskTemplate).filter(models.TaskTemplate.id == template_id).first()





def get_time_entry(db: Session, entry_id: int) -> models.TimeEntry | None:

    return db.query(models.TimeEntry).options(joinedload(models.TimeEntry.user), joinedload(models.TimeEntry.project), joinedload(models.TimeEntry.project_task)).filter(models.TimeEntry.id == entry_id).first()





def get_finance_category(db: Session, category_id: int) -> models.FinanceCategory | None:

    return db.query(models.FinanceCategory).filter(models.FinanceCategory.id == category_id).first()















def update_settings(db: Session, setting: models.Settings, hh_base_rate: Decimal, currency_default: str) -> models.Settings:

    rate, currency = validate_settings_values(hh_base_rate, currency_default)

    setting.hh_base_rate = rate

    setting.currency_default = currency

    _persist_admin_entity(db, setting, duplicate_message="No fue posible actualizar los parametros.")

    return setting



# === Presentation contexts by module ===



def _status_breakdown(values: list[str], known_statuses: list[str]) -> dict[str, int]:

    counts = {status: 0 for status in known_statuses}

    for value in values:

        counts[value] = counts.get(value, 0) + 1

    return counts





def _month_bounds(year: int, month: int) -> tuple[date, date]:

    start = date(year, month, 1)

    if month == 12:

        end = date(year + 1, 1, 1) - timedelta(days=1)

    else:

        end = date(year, month + 1, 1) - timedelta(days=1)

    return start, end















def _pct(value: Decimal, total: Decimal) -> Decimal:

    total_value = decimalize(total)

    if not total_value:

        return ZERO

    return ((decimalize(value) / total_value) * ONE_HUNDRED).quantize(Decimal("0.01"))
























def production_tasks_context(db: Session) -> dict[str, object]:

    items = list_project_tasks(db)
    time_entries = list_time_entries(db)
    today = date.today()
    current_week_start = today - timedelta(days=today.weekday())
    planning_items = list_work_plan_entries(db, today, today + timedelta(days=6))
    weekly_items = list_week_plan_entries(db, current_week_start)
    setting = get_settings_row(db)
    closures = list_week_closures(db)

    rows: list[dict[str, object]] = []
    project_map: dict[int, dict[str, object]] = {}
    planned_total = ZERO
    approved_total = ZERO
    pending_entry_hours = ZERO
    pending_entry_count = 0
    overdue_count = 0
    due_soon_count = 0
    unassigned_count = 0
    backlog_open_count = 0
    execution_without_progress_count = 0
    planned_without_execution_count = 0
    weak_context_due_count = 0
    status_counts = _status_breakdown([item.status for item in items], TASK_STATUSES)
    planning_by_task: dict[int, Decimal] = {}
    for row in planning_items:
        if row.project_task_id:
            planning_by_task[row.project_task_id] = planning_by_task.get(row.project_task_id, ZERO) + decimalize(row.planned_hours)
    for row in weekly_items:
        if row.project_task_id:
            planning_by_task[row.project_task_id] = planning_by_task.get(row.project_task_id, ZERO) + decimalize(row.planned_hours)
    hh_without_task_count = sum(1 for entry in time_entries if entry.project_task_id is None)
    hh_without_task_hours = sum((decimalize(entry.hours) for entry in time_entries if entry.project_task_id is None), ZERO)
    exception_rows: list[dict[str, object]] = []

    for item in items:
        planned_hours = decimalize(item.planned_hours)
        approved_hours = sum((decimalize(entry.hours) for entry in item.time_entries if entry.status == "approved"), ZERO)
        logged_hours = sum((decimalize(entry.hours) for entry in item.time_entries), ZERO)
        pending_entries = [entry for entry in item.time_entries if entry.status == "submitted"]
        rejected_entries = [entry for entry in item.time_entries if entry.status == "rejected"]
        draft_entries = [entry for entry in item.time_entries if entry.status == "draft"]
        planned_linked_hours = planning_by_task.get(item.id, ZERO).quantize(Decimal("0.01"))
        remaining_hours = (planned_hours - approved_hours).quantize(Decimal("0.01"))
        is_overdue = bool(item.due_date and item.due_date < today and item.status not in {"done", "cancelled"})
        is_due_soon = bool(item.due_date and today <= item.due_date <= today + timedelta(days=3) and item.status not in {"done", "cancelled"})
        is_active = item.status not in {"done", "cancelled"}
        has_execution_without_progress = bool(approved_hours > ZERO and item.status == "open")
        has_plan_without_execution = bool(is_active and planned_linked_hours > ZERO and logged_hours <= ZERO)
        has_weak_due_context = bool((is_overdue or is_due_soon) and (item.assigned_to_user is None or pending_entries or rejected_entries or draft_entries))
        exception_labels: list[str] = []
        if has_execution_without_progress:
            exception_labels.append("Ejecucion sin avance de estado")
        if has_plan_without_execution:
            exception_labels.append("Planificada sin ejecucion")
        if has_weak_due_context:
            exception_labels.append("Vencimiento con contexto debil")

        planned_total += planned_hours
        approved_total += approved_hours
        pending_entry_hours += sum((decimalize(entry.hours) for entry in pending_entries), ZERO)
        pending_entry_count += len(pending_entries)
        overdue_count += 1 if is_overdue else 0
        due_soon_count += 1 if is_due_soon else 0
        unassigned_count += 1 if item.assigned_to_user is None and is_active else 0
        backlog_open_count += 1 if is_active else 0
        execution_without_progress_count += 1 if has_execution_without_progress else 0
        planned_without_execution_count += 1 if has_plan_without_execution else 0
        weak_context_due_count += 1 if has_weak_due_context else 0

        risk_label = "En curso"
        risk_detail = "Tiene plan y avance visibles."
        if is_overdue:
            risk_label = "Atrasada"
            risk_detail = "La fecha compromiso ya paso y la tarea sigue abierta."
        elif pending_entries:
            risk_label = "Pendiente de aprobar"
            risk_detail = "Hay HH enviadas que pueden trabar cierres y avance."
        elif rejected_entries:
            risk_label = "HH rechazadas"
            risk_detail = "Hace falta corregir o reenviar registros."
        elif item.assigned_to_user is None and is_active:
            risk_label = "Sin responsable"
            risk_detail = "Conviene asignar duenio antes de seguir cargando trabajo."
        elif is_due_soon:
            risk_label = "Por vencer"
            risk_detail = "La fecha compromiso cae dentro de los proximos 3 dias."
        elif planned_hours > ZERO and approved_hours > planned_hours:
            risk_label = "Sobre plan"
            risk_detail = "Las HH aprobadas ya superaron la estimacion."
        elif planned_hours <= ZERO and is_active:
            risk_label = "Sin HH plan"
            risk_detail = "No hay base para medir avance ni desvio."

        project_bucket = project_map.setdefault(
            item.project_id,
            {
                "project": item.project,
                "task_count": 0,
                "open_count": 0,
                "overdue_count": 0,
                "pending_entry_count": 0,
                "unassigned_count": 0,
                "planned_hours": ZERO,
                "approved_hours": ZERO,
            },
        )
        project_bucket["task_count"] += 1
        project_bucket["open_count"] += 1 if is_active else 0
        project_bucket["overdue_count"] += 1 if is_overdue else 0
        project_bucket["pending_entry_count"] += len(pending_entries)
        project_bucket["unassigned_count"] += 1 if item.assigned_to_user is None and is_active else 0
        project_bucket["planned_hours"] += planned_hours
        project_bucket["approved_hours"] += approved_hours

        rows.append(
            {
                "task": item,
                "approved_hours": approved_hours.quantize(Decimal("0.01")),
                "remaining_hours": remaining_hours,
                "is_overdue": is_overdue,
                "is_due_soon": is_due_soon,
                "pending_entry_count": len(pending_entries),
                "submitted_hours": sum((decimalize(entry.hours) for entry in pending_entries), ZERO).quantize(Decimal("0.01")),
                "rejected_entry_count": len(rejected_entries),
                "draft_entry_count": len(draft_entries),
                "planned_linked_hours": planned_linked_hours,
                "risk_label": risk_label,
                "risk_detail": risk_detail,
                "has_execution_without_progress": has_execution_without_progress,
                "has_plan_without_execution": has_plan_without_execution,
                "has_weak_due_context": has_weak_due_context,
                "exception_labels": exception_labels,
            }
        )
        if exception_labels:
            exception_rows.append(
                {
                    "task": item,
                    "project": item.project,
                    "approved_hours": approved_hours.quantize(Decimal("0.01")),
                    "planned_linked_hours": planned_linked_hours,
                    "pending_entry_count": len(pending_entries),
                    "is_overdue": is_overdue,
                    "is_due_soon": is_due_soon,
                    "primary_exception": exception_labels[0],
                    "exception_labels": exception_labels,
                }
            )

    project_rows: list[dict[str, object]] = []
    for bucket in project_map.values():
        project_planned = decimalize(bucket["planned_hours"])
        project_approved = decimalize(bucket["approved_hours"])
        project_rows.append(
            {
                "project": bucket["project"],
                "task_count": bucket["task_count"],
                "open_count": bucket["open_count"],
                "overdue_count": bucket["overdue_count"],
                "pending_entry_count": bucket["pending_entry_count"],
                "unassigned_count": bucket["unassigned_count"],
                "planned_hours": project_planned.quantize(Decimal("0.01")),
                "approved_hours": project_approved.quantize(Decimal("0.01")),
                "remaining_hours": (project_planned - project_approved).quantize(Decimal("0.01")),
            }
        )
    project_rows.sort(key=lambda row: (row["overdue_count"], row["pending_entry_count"], row["open_count"]), reverse=True)

    focus_rows = sorted(
        rows,
        key=lambda row: (
            1 if row["is_overdue"] else 0,
            row["pending_entry_count"],
            1 if row["task"].assigned_to_user is None and row["task"].status not in {"done", "cancelled"} else 0,
            1 if row["is_due_soon"] else 0,
            row["task"].due_date or date.min,
        ),
        reverse=True,
    )[:5]
    exception_rows.sort(
        key=lambda row: (
            1 if row["is_overdue"] else 0,
            len(row["exception_labels"]),
            row["pending_entry_count"],
            row["planned_linked_hours"],
            row["approved_hours"],
        ),
        reverse=True,
    )

    entry_status_counts = _status_breakdown([entry.status for entry in time_entries], TIME_ENTRY_STATUSES)
    closure_rows: list[dict[str, object]] = []
    for closure in closures[:6]:
        hh_rate = closure.project.hh_rate or setting.hh_base_rate
        metrics = week_operational_metrics(db, closure.project_id, closure.week_start, hh_rate)
        closure_rows.append(
            {
                "closure": closure,
                "metrics": metrics,
                "needs_attention": bool(closure.reopened_at) or abs(decimalize(metrics["diff_hours"])) >= Decimal("4.00"),
            }
        )
    closure_rows.sort(key=lambda row: (1 if row["needs_attention"] else 0, abs(decimalize(row["metrics"]["diff_hours"]))), reverse=True)

    return {
        "rows": rows,
        "focus_rows": focus_rows,
        "exception_rows": exception_rows[:5],
        "project_rows": project_rows[:6],
        "closure_rows": closure_rows[:4],
        "summary": {
            "planned_total": planned_total.quantize(Decimal("0.01")),
            "approved_total": approved_total.quantize(Decimal("0.01")),
            "pending_entry_hours": pending_entry_hours.quantize(Decimal("0.01")),
            "pending_entry_count": pending_entry_count,
            "overdue_count": overdue_count,
            "due_soon_count": due_soon_count,
            "unassigned_count": unassigned_count,
            "status_counts": status_counts,
            "backlog_open_count": backlog_open_count,
            "draft_entry_count": entry_status_counts.get("draft", 0),
            "rejected_entry_count": entry_status_counts.get("rejected", 0),
            "submitted_entry_count": entry_status_counts.get("submitted", 0),
            "hh_without_task_count": hh_without_task_count,
            "hh_without_task_hours": hh_without_task_hours.quantize(Decimal("0.01")),
            "execution_without_progress_count": execution_without_progress_count,
            "planned_without_execution_count": planned_without_execution_count,
            "weak_context_due_count": weak_context_due_count,
            "planning_hours": sum((decimalize(item.planned_hours) for item in planning_items), ZERO).quantize(Decimal("0.01")),
            "planning_assignment_count": len(planning_items),
            "weekly_hours": sum((decimalize(item.planned_hours) for item in weekly_items), ZERO).quantize(Decimal("0.01")),
            "weekly_assignment_count": len(weekly_items),
            "closure_attention_count": sum(1 for row in closure_rows if row["needs_attention"]),
        },
    }


def production_task_detail_context(db: Session, item: models.ProjectTask) -> dict[str, object]:

    approved_hours = sum((decimalize(entry.hours) for entry in item.time_entries if entry.status == "approved"), ZERO)
    submitted_hours = sum((decimalize(entry.hours) for entry in item.time_entries if entry.status == "submitted"), ZERO)
    operational_comments = list_operational_comments(db, task_id=item.id)
    draft_hours = sum((decimalize(entry.hours) for entry in item.time_entries if entry.status == "draft"), ZERO)
    rejected_hours = sum((decimalize(entry.hours) for entry in item.time_entries if entry.status == "rejected"), ZERO)
    planned_hours = decimalize(item.planned_hours)
    remaining_hours = (planned_hours - approved_hours).quantize(Decimal("0.01"))
    progress_pct = ZERO
    if planned_hours > ZERO:
        progress_pct = min((approved_hours / planned_hours) * ONE_HUNDRED, ONE_HUNDRED)

    today = date.today()
    is_overdue = bool(item.due_date and item.due_date < today and item.status not in {"done", "cancelled"})
    is_due_soon = bool(item.due_date and today <= item.due_date <= today + timedelta(days=3) and item.status not in {"done", "cancelled"})
    status_counts = _status_breakdown([entry.status for entry in item.time_entries], TIME_ENTRY_STATUSES)
    entry_rows = sorted(item.time_entries, key=lambda row: (row.date, row.created_at), reverse=True)
    planning_items = list_task_work_plan_entries(db, item.id, today - timedelta(days=7), today + timedelta(days=21))
    weekly_items = [row for row in list_week_plan_entries(db, today - timedelta(days=today.weekday())) if row.project_task_id == item.id]
    planning_daily_hours = sum((decimalize(row.planned_hours) for row in planning_items), ZERO).quantize(Decimal("0.01"))
    planning_weekly_hours = sum((decimalize(row.planned_hours) for row in weekly_items), ZERO).quantize(Decimal("0.01"))
    planning_total_hours = (planning_daily_hours + planning_weekly_hours).quantize(Decimal("0.01"))
    logged_hours = (approved_hours + submitted_hours + draft_hours + rejected_hours).quantize(Decimal("0.01"))
    task_scope_status: dict[tuple[int | None, date], dict[str, object]] = {}
    for time_entry in item.time_entries:
        key = (time_entry.user_id, time_entry.date)
        bucket = task_scope_status.setdefault(key, {"approved_hours": ZERO, "submitted_count": 0, "rejected_count": 0, "draft_count": 0})
        if time_entry.status == "approved":
            bucket["approved_hours"] = decimalize(bucket["approved_hours"]) + decimalize(time_entry.hours)
        elif time_entry.status == "submitted":
            bucket["submitted_count"] = int(bucket["submitted_count"]) + 1
        elif time_entry.status == "rejected":
            bucket["rejected_count"] = int(bucket["rejected_count"]) + 1
        elif time_entry.status == "draft":
            bucket["draft_count"] = int(bucket["draft_count"]) + 1
    for plan_row in planning_items:
        scope = task_scope_status.get((plan_row.user_id, plan_row.date), {"approved_hours": ZERO, "submitted_count": 0, "rejected_count": 0, "draft_count": 0})
        plan_row.scope_approved_hours = decimalize(scope["approved_hours"]).quantize(Decimal("0.01"))
        plan_row.scope_submitted_count = int(scope["submitted_count"])
        plan_row.scope_rejected_count = int(scope["rejected_count"])
        plan_row.scope_draft_count = int(scope["draft_count"])
        plan_row.scope_locked = bool(plan_row.scope_approved_hours > ZERO or plan_row.scope_submitted_count > 0)
    has_execution_without_progress = bool(approved_hours > ZERO and item.status == "open")
    has_plan_without_execution = bool(item.status not in {"done", "cancelled"} and planning_total_hours > ZERO and logged_hours <= ZERO)
    has_weak_due_context = bool((is_overdue or is_due_soon) and (item.assigned_to_user is None or status_counts.get("submitted", 0) or status_counts.get("rejected", 0) or status_counts.get("draft", 0)))
    consistency_alerts: list[dict[str, str]] = []
    if has_execution_without_progress:
        consistency_alerts.append({
            "title": "Ejecucion sin avance de estado",
            "detail": "La tarea ya tiene HH aprobadas, pero sigue marcada como abierta.",
            "action": "Revisa si corresponde mover el estado antes de seguir reportando.",
        })
    if has_plan_without_execution:
        consistency_alerts.append({
            "title": "Planificada sin ejecucion",
            "detail": "Hay capacidad reservada en plan diario o semanal, pero aun no aparecen HH cargadas.",
            "action": "Confirma si el trabajo no ocurrio o si falta registrar HH.",
        })
    if has_weak_due_context:
        consistency_alerts.append({
            "title": "Vencimiento con contexto debil",
            "detail": "La fecha compromiso ya exige seguimiento y aun hay responsable indefinido o HH por ordenar.",
            "action": "Asegura duenio y deja limpio el circuito de HH antes de que la tarea siga escalando.",
        })
    next_steps: list[str] = []
    if item.assigned_to_user is None and item.status not in {"done", "cancelled"}:
        next_steps.append("Asigna responsable para que la tarea tenga duenio operativo claro.")
    if is_overdue:
        next_steps.append("Revisa fecha compromiso y define si corresponde replanificar o cerrar alcance.")
    if status_counts.get("submitted", 0):
        next_steps.append("Hay HH enviadas esperando aprobacion; destrabalas antes del cierre semanal.")
    if status_counts.get("rejected", 0):
        next_steps.append("Corrige o reenvia HH rechazadas para que el avance real no quede subreportado.")
    if planned_hours <= ZERO:
        next_steps.append("Carga HH planificadas para poder medir avance y desvio de esta tarea.")
    if not planning_items and item.status not in {"done", "cancelled"}:
        next_steps.append("No hay plan diario cercano asociado; agrega capacidad si esta tarea sigue activa.")

    return {
        "metrics": {
            "planned_hours": planned_hours.quantize(Decimal("0.01")),
            "approved_hours": approved_hours.quantize(Decimal("0.01")),
            "submitted_hours": submitted_hours.quantize(Decimal("0.01")),
            "draft_hours": draft_hours.quantize(Decimal("0.01")),
            "rejected_hours": rejected_hours.quantize(Decimal("0.01")),
            "remaining_hours": remaining_hours,
            "progress_pct": progress_pct.quantize(Decimal("0.01")),
            "time_entry_count": len(item.time_entries),
            "pending_approval_count": status_counts.get("submitted", 0),
            "planning_daily_hours": planning_daily_hours,
            "planning_weekly_hours": planning_weekly_hours,
            "planning_total_hours": planning_total_hours,
            "logged_hours": logged_hours,
        },
        "entry_rows": entry_rows,
        "planning_items": planning_items[:6],
        "daily_assignments": planning_items,
        "operational_comments": [{"comment": row, "locked": has_approved_time_entry_for_scope(db, row.project_task_id, row.user_id, row.work_date)} for row in operational_comments[:10]],
        "next_steps": next_steps,
        "consistency_alerts": consistency_alerts,
        "status_counts": status_counts,
        "planning_summary": {
            "daily_hours": planning_daily_hours,
            "daily_count": len(planning_items),
            "weekly_hours": planning_weekly_hours,
            "weekly_count": len(weekly_items),
        },
        "risk": {
            "is_overdue": is_overdue,
            "is_due_soon": is_due_soon,
            "needs_attention": bool(is_overdue or status_counts.get("submitted", 0) or status_counts.get("rejected", 0)),
            "has_execution_without_progress": has_execution_without_progress,
            "has_plan_without_execution": has_plan_without_execution,
            "has_weak_due_context": has_weak_due_context,
        },
    }


def time_entries_context(db: Session, user_id: int | None = None) -> dict[str, object]:

    entries = list_time_entries(db, user_id=user_id)
    status_counts = _status_breakdown([entry.status for entry in entries], TIME_ENTRY_STATUSES)
    hours_by_status = {status: ZERO for status in TIME_ENTRY_STATUSES}
    rows: list[dict[str, object]] = []
    project_totals: dict[int, dict[str, object]] = {}
    hh_without_task_count = 0
    hh_without_task_hours = ZERO
    weak_context_count = 0
    weak_context_hours = ZERO
    exception_rows: list[dict[str, object]] = []

    for entry in entries:
        hours = decimalize(entry.hours)
        hours_by_status[entry.status] += hours
        project_bucket = project_totals.setdefault(
            entry.project_id,
            {"project": entry.project, "hours": ZERO, "count": 0, "submitted_count": 0, "rejected_count": 0},
        )
        project_bucket["hours"] += hours
        project_bucket["count"] += 1
        project_bucket["submitted_count"] += 1 if entry.status == "submitted" else 0
        project_bucket["rejected_count"] += 1 if entry.status == "rejected" else 0

        has_no_task = entry.project_task is None
        has_blank_note = not (entry.notes or '').strip()
        has_weak_context = bool(has_no_task or (entry.status in {"draft", "submitted", "rejected"} and has_blank_note))
        exception_label = None
        exception_detail = None
        if has_no_task:
            exception_label = "Sin tarea asociada"
            exception_detail = "Conviene corregir contexto antes de usar esta HH para seguimiento fino o cierre."
            hh_without_task_count += 1
            hh_without_task_hours += hours
        elif entry.status in {"draft", "submitted", "rejected"} and has_blank_note:
            exception_label = "Contexto debil"
            exception_detail = "Falta una nota breve que ayude a revisar, aprobar o corregir sin reconstruir el caso."
            weak_context_count += 1
            weak_context_hours += hours

        next_action = "Revisar y enviar" if entry.status in {"draft", "rejected"} else "Esperar aprobacion" if entry.status == "submitted" else "Lista para cierre"
        if has_no_task:
            next_action = "Corregir tarea y despues seguir el flujo"
        elif entry.status in {"draft", "submitted", "rejected"} and has_blank_note:
            next_action = "Completar nota y revisar antes de seguir"

        row = {
            "entry": entry,
            "state_note": entry.decision_note or entry.notes or "-",
            "next_action": next_action,
            "can_submit": entry.status in {"draft", "rejected"},
            "exception_label": exception_label,
            "exception_detail": exception_detail,
            "needs_context_fix": has_weak_context,
        }
        rows.append(row)
        if exception_label:
            exception_rows.append(row)

    project_rows = [
        {
            "project": bucket["project"],
            "hours": decimalize(bucket["hours"]).quantize(Decimal("0.01")),
            "count": bucket["count"],
            "submitted_count": bucket["submitted_count"],
            "rejected_count": bucket["rejected_count"],
        }
        for bucket in project_totals.values()
    ]
    project_rows.sort(key=lambda row: (row["submitted_count"], row["rejected_count"], row["hours"]), reverse=True)
    exception_rows.sort(
        key=lambda row: (
            1 if row["entry"].project_task is None else 0,
            1 if row["entry"].status == "submitted" else 0,
            1 if row["entry"].status == "rejected" else 0,
            row["entry"].date,
        ),
        reverse=True,
    )

    return {
        "items": entries,
        "rows": rows,
        "project_rows": project_rows[:5],
        "exception_rows": exception_rows[:5],
        "summary": {
            "status_counts": status_counts,
            "hours_by_status": {key: value.quantize(Decimal("0.01")) for key, value in hours_by_status.items()},
            "total_hours": sum((decimalize(entry.hours) for entry in entries), ZERO).quantize(Decimal("0.01")),
            "needs_action_count": sum(1 for entry in entries if entry.status in {"draft", "rejected"}),
            "pending_approval_count": status_counts.get("submitted", 0),
            "hh_without_task_count": hh_without_task_count,
            "hh_without_task_hours": hh_without_task_hours.quantize(Decimal("0.01")),
            "weak_context_count": weak_context_count,
            "weak_context_hours": weak_context_hours.quantize(Decimal("0.01")),
        },
    }




def _attendance_reference_rows(db: Session, start_date: date, end_date: date) -> dict[tuple[int, date], dict[str, object]]:

    from .attendance import attendance_reference_map

    return attendance_reference_map(db, start_date, end_date)



def _attendance_short_label(reference: dict[str, object] | None) -> str:

    if not reference or not reference.get("has_attendance"):
        return "Sin asistencia valida"
    return str(reference.get("status") or "Asistencia registrada")



def _attendance_needs_attention(reference: dict[str, object] | None) -> bool:

    if reference is None:
        return True
    return str(reference.get("issue_code") or "missing") != "ok"


def production_pending_approvals_context(db: Session) -> dict[str, object]:

    items = list_time_entries(db, pending_only=True)
    comment_rows = list_operational_comments(db)
    comments_by_key = {(row.project_task_id, row.user_id, row.work_date): row for row in comment_rows}
    attendance_rows = _attendance_reference_rows(db, min((item.date for item in items), default=date.today()), max((item.date for item in items), default=date.today())) if items else {}
    rows: list[dict[str, object]] = []
    project_totals: dict[int, dict[str, object]] = {}
    user_totals: dict[int, dict[str, object]] = {}
    for item in items:
        project_bucket = project_totals.setdefault(item.project_id, {"project": item.project, "count": 0, "hours": ZERO})
        project_bucket["count"] += 1
        project_bucket["hours"] += decimalize(item.hours)
        user_bucket = user_totals.setdefault(item.user_id, {"user": item.user, "count": 0, "hours": ZERO})
        user_bucket["count"] += 1
        user_bucket["hours"] += decimalize(item.hours)
        operational_comment = comments_by_key.get((item.project_task_id, item.user_id, item.date)) if item.project_task_id else None
        attendance_ref = attendance_rows.get((item.user_id, item.date))
        attendance_needs_attention = _attendance_needs_attention(attendance_ref)
        rows.append(
            {
                "entry": item,
                "age_days": max((date.today() - item.date).days, 0),
                "operational_comment": operational_comment,
                "attendance_ref": attendance_ref,
                "attendance_label": _attendance_short_label(attendance_ref),
                "attendance_needs_attention": attendance_needs_attention,
                "needs_review": bool(not item.project_task_id or not (item.notes or "").strip() or (operational_comment and operational_comment.requires_review) or attendance_needs_attention),
            }
        )
    rows.sort(key=lambda row: (row["needs_review"], row["age_days"], decimalize(row["entry"].hours)), reverse=True)
    project_rows = [
        {"project": bucket["project"], "count": bucket["count"], "hours": decimalize(bucket["hours"]).quantize(Decimal("0.01"))}
        for bucket in project_totals.values()
    ]
    project_rows.sort(key=lambda row: (row["count"], row["hours"]), reverse=True)
    user_rows = [
        {"user": bucket["user"], "count": bucket["count"], "hours": decimalize(bucket["hours"]).quantize(Decimal("0.01"))}
        for bucket in user_totals.values()
    ]
    user_rows.sort(key=lambda row: (row["count"], row["hours"]), reverse=True)
    return {
        "items": items,
        "rows": rows,
        "project_rows": project_rows[:5],
        "user_rows": user_rows[:5],
        "summary": {
            "count": len(items),
            "hours": sum((decimalize(row.hours) for row in items), ZERO).quantize(Decimal("0.01")),
            "needs_review_count": sum(1 for row in rows if row["needs_review"]),
            "oldest_days": max([row["age_days"] for row in rows], default=0),
        },
    }


def production_planning_context(
    db: Session,
    active_date: date,
    project_id: int | None = None,
    task_id: int | None = None,
    user_id: int | None = None,
) -> dict[str, object]:

    items = list_work_plan_entries(db, active_date, active_date)
    day_entries = [entry for entry in list_time_entries(db) if entry.date == active_date]

    if project_id:
        items = [item for item in items if item.project_id == project_id]
        day_entries = [entry for entry in day_entries if entry.project_id == project_id]
    if task_id:
        items = [item for item in items if item.project_task_id == task_id]
        day_entries = [entry for entry in day_entries if entry.project_task_id == task_id]
    if user_id:
        items = [item for item in items if item.user_id == user_id]
        day_entries = [entry for entry in day_entries if entry.user_id == user_id]

    approved_entries = [entry for entry in day_entries if entry.status == "approved"]
    draft_entries = [entry for entry in day_entries if entry.status == "draft"]
    submitted_entries = [entry for entry in day_entries if entry.status == "submitted"]
    rejected_entries = [entry for entry in day_entries if entry.status == "rejected"]
    operational_comments = list_operational_comments(db, work_date=active_date)
    comments_by_key = {(item.project_task_id, item.user_id, item.work_date): item for item in operational_comments}
    attendance_rows = _attendance_reference_rows(db, active_date, active_date)

    def _entry_key(project_id: int, task_id: int | None, user_id: int | None) -> tuple[int, int | None, int | None]:
        return (project_id, task_id, user_id)

    approved_by_key: dict[tuple[int, int | None, int | None], Decimal] = {}
    drafts_by_key: dict[tuple[int, int | None, int | None], int] = {}
    submitted_by_key: dict[tuple[int, int | None, int | None], int] = {}

    for entry in approved_entries:
        key = _entry_key(entry.project_id, entry.project_task_id, entry.user_id)
        approved_by_key[key] = approved_by_key.get(key, ZERO) + decimalize(entry.hours)
    for entry in draft_entries:
        key = _entry_key(entry.project_id, entry.project_task_id, entry.user_id)
        drafts_by_key[key] = drafts_by_key.get(key, 0) + 1
    for entry in submitted_entries:
        key = _entry_key(entry.project_id, entry.project_task_id, entry.user_id)
        submitted_by_key[key] = submitted_by_key.get(key, 0) + 1

    assignment_rows: list[dict[str, object]] = []
    alerts: list[str] = []
    project_totals: dict[int, dict[str, object]] = {}
    pending_review_count = len(draft_entries) + len(submitted_entries)

    for item in items:
        key = _entry_key(item.project_id, item.project_task_id, item.user_id)
        planned_hours = decimalize(item.planned_hours).quantize(Decimal("0.01"))
        actual_hours = approved_by_key.get(key, ZERO).quantize(Decimal("0.01"))
        diff_hours = (actual_hours - planned_hours).quantize(Decimal("0.01"))
        state = "alineado"
        if item.user_id is None:
            state = "sin_usuario"
            alerts.append(f"{item.project_task.title if item.project_task else 'Asignacion sin tarea'}: falta usuario operativo para hoy.")
        elif actual_hours <= ZERO:
            state = "sin_real"
            alerts.append(f"{item.project_task.title if item.project_task else 'Asignacion sin tarea'}: hay plan de hoy pero aun no aparece HH aprobada.")
        elif diff_hours > ZERO:
            state = "bajo_plan"
            alerts.append(f"{item.project_task.title if item.project_task else 'Asignacion sin tarea'}: el real aprobado sigue por debajo del plan del dia.")
        elif diff_hours < ZERO:
            state = "sobre_plan"
            alerts.append(f"{item.project_task.title if item.project_task else 'Asignacion sin tarea'}: el real aprobado ya quedo por encima del plan del dia.")

        if drafts_by_key.get(key, 0):
            alerts.append(f"{item.project_task.title if item.project_task else 'Asignacion sin tarea'}: hay HH draft de hoy por revisar.")
        if submitted_by_key.get(key, 0):
            alerts.append(f"{item.project_task.title if item.project_task else 'Asignacion sin tarea'}: hay HH pendientes de aprobacion hoy.")

        operational_comment = comments_by_key.get((item.project_task_id, item.user_id, active_date)) if item.project_task_id and item.user_id else None
        if operational_comment:
            alerts.append(f"{item.project_task.title if item.project_task else 'Asignacion sin tarea'}: existe novedad operativa y la ejecucion requiere revision.")

        attendance_ref = attendance_rows.get((item.user_id, active_date)) if item.user_id else None
        attendance_label = _attendance_short_label(attendance_ref)
        attendance_needs_attention = bool(item.user_id) and _attendance_needs_attention(attendance_ref)
        if item.user_id and planned_hours > ZERO and attendance_needs_attention:
            alerts.append(f"{item.project_task.title if item.project_task else 'Asignacion sin tarea'}: hay plan diario pero {attendance_label.lower()}.")
        if item.user_id and (actual_hours > ZERO or drafts_by_key.get(key, 0) or submitted_by_key.get(key, 0)) and attendance_needs_attention:
            alerts.append(f"{item.project_task.title if item.project_task else 'Asignacion sin tarea'}: ya hay HH del dia pero {attendance_label.lower()}.")
        if operational_comment and attendance_needs_attention:
            alerts.append(f"{item.project_task.title if item.project_task else 'Asignacion sin tarea'}: hay novedad operativa y {attendance_label.lower()}.")

        assignment_rows.append({
            "entry": item,
            "planned_hours": planned_hours,
            "actual_hours": actual_hours,
            "diff_hours": diff_hours,
            "draft_count": drafts_by_key.get(key, 0),
            "submitted_count": submitted_by_key.get(key, 0),
            "scope_locked": bool(actual_hours > ZERO or submitted_by_key.get(key, 0) > 0),
            "state": state,
            "operational_comment": operational_comment,
            "requires_review": bool(operational_comment and operational_comment.requires_review),
            "comment_locked": bool(item.project_task_id and item.user_id and has_approved_time_entry_for_scope(db, item.project_task_id, item.user_id, active_date)),
            "attendance_ref": attendance_ref,
            "attendance_label": attendance_label,
            "attendance_needs_attention": attendance_needs_attention,
        })

        project_bucket = project_totals.setdefault(item.project_id, {
            "project": item.project,
            "planned_hours": ZERO,
            "actual_hours": ZERO,
            "assignment_count": 0,
        })
        project_bucket["planned_hours"] += planned_hours
        project_bucket["actual_hours"] += actual_hours
        project_bucket["assignment_count"] += 1

    unplanned_real_rows: list[dict[str, object]] = []
    planned_keys = {_entry_key(item.project_id, item.project_task_id, item.user_id) for item in items}
    for entry in approved_entries:
        key = _entry_key(entry.project_id, entry.project_task_id, entry.user_id)
        if key not in planned_keys:
            unplanned_real_rows.append({"entry": entry, "hours": decimalize(entry.hours).quantize(Decimal("0.01"))})
    if unplanned_real_rows:
        alerts.append("Hay HH aprobadas de hoy sin plan diario asociado.")

    planned_user_ids = {item.user_id for item in items if item.user_id is not None}
    activity_user_ids = {item.user_id for item in day_entries if item.user_id is not None}
    for (attendance_user_id, attendance_date), attendance_ref in attendance_rows.items():
        if attendance_date != active_date:
            continue
        if attendance_ref.get("has_attendance") and attendance_user_id not in planned_user_ids and attendance_user_id not in activity_user_ids:
            user_label = attendance_ref["user"].username if attendance_ref.get("user") else f"Usuario {attendance_user_id}"
            alerts.append(f"{user_label}: hubo asistencia del dia pero no aparece actividad planificada ni HH cargada en Produccion.")

    project_rows = [
        {
            "project": bucket["project"],
            "planned_hours": decimalize(bucket["planned_hours"]).quantize(Decimal("0.01")),
            "actual_hours": decimalize(bucket["actual_hours"]).quantize(Decimal("0.01")),
            "diff_hours": (decimalize(bucket["actual_hours"]) - decimalize(bucket["planned_hours"])).quantize(Decimal("0.01")),
            "assignment_count": bucket["assignment_count"],
        }
        for bucket in project_totals.values()
    ]
    project_rows.sort(key=lambda row: (abs(decimalize(row["diff_hours"])), row["assignment_count"]), reverse=True)

    assignment_rows.sort(key=lambda row: (
        1 if row["state"] in {"sin_usuario", "sin_real", "sobre_plan", "bajo_plan"} else 0,
        row["submitted_count"],
        row["draft_count"],
        decimalize(row["planned_hours"]),
    ), reverse=True)

    return {
        "items": items,
        "assignment_rows": assignment_rows,
        "project_rows": project_rows[:5],
        "unplanned_real_rows": unplanned_real_rows[:5],
        "operational_comments": operational_comments[:10],
        "alerts": alerts[:6],
        "summary": {
            "planned_hours": sum((decimalize(item.planned_hours) for item in items), ZERO).quantize(Decimal("0.01")),
            "assignment_count": len(items),
            "actual_hours": sum((decimalize(item.hours) for item in approved_entries), ZERO).quantize(Decimal("0.01")),
            "draft_count": len(draft_entries),
            "submitted_count": len(submitted_entries),
            "rejected_count": len(rejected_entries),
            "pending_review_count": pending_review_count,
        },
    }



def production_kiosk_today_context(
    db: Session,
    user: models.User,
    active_date: date,
) -> dict[str, object]:

    attendance_today = _attendance_reference_rows(db, active_date, active_date).get((user.id, active_date))
    week_start = active_date - timedelta(days=active_date.weekday())
    week_end = week_start + timedelta(days=6)

    plan_entries = [
        item
        for item in list_work_plan_entries(db, week_start, week_end)
        if item.user_id == user.id
    ]
    time_entries = [
        item
        for item in list_time_entries(db, user_id=user.id)
        if week_start <= item.date <= week_end
    ]
    operational_comments = [
        item
        for item in list_operational_comments(db)
        if item.user_id == user.id and week_start <= item.work_date <= week_end
    ]

    actual_by_key: dict[tuple[int, int | None, date], dict[str, object]] = {}
    for item in time_entries:
        key = (item.project_id, item.project_task_id, item.date)
        bucket = actual_by_key.setdefault(
            key,
            {
                "approved_hours": ZERO,
                "draft_count": 0,
                "submitted_count": 0,
                "items": [],
            },
        )
        bucket["items"].append(item)
        if item.status == "approved":
            bucket["approved_hours"] = decimalize(bucket["approved_hours"]) + decimalize(item.hours)
        elif item.status == "draft":
            bucket["draft_count"] = int(bucket["draft_count"]) + 1
        elif item.status == "submitted":
            bucket["submitted_count"] = int(bucket["submitted_count"]) + 1

    comments_by_key = {
        (item.project_task_id, item.work_date): item
        for item in operational_comments
    }

    today_entries = [item for item in plan_entries if item.date == active_date]
    today_rows: list[dict[str, object]] = []
    today_alerts: list[str] = []

    for item in today_entries:
        key = (item.project_id, item.project_task_id, item.date)
        actual = actual_by_key.get(key, {"approved_hours": ZERO, "draft_count": 0, "submitted_count": 0})
        operational_comment = comments_by_key.get((item.project_task_id, item.date)) if item.project_task_id else None
        approved_hours = decimalize(actual["approved_hours"]).quantize(Decimal("0.01"))
        planned_hours = decimalize(item.planned_hours).quantize(Decimal("0.01"))
        diff_hours = (approved_hours - planned_hours).quantize(Decimal("0.01"))

        state = "alineado"
        note = "Plan del dia sin observaciones visibles."
        if approved_hours <= ZERO and int(actual["draft_count"]) == 0 and int(actual["submitted_count"]) == 0:
            state = "sin_movimiento"
            note = "Todavia no aparecen HH reales para esta asignacion."
            today_alerts.append(f"{item.project_task.title if item.project_task else 'Asignacion del dia'}: todavia no registra HH reales.")
        elif int(actual["submitted_count"]) > 0:
            state = "pendiente"
            note = "Tiene HH enviadas a revision."
            today_alerts.append(f"{item.project_task.title if item.project_task else 'Asignacion del dia'}: hay HH pendientes de aprobacion.")
        elif int(actual["draft_count"]) > 0:
            state = "draft"
            note = "Tiene HH draft por revisar o completar."
            today_alerts.append(f"{item.project_task.title if item.project_task else 'Asignacion del dia'}: hay HH draft de hoy.")
        elif diff_hours > ZERO:
            state = "bajo_plan"
            note = "El real aprobado sigue por debajo del plan del dia."
            today_alerts.append(f"{item.project_task.title if item.project_task else 'Asignacion del dia'}: el real aprobado sigue por debajo del plan.")
        elif diff_hours < ZERO:
            state = "sobre_plan"
            note = "El real aprobado ya supero el plan del dia."
            today_alerts.append(f"{item.project_task.title if item.project_task else 'Asignacion del dia'}: el real aprobado ya supero el plan.")

        if operational_comment and operational_comment.requires_review:
            state = "revision"
            note = "Tiene novedad operativa y requiere revision."
            today_alerts.append(f"{item.project_task.title if item.project_task else 'Asignacion del dia'}: dejaste una novedad operativa para revisar.")

        attendance_needs_attention = _attendance_needs_attention(attendance_today)
        if planned_hours > ZERO and attendance_needs_attention:
            today_alerts.append(f"Tu jornada muestra carga planificada, pero {_attendance_short_label(attendance_today).lower()}.")
        if (approved_hours > ZERO or int(actual["draft_count"]) > 0 or int(actual["submitted_count"]) > 0) and attendance_needs_attention:
            today_alerts.append(f"Ya existe actividad del dia en Produccion, pero {_attendance_short_label(attendance_today).lower()}.")

        operational_subtask_hours = sum((decimalize(line.planned_hours) for line in item.operational_subtasks), ZERO).quantize(Decimal("0.01"))
        today_rows.append(
            {
                "entry": item,
                "planned_hours": planned_hours,
                "approved_hours": approved_hours,
                "draft_count": int(actual["draft_count"]),
                "submitted_count": int(actual["submitted_count"]),
                "diff_hours": diff_hours,
                "state": state,
                "state_label": {
                    "sin_movimiento": "Sin movimiento",
                    "pendiente": "Pendiente",
                    "draft": "Draft",
                    "bajo_plan": "Bajo plan",
                    "sobre_plan": "Sobre plan",
                    "revision": "Requiere revision",
                    "alineado": "Alineado",
                }.get(state, "Alineado"),
                "note": note,
                "operational_comment": operational_comment,
                "requires_review": bool(operational_comment and operational_comment.requires_review),
                "attendance_label": _attendance_short_label(attendance_today),
                "attendance_needs_attention": attendance_needs_attention,
                "operational_subtask_count": len(item.operational_subtasks),
                "operational_subtask_hours": operational_subtask_hours,
                "operational_subtask_preview": item.operational_subtasks[:3],
            }
        )

    today_rows.sort(
        key=lambda row: (
            1 if row["state"] in {"revision", "pendiente", "draft", "sin_movimiento", "bajo_plan", "sobre_plan"} else 0,
            decimalize(row["planned_hours"]),
        ),
        reverse=True,
    )

    week_days: list[dict[str, object]] = []
    for offset in range(7):
        day = week_start + timedelta(days=offset)
        day_entries = [item for item in plan_entries if item.date == day]
        day_rows: list[dict[str, object]] = []
        for item in day_entries:
            key = (item.project_id, item.project_task_id, item.date)
            actual = actual_by_key.get(key, {"approved_hours": ZERO, "draft_count": 0, "submitted_count": 0})
            assignable_users: list[models.User] = []
            if item.project_task and item.project_task.assigned_to_user:
                assignable_users.append(item.project_task.assigned_to_user)
            if item.project_task:
                seen_ids = {row.id for row in assignable_users}
                for user_row in item.project_task.operative_users:
                    if user_row.id not in seen_ids:
                        assignable_users.append(user_row)
                        seen_ids.add(user_row.id)
            day_rows.append(
                {
                    "entry": item,
                    "planned_hours": decimalize(item.planned_hours).quantize(Decimal("0.01")),
                    "approved_hours": decimalize(actual["approved_hours"]).quantize(Decimal("0.01")),
                    "draft_count": int(actual["draft_count"]),
                    "submitted_count": int(actual["submitted_count"]),
                    "operational_comment": comments_by_key.get((item.project_task_id, item.date)) if item.project_task_id else None,
                    "assignable_users": assignable_users,
                }
            )
        week_days.append(
            {
                "date": day,
                "is_active": day == active_date,
                "planned_hours": sum((decimalize(item.planned_hours) for item in day_entries), ZERO).quantize(Decimal("0.01")),
                "assignment_count": len(day_entries),
                "rows": day_rows,
            }
        )

    return {
        "today_rows": today_rows,
        "week_days": week_days,
        "today_alerts": today_alerts[:5],
        "summary": {
            "planned_hours": sum((decimalize(item.planned_hours) for item in today_entries), ZERO).quantize(Decimal("0.01")),
            "approved_hours": sum((decimalize(item.hours) for item in time_entries if item.date == active_date and item.status == "approved"), ZERO).quantize(Decimal("0.01")),
            "draft_count": sum(1 for item in time_entries if item.date == active_date and item.status == "draft"),
            "submitted_count": sum(1 for item in time_entries if item.date == active_date and item.status == "submitted"),
            "assignment_count": len(today_entries),
        },
        "attendance_today": attendance_today,
        "attendance_label": _attendance_short_label(attendance_today),
        "attendance_needs_attention": _attendance_needs_attention(attendance_today),
        "week_start": week_start,
        "week_end": week_end,
    }



def production_kiosk_assignment_context(
    db: Session,
    user: models.User,
    entry: models.WorkPlanEntry,
) -> dict[str, object]:

    attendance_ref = _attendance_reference_rows(db, entry.date, entry.date).get((user.id, entry.date))
    actual_entries = [
        item
        for item in list_time_entries(db, user_id=user.id)
        if item.date == entry.date and item.project_id == entry.project_id and item.project_task_id == entry.project_task_id
    ]
    approved_hours = sum(
        (decimalize(item.hours) for item in actual_entries if item.status == "approved"),
        ZERO,
    ).quantize(Decimal("0.01"))
    operational_comment = None
    comment_locked = False
    if entry.project_task_id and entry.user_id:
        operational_comment = get_operational_comment_for_scope(db, entry.project_task_id, entry.user_id, entry.date)
        comment_locked = has_approved_time_entry_for_scope(db, entry.project_task_id, entry.user_id, entry.date)

    return {
        "approved_hours": approved_hours,
        "draft_entries": [item for item in actual_entries if item.status == "draft"],
        "submitted_entries": [item for item in actual_entries if item.status == "submitted"],
        "approved_entries": [item for item in actual_entries if item.status == "approved"],
        "rejected_entries": [item for item in actual_entries if item.status == "rejected"],
        "operational_comment": operational_comment,
        "comment_locked": comment_locked,
        "attendance_ref": attendance_ref,
        "attendance_label": _attendance_short_label(attendance_ref),
        "attendance_needs_attention": _attendance_needs_attention(attendance_ref),
    }


def production_weekly_context(
    db: Session,
    week_start: date,
    project_id: int | None = None,
    task_id: int | None = None,
    user_id: int | None = None,
) -> dict[str, object]:

    week_end = week_start + timedelta(days=6)
    items = list_work_plan_entries(db, week_start, week_end)
    time_entries = [entry for entry in list_time_entries(db) if week_start <= entry.date <= week_end]
    actual_entries = [entry for entry in time_entries if entry.status == "approved"]

    if project_id:
        items = [item for item in items if item.project_id == project_id]
        time_entries = [entry for entry in time_entries if entry.project_id == project_id]
        actual_entries = [entry for entry in actual_entries if entry.project_id == project_id]
    if task_id:
        items = [item for item in items if item.project_task_id == task_id]
        time_entries = [entry for entry in time_entries if entry.project_task_id == task_id]
        actual_entries = [entry for entry in actual_entries if entry.project_task_id == task_id]
    if user_id:
        items = [item for item in items if item.user_id == user_id]
        time_entries = [entry for entry in time_entries if entry.user_id == user_id]
        actual_entries = [entry for entry in actual_entries if entry.user_id == user_id]

    project_totals: dict[int, dict[str, object]] = {}
    day_cards: list[dict[str, object]] = []
    days_with_gap = 0
    days_overloaded = 0

    for item in items:
        project_bucket = project_totals.setdefault(item.project_id, {
            "project": item.project,
            "planned_hours": ZERO,
            "assignment_count": 0,
            "actual_hours": ZERO,
        })
        project_bucket["planned_hours"] += decimalize(item.planned_hours)
        project_bucket["assignment_count"] += 1

    for entry in actual_entries:
        project_bucket = project_totals.setdefault(entry.project_id, {
            "project": entry.project,
            "planned_hours": ZERO,
            "assignment_count": 0,
            "actual_hours": ZERO,
        })
        project_bucket["actual_hours"] += decimalize(entry.hours)

    scope_actual: dict[tuple[int, int | None, int | None, date], dict[str, object]] = {}
    for time_entry in time_entries:
        key = (time_entry.project_id, time_entry.project_task_id, time_entry.user_id, time_entry.date)
        bucket = scope_actual.setdefault(
            key,
            {
                "approved_hours": ZERO,
                "draft_count": 0,
                "submitted_count": 0,
                "rejected_count": 0,
            },
        )
        if time_entry.status == "approved":
            bucket["approved_hours"] = decimalize(bucket["approved_hours"]) + decimalize(time_entry.hours)
        elif time_entry.status == "draft":
            bucket["draft_count"] = int(bucket["draft_count"]) + 1
        elif time_entry.status == "submitted":
            bucket["submitted_count"] = int(bucket["submitted_count"]) + 1
        elif time_entry.status == "rejected":
            bucket["rejected_count"] = int(bucket["rejected_count"]) + 1

    for item in items:
        assignable_users: list[models.User] = []
        if item.project_task and item.project_task.assigned_to_user:
            assignable_users.append(item.project_task.assigned_to_user)
        if item.project_task:
            seen_ids = {row.id for row in assignable_users}
            for user_row in item.project_task.operative_users:
                if user_row.id not in seen_ids:
                    assignable_users.append(user_row)
                    seen_ids.add(user_row.id)
        item.assignable_users = assignable_users
        scope = scope_actual.get((item.project_id, item.project_task_id, item.user_id, item.date), {"approved_hours": ZERO, "draft_count": 0, "submitted_count": 0, "rejected_count": 0})
        item.scope_approved_hours = decimalize(scope["approved_hours"]).quantize(Decimal("0.01"))
        item.scope_draft_count = int(scope["draft_count"])
        item.scope_submitted_count = int(scope["submitted_count"])
        item.scope_rejected_count = int(scope["rejected_count"])
        item.scope_locked = bool(item.scope_approved_hours > ZERO or item.scope_submitted_count > 0)
        item.operational_subtask_hours = sum((decimalize(line.planned_hours) for line in item.operational_subtasks), ZERO).quantize(Decimal("0.01"))
        item.operational_subtask_diff = (decimalize(item.planned_hours) - decimalize(item.operational_subtask_hours)).quantize(Decimal("0.01"))
        item.operational_subtask_gap_hours = abs(decimalize(item.operational_subtask_diff)).quantize(Decimal("0.01"))
        if item.operational_subtask_hours <= ZERO:
            item.operational_subtask_state = "empty"
        elif item.operational_subtask_diff > ZERO:
            item.operational_subtask_state = "under"
        elif item.operational_subtask_diff < ZERO:
            item.operational_subtask_state = "over"
        else:
            item.operational_subtask_state = "balanced"
        item.operational_subtask_preview = item.operational_subtasks[:3]

    day_names = ["Lunes", "Martes", "Miercoles", "Jueves", "Viernes", "Sabado", "Domingo"]
    cursor = week_start
    while cursor <= week_end:
        day_items = [item for item in items if item.date == cursor]
        day_actual = [entry for entry in actual_entries if entry.date == cursor]
        planned_hours = sum((decimalize(item.planned_hours) for item in day_items), ZERO).quantize(Decimal("0.01"))
        actual_hours = sum((decimalize(item.hours) for item in day_actual), ZERO).quantize(Decimal("0.01"))
        diff_hours = (actual_hours - planned_hours).quantize(Decimal("0.01"))
        if planned_hours <= ZERO:
            state = "sin_carga"
            days_with_gap += 1
        elif diff_hours > ZERO:
            state = "sobre_real"
            days_overloaded += 1
        elif diff_hours < ZERO:
            state = "pendiente"
        else:
            state = "alineado"
        day_cards.append({
            "date": cursor,
            "weekday_label": day_names[cursor.weekday()],
            "planned_hours": planned_hours,
            "actual_hours": actual_hours,
            "diff_hours": diff_hours,
            "state": state,
            "entries": sorted(day_items, key=lambda row: (row.project.name if row.project else '', row.project_task.title if row.project_task else '', row.user.username if row.user else '')),
        })
        cursor += timedelta(days=1)

    project_rows = [
        {
            "project": bucket["project"],
            "planned_hours": decimalize(bucket["planned_hours"]).quantize(Decimal("0.01")),
            "actual_hours": decimalize(bucket["actual_hours"]).quantize(Decimal("0.01")),
            "diff_hours": (decimalize(bucket["actual_hours"]) - decimalize(bucket["planned_hours"])).quantize(Decimal("0.01")),
            "assignment_count": bucket["assignment_count"],
        }
        for bucket in project_totals.values()
    ]
    project_rows.sort(key=lambda row: (abs(decimalize(row["diff_hours"])), row["assignment_count"]), reverse=True)

    alerts: list[str] = []
    for card in day_cards:
        if card["state"] == "sin_carga":
            alerts.append(f"{card['weekday_label']} {card['date']}: sin carga operativa planificada.")
        elif card["state"] == "sobre_real":
            alerts.append(f"{card['weekday_label']} {card['date']}: el real aprobado ya quedo por encima del plan del dia.")
    if any(item.user_id is None for item in items):
        alerts.append("Hay asignaciones semanales sin usuario operativo definido.")

    return {
        "items": items,
        "day_cards": day_cards,
        "project_rows": project_rows[:5],
        "alerts": alerts[:5],
        "summary": {
            "planned_hours": sum((decimalize(item.planned_hours) for item in items), ZERO).quantize(Decimal("0.01")),
            "assignment_count": len(items),
            "actual_hours": sum((decimalize(item.hours) for item in actual_entries), ZERO).quantize(Decimal("0.01")),
            "days_with_gap": days_with_gap,
            "days_overloaded": days_overloaded,
        },
    }


def production_closures_context(db: Session) -> dict[str, object]:

    items = list_week_closures(db)
    setting = get_settings_row(db)
    rows: list[dict[str, object]] = []
    attention_count = 0
    total_diff_hours = ZERO
    total_diff_cost = ZERO
    for item in items:
        hh_rate = item.project.hh_rate or setting.hh_base_rate
        metrics = week_operational_metrics(db, item.project_id, item.week_start, hh_rate)
        cause_count = len(list_deviation_causes(db, item.project_id, item.week_start))
        diff_hours = decimalize(metrics["diff_hours"])
        diff_cost = decimalize(metrics["diff_cost"])
        needs_attention = bool(item.reopened_at) or abs(diff_hours) >= Decimal("4.00") or cause_count > 0
        attention_count += 1 if needs_attention else 0
        total_diff_hours += diff_hours
        total_diff_cost += diff_cost
        rows.append({"closure": item, "metrics": metrics, "cause_count": cause_count, "needs_attention": needs_attention})

    return {
        "items": items,
        "rows": rows,
        "summary": {
            "closed_count": sum(1 for item in items if item.reopened_at is None),
            "reopened_count": sum(1 for item in items if item.reopened_at is not None),
            "attention_count": attention_count,
            "total_diff_hours": total_diff_hours.quantize(Decimal("0.01")),
            "total_diff_cost": total_diff_cost.quantize(Decimal("0.01")),
            "currency": setting.currency_default,
        },
    }


def production_closure_context(db: Session, closure: models.ProductionWeekClosure) -> dict[str, object]:

    setting = get_settings_row(db)
    hh_rate = closure.project.hh_rate or setting.hh_base_rate
    metrics = week_operational_metrics(db, closure.project_id, closure.week_start, hh_rate)
    causes = list_deviation_causes(db, closure.project_id, closure.week_start)
    week_end = closure.week_start + timedelta(days=6)
    plan_entries = [item for item in list_week_plan_entries(db, closure.week_start) if item.project_id == closure.project_id]
    actual_entries = [
        item for item in list_time_entries(db)
        if item.project_id == closure.project_id and closure.week_start <= item.date <= week_end and item.status == "approved"
    ]
    task_totals: dict[str, dict[str, object]] = {}
    for item in plan_entries:
        key = item.project_task.title if item.project_task else "Sin tarea puntual"
        bucket = task_totals.setdefault(key, {"label": key, "plan_hours": ZERO, "real_hours": ZERO})
        bucket["plan_hours"] += decimalize(item.planned_hours)
    for item in actual_entries:
        key = item.project_task.title if item.project_task else "Sin tarea puntual"
        bucket = task_totals.setdefault(key, {"label": key, "plan_hours": ZERO, "real_hours": ZERO})
        bucket["real_hours"] += decimalize(item.hours)
    task_rows = [
        {
            "label": bucket["label"],
            "plan_hours": decimalize(bucket["plan_hours"]).quantize(Decimal("0.01")),
            "real_hours": decimalize(bucket["real_hours"]).quantize(Decimal("0.01")),
            "diff_hours": (decimalize(bucket["real_hours"]) - decimalize(bucket["plan_hours"])).quantize(Decimal("0.01")),
        }
        for bucket in task_totals.values()
    ]
    task_rows.sort(key=lambda row: abs(decimalize(row["diff_hours"])), reverse=True)

    return {
        "metrics": metrics,
        "causes": causes,
        "plan_entries": plan_entries[:8],
        "actual_entries": actual_entries[:8],
        "task_rows": task_rows[:8],
        "summary": {
            "cause_count": len(causes),
            "hh_rate": hh_rate,
            "currency": setting.currency_default,
            "plan_entry_count": len(plan_entries),
            "actual_entry_count": len(actual_entries),
        },
    }



