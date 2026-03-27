from __future__ import annotations

from datetime import date, datetime, timezone
from decimal import Decimal

from sqlalchemy.orm import Session, joinedload, selectinload

from app import models

from .shared import ZERO, decimalize
from .core import FINANCE_STATUSES, FINANCE_TYPES, PURCHASE_STATUSES, _status_breakdown, get_settings_row


# === Purchases and Finance ===



def list_purchase_requests(db: Session) -> list[models.PurchaseRequest]:

    return (

        db.query(models.PurchaseRequest)

        .options(

            joinedload(models.PurchaseRequest.project),

            joinedload(models.PurchaseRequest.requested_by_user),

            selectinload(models.PurchaseRequest.items).joinedload(models.PurchaseRequestItem.material),

            selectinload(models.PurchaseRequest.items).selectinload(models.PurchaseRequestItem.receipts),

        )

        .order_by(models.PurchaseRequest.created_at.desc())

        .all()

    )





def get_purchase_request(db: Session, request_id: int) -> models.PurchaseRequest | None:

    return (

        db.query(models.PurchaseRequest)

        .options(

            joinedload(models.PurchaseRequest.project),

            joinedload(models.PurchaseRequest.requested_by_user),

            joinedload(models.PurchaseRequest.approved_by_user),

            joinedload(models.PurchaseRequest.rejected_by_user),

            selectinload(models.PurchaseRequest.items).joinedload(models.PurchaseRequestItem.material),

            selectinload(models.PurchaseRequest.items).selectinload(models.PurchaseRequestItem.receipts).joinedload(models.PurchaseReceipt.received_by_user),

            selectinload(models.PurchaseRequest.items).selectinload(models.PurchaseRequestItem.receipts).joinedload(models.PurchaseReceipt.inventory_movement),

        )

        .filter(models.PurchaseRequest.id == request_id)

        .first()

    )





def _refresh_purchase_estimate(pr: models.PurchaseRequest) -> None:

    pr.estimated_amount = sum((decimalize(item.qty) * decimalize(item.unit_price) for item in pr.items), ZERO)





def create_purchase_request(db: Session, data: dict[str, object]) -> models.PurchaseRequest:

    pr = models.PurchaseRequest(**data)

    db.add(pr)

    db.commit()

    db.refresh(pr)

    return pr



def create_purchase_request_from_budget_chapter(
    db: Session,
    chapter: models.BudgetChapter,
    requested_by_user_id: int,
) -> tuple[models.PurchaseRequest, bool]:

    if chapter.budget.status != "accepted":
        raise ValueError("Solo se puede generar una compra automatica desde un presupuesto aceptado.")

    if chapter.budget.project_id is None:
        raise ValueError("El capitulo no tiene un proyecto asociado para crear la compra.")

    material_rows = [item for item in chapter.materials if decimalize(item.qty) > ZERO]
    if not material_rows:
        raise ValueError("El capitulo no tiene materiales con cantidad mayor que cero para generar la compra.")

    title = f"Compra capitulo {chapter.order_no} - {chapter.name}"
    existing = (
        db.query(models.PurchaseRequest)
        .filter(
            models.PurchaseRequest.project_id == chapter.budget.project_id,
            models.PurchaseRequest.status == "draft",
            models.PurchaseRequest.title == title,
        )
        .order_by(models.PurchaseRequest.created_at.desc())
        .first()
    )
    if existing is not None:
        return (get_purchase_request(db, existing.id) or existing, False)

    setting = get_settings_row(db)
    chapter_label = f"Capitulo {chapter.order_no} - {chapter.name}"
    description = (
        f"Generada automaticamente desde el presupuesto {chapter.budget.title}. "
        f"Origen: {chapter_label}."
    )
    purchase = create_purchase_request(
        db,
        {
            "project_id": chapter.budget.project_id,
            "requested_by_user_id": requested_by_user_id,
            "title": title,
            "description": description,
            "supplier_suggested": None,
            "estimated_amount": ZERO,
            "currency": setting.currency_default,
            "status": "draft",
        },
    )

    origin_note = f"Origen automatico: {chapter_label} / Presupuesto {chapter.budget.title}"
    for material_row in material_rows:
        note_parts = []
        if material_row.notes and material_row.notes.strip():
            note_parts.append(material_row.notes.strip())
        note_parts.append(origin_note)
        add_purchase_request_item(
            db,
            purchase,
            {
                "material_id": material_row.material_id,
                "item_name": material_row.description.strip(),
                "qty": decimalize(material_row.qty),
                "unit": material_row.unit.strip(),
                "unit_price": decimalize(material_row.unit_cost),
                "note": "\n".join(note_parts),
            },
        )

    return (get_purchase_request(db, purchase.id) or purchase, True)



def update_purchase_request(db: Session, pr: models.PurchaseRequest, data: dict[str, object]) -> models.PurchaseRequest:

    for key, value in data.items():

        setattr(pr, key, value)

    db.commit()

    db.refresh(pr)

    return pr





def add_purchase_request_item(db: Session, pr: models.PurchaseRequest, data: dict[str, object]) -> models.PurchaseRequestItem:

    item = models.PurchaseRequestItem(pr_id=pr.id, **data)

    db.add(item)

    db.flush()

    db.refresh(pr)

    _refresh_purchase_estimate(pr)

    db.commit()

    db.refresh(item)

    return item



def purchase_item_received_qty(item: models.PurchaseRequestItem) -> Decimal:

    return sum((decimalize(receipt.qty) for receipt in item.receipts), ZERO).quantize(Decimal("0.01"))



def purchase_item_pending_qty(item: models.PurchaseRequestItem) -> Decimal:

    return (decimalize(item.qty) - purchase_item_received_qty(item)).quantize(Decimal("0.01"))



def purchase_item_receipt_status(item: models.PurchaseRequestItem) -> tuple[str, str]:

    received = purchase_item_received_qty(item)

    pending = purchase_item_pending_qty(item)

    if item.material_id is None:

        return ("manual_only", "Sin material")

    if item.material and not item.material.is_stock_item:

        return ("blocked", "Material no inventariable")

    if received <= ZERO:

        return ("pending", "Pendiente")

    if pending <= ZERO:

        return ("complete", "Recepcion total")

    return ("partial", "Recepcion parcial")



def get_purchase_request_item(db: Session, item_id: int) -> models.PurchaseRequestItem | None:

    return (

        db.query(models.PurchaseRequestItem)

        .options(

            joinedload(models.PurchaseRequestItem.purchase_request).joinedload(models.PurchaseRequest.project),

            joinedload(models.PurchaseRequestItem.material),

            selectinload(models.PurchaseRequestItem.receipts).joinedload(models.PurchaseReceipt.received_by_user),

            selectinload(models.PurchaseRequestItem.receipts).joinedload(models.PurchaseReceipt.inventory_movement),

        )

        .filter(models.PurchaseRequestItem.id == item_id)

        .first()

    )







def receive_purchase_request_item(

    db: Session,

    item: models.PurchaseRequestItem,

    qty: Decimal | float | int | str | None,

    *,

    note: str | None = None,

    received_by_user_id: int | None = None,

) -> models.PurchaseReceipt:

    from .inventory import InventoryValidationError, create_inventory_movement

    if item.purchase_request.status not in {"approved", "converted"}:

        raise InventoryValidationError("La compra debe estar aprobada antes de recepcionar stock.")

    if item.material_id is None or item.material is None:

        raise InventoryValidationError("Solo los items vinculados a un material pueden recepcionarse al inventario.")

    if not item.material.is_stock_item:

        raise InventoryValidationError("El material no es inventariable. Activalo en Materiales antes de recepcionar.")

    if not item.material.is_active:

        raise InventoryValidationError("No se pueden recepcionar compras hacia materiales inactivos.")

    clean_qty = decimalize(qty)

    if clean_qty <= ZERO:

        raise InventoryValidationError("La cantidad a recepcionar debe ser mayor que cero.")

    pending_qty = purchase_item_pending_qty(item)

    if pending_qty <= ZERO:

        raise InventoryValidationError("El item ya fue recepcionado completamente.")

    if clean_qty > pending_qty:

        raise InventoryValidationError("No se puede recepcionar mas cantidad que la pendiente.")

    reference_parts = [f"Compra #{item.purchase_request.id}", f"Item #{item.id}", item.item_name]

    if note:

        reference_parts.append(note)

    movement = create_inventory_movement(

        db,

        item.material,

        "purchase_receipt",

        clean_qty,

        reference_note=" | ".join(reference_parts),

        created_by_user_id=received_by_user_id,

    )

    receipt = models.PurchaseReceipt(

        purchase_request_item_id=item.id,

        inventory_movement_id=movement.id,

        qty=clean_qty,

        note=note,

        received_at=movement.occurred_at,

        received_by_user_id=received_by_user_id,

    )

    db.add(receipt)

    db.commit()

    db.refresh(receipt)

    return receipt



def submit_purchase_request(db: Session, pr: models.PurchaseRequest) -> models.PurchaseRequest:

    _refresh_purchase_estimate(pr)

    pr.status = "submitted"

    db.commit()

    db.refresh(pr)

    return pr





def approve_purchase_request(db: Session, pr: models.PurchaseRequest, approver: models.User, note: str | None) -> models.PurchaseRequest:

    _refresh_purchase_estimate(pr)

    pr.status = "approved"

    pr.approved_by_user_id = approver.id

    pr.approved_at = datetime.now(timezone.utc)

    pr.rejected_at = None

    pr.rejected_by_user_id = None

    pr.decision_note = (note or "").strip() or None

    db.commit()

    db.refresh(pr)

    return pr





def reject_purchase_request(db: Session, pr: models.PurchaseRequest, approver: models.User, note: str | None) -> models.PurchaseRequest:

    pr.status = "rejected"

    pr.rejected_by_user_id = approver.id

    pr.rejected_at = datetime.now(timezone.utc)

    pr.approved_at = None

    pr.approved_by_user_id = None

    pr.decision_note = (note or "").strip() or None

    db.commit()

    db.refresh(pr)

    return pr





def convert_purchase_request_to_finance(db: Session, pr: models.PurchaseRequest, user: models.User) -> models.FinanceTransaction:

    if pr.converted_finance_txn_id:

        existing = db.query(models.FinanceTransaction).filter(models.FinanceTransaction.id == pr.converted_finance_txn_id).first()

        if existing:

            return existing

    amount = sum((decimalize(item.qty) * decimalize(item.unit_price) for item in pr.items), ZERO)

    if amount == ZERO:

        amount = decimalize(pr.estimated_amount)

    txn = models.FinanceTransaction(

        type="expense",

        status="draft",

        date=date.today(),

        amount=amount,

        currency=pr.currency,

        vendor_name=pr.supplier_suggested,

        description=pr.title,

        category="Compras",

        payment_status="unpaid",

        project_id=pr.project_id,

        created_by_user_id=user.id,

    )

    db.add(txn)

    db.flush()

    pr.converted_finance_txn_id = txn.id

    pr.status = "converted"

    db.commit()

    db.refresh(txn)

    return txn






























































































def list_finance_categories(db: Session) -> list[models.FinanceCategory]:

    return db.query(models.FinanceCategory).order_by(models.FinanceCategory.name).all()





def create_finance_category(db: Session, name: str, created_by_user_id: int | None) -> models.FinanceCategory:

    category = models.FinanceCategory(name=name.strip(), created_by_user_id=created_by_user_id, is_active=True)

    db.add(category)

    db.commit()

    db.refresh(category)

    return category





def toggle_finance_category(db: Session, category: models.FinanceCategory) -> models.FinanceCategory:

    category.is_active = not category.is_active

    db.commit()

    db.refresh(category)

    return category





def list_finance_transactions(db: Session) -> list[models.FinanceTransaction]:

    return (

        db.query(models.FinanceTransaction)

        .options(joinedload(models.FinanceTransaction.project), joinedload(models.FinanceTransaction.created_by_user), selectinload(models.FinanceTransaction.attachments))

        .order_by(models.FinanceTransaction.date.desc(), models.FinanceTransaction.created_at.desc())

        .all()

    )





def get_finance_transaction(db: Session, transaction_id: int) -> models.FinanceTransaction | None:

    return (

        db.query(models.FinanceTransaction)

        .options(joinedload(models.FinanceTransaction.project), joinedload(models.FinanceTransaction.created_by_user), selectinload(models.FinanceTransaction.attachments).joinedload(models.FinanceAttachment.uploaded_by_user))

        .filter(models.FinanceTransaction.id == transaction_id)

        .first()

    )





def create_finance_transaction(db: Session, data: dict[str, object]) -> models.FinanceTransaction:

    txn = models.FinanceTransaction(**data)

    db.add(txn)

    db.commit()

    db.refresh(txn)

    return txn





def update_finance_transaction(db: Session, txn: models.FinanceTransaction, data: dict[str, object]) -> models.FinanceTransaction:

    for key, value in data.items():

        setattr(txn, key, value)

    db.commit()

    db.refresh(txn)

    return txn





def post_finance_transaction(db: Session, txn: models.FinanceTransaction) -> models.FinanceTransaction:

    txn.status = "posted"

    db.commit()

    db.refresh(txn)

    return txn





def void_finance_transaction(db: Session, txn: models.FinanceTransaction) -> models.FinanceTransaction:

    txn.status = "void"

    db.commit()

    db.refresh(txn)

    return txn






def create_finance_attachment(

    db: Session,

    txn: models.FinanceTransaction,

    original_filename: str,

    storage_filename: str,

    content_type: str,

    size_bytes: int,

    uploaded_by_user_id: int | None,

) -> models.FinanceAttachment:

    attachment = models.FinanceAttachment(

        txn_id=txn.id,

        original_filename=original_filename,

        storage_filename=storage_filename,

        content_type=content_type,

        size_bytes=size_bytes,

        uploaded_by_user_id=uploaded_by_user_id,

    )

    db.add(attachment)

    db.commit()

    db.refresh(attachment)

    return attachment





def finance_export_rows(db: Session) -> list[models.FinanceTransaction]:

    return list_finance_transactions(db)


def _purchase_priority(item: models.PurchaseRequest) -> int:

    if item.status == "submitted":

        return 0

    if item.status == "approved" and not item.converted_finance_txn_id:

        return 1

    if item.status == "rejected":

        return 2

    if item.status == "draft":

        return 3

    return 4



def _purchase_action_summary(item: models.PurchaseRequest) -> tuple[str, str, str | None]:

    if item.status == "draft":

        if not item.items:

            return ("Completar solicitud", "Faltan items y monto base para enviarla a revision.", "Sin items cargados")

        if not item.project_id:

            return ("Revisar contexto", "Conviene asociarla a un proyecto antes de enviarla para no perder trazabilidad.", "Sin proyecto asociado")

        return ("Enviar a revision", "La solicitud ya tiene items y puede pasar a aprobacion.", None)

    if item.status == "submitted":

        return ("Esperando aprobacion", "Requiere revision humana para aprobar o rechazar.", None)

    if item.status == "approved":

        return ("Convertir a gasto", "Puede convertirse a finanzas para registrar el gasto y continuar con pago o contabilizacion.", None)

    if item.status == "rejected":

        return ("Corregir y reenviar", "Revisa la decision, ajusta la solicitud y vuelve a enviarla.", item.decision_note or "Rechazada con observacion")

    return ("Seguimiento financiero", "La solicitud ya genero un movimiento financiero; sigue el control desde finanzas.", None)



def _purchase_timeline(item: models.PurchaseRequest, finance_txn: models.FinanceTransaction | None) -> list[dict[str, object]]:

    events: list[dict[str, object]] = [

        {

            "label": "Solicitud creada",

            "at": item.created_at,

            "detail": f"Creada por {item.requested_by_user.username}",

        }

    ]

    if item.status in {"submitted", "approved", "rejected", "converted"}:

        events.append(

            {

                "label": "Enviada a revision",

                "at": item.updated_at,

                "detail": "Lista para decision de aprobacion.",

            }

        )

    if item.approved_at:

        events.append(

            {

                "label": "Solicitud aprobada",

                "at": item.approved_at,

                "detail": f"Aprobada por {item.approved_by_user.username if item.approved_by_user else 'usuario no disponible'}" + (f". Nota: {item.decision_note}" if item.decision_note else ""),

            }

        )

    if item.rejected_at:

        events.append(

            {

                "label": "Solicitud rechazada",

                "at": item.rejected_at,

                "detail": f"Rechazada por {item.rejected_by_user.username if item.rejected_by_user else 'usuario no disponible'}" + (f". Motivo: {item.decision_note}" if item.decision_note else ""),

            }

        )

    if finance_txn:

        events.append(

            {

                "label": "Convertida a finanzas",

                "at": finance_txn.created_at,

                "detail": f"Genero el movimiento #{finance_txn.id} en estado {finance_txn.status}.",

            }

        )

    return sorted(events, key=lambda row: row["at"] or datetime.min.replace(tzinfo=timezone.utc))



def _finance_priority(item: models.FinanceTransaction) -> int:

    if item.status == "draft":

        return 0

    if item.status != "void" and item.payment_status == "unpaid":

        return 1

    if item.status != "void" and not item.is_reconciled:

        return 2

    if item.status != "void" and not item.attachments:

        return 3

    return 4



def _finance_action_summary(item: models.FinanceTransaction, purchase_request: models.PurchaseRequest | None) -> tuple[str, str, str | None]:

    if item.status == "draft":

        return ("Contabilizar o completar", "El movimiento aun no impacta como contabilizado; revisa monto, respaldo y contexto antes de postear.", None)

    if item.status == "void":

        return ("Movimiento anulado", "Ya no debe contar en seguimiento economico activo.", None)

    if item.payment_status == "unpaid":

        return ("Gestionar pago", "El movimiento sigue pendiente de pago y requiere seguimiento financiero.", None)

    if not item.is_reconciled:

        return ("Conciliar", "El pago existe, pero aun falta validacion bancaria o documental.", None)

    if not item.attachments:

        return ("Adjuntar respaldo", "El movimiento esta operativo pero sin documento asociado para trazabilidad.", None)

    if purchase_request:

        return ("Circuito completo", "El movimiento ya esta vinculado a una compra y cuenta con control operativo basico.", None)

    return ("Seguimiento normal", "No presenta alertas criticas inmediatas.", None)



def linked_purchase_requests_by_txn_ids(db: Session, txn_ids: list[int]) -> dict[int, models.PurchaseRequest]:

    if not txn_ids:

        return {}

    items = (

        db.query(models.PurchaseRequest)

        .options(joinedload(models.PurchaseRequest.project), joinedload(models.PurchaseRequest.requested_by_user))

        .filter(models.PurchaseRequest.converted_finance_txn_id.in_(txn_ids))

        .all()

    )

    return {item.converted_finance_txn_id: item for item in items if item.converted_finance_txn_id}



def purchases_index_context(db: Session, status_filter: str | None = None, project_id: int | None = None) -> dict[str, object]:

    all_items = list_purchase_requests(db)

    items = [

        item for item in all_items if (not status_filter or item.status == status_filter) and (project_id is None or item.project_id == project_id)

    ]

    status_counts = _status_breakdown([item.status for item in all_items], PURCHASE_STATUSES)

    rows = []

    submitted_total = ZERO

    converted_total = ZERO

    blocked_count = 0

    attention_count = 0

    for item in items:

        estimated = decimalize(item.estimated_amount).quantize(Decimal("0.01"))

        next_action, action_detail, blocking_reason = _purchase_action_summary(item)

        requires_attention = item.status in {"submitted", "approved", "rejected"} or (item.status == "draft" and (not item.items or not item.project_id))

        if item.status == "submitted":

            submitted_total += estimated

        if item.status == "converted":

            converted_total += estimated

        if blocking_reason:

            blocked_count += 1

        if requires_attention:

            attention_count += 1

        rows.append(

            {

                "request": item,

                "item_count": len(item.items),

                "has_finance": bool(item.converted_finance_txn_id),

                "estimated_amount": estimated,

                "requires_attention": requires_attention,

                "blocking_reason": blocking_reason,

                "next_action": next_action,

                "action_detail": action_detail,

            }

        )

    rows.sort(key=lambda row: (_purchase_priority(row["request"]), -(row["estimated_amount"]), -row["request"].id))

    return {

        "rows": rows,

        "summary": {

            "status_counts": status_counts,

            "submitted_total": submitted_total.quantize(Decimal("0.01")),

            "converted_total": converted_total.quantize(Decimal("0.01")),

            "attention_count": attention_count,

            "blocked_count": blocked_count,

            "approved_pending_conversion": len([item for item in all_items if item.status == "approved" and not item.converted_finance_txn_id]),

        },

    }



def purchase_detail_context(db: Session, item: models.PurchaseRequest) -> dict[str, object]:

    finance_txn = get_finance_transaction(db, item.converted_finance_txn_id) if item.converted_finance_txn_id else None

    item_rows = []

    for row in item.items:

        received_qty = purchase_item_received_qty(row)

        pending_qty = purchase_item_pending_qty(row)

        receipt_code, receipt_label = purchase_item_receipt_status(row)

        receipt_block_reason = None

        if row.material_id is None:

            receipt_block_reason = "Este item no esta vinculado a un material del catalogo."

        elif row.material and not row.material.is_stock_item:

            receipt_block_reason = "El material asociado no esta marcado como inventariable."

        elif item.status not in {"approved", "converted"}:

            receipt_block_reason = "La compra debe estar aprobada para registrar recepciones."

        elif pending_qty <= ZERO:

            receipt_block_reason = "Recepcion completada."

        item_rows.append(

            {

                "item": row,

                "total": (decimalize(row.qty) * decimalize(row.unit_price)).quantize(Decimal("0.01")),

                "received_qty": received_qty,

                "pending_qty": pending_qty,

                "receipt_code": receipt_code,

                "receipt_label": receipt_label,

                "receipt_block_reason": receipt_block_reason,

                "receipts": list(row.receipts),

            }

        )

    next_action, action_detail, blocking_reason = _purchase_action_summary(item)

    conversion_preview = None

    if item.status in {"approved", "converted"}:

        conversion_preview = {

            "type": "expense",

            "status": finance_txn.status if finance_txn else "draft",

            "payment_status": finance_txn.payment_status if finance_txn else "unpaid",

            "project_name": item.project.name if item.project else "Sin proyecto",

            "vendor_name": item.supplier_suggested or "Sin proveedor sugerido",

            "amount": decimalize(item.estimated_amount).quantize(Decimal("0.01")),

            "currency": item.currency,

        }

    return {

        "finance_txn": finance_txn,

        "item_rows": item_rows,

        "timeline": _purchase_timeline(item, finance_txn),

        "next_action": next_action,

        "action_detail": action_detail,

        "blocking_reason": blocking_reason,

        "conversion_preview": conversion_preview,

        "summary": {

            "item_count": len(item_rows),

            "estimated_amount": decimalize(item.estimated_amount).quantize(Decimal("0.01")),

            "has_supplier": bool(item.supplier_suggested),

            "has_project": bool(item.project_id),

            "is_converted": finance_txn is not None,

        },

    }



def finance_index_context(db: Session, status_filter: str | None = None, project_id: int | None = None, payment_filter: str | None = None) -> dict[str, object]:

    all_items = list_finance_transactions(db)

    linked_purchases = linked_purchase_requests_by_txn_ids(db, [item.id for item in all_items])

    items = [

        item

        for item in all_items

        if (not status_filter or item.status == status_filter)

        and (project_id is None or item.project_id == project_id)

        and (not payment_filter or item.payment_status == payment_filter)

    ]

    status_counts = _status_breakdown([item.status for item in all_items], FINANCE_STATUSES)

    type_counts = _status_breakdown([item.type for item in all_items], FINANCE_TYPES)

    unpaid_total = ZERO

    posted_total = ZERO

    income_total = ZERO

    expense_total = ZERO

    pending_payment_count = 0

    unreconciled_count = 0

    missing_support_count = 0

    project_expense_totals: dict[str, Decimal] = {}

    rows = []

    for item in items:

        amount = decimalize(item.amount).quantize(Decimal("0.01"))

        purchase_request = linked_purchases.get(item.id)

        next_action, action_detail, blocking_reason = _finance_action_summary(item, purchase_request)

        has_support = bool(item.attachments)

        requires_attention = item.status == "draft" or (item.status != "void" and (item.payment_status == "unpaid" or not item.is_reconciled or not has_support))

        if item.payment_status == "unpaid" and item.status != "void":

            unpaid_total += amount

            pending_payment_count += 1

        if item.status == "posted":

            posted_total += amount

        if item.type == "income" and item.status != "void":

            income_total += amount

        if item.type == "expense" and item.status != "void":

            expense_total += amount

            project_name = item.project.name if item.project else "Sin proyecto"

            project_expense_totals[project_name] = project_expense_totals.get(project_name, ZERO) + amount

        if item.status != "void" and not item.is_reconciled:

            unreconciled_count += 1

        if item.status != "void" and not has_support:

            missing_support_count += 1

        rows.append(

            {

                "transaction": item,

                "attachment_count": len(item.attachments),

                "purchase_request": purchase_request,

                "amount": amount,

                "has_support": has_support,

                "requires_attention": requires_attention,

                "next_action": next_action,

                "action_detail": action_detail,

                "blocking_reason": blocking_reason,

            }

        )

    rows.sort(key=lambda row: (_finance_priority(row["transaction"]), -row["amount"], -row["transaction"].id))

    top_project_name = None

    top_project_amount = ZERO

    if project_expense_totals:

        top_project_name, top_project_amount = max(project_expense_totals.items(), key=lambda pair: pair[1])

    return {

        "rows": rows,

        "summary": {

            "status_counts": status_counts,

            "type_counts": type_counts,

            "unpaid_total": unpaid_total.quantize(Decimal("0.01")),

            "posted_total": posted_total.quantize(Decimal("0.01")),

            "income_total": income_total.quantize(Decimal("0.01")),

            "expense_total": expense_total.quantize(Decimal("0.01")),

            "pending_payment_count": pending_payment_count,

            "unreconciled_count": unreconciled_count,

            "missing_support_count": missing_support_count,

            "top_project_name": top_project_name,

            "top_project_amount": top_project_amount.quantize(Decimal("0.01")),

        },

    }



def finance_detail_context(db: Session, item: models.FinanceTransaction) -> dict[str, object]:

    purchase_request = None

    if item.id:

        purchase_request = linked_purchase_requests_by_txn_ids(db, [item.id]).get(item.id)

    next_action, action_detail, blocking_reason = _finance_action_summary(item, purchase_request)

    return {

        "purchase_request": purchase_request,

        "next_action": next_action,

        "action_detail": action_detail,

        "blocking_reason": blocking_reason,

        "summary": {

            "attachment_count": len(item.attachments),

            "is_paid": item.payment_status == "paid",

            "is_reconciled": item.is_reconciled,

            "has_support": bool(item.attachments),

        }

    }
