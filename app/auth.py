from __future__ import annotations

from typing import Any

from fastapi import HTTPException, Request, status
from sqlalchemy.orm import Session, joinedload

from app import models


STATUS_LABELS = {
    "draft": "Borrador",
    "sent": "Enviado",
    "accepted": "Aceptado",
    "archived": "Archivado",
    "open": "Abierta",
    "in_progress": "En curso",
    "done": "Terminada",
    "resolved": "Resuelta",
    "cancelled": "Cancelada",
    "submitted": "En revision",
    "approved": "Aprobado",
    "rejected": "Rechazado",
    "converted": "Convertido",
    "posted": "Contabilizado",
    "void": "Anulado",
    "expense": "Gasto",
    "income": "Ingreso",
    "paid": "Pagado",
    "unpaid": "Pendiente",
    "IN": "Entrada",
    "OUT": "Salida",
    "MEAL_OUT": "Salir a colacion",
    "MEAL_IN": "Volver de colacion",
    "BREAK_START": "Iniciar break",
    "BREAK_END": "Terminar break",
    "preview": "Preview",
    "executed": "Ejecutada",
    "success": "Correcta",
    "running": "En ejecucion",
    "blocked": "Bloqueada",
    "internal": "Interna",
    "external": "Externa",
    "low": "Baja",
    "medium": "Media",
    "high": "Alta",
    "urgent": "Urgente",
    "equipment": "Equipo",
    "infrastructure": "Infraestructura",
    "facility_area": "Area / instalacion",
    "other": "Otro",
    "date": "Fecha",
    "hourmeter": "Horometro",
    "mixed": "Mixta",
}

KIOSK_SESSION_USER_ID = "kiosk_user_id"


SHELL_NAV = [
    {
        "label": "Operacion",
        "items": [
            {"permission": "dashboard.view", "label": "Dashboard", "href": "/", "match_prefix": "/"},
            {"permission": "clients.manage", "label": "Clientes", "href": "/clients", "match_prefix": "/clients"},
            {"permission": "projects.manage", "label": "Proyectos", "href": "/projects", "match_prefix": "/projects"},
            {"permission": "budgets.manage", "label": "Presupuestos", "href": "/budgets", "match_prefix": "/budgets"},
            {"permission": "materials.manage", "label": "Materiales", "href": "/materials", "match_prefix": "/materials"},
            {"permission": "materials.manage", "label": "Inventario", "href": "/inventory", "match_prefix": "/inventory"},
        ],
    },
    {
        "label": "Control",
        "items": [
            {"permission": "production.manage", "label": "Produccion", "href": "/production/tasks", "match_prefix": "/production"},
            {"permission": "maintenance.manage", "label": "Mantenimiento", "href": "/maintenance/equipment", "match_prefix": "/maintenance"},
            {"permission": "purchases.manage", "label": "Compras", "href": "/purchases", "match_prefix": "/purchases"},
            {"permission": "finance.manage", "label": "Finanzas", "href": "/finance", "match_prefix": "/finance"},
            {"permission": "attendance.manage", "label": "Asistencia", "href": "/attendance", "match_prefix": "/attendance"},
        ],
    },
    {
        "label": "Soporte",
        "items": [
            {"permission": "docs.manage", "label": "Docs", "href": "/docs", "match_prefix": "/docs"},
            {"permission": "tools.use", "label": "Tools", "href": "/tools", "match_prefix": "/tools"},
            {"permission": "assistant.use", "label": "Asistente", "href": "/assistant", "match_prefix": "/assistant"},
            {
                "permission": ("admin.users.manage", "admin.roles.manage", "admin.audit.view", "admin.settings.manage"),
                "label": "Admin",
                "href": "/admin/users",
                "match_prefix": "/admin",
            },
        ],
    },
]


def flash(request: Request, message: str, category: str = "info") -> None:
    flashes = request.session.setdefault("_flashes", [])
    flashes.append({"message": message, "category": category})
    request.session["_flashes"] = flashes


def pop_flashes(request: Request) -> list[dict[str, str]]:
    return request.session.pop("_flashes", [])


def login_user(request: Request, user: models.User) -> None:
    request.session["user_id"] = user.id


def logout_user(request: Request) -> None:
    request.session.pop("user_id", None)


def login_kiosk_user(request: Request, user: models.User) -> None:
    request.session[KIOSK_SESSION_USER_ID] = user.id


def logout_kiosk_user(request: Request) -> None:
    request.session.pop(KIOSK_SESSION_USER_ID, None)


def get_current_user(request: Request, db: Session) -> models.User | None:
    user_id = request.session.get("user_id")
    if not user_id:
        return None
    return (
        db.query(models.User)
        .options(
            joinedload(models.User.role)
            .joinedload(models.Role.role_permissions)
            .joinedload(models.RolePermission.permission)
        )
        .filter(models.User.id == user_id)
        .first()
    )


def get_current_kiosk_user(request: Request, db: Session) -> models.User | None:
    user_id = request.session.get(KIOSK_SESSION_USER_ID)
    if not user_id:
        return None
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
    if user is None or not user.is_active or not user.kiosk_enabled:
        logout_kiosk_user(request)
        return None
    return user


def has_permission(user: models.User | None, permission_key: str) -> bool:
    if user is None or not user.is_active or user.role is None or not user.role.is_active:
        return False
    return permission_key in user.permission_keys


def has_any_permission(user: models.User | None, permission_keys: tuple[str, ...]) -> bool:
    return any(has_permission(user, permission_key) for permission_key in permission_keys)


def status_label(value: Any) -> str:
    raw = "" if value is None else str(value).strip()
    if not raw:
        return "-"
    return STATUS_LABELS.get(raw, raw.replace("_", " ").capitalize())


def build_shell_nav(user: models.User | None, current_path: str) -> tuple[list[dict[str, object]], str | None]:
    sections: list[dict[str, object]] = []
    current_label: str | None = None
    for section in SHELL_NAV:
        items: list[dict[str, object]] = []
        for item in section["items"]:
            permission = item["permission"]
            allowed = has_any_permission(user, permission) if isinstance(permission, tuple) else has_permission(user, permission)
            if not allowed:
                continue
            match_prefix = item["match_prefix"]
            is_active = current_path == match_prefix or (match_prefix != "/" and current_path.startswith(match_prefix))
            if is_active:
                current_label = item["label"]
            items.append({"label": item["label"], "href": item["href"], "is_active": is_active})
        if items:
            sections.append({"label": section["label"], "items": items})
    return sections, current_label


def require_login(request: Request, db: Session) -> models.User:
    user = get_current_user(request, db)
    if user is None or not user.is_active:
        raise HTTPException(status_code=status.HTTP_303_SEE_OTHER, headers={"Location": "/login"})
    if should_force_password_change(request.url.path, user):
        raise HTTPException(status_code=status.HTTP_303_SEE_OTHER, headers={"Location": "/profile/password"})
    return user


def require_permission(request: Request, db: Session, permission_key: str) -> models.User:
    user = require_login(request, db)
    if not has_permission(user, permission_key):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Sin permisos suficientes.")
    return user


def require_kiosk_user(request: Request, db: Session) -> models.User:
    user = get_current_kiosk_user(request, db)
    if user is None:
        raise HTTPException(status_code=status.HTTP_303_SEE_OTHER, headers={"Location": "/kiosk"})
    if user.must_change_password:
        logout_kiosk_user(request)
        raise HTTPException(status_code=status.HTTP_303_SEE_OTHER, headers={"Location": "/kiosk"})
    return user


def should_force_password_change(path: str, user: models.User | None) -> bool:
    if user is None or not user.must_change_password:
        return False
    allowed_paths = {
        "/logout",
        "/profile/password",
        "/attendance/kiosk",
        "/attendance/kiosk/punch",
    }
    return path not in allowed_paths


def create_audit_log(
    db: Session,
    request: Request | None,
    user: models.User | None,
    action: str,
    entity: str,
    entity_id: int | None = None,
    detail: str | None = None,
) -> models.AuditLog:
    audit = models.AuditLog(
        user_id=user.id if user else None,
        action=action,
        entity=entity,
        entity_id=entity_id,
        ip=request.client.host if request and request.client else None,
        user_agent=request.headers.get("user-agent") if request else None,
        detail=detail,
    )
    db.add(audit)
    db.commit()
    db.refresh(audit)
    return audit


def template_context(
    request: Request,
    db: Session,
    user: models.User | None = None,
    **extra: Any,
) -> dict[str, Any]:
    current_user = user or get_current_user(request, db)
    shell_nav, current_nav_label = build_shell_nav(current_user, request.url.path)
    return {
        "request": request,
        "current_user": current_user,
        "current_path": request.url.path,
        "current_nav_label": current_nav_label,
        "shell_nav": shell_nav,
        "flashes": pop_flashes(request),
        "has_permission": has_permission,
        "status_label": status_label,
        **extra,
    }

