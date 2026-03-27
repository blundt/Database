from __future__ import annotations

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import HTMLResponse
from sqlalchemy.orm import Session

from app import crud
from app.auth import create_audit_log, flash, require_permission
from app.db import get_db
from app.routers.web_shared import go, parse_non_negative_int, parse_positive_decimal, render, text_or_none


router = APIRouter()


@router.get("/inventory", response_class=HTMLResponse)
def inventory_list(request: Request, db: Session = Depends(get_db)):
    user = require_permission(request, db, "materials.manage")
    return render(request, db, "inventory/list.html", user=user, **crud.inventory_index_context(db))


@router.get("/inventory/reorder", response_class=HTMLResponse)
def inventory_reorder(request: Request, db: Session = Depends(get_db)):
    user = require_permission(request, db, "materials.manage")
    show_all = request.query_params.get("show") == "all"
    return render(request, db, "inventory/reorder.html", user=user, **crud.inventory_reorder_context(db, show_all=show_all))


@router.get("/inventory/{material_id}", response_class=HTMLResponse)
def inventory_detail(request: Request, material_id: int, db: Session = Depends(get_db)):
    user = require_permission(request, db, "materials.manage")
    item = crud.get_inventory_material(db, material_id)
    if item is None:
        flash(request, "Material de inventario no encontrado o no activo.", "error")
        return go("/inventory")
    return render(request, db, "inventory/detail.html", user=user, item=item, projects=crud.active_projects(db), **crud.inventory_detail_context(db, item))


@router.post("/inventory/reorder/{material_id}/purchase-draft")
def inventory_reorder_purchase_draft(request: Request, material_id: int, suggested_qty: str = Form(...), db: Session = Depends(get_db)):
    user = require_permission(request, db, "purchases.manage")
    item = crud.get_inventory_material(db, material_id)
    if item is None:
        flash(request, "Material de inventario no encontrado o no activo.", "error")
        return go("/inventory/reorder")
    try:
        purchase = crud.create_reorder_purchase_draft(db, item, parse_positive_decimal(suggested_qty, "La sugerencia de compra"), user.id)
    except (ValueError, crud.InventoryValidationError) as exc:
        flash(request, str(exc), "error")
        return go("/inventory/reorder")
    create_audit_log(db, request, user, "create", "purchase_request", purchase.id, f"Reposicion desde inventario para material {item.id}")
    flash(request, "Borrador de compra creado desde reposicion.", "success")
    return go(f"/purchases/{purchase.id}")


@router.post("/inventory/{material_id}/movements/in")
def inventory_move_in(request: Request, material_id: int, qty: str = Form(...), reference_note: str | None = Form(None), db: Session = Depends(get_db)):
    user = require_permission(request, db, "materials.manage")
    item = crud.get_inventory_material(db, material_id)
    if item is None:
        flash(request, "Material de inventario no encontrado o no activo.", "error")
        return go("/inventory")
    try:
        movement = crud.create_inventory_movement(db, item, "in_manual", parse_positive_decimal(qty, "La cantidad"), reference_note=text_or_none(reference_note), created_by_user_id=user.id)
    except (ValueError, crud.InventoryValidationError) as exc:
        flash(request, str(exc), "error")
        return go(f"/inventory/{material_id}")
    create_audit_log(db, request, user, "create", "inventory_movement", movement.id, f"{item.name} in_manual {movement.qty}")
    flash(request, "Entrada manual registrada.", "success")
    return go(f"/inventory/{material_id}")


@router.post("/inventory/{material_id}/movements/out")
def inventory_move_out(request: Request, material_id: int, qty: str = Form(...), reference_note: str | None = Form(None), db: Session = Depends(get_db)):
    user = require_permission(request, db, "materials.manage")
    item = crud.get_inventory_material(db, material_id)
    if item is None:
        flash(request, "Material de inventario no encontrado o no activo.", "error")
        return go("/inventory")
    try:
        movement = crud.create_inventory_movement(db, item, "out_manual", parse_positive_decimal(qty, "La cantidad"), reference_note=text_or_none(reference_note), created_by_user_id=user.id)
    except (ValueError, crud.InventoryValidationError) as exc:
        flash(request, str(exc), "error")
        return go(f"/inventory/{material_id}")
    create_audit_log(db, request, user, "create", "inventory_movement", movement.id, f"{item.name} out_manual {movement.qty}")
    flash(request, "Salida manual registrada.", "success")
    return go(f"/inventory/{material_id}")


@router.post("/inventory/{material_id}/movements/adjust")
def inventory_adjust(request: Request, material_id: int, adjustment_type: str = Form(...), qty: str = Form(...), reference_note: str | None = Form(None), db: Session = Depends(get_db)):
    user = require_permission(request, db, "materials.manage")
    item = crud.get_inventory_material(db, material_id)
    if item is None:
        flash(request, "Material de inventario no encontrado o no activo.", "error")
        return go("/inventory")
    if adjustment_type not in {"adjustment_plus", "adjustment_minus"}:
        flash(request, "El ajuste de inventario no es valido.", "error")
        return go(f"/inventory/{material_id}")
    try:
        movement = crud.create_inventory_movement(db, item, adjustment_type, parse_positive_decimal(qty, "La cantidad"), reference_note=text_or_none(reference_note), created_by_user_id=user.id)
    except (ValueError, crud.InventoryValidationError) as exc:
        flash(request, str(exc), "error")
        return go(f"/inventory/{material_id}")
    create_audit_log(db, request, user, "create", "inventory_movement", movement.id, f"{item.name} {adjustment_type} {movement.qty}")
    flash(request, "Ajuste registrado.", "success")
    return go(f"/inventory/{material_id}")


@router.post("/inventory/{material_id}/movements/issue")
def inventory_operational_issue(request: Request, material_id: int, movement_type: str = Form(...), qty: str = Form(...), reference_note: str | None = Form(None), project_id: str | None = Form(None), db: Session = Depends(get_db)):
    user = require_permission(request, db, "materials.manage")
    item = crud.get_inventory_material(db, material_id)
    if item is None:
        flash(request, "Material de inventario no encontrado o no activo.", "error")
        return go("/inventory")
    try:
        project_value = parse_non_negative_int(project_id, "El proyecto", allow_blank=True, minimum=1)
        movement = crud.create_inventory_operational_issue(
            db,
            item,
            movement_type,
            parse_positive_decimal(qty, "La cantidad"),
            project_id=project_value,
            reference_note=text_or_none(reference_note),
            created_by_user_id=user.id,
        )
    except (ValueError, crud.InventoryValidationError) as exc:
        flash(request, str(exc), "error")
        return go(f"/inventory/{material_id}")
    create_audit_log(db, request, user, "create", "inventory_movement", movement.id, f"{item.name} {movement_type} {movement.qty}")
    flash(request, "Salida operativa registrada.", "success")
    return go(f"/inventory/{material_id}")
