from __future__ import annotations

from types import SimpleNamespace

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import HTMLResponse
from sqlalchemy.orm import Session

from app import crud
from app.auth import create_audit_log, flash, require_permission
from app.db import get_db
from app.routers.web_shared import date_or_none, decimal_or_none, go, int_or_none, render


router = APIRouter()


@router.get("/maintenance/equipment", response_class=HTMLResponse)
def maintenance_equipment_list(request: Request, db: Session = Depends(get_db)):
    user = require_permission(request, db, "maintenance.manage")
    return render(request, db, "maintenance/equipment_list.html", user=user, items=crud.list_maintenance_equipment(db))


@router.get("/maintenance/equipment/new", response_class=HTMLResponse)
def maintenance_equipment_new(request: Request, db: Session = Depends(get_db)):
    user = require_permission(request, db, "maintenance.manage")
    return render(request, db, "maintenance/equipment_form.html", user=user, item=None, asset_types=crud.MAINTENANCE_ASSET_TYPES, maintenance_strategies=crud.MAINTENANCE_STRATEGIES)


@router.post("/maintenance/equipment/new")
def maintenance_equipment_create(
    request: Request,
    code: str | None = Form(None),
    name: str = Form(...),
    category: str | None = Form(None),
    location: str | None = Form(None),
    brand: str | None = Form(None),
    model: str | None = Form(None),
    serial_no: str | None = Form(None),
    asset_type: str = Form("equipment"),
    maintenance_strategy: str = Form("date"),
    uses_hourmeter: str | None = Form(None),
    notes: str | None = Form(None),
    db: Session = Depends(get_db),
):
    user = require_permission(request, db, "maintenance.manage")
    form_item = SimpleNamespace(code=code or "", name=name or "", category=category or "", location=location or "", brand=brand or "", model=model or "", serial_no=serial_no or "", asset_type=asset_type or "equipment", maintenance_strategy=maintenance_strategy or "date", uses_hourmeter=bool(uses_hourmeter), current_hourmeter=None, notes=notes or "", is_active=True)
    try:
        item = crud.create_maintenance_equipment(db, {
            "code": code,
            "name": name,
            "category": category,
            "location": location,
            "brand": brand,
            "model": model,
            "serial_no": serial_no,
            "asset_type": asset_type,
            "maintenance_strategy": maintenance_strategy,
            "uses_hourmeter": uses_hourmeter,
            "notes": notes,
            "is_active": True,
        })
    except crud.MaintenanceValidationError as exc:
        flash(request, str(exc), "error")
        return render(request, db, "maintenance/equipment_form.html", user=user, item=form_item, asset_types=crud.MAINTENANCE_ASSET_TYPES, maintenance_strategies=crud.MAINTENANCE_STRATEGIES)
    crud.create_maintenance_event(db, equipment_id=item.id, event_type="equipment_created", detail=f"Activo creado: {item.name}.", user_id=user.id)
    create_audit_log(db, request, user, "create", "maintenance_equipment", item.id, item.name)
    flash(request, "Activo registrado.", "success")
    return go(f"/maintenance/equipment/{item.id}")


@router.get("/maintenance/equipment/{equipment_id}", response_class=HTMLResponse)
def maintenance_equipment_detail(request: Request, equipment_id: int, db: Session = Depends(get_db)):
    user = require_permission(request, db, "maintenance.manage")
    item = crud.get_maintenance_equipment(db, equipment_id)
    if item is None:
        flash(request, "Activo no encontrado.", "error")
        return go("/maintenance/equipment")
    return render(request, db, "maintenance/equipment_detail.html", user=user, item=item, **crud.maintenance_equipment_detail_context(db, item))


@router.get("/maintenance/equipment/{equipment_id}/edit", response_class=HTMLResponse)
def maintenance_equipment_edit(request: Request, equipment_id: int, db: Session = Depends(get_db)):
    user = require_permission(request, db, "maintenance.manage")
    item = crud.get_maintenance_equipment(db, equipment_id)
    if item is None:
        flash(request, "Activo no encontrado.", "error")
        return go("/maintenance/equipment")
    return render(request, db, "maintenance/equipment_form.html", user=user, item=item, asset_types=crud.MAINTENANCE_ASSET_TYPES, maintenance_strategies=crud.MAINTENANCE_STRATEGIES)


@router.post("/maintenance/equipment/{equipment_id}/edit")
def maintenance_equipment_update(
    request: Request,
    equipment_id: int,
    code: str | None = Form(None),
    name: str = Form(...),
    category: str | None = Form(None),
    location: str | None = Form(None),
    brand: str | None = Form(None),
    model: str | None = Form(None),
    serial_no: str | None = Form(None),
    asset_type: str = Form("equipment"),
    maintenance_strategy: str = Form("date"),
    uses_hourmeter: str | None = Form(None),
    notes: str | None = Form(None),
    db: Session = Depends(get_db),
):
    user = require_permission(request, db, "maintenance.manage")
    item = crud.get_maintenance_equipment(db, equipment_id)
    if item is None:
        flash(request, "Activo no encontrado.", "error")
        return go("/maintenance/equipment")
    form_item = SimpleNamespace(id=equipment_id, code=code or "", name=name or "", category=category or "", location=location or "", brand=brand or "", model=model or "", serial_no=serial_no or "", asset_type=asset_type or item.asset_type, maintenance_strategy=maintenance_strategy or item.maintenance_strategy, uses_hourmeter=bool(uses_hourmeter), current_hourmeter=item.current_hourmeter, notes=notes or "", is_active=item.is_active)
    try:
        crud.update_maintenance_equipment(db, item, {
            "code": code,
            "name": name,
            "category": category,
            "location": location,
            "brand": brand,
            "model": model,
            "serial_no": serial_no,
            "asset_type": asset_type,
            "maintenance_strategy": maintenance_strategy,
            "uses_hourmeter": uses_hourmeter,
            "notes": notes,
        })
    except crud.MaintenanceValidationError as exc:
        flash(request, str(exc), "error")
        return render(request, db, "maintenance/equipment_form.html", user=user, item=form_item, asset_types=crud.MAINTENANCE_ASSET_TYPES, maintenance_strategies=crud.MAINTENANCE_STRATEGIES)
    crud.create_maintenance_event(db, equipment_id=item.id, event_type="equipment_updated", detail=f"Activo actualizado: {item.name}.", user_id=user.id)
    create_audit_log(db, request, user, "update", "maintenance_equipment", item.id, item.name)
    flash(request, "Activo actualizado.", "success")
    return go(f"/maintenance/equipment/{item.id}")


@router.post("/maintenance/equipment/{equipment_id}/toggle")
def maintenance_equipment_toggle(request: Request, equipment_id: int, db: Session = Depends(get_db)):
    user = require_permission(request, db, "maintenance.manage")
    item = crud.get_maintenance_equipment(db, equipment_id)
    if item is None:
        flash(request, "Activo no encontrado.", "error")
        return go("/maintenance/equipment")
    try:
        crud.toggle_maintenance_equipment(db, item)
    except crud.MaintenanceValidationError as exc:
        flash(request, str(exc), "error")
        return go(f"/maintenance/equipment/{equipment_id}")
    crud.create_maintenance_event(db, equipment_id=item.id, event_type="equipment_toggled", detail=f"Equipo {'activo' if item.is_active else 'inactivo'}.", user_id=user.id)
    create_audit_log(db, request, user, "toggle", "maintenance_equipment", item.id, f"Activo={item.is_active}")
    flash(request, "Estado del activo actualizado.", "success")
    return go(f"/maintenance/equipment/{item.id}")


@router.get("/maintenance/equipment/{equipment_id}/hourmeter", response_class=HTMLResponse)
def maintenance_hourmeter_new(request: Request, equipment_id: int, db: Session = Depends(get_db)):
    user = require_permission(request, db, "maintenance.manage")
    item = crud.get_maintenance_equipment(db, equipment_id)
    if item is None:
        flash(request, "Activo no encontrado.", "error")
        return go("/maintenance/equipment")
    return render(request, db, "maintenance/hourmeter_form.html", user=user, item=item, form_item=None)


@router.post("/maintenance/equipment/{equipment_id}/hourmeter")
def maintenance_hourmeter_create(
    request: Request,
    equipment_id: int,
    reading_value: str = Form(...),
    note: str | None = Form(None),
    db: Session = Depends(get_db),
):
    user = require_permission(request, db, "maintenance.manage")
    item = crud.get_maintenance_equipment(db, equipment_id)
    if item is None:
        flash(request, "Activo no encontrado.", "error")
        return go("/maintenance/equipment")
    form_item = SimpleNamespace(reading_value=reading_value or "", note=note or "")
    try:
        reading = crud.create_maintenance_hourmeter_reading(db, item, reading_value=decimal_or_none(reading_value), note=note, recorded_at=None, user_id=user.id)
    except crud.MaintenanceValidationError as exc:
        flash(request, str(exc), "error")
        return render(request, db, "maintenance/hourmeter_form.html", user=user, item=item, form_item=form_item)
    create_audit_log(db, request, user, "create", "maintenance_hourmeter_reading", reading.id, str(reading.reading_value))
    flash(request, "Lectura de horometro registrada.", "success")
    return go(f"/maintenance/equipment/{equipment_id}")


@router.get("/maintenance/equipment/{equipment_id}/plans/new", response_class=HTMLResponse)
def maintenance_plan_new(request: Request, equipment_id: int, db: Session = Depends(get_db)):
    user = require_permission(request, db, "maintenance.manage")
    item = crud.get_maintenance_equipment(db, equipment_id)
    if item is None:
        flash(request, "Activo no encontrado.", "error")
        return go("/maintenance/equipment")
    return render(request, db, "maintenance/plan_form.html", user=user, item=item, plan=None, form_item=None, plan_types=crud.MAINTENANCE_PLAN_TYPES)


@router.post("/maintenance/equipment/{equipment_id}/plans/new")
def maintenance_plan_create(
    request: Request,
    equipment_id: int,
    name: str = Form(...),
    plan_type: str = Form("date"),
    interval_days: str | None = Form(None),
    interval_hours: str | None = Form(None),
    last_service_date: str | None = Form(None),
    last_service_hourmeter: str | None = Form(None),
    notes: str | None = Form(None),
    is_active: str | None = Form(None),
    db: Session = Depends(get_db),
):
    user = require_permission(request, db, "maintenance.manage")
    item = crud.get_maintenance_equipment(db, equipment_id)
    if item is None:
        flash(request, "Activo no encontrado.", "error")
        return go("/maintenance/equipment")
    form_item = SimpleNamespace(name=name or "", plan_type=plan_type or "date", interval_days=interval_days or "", interval_hours=interval_hours or "", last_service_date=last_service_date or "", last_service_hourmeter=last_service_hourmeter or "", notes=notes or "", is_active=(is_active is not None))
    try:
        plan = crud.create_maintenance_plan(db, item, {"name": name, "plan_type": plan_type, "interval_days": int_or_none(interval_days), "interval_hours": decimal_or_none(interval_hours), "last_service_date": date_or_none(last_service_date), "last_service_hourmeter": decimal_or_none(last_service_hourmeter), "notes": notes, "is_active": is_active is not None}, user_id=user.id)
    except crud.MaintenanceValidationError as exc:
        flash(request, str(exc), "error")
        return render(request, db, "maintenance/plan_form.html", user=user, item=item, plan=None, form_item=form_item, plan_types=crud.MAINTENANCE_PLAN_TYPES)
    create_audit_log(db, request, user, "create", "maintenance_plan", plan.id, plan.name)
    flash(request, "Plan preventivo creado.", "success")
    return go(f"/maintenance/equipment/{equipment_id}")


@router.get("/maintenance/plans/{plan_id}/edit", response_class=HTMLResponse)
def maintenance_plan_edit(request: Request, plan_id: int, db: Session = Depends(get_db)):
    user = require_permission(request, db, "maintenance.manage")
    plan = crud.get_maintenance_plan(db, plan_id)
    if plan is None:
        flash(request, "Plan preventivo no encontrado.", "error")
        return go("/maintenance/preventive")
    item = crud.get_maintenance_equipment(db, plan.equipment_id)
    if item is None:
        flash(request, "Activo no encontrado.", "error")
        return go("/maintenance/equipment")
    return render(request, db, "maintenance/plan_form.html", user=user, item=item, plan=plan, form_item=plan, plan_types=crud.MAINTENANCE_PLAN_TYPES)


@router.post("/maintenance/plans/{plan_id}/edit")
def maintenance_plan_update(
    request: Request,
    plan_id: int,
    name: str = Form(...),
    plan_type: str = Form("date"),
    interval_days: str | None = Form(None),
    interval_hours: str | None = Form(None),
    last_service_date: str | None = Form(None),
    last_service_hourmeter: str | None = Form(None),
    notes: str | None = Form(None),
    is_active: str | None = Form(None),
    db: Session = Depends(get_db),
):
    user = require_permission(request, db, "maintenance.manage")
    plan = crud.get_maintenance_plan(db, plan_id)
    if plan is None:
        flash(request, "Plan preventivo no encontrado.", "error")
        return go("/maintenance/preventive")
    item = crud.get_maintenance_equipment(db, plan.equipment_id)
    if item is None:
        flash(request, "Activo no encontrado.", "error")
        return go("/maintenance/equipment")
    form_item = SimpleNamespace(id=plan_id, name=name or "", plan_type=plan_type or "date", interval_days=interval_days or "", interval_hours=interval_hours or "", last_service_date=last_service_date or "", last_service_hourmeter=last_service_hourmeter or "", notes=notes or "", is_active=(is_active is not None))
    try:
        updated = crud.update_maintenance_plan(db, plan, {"name": name, "plan_type": plan_type, "interval_days": int_or_none(interval_days), "interval_hours": decimal_or_none(interval_hours), "last_service_date": date_or_none(last_service_date), "last_service_hourmeter": decimal_or_none(last_service_hourmeter), "notes": notes, "is_active": is_active is not None}, user_id=user.id)
    except crud.MaintenanceValidationError as exc:
        flash(request, str(exc), "error")
        return render(request, db, "maintenance/plan_form.html", user=user, item=item, plan=plan, form_item=form_item, plan_types=crud.MAINTENANCE_PLAN_TYPES)
    create_audit_log(db, request, user, "update", "maintenance_plan", updated.id, updated.name)
    flash(request, "Plan preventivo actualizado.", "success")
    return go(f"/maintenance/equipment/{item.id}")


@router.post("/maintenance/plans/{plan_id}/execute")
def maintenance_plan_execute(
    request: Request,
    plan_id: int,
    return_to: str | None = Form(None),
    db: Session = Depends(get_db),
):
    user = require_permission(request, db, "maintenance.manage")
    plan = crud.get_maintenance_plan(db, plan_id)
    if plan is None:
        flash(request, "Plan preventivo no encontrado.", "error")
        return go("/maintenance/preventive")
    try:
        updated = crud.execute_maintenance_plan(db, plan, user_id=user.id)
    except crud.MaintenanceValidationError as exc:
        flash(request, str(exc), "error")
        return go(return_to or "/maintenance/preventive")
    create_audit_log(db, request, user, "execute", "maintenance_plan", updated.id, updated.name)
    flash(request, "Plan preventivo ejecutado.", "success")
    return go(return_to or f"/maintenance/equipment/{updated.equipment_id}")


@router.get("/maintenance/preventive", response_class=HTMLResponse)
def maintenance_preventive_list(request: Request, db: Session = Depends(get_db)):
    user = require_permission(request, db, "maintenance.manage")
    return render(request, db, "maintenance/preventive_list.html", user=user, **crud.maintenance_preventive_index_context(db))


@router.get("/maintenance/requests", response_class=HTMLResponse)
def maintenance_request_list(request: Request, db: Session = Depends(get_db)):
    user = require_permission(request, db, "maintenance.manage")
    status_filter = request.query_params.get("status") or None
    service_mode_filter = request.query_params.get("service_mode") or None
    priority_filter = request.query_params.get("priority") or None
    equipment_id = int_or_none(request.query_params.get("equipment_id"))
    if status_filter and status_filter not in crud.MAINTENANCE_REQUEST_STATUSES:
        status_filter = None
    if service_mode_filter and service_mode_filter not in crud.MAINTENANCE_SERVICE_MODES:
        service_mode_filter = None
    if priority_filter and priority_filter not in crud.MAINTENANCE_PRIORITIES:
        priority_filter = None
    return render(
        request,
        db,
        "maintenance/request_list.html",
        user=user,
        items=crud.active_maintenance_equipment(db),
        selected_status=status_filter,
        selected_service_mode=service_mode_filter,
        selected_priority=priority_filter,
        selected_equipment_id=equipment_id,
        request_statuses=crud.MAINTENANCE_REQUEST_STATUSES,
        service_modes=crud.MAINTENANCE_SERVICE_MODES,
        priorities=crud.MAINTENANCE_PRIORITIES,
        **crud.maintenance_requests_index_context(db, status_filter=status_filter, service_mode_filter=service_mode_filter, equipment_id=equipment_id, priority_filter=priority_filter),
    )


@router.get("/maintenance/requests/new", response_class=HTMLResponse)
def maintenance_request_new(request: Request, db: Session = Depends(get_db), equipment_id: int | None = None):
    user = require_permission(request, db, "maintenance.manage")
    return render(
        request,
        db,
        "maintenance/request_form.html",
        user=user,
        item=None,
        selected_equipment_id=equipment_id,
        equipment_options=crud.active_maintenance_equipment(db),
        service_modes=crud.MAINTENANCE_SERVICE_MODES,
        priorities=crud.MAINTENANCE_PRIORITIES,
        user_options=crud.active_users(db),
    )


@router.post("/maintenance/requests/new")
def maintenance_request_create(
    request: Request,
    equipment_id: str = Form(...),
    title: str = Form(...),
    problem_description: str = Form(...),
    service_mode: str = Form(...),
    priority: str = Form("medium"),
    assigned_to_user_id: str | None = Form(None),
    target_date: str | None = Form(None),
    external_vendor_name: str | None = Form(None),
    db: Session = Depends(get_db),
):
    user = require_permission(request, db, "maintenance.manage")
    equipment_value = int_or_none(equipment_id)
    assigned_user_value = int_or_none(assigned_to_user_id)
    target_date_value = date_or_none(target_date)
    form_item = SimpleNamespace(equipment_id=equipment_value, title=title or "", problem_description=problem_description or "", service_mode=service_mode or "internal", priority=priority or "medium", assigned_to_user_id=assigned_user_value, target_date=target_date_value, external_vendor_name=external_vendor_name or "")
    if equipment_value is None:
        flash(request, "Debes seleccionar un equipo valido.", "error")
        return render(request, db, "maintenance/request_form.html", user=user, item=form_item, selected_equipment_id=None, equipment_options=crud.active_maintenance_equipment(db), service_modes=crud.MAINTENANCE_SERVICE_MODES, priorities=crud.MAINTENANCE_PRIORITIES, user_options=crud.active_users(db))
    try:
        item = crud.create_maintenance_request(db, {
            "equipment_id": equipment_value,
            "created_by_user_id": user.id,
            "assigned_to_user_id": assigned_user_value,
            "title": title,
            "problem_description": problem_description,
            "status": "open",
            "service_mode": service_mode,
            "priority": priority,
            "target_date": target_date_value,
            "external_vendor_name": external_vendor_name,
        })
    except crud.MaintenanceValidationError as exc:
        flash(request, str(exc), "error")
        return render(request, db, "maintenance/request_form.html", user=user, item=form_item, selected_equipment_id=equipment_value, equipment_options=crud.active_maintenance_equipment(db), service_modes=crud.MAINTENANCE_SERVICE_MODES, priorities=crud.MAINTENANCE_PRIORITIES, user_options=crud.active_users(db))
    create_audit_log(db, request, user, "create", "maintenance_request", item.id, item.title)
    flash(request, "Solicitud de mantenimiento creada.", "success")
    return go(f"/maintenance/requests/{item.id}")


@router.get("/maintenance/requests/{request_id}", response_class=HTMLResponse)
def maintenance_request_detail(request: Request, request_id: int, db: Session = Depends(get_db)):
    user = require_permission(request, db, "maintenance.manage")
    item = crud.get_maintenance_request(db, request_id)
    if item is None:
        flash(request, "Solicitud no encontrada.", "error")
        return go("/maintenance/requests")
    return render(request, db, "maintenance/request_detail.html", user=user, item=item, **crud.maintenance_request_detail_context(db, item))


@router.get("/maintenance/requests/{request_id}/edit", response_class=HTMLResponse)
def maintenance_request_edit(request: Request, request_id: int, db: Session = Depends(get_db)):
    user = require_permission(request, db, "maintenance.manage")
    item = crud.get_maintenance_request(db, request_id)
    if item is None:
        flash(request, "Solicitud no encontrada.", "error")
        return go("/maintenance/requests")
    return render(
        request,
        db,
        "maintenance/request_form.html",
        user=user,
        item=item,
        selected_equipment_id=item.equipment_id,
        equipment_options=crud.active_maintenance_equipment(db),
        service_modes=crud.MAINTENANCE_SERVICE_MODES,
        priorities=crud.MAINTENANCE_PRIORITIES,
        user_options=crud.active_users(db),
    )


@router.post("/maintenance/requests/{request_id}/edit")
def maintenance_request_update(
    request: Request,
    request_id: int,
    equipment_id: str = Form(...),
    title: str = Form(...),
    problem_description: str = Form(...),
    service_mode: str = Form(...),
    priority: str = Form("medium"),
    assigned_to_user_id: str | None = Form(None),
    target_date: str | None = Form(None),
    external_vendor_name: str | None = Form(None),
    db: Session = Depends(get_db),
):
    user = require_permission(request, db, "maintenance.manage")
    item = crud.get_maintenance_request(db, request_id)
    if item is None:
        flash(request, "Solicitud no encontrada.", "error")
        return go("/maintenance/requests")
    equipment_value = int_or_none(equipment_id)
    assigned_user_value = int_or_none(assigned_to_user_id)
    target_date_value = date_or_none(target_date)
    form_item = SimpleNamespace(id=request_id, equipment_id=equipment_value, title=title or "", problem_description=problem_description or "", service_mode=service_mode or "internal", priority=priority or "medium", assigned_to_user_id=assigned_user_value, target_date=target_date_value, external_vendor_name=external_vendor_name or "", created_by_user=item.created_by_user, status=item.status, closed_at=item.closed_at, resolution_summary=item.resolution_summary)
    if equipment_value is None:
        flash(request, "Debes seleccionar un equipo valido.", "error")
        return render(request, db, "maintenance/request_form.html", user=user, item=form_item, selected_equipment_id=None, equipment_options=crud.active_maintenance_equipment(db), service_modes=crud.MAINTENANCE_SERVICE_MODES, priorities=crud.MAINTENANCE_PRIORITIES, user_options=crud.active_users(db))
    try:
        updated = crud.update_maintenance_request(db, item, {
            "equipment_id": equipment_value,
            "assigned_to_user_id": assigned_user_value,
            "title": title,
            "problem_description": problem_description,
            "service_mode": service_mode,
            "priority": priority,
            "target_date": target_date_value,
            "external_vendor_name": external_vendor_name,
        }, user_id=user.id)
    except crud.MaintenanceValidationError as exc:
        flash(request, str(exc), "error")
        return render(request, db, "maintenance/request_form.html", user=user, item=form_item, selected_equipment_id=equipment_value, equipment_options=crud.active_maintenance_equipment(db), service_modes=crud.MAINTENANCE_SERVICE_MODES, priorities=crud.MAINTENANCE_PRIORITIES, user_options=crud.active_users(db))
    create_audit_log(db, request, user, "update", "maintenance_request", updated.id, updated.title)
    flash(request, "Solicitud de mantenimiento actualizada.", "success")
    return go(f"/maintenance/requests/{updated.id}")


@router.post("/maintenance/requests/{request_id}/status")
def maintenance_request_status_update(
    request: Request,
    request_id: int,
    status: str = Form(...),
    resolution_summary: str | None = Form(None),
    db: Session = Depends(get_db),
):
    user = require_permission(request, db, "maintenance.manage")
    item = crud.get_maintenance_request(db, request_id)
    if item is None:
        flash(request, "Solicitud no encontrada.", "error")
        return go("/maintenance/requests")
    try:
        updated = crud.change_maintenance_request_status(db, item, new_status=status, user_id=user.id, resolution_summary=resolution_summary)
    except crud.MaintenanceValidationError as exc:
        flash(request, str(exc), "error")
        return go(f"/maintenance/requests/{request_id}")
    create_audit_log(db, request, user, "update", "maintenance_request_status", updated.id, f"Estado={updated.status}")
    flash(request, "Estado de solicitud actualizado.", "success")
    return go(f"/maintenance/requests/{updated.id}")
