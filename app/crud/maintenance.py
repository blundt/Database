from __future__ import annotations

import re

from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, joinedload, selectinload

from app import models

from .core import get_user
from .shared import ZERO, decimalize


MAINTENANCE_REQUEST_STATUSES = ["open", "in_progress", "resolved", "cancelled"]

MAINTENANCE_SERVICE_MODES = ["internal", "external"]

MAINTENANCE_PRIORITIES = ["low", "medium", "high", "urgent"]

MAINTENANCE_ASSET_TYPES = ["equipment", "infrastructure", "facility_area", "other"]

MAINTENANCE_STRATEGIES = ["date", "hourmeter", "mixed"]

MAINTENANCE_PLAN_TYPES = ["date", "hourmeter"]

MAINTENANCE_EVENT_LABELS = {
    "equipment_created": "Equipo creado",
    "equipment_updated": "Equipo actualizado",
    "equipment_toggled": "Cambio de estado de equipo",
    "request_created": "Solicitud creada",
    "request_updated": "Solicitud actualizada",
    "status_changed": "Cambio de estado",
    "request_resolved": "Solicitud resuelta",
    "request_cancelled": "Solicitud cancelada",
    "hourmeter_recorded": "Lectura de horometro",
    "plan_created": "Plan preventivo creado",
    "plan_updated": "Plan preventivo actualizado",
    "plan_executed": "Plan preventivo ejecutado",
}

class MaintenanceValidationError(ValueError):
    pass

def _clean_maintenance_text(value: str | None, field_label: str, *, required: bool = False, max_length: int | None = None) -> str | None:
    clean = (value or "").strip()
    if required and not clean:
        raise MaintenanceValidationError(f"{field_label} es obligatorio.")
    if not clean:
        return None
    if max_length is not None and len(clean) > max_length:
        raise MaintenanceValidationError(f"{field_label} supera el largo permitido.")
    return clean

def _normalize_maintenance_code(code: str | None) -> str | None:
    clean = _clean_maintenance_text(code, "El codigo", max_length=80)
    if clean is None:
        return None
    normalized = clean.upper()
    if not re.fullmatch(r"[A-Z0-9._/\ -]+", normalized):
        raise MaintenanceValidationError("El codigo solo puede usar letras, numeros, espacios y . _ / -")
    return normalized

def _save_maintenance_entity(db: Session, entity: object, *, duplicate_code_message: str | None = None):
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        error_text = str(exc.orig).lower() if exc.orig else str(exc).lower()
        if duplicate_code_message and "maintenance_equipment" in error_text and "code" in error_text:
            raise MaintenanceValidationError(duplicate_code_message) from exc
        raise
    db.refresh(entity)
    return entity

def _validate_maintenance_request_status(status: str) -> str:
    if status not in MAINTENANCE_REQUEST_STATUSES:
        raise MaintenanceValidationError("El estado de la solicitud no es valido.")
    return status

def _validate_maintenance_service_mode(service_mode: str) -> str:
    if service_mode not in MAINTENANCE_SERVICE_MODES:
        raise MaintenanceValidationError("La modalidad de atencion no es valida.")
    return service_mode

def _validate_maintenance_priority(priority: str | None) -> str:
    clean_priority = str(priority or "medium")
    if clean_priority not in MAINTENANCE_PRIORITIES:
        raise MaintenanceValidationError("La prioridad de la solicitud no es valida.")
    return clean_priority

def _validate_maintenance_assigned_user(db: Session, assigned_to_user_id: int | None) -> models.User | None:
    if assigned_to_user_id is None:
        return None
    user = get_user(db, assigned_to_user_id)
    if user is None or not user.is_active:
        raise MaintenanceValidationError("El responsable asignado no existe o esta inactivo.")
    return user

def _clean_external_vendor_name(service_mode: str, external_vendor_name: str | None) -> str | None:
    clean_vendor = _clean_maintenance_text(external_vendor_name, "El proveedor externo", max_length=255)
    if service_mode != "external":
        return None
    return clean_vendor

def _maintenance_due_state(item: models.MaintenanceRequest) -> dict[str, object]:
    if item.target_date is None or item.status in {"resolved", "cancelled"}:
        return {"code": "none", "label": "Sin fecha objetivo", "is_overdue": False}
    today = date.today()
    if item.target_date < today:
        return {"code": "overdue", "label": "Atrasada", "is_overdue": True}
    if item.target_date == today:
        return {"code": "today", "label": "Vence hoy", "is_overdue": False}
    return {"code": "planned", "label": "En plazo", "is_overdue": False}

def _maintenance_request_update_detail(before: dict[str, object], item: models.MaintenanceRequest) -> str:
    changes: list[str] = []
    if before["priority"] != item.priority:
        changes.append(f"Prioridad: {before['priority']} -> {item.priority}")
    if before["service_mode"] != item.service_mode:
        changes.append(f"Atencion: {before['service_mode']} -> {item.service_mode}")
    if before["assigned_to_user_id"] != item.assigned_to_user_id:
        changes.append(
            "Asignado: {0} -> {1}".format(
                before["assigned_label"],
                item.assigned_to_user.username if item.assigned_to_user else "Sin asignar",
            )
        )
    if before["target_date"] != item.target_date:
        changes.append(f"Fecha objetivo: {before['target_date'] or '-'} -> {item.target_date or '-'}")
    if before["external_vendor_name"] != item.external_vendor_name:
        changes.append(f"Proveedor externo: {before['external_vendor_name'] or '-'} -> {item.external_vendor_name or '-'}")
    if before["title"] != item.title:
        changes.append("Titulo actualizado")
    if before["problem_description"] != item.problem_description:
        changes.append("Descripcion del problema actualizada")
    return "; ".join(changes) if changes else "Solicitud actualizada sin cambios detectables."

def list_maintenance_equipment(db: Session, include_inactive: bool = True) -> list[models.MaintenanceEquipment]:
    query = db.query(models.MaintenanceEquipment).order_by(models.MaintenanceEquipment.name.asc(), models.MaintenanceEquipment.id.desc())
    if not include_inactive:
        query = query.filter(models.MaintenanceEquipment.is_active.is_(True))
    return query.all()

def active_maintenance_equipment(db: Session) -> list[models.MaintenanceEquipment]:
    return list_maintenance_equipment(db, include_inactive=False)

def get_maintenance_equipment(db: Session, equipment_id: int, include_inactive: bool = True) -> models.MaintenanceEquipment | None:
    query = (
        db.query(models.MaintenanceEquipment)
        .options(
            selectinload(models.MaintenanceEquipment.requests).joinedload(models.MaintenanceRequest.created_by_user),
            selectinload(models.MaintenanceEquipment.requests).joinedload(models.MaintenanceRequest.assigned_to_user),
            selectinload(models.MaintenanceEquipment.requests).selectinload(models.MaintenanceRequest.events).joinedload(models.MaintenanceEvent.user),
            selectinload(models.MaintenanceEquipment.events).joinedload(models.MaintenanceEvent.user),
            selectinload(models.MaintenanceEquipment.events).joinedload(models.MaintenanceEvent.request),
            selectinload(models.MaintenanceEquipment.hourmeter_readings).joinedload(models.MaintenanceHourmeterReading.user),
            selectinload(models.MaintenanceEquipment.plans),
        )
        .filter(models.MaintenanceEquipment.id == equipment_id)
    )
    if not include_inactive:
        query = query.filter(models.MaintenanceEquipment.is_active.is_(True))
    return query.first()

def create_maintenance_event(
    db: Session,
    *,
    equipment_id: int,
    event_type: str,
    detail: str,
    user_id: int | None = None,
    request_id: int | None = None,
    occurred_at: datetime | None = None,
    commit: bool = True,
) -> models.MaintenanceEvent:
    event = models.MaintenanceEvent(
        equipment_id=equipment_id,
        request_id=request_id,
        event_type=event_type,
        detail=detail,
        user_id=user_id,
        occurred_at=occurred_at or datetime.now(timezone.utc),
    )
    db.add(event)
    if commit:
        db.commit()
        db.refresh(event)
    return event

def _validate_maintenance_asset_type(asset_type: str | None) -> str:
    value = str(asset_type or "equipment")
    if value not in MAINTENANCE_ASSET_TYPES:
        raise MaintenanceValidationError("El tipo de activo no es valido.")
    return value

def _validate_maintenance_strategy(strategy: str | None) -> str:
    value = str(strategy or "date")
    if value not in MAINTENANCE_STRATEGIES:
        raise MaintenanceValidationError("La estrategia de mantenimiento no es valida.")
    return value

def _parse_maintenance_bool(value: object) -> bool:
    if isinstance(value, bool):
        return value
    if value is None:
        return False
    return str(value).strip().lower() in {"1", "true", "on", "yes", "si"}

def _validate_maintenance_asset_config(asset_type: str | None, strategy: str | None, uses_hourmeter: object) -> tuple[str, str, bool]:
    clean_asset_type = _validate_maintenance_asset_type(asset_type)
    clean_strategy = _validate_maintenance_strategy(strategy)
    clean_uses_hourmeter = _parse_maintenance_bool(uses_hourmeter)
    if clean_strategy in {"hourmeter", "mixed"} and not clean_uses_hourmeter:
        raise MaintenanceValidationError("Los activos con estrategia por horometro o mixta deben usar horometro.")
    if clean_strategy == "date" and clean_uses_hourmeter:
        clean_strategy = "mixed"
    return clean_asset_type, clean_strategy, clean_uses_hourmeter

def _as_maintenance_decimal(value: object, field_label: str) -> Decimal:
    try:
        clean_value = decimalize(value)
    except Exception as exc:
        raise MaintenanceValidationError(f"{field_label} no es valido.") from exc
    return clean_value

def _maintenance_hourmeter_value(value: object, field_label: str) -> Decimal:
    clean_value = _as_maintenance_decimal(value, field_label)
    if clean_value <= ZERO:
        raise MaintenanceValidationError(f"{field_label} debe ser mayor que cero.")
    return clean_value

def _validate_maintenance_plan_type(plan_type: str | None) -> str:
    value = str(plan_type or "date")
    if value not in MAINTENANCE_PLAN_TYPES:
        raise MaintenanceValidationError("El tipo de plan preventivo no es valido.")
    return value

def _calculate_maintenance_plan_schedule(plan_type: str, interval_days: object, interval_hours: object, last_service_date: date | None, last_service_hourmeter: object) -> dict[str, object]:
    if plan_type == "date":
        if interval_days in (None, ""):
            raise MaintenanceValidationError("Debes indicar un intervalo en dias para el plan por fecha.")
        try:
            clean_interval_days = int(interval_days)
        except (TypeError, ValueError) as exc:
            raise MaintenanceValidationError("El intervalo en dias no es valido.") from exc
        if clean_interval_days <= 0:
            raise MaintenanceValidationError("El intervalo en dias debe ser mayor que cero.")
        if last_service_date is None:
            raise MaintenanceValidationError("Debes indicar la fecha base del ultimo servicio para el plan por fecha.")
        return {
            "interval_days": clean_interval_days,
            "interval_hours": None,
            "last_service_date": last_service_date,
            "last_service_hourmeter": None,
            "next_due_date": last_service_date + timedelta(days=clean_interval_days),
            "next_due_hourmeter": None,
        }

    if interval_hours in (None, ""):
        raise MaintenanceValidationError("Debes indicar un intervalo en horas para el plan por horometro.")
    clean_interval_hours = _maintenance_hourmeter_value(interval_hours, "El intervalo en horas")
    if last_service_hourmeter in (None, ""):
        raise MaintenanceValidationError("Debes indicar la lectura base del ultimo servicio para el plan por horometro.")
    clean_last_service_hourmeter = _maintenance_hourmeter_value(last_service_hourmeter, "La lectura base del ultimo servicio")
    return {
        "interval_days": None,
        "interval_hours": clean_interval_hours,
        "last_service_date": None,
        "last_service_hourmeter": clean_last_service_hourmeter,
        "next_due_date": None,
        "next_due_hourmeter": (clean_last_service_hourmeter + clean_interval_hours).quantize(Decimal("0.01")),
    }

def _maintenance_plan_due_state(plan: models.MaintenancePlan, equipment: models.MaintenanceEquipment | None = None) -> dict[str, object]:
    equipment_row = equipment or plan.equipment
    if not plan.is_active:
        return {"code": "inactive", "label": "Plan inactivo", "is_overdue": False, "sort_value": 9}
    if plan.plan_type == "date":
        if plan.next_due_date is None:
            return {"code": "none", "label": "Sin vencimiento", "is_overdue": False, "sort_value": 8}
        today = date.today()
        if plan.next_due_date < today:
            days = (today - plan.next_due_date).days
            return {"code": "overdue_date", "label": f"Vencido hace {days} dia(s)", "is_overdue": True, "sort_value": 0}
        if plan.next_due_date == today:
            return {"code": "today", "label": "Vence hoy", "is_overdue": False, "sort_value": 1}
        days_left = (plan.next_due_date - today).days
        return {"code": "upcoming_date", "label": f"Proximo en {days_left} dia(s)", "is_overdue": False, "sort_value": 2}
    if plan.next_due_hourmeter is None:
        return {"code": "none", "label": "Sin umbral configurado", "is_overdue": False, "sort_value": 8}
    current_hourmeter = equipment_row.current_hourmeter if equipment_row is not None else None
    if current_hourmeter is None:
        return {"code": "pending_reading", "label": "Sin lectura actual", "is_overdue": False, "sort_value": 5}
    current_hourmeter = decimalize(current_hourmeter)
    remaining = (decimalize(plan.next_due_hourmeter) - current_hourmeter).quantize(Decimal("0.01"))
    if remaining <= ZERO:
        return {"code": "overdue_hourmeter", "label": f"Vencido por {abs(remaining)} h", "is_overdue": True, "sort_value": 0}
    return {"code": "upcoming_hourmeter", "label": f"Faltan {remaining} h", "is_overdue": False, "sort_value": 3}

def list_maintenance_hourmeter_readings(db: Session, equipment_id: int) -> list[models.MaintenanceHourmeterReading]:
    return (
        db.query(models.MaintenanceHourmeterReading)
        .options(joinedload(models.MaintenanceHourmeterReading.user), joinedload(models.MaintenanceHourmeterReading.equipment))
        .filter(models.MaintenanceHourmeterReading.equipment_id == equipment_id)
        .order_by(models.MaintenanceHourmeterReading.recorded_at.desc(), models.MaintenanceHourmeterReading.id.desc())
        .all()
    )

def create_maintenance_equipment(db: Session, data: dict[str, object]) -> models.MaintenanceEquipment:
    asset_type, maintenance_strategy, uses_hourmeter = _validate_maintenance_asset_config(
        data.get("asset_type") if isinstance(data.get("asset_type"), str) else None,
        data.get("maintenance_strategy") if isinstance(data.get("maintenance_strategy"), str) else None,
        data.get("uses_hourmeter"),
    )
    item = models.MaintenanceEquipment(
        code=_normalize_maintenance_code(data.get("code") if isinstance(data.get("code"), str) else None),
        name=_clean_maintenance_text(data.get("name") if isinstance(data.get("name"), str) else None, "El nombre del activo", required=True, max_length=255),
        category=_clean_maintenance_text(data.get("category") if isinstance(data.get("category"), str) else None, "La categoria", max_length=120),
        location=_clean_maintenance_text(data.get("location") if isinstance(data.get("location"), str) else None, "La ubicacion", max_length=255),
        brand=_clean_maintenance_text(data.get("brand") if isinstance(data.get("brand"), str) else None, "La marca", max_length=120),
        model=_clean_maintenance_text(data.get("model") if isinstance(data.get("model"), str) else None, "El modelo", max_length=120),
        serial_no=_clean_maintenance_text(data.get("serial_no") if isinstance(data.get("serial_no"), str) else None, "El numero de serie", max_length=120),
        asset_type=asset_type,
        maintenance_strategy=maintenance_strategy,
        uses_hourmeter=uses_hourmeter,
        current_hourmeter=None,
        notes=_clean_maintenance_text(data.get("notes") if isinstance(data.get("notes"), str) else None, "Las notas"),
        is_active=bool(data.get("is_active", True)),
    )
    db.add(item)
    return _save_maintenance_entity(db, item, duplicate_code_message="Ya existe un activo con ese codigo.")

def update_maintenance_equipment(db: Session, item: models.MaintenanceEquipment, data: dict[str, object]) -> models.MaintenanceEquipment:
    asset_type, maintenance_strategy, uses_hourmeter = _validate_maintenance_asset_config(
        data.get("asset_type") if isinstance(data.get("asset_type"), str) else item.asset_type,
        data.get("maintenance_strategy") if isinstance(data.get("maintenance_strategy"), str) else item.maintenance_strategy,
        data.get("uses_hourmeter", item.uses_hourmeter),
    )
    if not uses_hourmeter:
        open_hourmeter_plans = [plan for plan in item.plans if plan.is_active and plan.plan_type == "hourmeter"]
        if item.current_hourmeter is not None or item.hourmeter_readings or open_hourmeter_plans:
            raise MaintenanceValidationError("No puedes quitar el horometro mientras existan lecturas o planes preventivos por horas.")
    item.code = _normalize_maintenance_code(data.get("code") if isinstance(data.get("code"), str) else None)
    item.name = _clean_maintenance_text(data.get("name") if isinstance(data.get("name"), str) else None, "El nombre del activo", required=True, max_length=255)
    item.category = _clean_maintenance_text(data.get("category") if isinstance(data.get("category"), str) else None, "La categoria", max_length=120)
    item.location = _clean_maintenance_text(data.get("location") if isinstance(data.get("location"), str) else None, "La ubicacion", max_length=255)
    item.brand = _clean_maintenance_text(data.get("brand") if isinstance(data.get("brand"), str) else None, "La marca", max_length=120)
    item.model = _clean_maintenance_text(data.get("model") if isinstance(data.get("model"), str) else None, "El modelo", max_length=120)
    item.serial_no = _clean_maintenance_text(data.get("serial_no") if isinstance(data.get("serial_no"), str) else None, "El numero de serie", max_length=120)
    item.asset_type = asset_type
    item.maintenance_strategy = maintenance_strategy
    item.uses_hourmeter = uses_hourmeter
    if not uses_hourmeter:
        item.current_hourmeter = None
    item.notes = _clean_maintenance_text(data.get("notes") if isinstance(data.get("notes"), str) else None, "Las notas")
    return _save_maintenance_entity(db, item, duplicate_code_message="Ya existe un activo con ese codigo.")

def toggle_maintenance_equipment(db: Session, item: models.MaintenanceEquipment) -> models.MaintenanceEquipment:
    if item.is_active and any(request.status in {"open", "in_progress"} for request in item.requests):
        raise MaintenanceValidationError("No puedes desactivar un activo con solicitudes abiertas o en curso.")
    item.is_active = not item.is_active
    db.commit()
    db.refresh(item)
    return item

def create_maintenance_hourmeter_reading(db: Session, equipment: models.MaintenanceEquipment, *, reading_value: object, note: str | None, recorded_at: datetime | None, user_id: int | None) -> models.MaintenanceHourmeterReading:
    if not equipment.is_active:
        raise MaintenanceValidationError("No puedes registrar lecturas en un activo inactivo.")
    if not equipment.uses_hourmeter:
        raise MaintenanceValidationError("Este activo no usa horometro.")
    clean_reading = _maintenance_hourmeter_value(reading_value, "La lectura de horometro")
    current_value = decimalize(equipment.current_hourmeter) if equipment.current_hourmeter is not None else None
    if current_value is not None and clean_reading < current_value:
        raise MaintenanceValidationError("La nueva lectura no puede ser menor que la lectura actual.")
    clean_note = _clean_maintenance_text(note, "La nota", max_length=500)
    item = models.MaintenanceHourmeterReading(
        equipment_id=equipment.id,
        reading_value=clean_reading,
        note=clean_note,
        recorded_at=recorded_at or datetime.now(timezone.utc),
        user_id=user_id,
    )
    equipment.current_hourmeter = clean_reading
    db.add(item)
    db.flush()
    create_maintenance_event(
        db,
        equipment_id=equipment.id,
        event_type="hourmeter_recorded",
        detail=f"Lectura de horometro registrada en {clean_reading} h." + (f" Nota: {clean_note}" if clean_note else ""),
        user_id=user_id,
        commit=False,
    )
    db.commit()
    db.refresh(item)
    return item

def list_maintenance_plans(db: Session, *, only_active: bool = False) -> list[models.MaintenancePlan]:
    query = (
        db.query(models.MaintenancePlan)
        .options(joinedload(models.MaintenancePlan.equipment))
        .order_by(models.MaintenancePlan.next_due_date.asc().nulls_last(), models.MaintenancePlan.id.desc())
    )
    if only_active:
        query = query.filter(models.MaintenancePlan.is_active.is_(True))
    return query.all()

def get_maintenance_plan(db: Session, plan_id: int) -> models.MaintenancePlan | None:
    return (
        db.query(models.MaintenancePlan)
        .options(joinedload(models.MaintenancePlan.equipment))
        .filter(models.MaintenancePlan.id == plan_id)
        .first()
    )

def create_maintenance_plan(db: Session, equipment: models.MaintenanceEquipment, data: dict[str, object], *, user_id: int | None) -> models.MaintenancePlan:
    if not equipment.is_active:
        raise MaintenanceValidationError("No puedes crear planes preventivos sobre activos inactivos.")
    plan_type = _validate_maintenance_plan_type(data.get("plan_type") if isinstance(data.get("plan_type"), str) else None)
    if plan_type == "hourmeter" and not equipment.uses_hourmeter:
        raise MaintenanceValidationError("Solo puedes crear planes por horometro en activos que usan horometro.")
    schedule = _calculate_maintenance_plan_schedule(
        plan_type,
        data.get("interval_days"),
        data.get("interval_hours"),
        data.get("last_service_date") if isinstance(data.get("last_service_date"), date) else None,
        data.get("last_service_hourmeter"),
    )
    item = models.MaintenancePlan(
        equipment_id=equipment.id,
        name=_clean_maintenance_text(data.get("name") if isinstance(data.get("name"), str) else None, "El nombre del plan", required=True, max_length=255),
        plan_type=plan_type,
        is_active=bool(data.get("is_active", True)),
        interval_days=schedule["interval_days"],
        interval_hours=schedule["interval_hours"],
        last_service_date=schedule["last_service_date"],
        last_service_hourmeter=schedule["last_service_hourmeter"],
        next_due_date=schedule["next_due_date"],
        next_due_hourmeter=schedule["next_due_hourmeter"],
        notes=_clean_maintenance_text(data.get("notes") if isinstance(data.get("notes"), str) else None, "Las notas"),
    )
    db.add(item)
    db.flush()
    due_text = item.next_due_date.isoformat() if item.plan_type == "date" and item.next_due_date else f"{item.next_due_hourmeter} h"
    create_maintenance_event(
        db,
        equipment_id=equipment.id,
        event_type="plan_created",
        detail=f"Plan preventivo creado: {item.name}. Proximo vencimiento {due_text}.",
        user_id=user_id,
        commit=False,
    )
    db.commit()
    db.refresh(item)
    return item

def update_maintenance_plan(db: Session, item: models.MaintenancePlan, data: dict[str, object], *, user_id: int | None) -> models.MaintenancePlan:
    equipment = get_maintenance_equipment(db, item.equipment_id)
    if equipment is None:
        raise MaintenanceValidationError("El activo del plan no existe.")
    plan_type = _validate_maintenance_plan_type(data.get("plan_type") if isinstance(data.get("plan_type"), str) else item.plan_type)
    if plan_type == "hourmeter" and not equipment.uses_hourmeter:
        raise MaintenanceValidationError("Solo puedes usar planes por horometro en activos que usan horometro.")
    schedule = _calculate_maintenance_plan_schedule(
        plan_type,
        data.get("interval_days"),
        data.get("interval_hours"),
        data.get("last_service_date") if isinstance(data.get("last_service_date"), date) else None,
        data.get("last_service_hourmeter"),
    )
    item.name = _clean_maintenance_text(data.get("name") if isinstance(data.get("name"), str) else None, "El nombre del plan", required=True, max_length=255)
    item.plan_type = plan_type
    item.is_active = bool(data.get("is_active", True))
    item.interval_days = schedule["interval_days"]
    item.interval_hours = schedule["interval_hours"]
    item.last_service_date = schedule["last_service_date"]
    item.last_service_hourmeter = schedule["last_service_hourmeter"]
    item.next_due_date = schedule["next_due_date"]
    item.next_due_hourmeter = schedule["next_due_hourmeter"]
    item.notes = _clean_maintenance_text(data.get("notes") if isinstance(data.get("notes"), str) else None, "Las notas")
    create_maintenance_event(
        db,
        equipment_id=item.equipment_id,
        event_type="plan_updated",
        detail=f"Plan preventivo actualizado: {item.name}.",
        user_id=user_id,
        commit=False,
    )
    db.commit()
    db.refresh(item)
    return item

def execute_maintenance_plan(db: Session, item: models.MaintenancePlan, *, user_id: int | None) -> models.MaintenancePlan:
    equipment = get_maintenance_equipment(db, item.equipment_id)
    if equipment is None:
        raise MaintenanceValidationError("El activo del plan no existe.")
    if not item.is_active:
        raise MaintenanceValidationError("No puedes ejecutar un plan preventivo inactivo.")
    if item.plan_type == "date":
        if item.interval_days is None or item.interval_days <= 0:
            raise MaintenanceValidationError("El plan por fecha no tiene un intervalo valido.")
        executed_on = date.today()
        item.last_service_date = executed_on
        item.last_service_hourmeter = None
        item.next_due_date = executed_on + timedelta(days=item.interval_days)
        item.next_due_hourmeter = None
        detail = f"Plan preventivo ejecutado: {item.name}. Ultimo servicio {item.last_service_date}. Proximo vencimiento {item.next_due_date}."
    else:
        if not equipment.uses_hourmeter:
            raise MaintenanceValidationError("El activo del plan no usa horometro.")
        if item.interval_hours is None or decimalize(item.interval_hours) <= ZERO:
            raise MaintenanceValidationError("El plan por horometro no tiene un intervalo valido.")
        if equipment.current_hourmeter is None:
            raise MaintenanceValidationError("Debes registrar una lectura de horometro antes de ejecutar este plan.")
        base_hourmeter = decimalize(equipment.current_hourmeter)
        item.last_service_date = None
        item.last_service_hourmeter = base_hourmeter
        item.next_due_date = None
        item.next_due_hourmeter = (base_hourmeter + decimalize(item.interval_hours)).quantize(Decimal("0.01"))
        detail = f"Plan preventivo ejecutado: {item.name}. Ultimo servicio en {item.last_service_hourmeter} h. Proximo vencimiento {item.next_due_hourmeter} h."
    create_maintenance_event(
        db,
        equipment_id=item.equipment_id,
        event_type="plan_executed",
        detail=detail,
        user_id=user_id,
        commit=False,
    )
    db.commit()
    db.refresh(item)
    return item

def list_maintenance_requests(
    db: Session,
    *,
    status: str | None = None,
    service_mode: str | None = None,
    equipment_id: int | None = None,
    priority: str | None = None,
) -> list[models.MaintenanceRequest]:
    query = (
        db.query(models.MaintenanceRequest)
        .options(
            joinedload(models.MaintenanceRequest.equipment),
            joinedload(models.MaintenanceRequest.created_by_user),
            joinedload(models.MaintenanceRequest.assigned_to_user),
            selectinload(models.MaintenanceRequest.events).joinedload(models.MaintenanceEvent.user),
        )
        .order_by(models.MaintenanceRequest.reported_at.desc(), models.MaintenanceRequest.id.desc())
    )
    if status:
        query = query.filter(models.MaintenanceRequest.status == status)
    if service_mode:
        query = query.filter(models.MaintenanceRequest.service_mode == service_mode)
    if equipment_id is not None:
        query = query.filter(models.MaintenanceRequest.equipment_id == equipment_id)
    if priority:
        query = query.filter(models.MaintenanceRequest.priority == priority)
    return query.all()

def get_maintenance_request(db: Session, request_id: int) -> models.MaintenanceRequest | None:
    return (
        db.query(models.MaintenanceRequest)
        .options(
            joinedload(models.MaintenanceRequest.equipment),
            joinedload(models.MaintenanceRequest.created_by_user),
            joinedload(models.MaintenanceRequest.assigned_to_user),
            selectinload(models.MaintenanceRequest.events).joinedload(models.MaintenanceEvent.user),
        )
        .filter(models.MaintenanceRequest.id == request_id)
        .first()
    )

def create_maintenance_request(db: Session, data: dict[str, object]) -> models.MaintenanceRequest:
    equipment_id = int(data.get("equipment_id") or 0)
    equipment = get_maintenance_equipment(db, equipment_id, include_inactive=False)
    if equipment is None:
        raise MaintenanceValidationError("El equipo seleccionado no existe o esta inactivo.")
    created_by_user_id = int(data.get("created_by_user_id") or 0)
    if get_user(db, created_by_user_id) is None:
        raise MaintenanceValidationError("El usuario creador no existe.")
    assigned_to_user_id = int(data.get("assigned_to_user_id")) if data.get("assigned_to_user_id") is not None else None
    _validate_maintenance_assigned_user(db, assigned_to_user_id)
    service_mode = _validate_maintenance_service_mode(str(data.get("service_mode") or "internal"))
    item = models.MaintenanceRequest(
        equipment_id=equipment.id,
        created_by_user_id=created_by_user_id,
        assigned_to_user_id=assigned_to_user_id,
        title=_clean_maintenance_text(data.get("title") if isinstance(data.get("title"), str) else None, "El titulo", required=True, max_length=255),
        problem_description=_clean_maintenance_text(data.get("problem_description") if isinstance(data.get("problem_description"), str) else None, "La descripcion del problema", required=True),
        status=_validate_maintenance_request_status(str(data.get("status") or "open")),
        service_mode=service_mode,
        priority=_validate_maintenance_priority(data.get("priority") if isinstance(data.get("priority"), str) else None),
        target_date=data.get("target_date") if isinstance(data.get("target_date"), date) else None,
        external_vendor_name=_clean_external_vendor_name(service_mode, data.get("external_vendor_name") if isinstance(data.get("external_vendor_name"), str) else None),
        reported_at=datetime.now(timezone.utc),
        resolution_summary=None,
        closed_at=None,
    )
    db.add(item)
    db.flush()
    create_maintenance_event(
        db,
        equipment_id=equipment.id,
        request_id=item.id,
        event_type="request_created",
        detail=f"Solicitud #{item.id} creada: {item.title}. Prioridad {item.priority}.",
        user_id=created_by_user_id,
        commit=False,
    )
    db.commit()
    db.refresh(item)
    return get_maintenance_request(db, item.id) or item

def update_maintenance_request(db: Session, item: models.MaintenanceRequest, data: dict[str, object], *, user_id: int | None) -> models.MaintenanceRequest:
    equipment_id = int(data.get("equipment_id") or 0)
    equipment = get_maintenance_equipment(db, equipment_id, include_inactive=False)
    if equipment is None:
        raise MaintenanceValidationError("El equipo seleccionado no existe o esta inactivo.")
    assigned_to_user_id = int(data.get("assigned_to_user_id")) if data.get("assigned_to_user_id") is not None else None
    _validate_maintenance_assigned_user(db, assigned_to_user_id)
    service_mode = _validate_maintenance_service_mode(str(data.get("service_mode") or item.service_mode))
    before = {
        "priority": item.priority,
        "service_mode": item.service_mode,
        "assigned_to_user_id": item.assigned_to_user_id,
        "assigned_label": item.assigned_to_user.username if item.assigned_to_user else "Sin asignar",
        "target_date": item.target_date,
        "external_vendor_name": item.external_vendor_name,
        "title": item.title,
        "problem_description": item.problem_description,
    }
    item.equipment_id = equipment.id
    item.assigned_to_user_id = assigned_to_user_id
    item.title = _clean_maintenance_text(data.get("title") if isinstance(data.get("title"), str) else None, "El titulo", required=True, max_length=255)
    item.problem_description = _clean_maintenance_text(data.get("problem_description") if isinstance(data.get("problem_description"), str) else None, "La descripcion del problema", required=True)
    item.service_mode = service_mode
    item.priority = _validate_maintenance_priority(data.get("priority") if isinstance(data.get("priority"), str) else item.priority)
    item.target_date = data.get("target_date") if isinstance(data.get("target_date"), date) else None
    item.external_vendor_name = _clean_external_vendor_name(service_mode, data.get("external_vendor_name") if isinstance(data.get("external_vendor_name"), str) else None)
    detail = _maintenance_request_update_detail(before, item)
    create_maintenance_event(
        db,
        equipment_id=item.equipment_id,
        request_id=item.id,
        event_type="request_updated",
        detail=detail,
        user_id=user_id,
        commit=False,
    )
    db.commit()
    db.refresh(item)
    return get_maintenance_request(db, item.id) or item

def change_maintenance_request_status(
    db: Session,
    item: models.MaintenanceRequest,
    *,
    new_status: str,
    user_id: int | None,
    resolution_summary: str | None = None,
) -> models.MaintenanceRequest:
    new_status = _validate_maintenance_request_status(new_status)
    if item.status == new_status:
        raise MaintenanceValidationError("La solicitud ya tiene ese estado.")
    allowed_transitions = {
        "open": {"in_progress", "resolved", "cancelled"},
        "in_progress": {"resolved", "cancelled"},
        "resolved": set(),
        "cancelled": set(),
    }
    if new_status not in allowed_transitions.get(item.status, set()):
        raise MaintenanceValidationError("La transicion de estado no es valida para la solicitud actual.")

    clean_resolution = _clean_maintenance_text(resolution_summary, "El resumen de resolucion")
    previous_status = item.status
    item.status = new_status
    event_type = "status_changed"
    event_detail = f"Solicitud #{item.id} paso de {previous_status} a {new_status}."
    if new_status == "resolved":
        if not clean_resolution:
            raise MaintenanceValidationError("Debes indicar un resumen de resolucion para cerrar la solicitud.")
        item.resolution_summary = clean_resolution
        item.closed_at = datetime.now(timezone.utc)
        event_type = "request_resolved"
        event_detail = f"Solicitud #{item.id} resuelta: {clean_resolution}"
    elif new_status == "cancelled":
        item.resolution_summary = clean_resolution
        item.closed_at = datetime.now(timezone.utc)
        event_type = "request_cancelled"
        event_detail = f"Solicitud #{item.id} cancelada." if not clean_resolution else f"Solicitud #{item.id} cancelada: {clean_resolution}"
    else:
        item.closed_at = None
        item.resolution_summary = None

    create_maintenance_event(
        db,
        equipment_id=item.equipment_id,
        request_id=item.id,
        event_type=event_type,
        detail=event_detail,
        user_id=user_id,
        commit=False,
    )
    db.commit()
    db.refresh(item)
    return get_maintenance_request(db, item.id) or item

def maintenance_equipment_detail_context(db: Session, item: models.MaintenanceEquipment) -> dict[str, object]:
    requests = list(item.requests)
    events = list(item.events)
    plan_rows: list[dict[str, object]] = []
    request_rows = []
    open_count = 0
    external_open_count = 0
    overdue_count = 0
    for request in requests:
        due_state = _maintenance_due_state(request)
        if request.status in {"open", "in_progress"}:
            open_count += 1
            if request.service_mode == "external":
                external_open_count += 1
        if due_state["is_overdue"]:
            overdue_count += 1
        request_rows.append({"request": request, "event_count": len(request.events), "due_state": due_state})
    for plan in item.plans:
        due_state = _maintenance_plan_due_state(plan, item)
        plan_rows.append({"plan": plan, "due_state": due_state})
    plan_rows.sort(key=lambda row: (row["due_state"]["sort_value"], row["plan"].next_due_date or date.max, row["plan"].id))
    hourmeter_rows = list(item.hourmeter_readings)[:8]
    event_rows = [{"event": event, "event_label": MAINTENANCE_EVENT_LABELS.get(event.event_type, event.event_type)} for event in events]
    open_request_rows = [row for row in request_rows if row["request"].status in {"open", "in_progress"}][:5]
    active_plan_rows = [row for row in plan_rows if row["plan"].is_active]
    return {
        "request_rows": request_rows,
        "open_request_rows": open_request_rows,
        "event_rows": event_rows,
        "hourmeter_rows": hourmeter_rows,
        "plan_rows": active_plan_rows,
        "next_due_plan": active_plan_rows[0] if active_plan_rows else None,
        "summary": {
            "request_count": len(request_rows),
            "open_count": open_count,
            "external_open_count": external_open_count,
            "overdue_count": overdue_count,
            "resolved_count": len([row for row in request_rows if row["request"].status == "resolved"]),
            "last_reported_at": requests[0].reported_at if requests else None,
            "active_plan_count": len(active_plan_rows),
            "overdue_plan_count": len([row for row in active_plan_rows if row["due_state"]["is_overdue"]]),
            "upcoming_date_count": len([row for row in active_plan_rows if row["due_state"]["code"] in {"today", "upcoming_date"}]),
            "upcoming_hourmeter_count": len([row for row in active_plan_rows if row["due_state"]["code"] == "upcoming_hourmeter"]),
        },
    }

def maintenance_requests_index_context(
    db: Session,
    *,
    status_filter: str | None = None,
    service_mode_filter: str | None = None,
    equipment_id: int | None = None,
    priority_filter: str | None = None,
) -> dict[str, object]:
    all_items = list_maintenance_requests(db)
    items = [
        item
        for item in all_items
        if (not status_filter or item.status == status_filter)
        and (not service_mode_filter or item.service_mode == service_mode_filter)
        and (equipment_id is None or item.equipment_id == equipment_id)
        and (not priority_filter or item.priority == priority_filter)
    ]
    rows = []
    overdue_count = 0
    external_count = 0
    for item in items:
        due_state = _maintenance_due_state(item)
        if due_state["is_overdue"]:
            overdue_count += 1
        if item.service_mode == "external":
            external_count += 1
        rows.append({"request": item, "event_count": len(item.events), "is_closed": item.status in {"resolved", "cancelled"}, "due_state": due_state})
    priority_weight = {"urgent": 0, "high": 1, "medium": 2, "low": 3}
    rows.sort(key=lambda row: (0 if row["due_state"]["is_overdue"] else 1, priority_weight.get(row["request"].priority, 9), row["request"].target_date or date.max, -row["request"].id))
    return {
        "rows": rows,
        "summary": {
            "total": len(items),
            "open_count": len([item for item in items if item.status == "open"]),
            "in_progress_count": len([item for item in items if item.status == "in_progress"]),
            "resolved_count": len([item for item in items if item.status == "resolved"]),
            "overdue_count": overdue_count,
            "external_count": external_count,
        },
    }

def maintenance_request_detail_context(db: Session, item: models.MaintenanceRequest) -> dict[str, object]:
    events = list(item.events)
    allowed_next_statuses = {
        "open": ["in_progress", "resolved", "cancelled"],
        "in_progress": ["resolved", "cancelled"],
        "resolved": [],
        "cancelled": [],
    }.get(item.status, [])
    due_state = _maintenance_due_state(item)
    return {
        "event_rows": [{"event": event, "event_label": MAINTENANCE_EVENT_LABELS.get(event.event_type, event.event_type)} for event in events],
        "allowed_next_statuses": allowed_next_statuses,
        "due_state": due_state,
        "summary": {"event_count": len(events), "is_closed": item.status in {"resolved", "cancelled"}},
    }

def maintenance_preventive_index_context(db: Session) -> dict[str, object]:
    plan_rows = []
    for plan in list_maintenance_plans(db, only_active=True):
        due_state = _maintenance_plan_due_state(plan)
        plan_rows.append({"plan": plan, "equipment": plan.equipment, "due_state": due_state})
    plan_rows.sort(key=lambda row: (row["due_state"]["sort_value"], row["plan"].next_due_date or date.max, row["equipment"].name.lower(), row["plan"].id))
    return {
        "rows": plan_rows,
        "summary": {
            "total": len(plan_rows),
            "overdue_count": len([row for row in plan_rows if row["due_state"]["is_overdue"]]),
            "date_count": len([row for row in plan_rows if row["plan"].plan_type == "date"]),
            "hourmeter_count": len([row for row in plan_rows if row["plan"].plan_type == "hourmeter"]),
            "upcoming_date_count": len([row for row in plan_rows if row["due_state"]["code"] in {"today", "upcoming_date"}]),
            "upcoming_hourmeter_count": len([row for row in plan_rows if row["due_state"]["code"] == "upcoming_hourmeter"]),
        },
    }

__all__ = [
    "MAINTENANCE_REQUEST_STATUSES",
    "MAINTENANCE_SERVICE_MODES",
    "MAINTENANCE_PRIORITIES",
    "MAINTENANCE_ASSET_TYPES",
    "MAINTENANCE_STRATEGIES",
    "MAINTENANCE_PLAN_TYPES",
    "MAINTENANCE_EVENT_LABELS",
    "MaintenanceValidationError",
    "list_maintenance_equipment",
    "active_maintenance_equipment",
    "get_maintenance_equipment",
    "create_maintenance_event",
    "list_maintenance_hourmeter_readings",
    "create_maintenance_equipment",
    "update_maintenance_equipment",
    "toggle_maintenance_equipment",
    "create_maintenance_hourmeter_reading",
    "list_maintenance_plans",
    "get_maintenance_plan",
    "create_maintenance_plan",
    "update_maintenance_plan",
    "execute_maintenance_plan",
    "list_maintenance_requests",
    "get_maintenance_request",
    "create_maintenance_request",
    "update_maintenance_request",
    "change_maintenance_request_status",
    "maintenance_equipment_detail_context",
    "maintenance_requests_index_context",
    "maintenance_request_detail_context",
    "maintenance_preventive_index_context",
]
