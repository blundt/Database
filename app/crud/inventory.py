from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal

from sqlalchemy.orm import Session, joinedload

from app import models

from .core import get_project
from .finance_purchases import add_purchase_request_item, create_purchase_request, get_purchase_request
from .shared import ZERO, decimalize


INVENTORY_MOVEMENT_TYPES = ["in_manual", "out_manual", "adjustment_plus", "adjustment_minus", "purchase_receipt", "project_issue", "internal_issue", "loss"]

INVENTORY_MOVEMENT_LABELS = {
    "in_manual": "Entrada manual",
    "out_manual": "Salida manual",
    "adjustment_plus": "Ajuste positivo",
    "adjustment_minus": "Ajuste negativo",
    "purchase_receipt": "Recepcion de compra",
    "project_issue": "Salida a proyecto",
    "internal_issue": "Salida interna",
    "loss": "Merma / perdida",
}

INVENTORY_MOVEMENT_SIGNS = {
    "in_manual": Decimal("1.00"),
    "out_manual": Decimal("-1.00"),
    "adjustment_plus": Decimal("1.00"),
    "adjustment_minus": Decimal("-1.00"),
    "purchase_receipt": Decimal("1.00"),
    "project_issue": Decimal("-1.00"),
    "internal_issue": Decimal("-1.00"),
    "loss": Decimal("-1.00"),
}

class InventoryValidationError(ValueError):
    pass

def normalize_material_inventory_settings(is_stock_item: bool, min_stock: Decimal | float | int | str | None, reorder_point: Decimal | float | int | str | None) -> dict[str, object]:
    stock_enabled = bool(is_stock_item)
    min_value = decimalize(min_stock)
    reorder_value = decimalize(reorder_point)
    if min_value < ZERO:
        raise InventoryValidationError("El stock minimo no puede ser negativo.")
    if reorder_value < ZERO:
        raise InventoryValidationError("El punto de pedido no puede ser negativo.")
    if reorder_value < min_value:
        raise InventoryValidationError("El punto de pedido no puede ser menor al stock minimo.")
    if not stock_enabled:
        return {
            "is_stock_item": False,
            "min_stock": ZERO,
            "reorder_point": ZERO,
        }
    return {
        "is_stock_item": True,
        "min_stock": min_value,
        "reorder_point": reorder_value,
    }

def _inventory_signed_qty(movement_type: str, qty: Decimal | float | int | str | None) -> Decimal:
    if movement_type not in INVENTORY_MOVEMENT_SIGNS:
        raise InventoryValidationError("El tipo de movimiento de inventario no es valido.")
    return (decimalize(qty) * INVENTORY_MOVEMENT_SIGNS[movement_type]).quantize(Decimal("0.01"))

def _inventory_status(material: models.Material, current_stock: Decimal) -> dict[str, object]:
    min_stock = decimalize(material.min_stock)
    reorder_point = decimalize(material.reorder_point)
    is_critical = min_stock > ZERO and current_stock <= min_stock
    is_low = is_critical or (reorder_point > ZERO and current_stock <= reorder_point)
    if is_critical:
        return {
            "code": "critical",
            "label": "Stock minimo",
            "tone": "danger",
            "is_low": True,
        }
    if is_low:
        return {
            "code": "warning",
            "label": "Bajo stock",
            "tone": "warning",
            "is_low": True,
        }
    return {
        "code": "ok",
        "label": "Normal",
        "tone": "success",
        "is_low": False,
    }

def _inventory_balances_by_material_ids(db: Session, material_ids: list[int]) -> dict[int, Decimal]:
    balances = {material_id: ZERO for material_id in material_ids}
    if not material_ids:
        return balances
    rows = (
        db.query(
            models.InventoryMovement.material_id,
            models.InventoryMovement.movement_type,
            models.InventoryMovement.qty,
        )
        .filter(models.InventoryMovement.material_id.in_(material_ids))
        .all()
    )
    for material_id, movement_type, qty in rows:
        balances[material_id] = (balances.get(material_id, ZERO) + _inventory_signed_qty(movement_type, qty)).quantize(Decimal("0.01"))
    return balances

def inventory_balance_for_material(db: Session, material_id: int) -> Decimal:
    return _inventory_balances_by_material_ids(db, [material_id]).get(material_id, ZERO).quantize(Decimal("0.01"))

def list_inventory_materials(db: Session, include_inactive: bool = False) -> list[models.Material]:
    query = db.query(models.Material).filter(models.Material.is_stock_item.is_(True))
    if not include_inactive:
        query = query.filter(models.Material.is_active.is_(True))
    return query.order_by(models.Material.name).all()

def get_inventory_material(db: Session, material_id: int, include_inactive: bool = False) -> models.Material | None:
    query = db.query(models.Material).filter(
        models.Material.id == material_id,
        models.Material.is_stock_item.is_(True),
    )
    if not include_inactive:
        query = query.filter(models.Material.is_active.is_(True))
    return query.first()

def list_inventory_movements(db: Session, material_id: int) -> list[models.InventoryMovement]:
    return (
        db.query(models.InventoryMovement)
        .options(joinedload(models.InventoryMovement.created_by_user), joinedload(models.InventoryMovement.project))
        .filter(models.InventoryMovement.material_id == material_id)
        .order_by(models.InventoryMovement.occurred_at.desc(), models.InventoryMovement.id.desc())
        .all()
    )

def create_inventory_movement(
    db: Session,
    material: models.Material,
    movement_type: str,
    qty: Decimal | float | int | str | None,
    *,
    reference_note: str | None = None,
    created_by_user_id: int | None = None,
    project_id: int | None = None,
) -> models.InventoryMovement:
    if material is None or not material.is_stock_item:
        raise InventoryValidationError("El material indicado no participa en inventario.")
    if not material.is_active:
        raise InventoryValidationError("No se pueden registrar movimientos sobre materiales inactivos.")
    clean_qty = decimalize(qty)
    if clean_qty <= ZERO:
        raise InventoryValidationError("La cantidad debe ser mayor que cero.")
    project = None
    if movement_type == "project_issue":
        if project_id is None:
            raise InventoryValidationError("La salida a proyecto requiere un proyecto valido.")
        project = get_project(db, project_id)
        if project is None or not project.is_active or project.archived_at is not None:
            raise InventoryValidationError("El proyecto seleccionado no es valido o no esta activo.")
    elif project_id is not None:
        project = get_project(db, project_id)
        if project is None or not project.is_active or project.archived_at is not None:
            raise InventoryValidationError("El proyecto seleccionado no es valido o no esta activo.")
    current_stock = inventory_balance_for_material(db, material.id)
    delta = _inventory_signed_qty(movement_type, clean_qty)
    resulting_stock = (current_stock + delta).quantize(Decimal("0.01"))
    if delta < ZERO and resulting_stock < ZERO:
        raise InventoryValidationError("La salida o ajuste no puede dejar stock negativo.")
    movement = models.InventoryMovement(
        material_id=material.id,
        project_id=project.id if project else None,
        movement_type=movement_type,
        qty=clean_qty,
        occurred_at=datetime.now(timezone.utc),
        reference_note=reference_note,
        created_by_user_id=created_by_user_id,
    )
    db.add(movement)
    db.commit()
    db.refresh(movement)
    return movement

def create_inventory_operational_issue(

    db: Session,

    material: models.Material,

    movement_type: str,

    qty: Decimal | float | int | str | None,

    *,

    project_id: int | None = None,

    reference_note: str | None = None,

    created_by_user_id: int | None = None,

) -> models.InventoryMovement:

    if movement_type not in {"project_issue", "internal_issue", "loss"}:

        raise InventoryValidationError("El tipo de salida operativa no es valido.")

    return create_inventory_movement(

        db,

        material,

        movement_type,

        qty,

        reference_note=reference_note,

        created_by_user_id=created_by_user_id,

        project_id=project_id,

    )

def inventory_index_context(db: Session) -> dict[str, object]:
    items = list_inventory_materials(db)
    balances = _inventory_balances_by_material_ids(db, [item.id for item in items])
    rows = []
    low_stock_count = 0
    critical_count = 0
    for item in items:
        current_stock = balances.get(item.id, ZERO).quantize(Decimal("0.01"))
        status = _inventory_status(item, current_stock)
        if status["is_low"]:
            low_stock_count += 1
        if status["code"] == "critical":
            critical_count += 1
        rows.append({
            "material": item,
            "current_stock": current_stock,
            "movement_count": db.query(models.InventoryMovement).filter(models.InventoryMovement.material_id == item.id).count(),
            "status": status,
        })
    rows.sort(key=lambda row: (0 if row["status"]["is_low"] else 1, row["material"].name.lower()))
    return {
        "rows": rows,
        "summary": {
            "stock_items": len(rows),
            "low_stock_count": low_stock_count,
            "critical_count": critical_count,
        },
    }

def inventory_reorder_row(material: models.Material, current_stock: Decimal) -> dict[str, object]:
    status = _inventory_status(material, current_stock)
    reorder_point = decimalize(material.reorder_point)
    min_stock = decimalize(material.min_stock)
    suggested_qty = ZERO
    if reorder_point > ZERO and current_stock < reorder_point:
        suggested_qty = (reorder_point - current_stock).quantize(Decimal("0.01"))
    reason = "Sin accion inmediata."
    if status["code"] == "critical":
        reason = f"El saldo esta en o bajo el stock minimo de {min_stock}."
    elif status["code"] == "warning":
        reason = f"El saldo esta bajo el punto de pedido de {reorder_point}."
    return {
        "material": material,
        "current_stock": current_stock.quantize(Decimal("0.01")),
        "min_stock": min_stock,
        "reorder_point": reorder_point,
        "status": status,
        "suggested_qty": suggested_qty,
        "needs_reorder": suggested_qty > ZERO,
        "reason": reason,
    }

def inventory_reorder_context(db: Session, show_all: bool = False) -> dict[str, object]:
    items = list_inventory_materials(db)
    balances = _inventory_balances_by_material_ids(db, [item.id for item in items])
    rows = [inventory_reorder_row(item, balances.get(item.id, ZERO)) for item in items]
    attention_rows = [row for row in rows if row["needs_reorder"]]
    ok_rows = [row for row in rows if not row["needs_reorder"]]
    visible_rows = rows if show_all else attention_rows
    visible_rows.sort(key=lambda row: (0 if row["status"]["is_low"] else 1, row["material"].name.lower()))
    return {
        "rows": visible_rows,
        "show_all": show_all,
        "summary": {
            "attention_count": len(attention_rows),
            "critical_count": len([row for row in rows if row["status"]["code"] == "critical"]),
            "ok_count": len(ok_rows),
            "suggestion_rule": "Si el saldo esta bajo el punto de pedido, se sugiere comprar hasta llegar al reorder point.",
        },
    }

def create_reorder_purchase_draft(db: Session, material: models.Material, suggested_qty: Decimal, requested_by_user_id: int) -> models.PurchaseRequest:
    if material is None or not material.is_stock_item or not material.is_active:
        raise InventoryValidationError("El material no esta disponible para reposicion.")
    clean_qty = decimalize(suggested_qty)
    if clean_qty <= ZERO:
        raise InventoryValidationError("La sugerencia de compra debe ser mayor que cero.")
    current_stock = inventory_balance_for_material(db, material.id)
    pr = create_purchase_request(db, {
        "project_id": None,
        "requested_by_user_id": requested_by_user_id,
        "title": f"Reposicion stock - {material.name}",
        "description": f"Reposicion sugerida desde inventario. Saldo actual: {current_stock}. Stock minimo: {decimalize(material.min_stock)}. Punto de pedido: {decimalize(material.reorder_point)}.",
        "supplier_suggested": None,
        "estimated_amount": Decimal("0.00"),
        "currency": "CLP",
        "status": "draft",
    })
    add_purchase_request_item(db, pr, {
        "material_id": material.id,
        "item_name": material.name,
        "qty": clean_qty,
        "unit": material.unit,
        "unit_price": decimalize(material.unit_cost),
        "note": f"Sugerencia de reposicion desde inventario por {clean_qty} {material.unit}.",
    })
    return get_purchase_request(db, pr.id) or pr

def inventory_detail_context(db: Session, material: models.Material) -> dict[str, object]:
    movements = list_inventory_movements(db, material.id)
    receipt_map = {}
    if movements:
        receipt_map = {
            item.inventory_movement_id: item
            for item in db.query(models.PurchaseReceipt)
            .options(joinedload(models.PurchaseReceipt.purchase_request_item).joinedload(models.PurchaseRequestItem.purchase_request))
            .filter(models.PurchaseReceipt.inventory_movement_id.in_([movement.id for movement in movements]))
            .all()
        }
    current_stock = inventory_balance_for_material(db, material.id)
    status = _inventory_status(material, current_stock)
    running_balance = current_stock
    movement_rows = []
    for movement in movements:
        delta = _inventory_signed_qty(movement.movement_type, movement.qty)
        receipt = receipt_map.get(movement.id)
        reference_label = None
        if receipt and receipt.purchase_request_item and receipt.purchase_request_item.purchase_request:
            reference_label = f"Compra #{receipt.purchase_request_item.purchase_request.id} / Item #{receipt.purchase_request_item.id}"
        elif movement.project:
            reference_label = f"Proyecto: {movement.project.name}"
        movement_rows.append({
            "movement": movement,
            "type_label": INVENTORY_MOVEMENT_LABELS.get(movement.movement_type, movement.movement_type),
            "delta": delta,
            "balance_after": running_balance.quantize(Decimal("0.01")),
            "reference_label": reference_label,
        })
        running_balance = (running_balance - delta).quantize(Decimal("0.01"))
    return {
        "movement_rows": movement_rows,
        "status": status,
        "summary": {
            "current_stock": current_stock.quantize(Decimal("0.01")),
            "movement_count": len(movement_rows),
            "min_stock": decimalize(material.min_stock),
            "reorder_point": decimalize(material.reorder_point),
            "last_movement_at": movements[0].occurred_at if movements else None,
        },
        "movement_type_labels": INVENTORY_MOVEMENT_LABELS,
    }

__all__ = [
    "INVENTORY_MOVEMENT_TYPES",
    "INVENTORY_MOVEMENT_LABELS",
    "INVENTORY_MOVEMENT_SIGNS",
    "InventoryValidationError",
    "normalize_material_inventory_settings",
    "inventory_balance_for_material",
    "list_inventory_materials",
    "get_inventory_material",
    "list_inventory_movements",
    "create_inventory_movement",
    "create_inventory_operational_issue",
    "inventory_index_context",
    "inventory_reorder_row",
    "inventory_reorder_context",
    "create_reorder_purchase_draft",
    "inventory_detail_context",
]
