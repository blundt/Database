from __future__ import annotations

import json
import re
import unicodedata
from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Any

from sqlalchemy import func
from sqlalchemy.orm import Session, joinedload, selectinload

from app import crud, models
from app.config import settings


ASSISTANT_KIND_LABELS = {
    "query": "Consulta",
    "proposal": "Propuesta",
    "execution": "Accion ejecutada",
    "error": "Error",
    "warning": "Advertencia",
    "info": "Informacion",
    "request": "Solicitud",
}

ASSISTANT_ACTION_LABELS = {
    "create_client": "Crear cliente",
    "create_project": "Crear proyecto",
    "create_budget_draft": "Crear presupuesto borrador",
    "add_budget_chapter": "Agregar capitulo a presupuesto",
    "create_purchase_request_draft": "Crear solicitud de compra borrador",
}

ASSISTANT_SAFE_ACTION_PERMISSIONS: dict[str, tuple[str, ...]] = {
    "create_client": ("assistant.execute", "clients.manage"),
    "create_project": ("assistant.execute", "projects.manage"),
    "create_budget_draft": ("assistant.execute", "budgets.manage"),
    "add_budget_chapter": ("assistant.execute", "budgets.manage"),
    "create_purchase_request_draft": ("assistant.execute", "purchases.manage"),
}

ASSISTANT_IMPORT_FLOW = [
    {"step": "Subir archivo", "status": "planned"},
    {"step": "Parsear a staging", "status": "planned"},
    {"step": "Mapear columnas", "status": "planned"},
    {"step": "Mostrar preview", "status": "planned"},
    {"step": "Confirmar", "status": "planned"},
    {"step": "Ejecutar alta real", "status": "planned"},
    {"step": "Guardar snapshot y auditoria", "status": "planned"},
]

ASSISTANT_EXAMPLE_PROMPTS = [
    {"mode": "Consulta", "prompt": "resumen dashboard"},
    {"mode": "Consulta", "prompt": "proyecto 1"},
    {"mode": "Consulta", "prompt": "presupuestos abiertos"},
    {"mode": "Consulta", "prompt": "compras pendientes"},
    {"mode": "Tool", "prompt": "/tool qa-smoke mensaje=hola | horas=4 | modo=normal"},
    {"mode": "Propuesta", "prompt": "crear cliente | nombre=Cliente Demo | rut=76.000.000-1 | contacto=Maria Torres"},
    {"mode": "Propuesta", "prompt": "crear proyecto | cliente=Cliente Demo | nombre=Remolcador Sur | notas=Inicio de obra"},
    {"mode": "Propuesta", "prompt": "crear presupuesto | proyecto=Remolcador Sur | titulo=Presupuesto inicial"},
    {"mode": "Propuesta", "prompt": "agregar capitulo | presupuesto_id=1 | nombre=Corte y armado | orden=1"},
    {"mode": "Propuesta", "prompt": "crear solicitud de compra | proyecto=Remolcador Sur | titulo=Acero naval inicial | proveedor=Proveedor Base"},
]


class AssistantError(ValueError):
    pass


def assistant_kind_label(kind: str | None) -> str:
    raw = str(kind or "info")
    return ASSISTANT_KIND_LABELS.get(raw, raw.replace("_", " ").capitalize())


def assistant_action_label(action_key: str | None) -> str:
    raw = str(action_key or "accion")
    return ASSISTANT_ACTION_LABELS.get(raw, raw.replace("_", " ").capitalize())


def _assistant_now() -> datetime:
    return datetime.now(timezone.utc)


def _assistant_has_permission(user: models.User, permission_key: str) -> bool:
    return permission_key in user.permission_keys


def _assistant_missing_permissions(user: models.User, permission_keys: tuple[str, ...] | list[str]) -> list[str]:
    return [permission_key for permission_key in permission_keys if not _assistant_has_permission(user, permission_key)]


def _assistant_normalize(text: str) -> str:
    ascii_text = unicodedata.normalize("NFKD", text or "").encode("ascii", "ignore").decode("ascii")
    return re.sub(r"\s+", " ", ascii_text.strip().lower())


def _assistant_default_title(prompt: str) -> str:
    normalized = (prompt or "Nueva conversacion").strip() or "Nueva conversacion"
    return normalized[:80]


def _assistant_optional_field(fields: dict[str, str], *names: str) -> str | None:
    for name in names:
        value = fields.get(name)
        if value is not None and value.strip():
            return value.strip()
    return None


def _assistant_parse_fields(raw_text: str) -> dict[str, str]:
    fields: dict[str, str] = {}
    for chunk in re.split(r"[\n|]", raw_text or ""):
        piece = chunk.strip().strip(",")
        if not piece:
            continue
        if "=" in piece:
            key, value = piece.split("=", 1)
        elif ":" in piece and len(piece.split(":", 1)[0].split()) == 1:
            key, value = piece.split(":", 1)
        else:
            continue
        normalized_key = _assistant_normalize(key).replace(" ", "_")
        fields[normalized_key] = value.strip()
    return fields


def _assistant_parse_decimal(value: str | None, field_label: str) -> Decimal | None:
    if value in (None, ""):
        return None
    try:
        return crud.decimalize(value)
    except Exception as exc:
        raise AssistantError(f"{field_label} no es valido.") from exc


def _assistant_parse_int(value: str | None, field_label: str) -> int | None:
    if value in (None, ""):
        return None
    try:
        return int(str(value).strip())
    except (TypeError, ValueError) as exc:
        raise AssistantError(f"{field_label} no es valido.") from exc


def _assistant_summary_text(lines: list[str]) -> str:
    return "\n".join(line for line in lines if line)


def _assistant_json_safe(value: Any) -> Any:
    if value is None:
        return None
    return json.loads(json.dumps(value, default=str))


def create_conversation(db: Session, user: models.User, title: str | None = None) -> models.AssistantConversation:
    conversation = models.AssistantConversation(
        user_id=user.id,
        title=(title or "Nueva conversacion").strip() or "Nueva conversacion",
        status="open",
    )
    db.add(conversation)
    db.commit()
    db.refresh(conversation)
    return conversation


def get_conversation(db: Session, conversation_id: int, user_id: int) -> models.AssistantConversation | None:
    return (
        db.query(models.AssistantConversation)
        .options(
            selectinload(models.AssistantConversation.messages).joinedload(models.AssistantMessage.user),
            selectinload(models.AssistantConversation.action_runs).joinedload(models.AssistantActionRun.confirmed_by_user),
        )
        .filter(models.AssistantConversation.id == conversation_id, models.AssistantConversation.user_id == user_id)
        .first()
    )


def list_conversations(db: Session, user_id: int, limit: int = 12) -> list[models.AssistantConversation]:
    return (
        db.query(models.AssistantConversation)
        .options(
            selectinload(models.AssistantConversation.messages).joinedload(models.AssistantMessage.user),
            selectinload(models.AssistantConversation.action_runs).joinedload(models.AssistantActionRun.confirmed_by_user),
        )
        .filter(models.AssistantConversation.user_id == user_id)
        .order_by(models.AssistantConversation.updated_at.desc())
        .limit(limit)
        .all()
    )


def create_message(
    db: Session,
    conversation: models.AssistantConversation,
    role: str,
    kind: str,
    content: str,
    user_id: int | None = None,
    meta_json: dict[str, Any] | list | None = None,
) -> models.AssistantMessage:
    message = models.AssistantMessage(
        conversation_id=conversation.id,
        user_id=user_id,
        role=role,
        kind=kind,
        content=content.strip(),
        meta_json=_assistant_json_safe(meta_json),
    )
    db.add(message)
    conversation.updated_at = _assistant_now()
    db.commit()
    db.refresh(message)
    db.refresh(conversation)
    return message


def _assistant_set_title_from_prompt(db: Session, conversation: models.AssistantConversation, prompt: str) -> None:
    if conversation.title != "Nueva conversacion":
        return
    conversation.title = _assistant_default_title(prompt)
    conversation.updated_at = _assistant_now()
    db.commit()
    db.refresh(conversation)


def create_action_run(
    db: Session,
    conversation: models.AssistantConversation,
    requested_by_user_id: int,
    action_key: str,
    action_mode: str,
    status: str = "preview",
    input_json: dict[str, Any] | list | None = None,
    preview_json: dict[str, Any] | list | None = None,
    result_json: dict[str, Any] | list | None = None,
    target_entity: str | None = None,
    target_entity_id: int | None = None,
    error_message: str | None = None,
) -> models.AssistantActionRun:
    action_run = models.AssistantActionRun(
        conversation_id=conversation.id,
        requested_by_user_id=requested_by_user_id,
        action_key=action_key,
        action_mode=action_mode,
        status=status,
        input_json=_assistant_json_safe(input_json),
        preview_json=_assistant_json_safe(preview_json),
        result_json=_assistant_json_safe(result_json),
        target_entity=target_entity,
        target_entity_id=target_entity_id,
        error_message=error_message,
    )
    db.add(action_run)
    conversation.updated_at = _assistant_now()
    db.commit()
    db.refresh(action_run)
    db.refresh(conversation)
    return action_run


def get_action_run(db: Session, action_run_id: int, user_id: int) -> models.AssistantActionRun | None:
    return (
        db.query(models.AssistantActionRun)
        .options(joinedload(models.AssistantActionRun.conversation))
        .filter(models.AssistantActionRun.id == action_run_id, models.AssistantActionRun.requested_by_user_id == user_id)
        .first()
    )


def list_recent_action_runs(db: Session, user: models.User, limit: int = 10) -> list[models.AssistantActionRun]:
    return (
        db.query(models.AssistantActionRun)
        .options(joinedload(models.AssistantActionRun.conversation), joinedload(models.AssistantActionRun.confirmed_by_user))
        .filter(models.AssistantActionRun.requested_by_user_id == user.id)
        .order_by(models.AssistantActionRun.created_at.desc())
        .limit(limit)
        .all()
    )


def available_tools(db: Session, user: models.User) -> list[models.Tool]:
    if not _assistant_has_permission(user, "tools.use"):
        return []
    return [
        tool
        for tool in crud.list_tools(db, only_enabled=True)
        if not tool.required_permission_key or tool.required_permission_key in user.permission_keys
    ]


def workspace_context(db: Session, user: models.User, conversation_id: int | None = None) -> dict[str, Any]:
    conversations = list_conversations(db, user.id)
    selected_conversation = get_conversation(db, conversation_id, user.id) if conversation_id is not None else None
    if selected_conversation is None and conversations:
        selected_conversation = conversations[0]
    if selected_conversation and all(item.id != selected_conversation.id for item in conversations):
        conversations = [selected_conversation, *conversations]

    conversation_rows = []
    for item in conversations:
        last_message = item.messages[-1] if item.messages else None
        pending_actions = len([action for action in item.action_runs if action.status == "preview"])
        conversation_rows.append(
            {
                "conversation": item,
                "last_message": last_message,
                "message_count": len(item.messages),
                "pending_actions": pending_actions,
            }
        )

    message_rows = []
    if selected_conversation:
        action_map = {action.id: action for action in selected_conversation.action_runs}
        for message in selected_conversation.messages:
            meta = message.meta_json if isinstance(message.meta_json, dict) else {}
            action_run = None
            action_run_id = meta.get("action_run_id")
            if isinstance(action_run_id, int):
                action_run = action_map.get(action_run_id)
            elif isinstance(action_run_id, str) and action_run_id.isdigit():
                action_run = action_map.get(int(action_run_id))
            message_rows.append({"message": message, "meta": meta, "action_run": action_run})

    return {
        "conversations": conversation_rows,
        "selected_conversation": selected_conversation,
        "message_rows": message_rows,
        "available_tools": available_tools(db, user),
        "recent_actions": list_recent_action_runs(db, user),
        "assistant_examples": ASSISTANT_EXAMPLE_PROMPTS,
        "assistant_import_flow": ASSISTANT_IMPORT_FLOW,
        "assistant_kind_labels": ASSISTANT_KIND_LABELS,
        "assistant_action_labels": ASSISTANT_ACTION_LABELS,
    }


def _assistant_find_client_reference(db: Session, raw_value: str | None) -> models.Client | None:
    if raw_value is None or not raw_value.strip():
        return None
    value = raw_value.strip()
    if value.isdigit():
        return crud.get_client(db, int(value))
    return db.query(models.Client).filter(func.lower(models.Client.name) == value.lower()).first()


def _assistant_find_project_reference(db: Session, raw_value: str | None) -> models.Project | None:
    if raw_value is None or not raw_value.strip():
        return None
    value = raw_value.strip()
    if value.isdigit():
        return crud.get_project(db, int(value))
    return (
        db.query(models.Project)
        .options(joinedload(models.Project.client))
        .filter(func.lower(models.Project.name) == value.lower())
        .first()
    )


def _assistant_find_budget_reference(db: Session, raw_value: str | None) -> models.Budget | None:
    if raw_value is None or not raw_value.strip():
        return None
    value = raw_value.strip()
    if not value.isdigit():
        return None
    return crud.get_budget(db, int(value))


def _assistant_budget_next_order(budget: models.Budget) -> int:
    existing_orders = [chapter.order_no for chapter in budget.chapters if not chapter.is_deleted]
    return (max(existing_orders) + 1) if existing_orders else 1


def _blocked_response(
    db: Session,
    conversation: models.AssistantConversation,
    intent_label: str,
    missing_permissions: list[str],
) -> dict[str, Any]:
    content = _assistant_summary_text(
        [
            f"No pude continuar con '{intent_label}' porque faltan permisos.",
            "Permisos requeridos: " + ", ".join(missing_permissions),
            "La separacion entre leer, proponer y ejecutar se mantiene bloqueando cualquier accion sin autorizacion explicita.",
        ]
    )
    message = create_message(
        db,
        conversation,
        role="assistant",
        kind="warning",
        content=content,
        meta_json={"intent_label": intent_label, "missing_permissions": missing_permissions},
    )
    return {"assistant_message": message, "kind": "warning", "intent_label": intent_label}


def _proposal_response(
    db: Session,
    conversation: models.AssistantConversation,
    user: models.User,
    action_key: str,
    input_json: dict[str, Any],
    preview_json: dict[str, Any],
    intent_label: str,
) -> dict[str, Any]:
    missing_permissions = _assistant_missing_permissions(user, ASSISTANT_SAFE_ACTION_PERMISSIONS[action_key])
    if missing_permissions:
        return _blocked_response(db, conversation, intent_label, missing_permissions)

    action_run = create_action_run(
        db,
        conversation,
        requested_by_user_id=user.id,
        action_key=action_key,
        action_mode="safe_write",
        status="preview",
        input_json=input_json,
        preview_json=preview_json,
    )
    content = _assistant_summary_text(
        [
            f"Prepare una propuesta segura: {assistant_action_label(action_key)}.",
            "No ejecute nada todavia. Revisa el preview y confirma si corresponde.",
            *[f"- {line}" for line in preview_json.get("summary_lines", []) if isinstance(line, str)],
        ]
    )
    message = create_message(
        db,
        conversation,
        role="assistant",
        kind="proposal",
        content=content,
        meta_json={
            "intent_label": intent_label,
            "action_run_id": action_run.id,
            "preview": preview_json,
            "action_key": action_key,
            "confirmation_required": True,
        },
    )
    return {"assistant_message": message, "action_run": action_run, "kind": "proposal", "intent_label": intent_label}


def _build_client_proposal(fields: dict[str, str]) -> tuple[dict[str, Any], dict[str, Any]]:
    name = _assistant_optional_field(fields, "nombre", "name")
    if not name:
        raise AssistantError("Para crear cliente necesito 'nombre'.")
    data = {
        "name": name,
        "rut": _assistant_optional_field(fields, "rut"),
        "contact_name": _assistant_optional_field(fields, "contacto", "contact_name"),
        "email": _assistant_optional_field(fields, "email"),
        "phone": _assistant_optional_field(fields, "telefono", "phone"),
        "notes": _assistant_optional_field(fields, "notas", "notes"),
        "is_active": True,
    }
    preview = {
        "action_label": assistant_action_label("create_client"),
        "confirm_text": f"Confirmar alta de cliente '{name}'",
        "summary_lines": [
            f"Nombre: {name}",
            f"RUT: {data['rut'] or '-'}",
            f"Contacto: {data['contact_name'] or '-'}",
            f"Email: {data['email'] or '-'}",
            f"Telefono: {data['phone'] or '-'}",
        ],
    }
    return data, preview


def _build_project_proposal(db: Session, fields: dict[str, str]) -> tuple[dict[str, Any], dict[str, Any]]:
    name = _assistant_optional_field(fields, "nombre", "name")
    if not name:
        raise AssistantError("Para crear proyecto necesito 'nombre'.")
    client_ref = _assistant_optional_field(fields, "cliente_id", "client_id", "cliente", "client")
    client = _assistant_find_client_reference(db, client_ref)
    if client is None:
        raise AssistantError("Para crear proyecto necesito un cliente valido via cliente_id o cliente.")
    data = {
        "client_id": client.id,
        "name": name,
        "notes": _assistant_optional_field(fields, "notas", "notes"),
        "hh_rate": _assistant_parse_decimal(_assistant_optional_field(fields, "hh_rate", "tarifa_hh"), "La tarifa HH"),
        "is_active": True,
        "archived_at": None,
    }
    preview = {
        "action_label": assistant_action_label("create_project"),
        "confirm_text": f"Confirmar alta de proyecto '{name}'",
        "summary_lines": [
            f"Proyecto: {name}",
            f"Cliente: {client.name} (ID {client.id})",
            f"Tarifa HH: {data['hh_rate'] if data['hh_rate'] is not None else '-'}",
            f"Notas: {data['notes'] or '-'}",
        ],
    }
    return data, preview


def _build_budget_proposal(db: Session, fields: dict[str, str]) -> tuple[dict[str, Any], dict[str, Any]]:
    project_ref = _assistant_optional_field(fields, "proyecto_id", "project_id", "proyecto", "project")
    project = _assistant_find_project_reference(db, project_ref)
    if project is None:
        raise AssistantError("Para crear presupuesto necesito un proyecto valido via proyecto_id o proyecto.")
    title = _assistant_optional_field(fields, "titulo", "title") or f"Presupuesto borrador {project.name}"
    data = {"project_id": project.id, "title": title}
    preview = {
        "action_label": assistant_action_label("create_budget_draft"),
        "confirm_text": f"Confirmar presupuesto borrador '{title}'",
        "summary_lines": [
            f"Presupuesto: {title}",
            f"Proyecto: {project.name} (ID {project.id})",
            f"Cliente: {project.client.name if project.client else '-'}",
            "Estado inicial: draft",
        ],
    }
    return data, preview


def _build_budget_chapter_proposal(db: Session, fields: dict[str, str]) -> tuple[dict[str, Any], dict[str, Any]]:
    budget_ref = _assistant_optional_field(fields, "presupuesto_id", "budget_id")
    budget = _assistant_find_budget_reference(db, budget_ref)
    if budget is None:
        raise AssistantError("Para agregar capitulo necesito presupuesto_id valido.")
    name = _assistant_optional_field(fields, "nombre", "name")
    if not name:
        raise AssistantError("Para agregar capitulo necesito 'nombre'.")
    order_no = _assistant_parse_int(_assistant_optional_field(fields, "orden", "order_no"), "El orden") or _assistant_budget_next_order(budget)
    data = {
        "budget_id": budget.id,
        "name": name,
        "order_no": order_no,
        "duration_days": _assistant_parse_int(_assistant_optional_field(fields, "duracion_dias", "duration_days"), "La duracion"),
        "crew_size": _assistant_parse_int(_assistant_optional_field(fields, "dotacion", "crew_size"), "La dotacion"),
        "notes": _assistant_optional_field(fields, "notas", "notes"),
        "overhead_pct": _assistant_parse_decimal(_assistant_optional_field(fields, "overhead_pct", "overhead"), "El overhead") or crud.ZERO,
        "profit_pct": _assistant_parse_decimal(_assistant_optional_field(fields, "profit_pct", "utilidad"), "La utilidad") or crud.ZERO,
        "contingency_pct": _assistant_parse_decimal(_assistant_optional_field(fields, "contingency_pct", "contingencia"), "La contingencia") or crud.ZERO,
    }
    preview = {
        "action_label": assistant_action_label("add_budget_chapter"),
        "confirm_text": f"Confirmar capitulo '{name}'",
        "summary_lines": [
            f"Capitulo: {name}",
            f"Presupuesto: {budget.title} (ID {budget.id})",
            f"Proyecto: {budget.project.name if budget.project else '-'}",
            f"Orden: {order_no}",
            f"Margenes: OH {data['overhead_pct']} / Utilidad {data['profit_pct']} / Contingencia {data['contingency_pct']}",
        ],
    }
    return data, preview


def _build_purchase_request_proposal(db: Session, user: models.User, fields: dict[str, str]) -> tuple[dict[str, Any], dict[str, Any]]:
    title = _assistant_optional_field(fields, "titulo", "title")
    if not title:
        raise AssistantError("Para crear solicitud de compra necesito 'titulo'.")
    project_ref = _assistant_optional_field(fields, "proyecto_id", "project_id", "proyecto", "project")
    project = _assistant_find_project_reference(db, project_ref) if project_ref else None
    if project_ref and project is None:
        raise AssistantError("El proyecto indicado para la compra no existe.")
    currency = (_assistant_optional_field(fields, "moneda", "currency") or settings.default_currency).upper()
    data = {
        "project_id": project.id if project else None,
        "requested_by_user_id": user.id,
        "title": title,
        "description": _assistant_optional_field(fields, "descripcion", "description"),
        "supplier_suggested": _assistant_optional_field(fields, "proveedor", "supplier", "supplier_suggested"),
        "estimated_amount": crud.ZERO,
        "currency": currency,
        "status": "draft",
    }
    preview = {
        "action_label": assistant_action_label("create_purchase_request_draft"),
        "confirm_text": f"Confirmar solicitud de compra '{title}'",
        "summary_lines": [
            f"Solicitud: {title}",
            f"Proyecto: {project.name if project else 'Sin proyecto'}",
            f"Proveedor sugerido: {data['supplier_suggested'] or '-'}",
            f"Moneda: {currency}",
            "Estado inicial: draft",
        ],
    }
    return data, preview


def _query_response(db: Session, conversation: models.AssistantConversation, user: models.User, prompt: str) -> dict[str, Any]:
    normalized = _assistant_normalize(prompt)
    intent_label = "Consulta operativa"
    required_permissions: tuple[str, ...] = ("assistant.use",)
    lines: list[str] = []
    meta: dict[str, Any] = {}

    if "excel" in normalized or "import" in normalized:
        intent_label = "Base futura de importacion Excel"
        lines = [
            "La importacion Excel todavia no ejecuta altas reales en esta v1.",
            "El flujo preparado es: subir archivo -> staging -> mapping -> preview -> confirmacion -> ejecucion -> snapshot/auditoria.",
            "Por ahora deje visible el punto de integracion y las restricciones para evitar cargas opacas o masivas.",
        ]
        meta = {"import_flow": ASSISTANT_IMPORT_FLOW}
    elif "tool" in normalized and any(token in normalized for token in ["listar", "dispon", "catalog", "hub"]):
        intent_label = "Catalogo de tools habilitadas"
        required_permissions = ("tools.use",)
        tools = available_tools(db, user)
        lines = ["Tools habilitadas para tu usuario:"]
        if tools:
            lines.extend([f"- {tool.name} ({tool.key}) / {tool.category or 'Sin categoria'}" for tool in tools[:10]])
        else:
            lines.append("- No hay tools habilitadas para tu perfil.")
        meta = {
            "tools": [
                {
                    "id": tool.id,
                    "key": tool.key,
                    "name": tool.name,
                    "category": tool.category,
                    "required_permission_key": tool.required_permission_key,
                }
                for tool in tools[:10]
            ]
        }
    elif "dashboard" in normalized or "resumen general" in normalized or "estado general" in normalized or normalized == "resumen":
        intent_label = "Resumen dashboard"
        required_permissions = ("dashboard.view",)
        summary = crud.dashboard_summary(db)
        lines = [
            "Resumen operativo actual:",
            f"- Clientes activos: {summary['active_clients']}",
            f"- Proyectos activos: {summary['active_projects']}",
            f"- Presupuestos abiertos: {summary['open_budgets']}",
            f"- Compras pendientes: {summary['pending_purchase_requests']}",
            f"- HH por aprobar: {summary['pending_hh_approvals']}",
            f"- Finanzas impagas: {summary['unpaid_finance_transactions']}",
            f"- Anomalias de asistencia: {summary['open_attendance_anomalies']}",
            f"- Smoke diario: {summary['daily_smoke']['label']}",
        ]
        meta = {"summary": summary}
    elif "presupuesto" in normalized:
        required_permissions = ("budgets.manage",)
        match = re.search(r"presupuesto\s+(\d+)", normalized)
        if match:
            budget = crud.get_budget(db, int(match.group(1)))
            if budget is None:
                intent_label = "Consulta de presupuesto no encontrado"
                lines = ["No encontre ese presupuesto."]
            else:
                intent_label = f"Detalle de presupuesto {budget.id}"
                detail = crud.budget_detail_context(db, budget)
                lines = [
                    f"Presupuesto #{budget.id}: {budget.title}",
                    f"- Proyecto: {budget.project.name}",
                    f"- Cliente: {budget.project.client.name}",
                    f"- Estado: {budget.status}",
                    f"- Capitulos activos: {len([chapter for chapter in budget.chapters if not chapter.is_deleted])}",
                    f"- Total base: {detail['totals']['grand_base']} {detail['totals']['currency']}",
                    f"- Total final: {detail['totals']['grand_total']} {detail['totals']['currency']}",
                ]
                meta = {"budget": {"id": budget.id, "title": budget.title, "status": budget.status}}
        else:
            intent_label = "Resumen de presupuestos"
            budgets = [budget for budget in crud.list_budgets(db) if budget.status in {"draft", "sent"}]
            lines = [f"Hay {len(budgets)} presupuestos abiertos."]
            lines.extend([f"- #{budget.id} {budget.title} / {budget.project.name} / {budget.status}" for budget in budgets[:8]])
            meta = {"budget_ids": [budget.id for budget in budgets[:8]]}
    elif "proyecto" in normalized:
        required_permissions = ("projects.manage",)
        match = re.search(r"proyecto\s+(\d+)", normalized)
        if match:
            project = crud.get_project(db, int(match.group(1)))
            if project is None:
                intent_label = "Consulta de proyecto no encontrado"
                lines = ["No encontre ese proyecto."]
            else:
                intent_label = f"Detalle de proyecto {project.id}"
                lines = [
                    f"Proyecto #{project.id}: {project.name}",
                    f"- Cliente: {project.client.name if project.client else '-'}",
                    f"- Tarifa HH: {project.hh_rate or '-'}",
                    f"- Archivado: {'Si' if project.archived_at else 'No'}",
                    f"- Presupuestos: {len(project.budgets)}",
                    f"- Tareas: {len(project.tasks)}",
                ]
                meta = {"project": {"id": project.id, "name": project.name}}
        else:
            intent_label = "Resumen de proyectos"
            projects = crud.active_projects(db)
            lines = [f"Hay {len(projects)} proyectos activos."]
            lines.extend([f"- #{project.id} {project.name} / {project.client.name if project.client else 'Sin cliente'}" for project in projects[:8]])
            meta = {"project_ids": [project.id for project in projects[:8]]}
    elif "compra" in normalized or "solicitud" in normalized:
        intent_label = "Resumen de compras"
        required_permissions = ("purchases.manage",)
        only_pending = "pend" in normalized or "aprob" in normalized
        context = crud.purchases_index_context(db, status_filter="submitted" if only_pending else None)
        summary = context["summary"]
        lines = [
            f"Solicitudes visibles: {len(context['rows'])}",
            f"- Enviadas: {summary['status_counts'].get('submitted', 0)}",
            f"- Aprobadas pendientes de conversion: {summary['approved_pending_conversion']}",
            f"- Total enviado estimado: {summary['submitted_total']}",
            f"- Requieren atencion: {summary['attention_count']}",
        ]
        meta = {"summary": summary}
    elif "finanza" in normalized or "gasto" in normalized or "pago" in normalized:
        intent_label = "Resumen de finanzas"
        required_permissions = ("finance.manage",)
        unpaid_only = "impag" in normalized or "pend" in normalized
        context = crud.finance_index_context(db, payment_filter="unpaid" if unpaid_only else None)
        summary = context["summary"]
        lines = [
            f"Movimientos visibles: {len(context['rows'])}",
            f"- Impagos: {summary['pending_payment_count']} por {summary['unpaid_total']}",
            f"- Contabilizados: {summary['status_counts'].get('posted', 0)}",
            f"- Sin soporte: {summary['missing_support_count']}",
            f"- Sin conciliar: {summary['unreconciled_count']}",
        ]
        meta = {"summary": summary}
    elif "asistencia" in normalized or "kiosk" in normalized:
        intent_label = "Resumen de asistencia"
        required_permissions = ("attendance.manage",)
        today = date.today()
        context = crud.attendance_overview_context(db, today, today.year, today.month)
        summary = context["summary"]
        lines = [
            f"Periodo: {context['period']['label']}",
            f"- Marcaciones hoy: {summary['today_count']}",
            f"- Personas con marcacion hoy: {summary['today_marked_users']}",
            f"- Personas sin marcacion hoy: {summary['today_missing_users']}",
            f"- Revisiones activas hoy: {summary['today_review_count']}",
            f"- Anomalias del mes: {summary['anomaly_count']}",
        ]
        meta = {"summary": summary, "period": context["period"]}
    else:
        intent_label = "Ayuda del asistente"
        lines = [
            "Todavia trabajo en modo controlado. Puedo ayudarte con consultas operativas, tools y propuestas seguras.",
            "Prueba con ejemplos como: resumen dashboard, proyecto 1, presupuestos abiertos, compras pendientes, /tool qa-smoke ..., crear cliente | nombre=...",
        ]
        meta = {"examples": ASSISTANT_EXAMPLE_PROMPTS[:5]}

    missing_permissions = _assistant_missing_permissions(user, required_permissions)
    if missing_permissions:
        return _blocked_response(db, conversation, intent_label, missing_permissions)

    message = create_message(
        db,
        conversation,
        role="assistant",
        kind="query",
        content=_assistant_summary_text(lines),
        meta_json={"intent_label": intent_label, "required_permissions": list(required_permissions), **meta},
    )
    return {"assistant_message": message, "kind": "query", "intent_label": intent_label}


def _build_safe_action(db: Session, user: models.User, prompt: str) -> tuple[str, dict[str, Any], dict[str, Any], str]:
    normalized = _assistant_normalize(prompt)
    fields = _assistant_parse_fields(prompt)
    if normalized.startswith("crear cliente"):
        data, preview = _build_client_proposal(fields)
        return "create_client", data, preview, "Propuesta de alta de cliente"
    if normalized.startswith("crear proyecto"):
        data, preview = _build_project_proposal(db, fields)
        return "create_project", data, preview, "Propuesta de alta de proyecto"
    if normalized.startswith("crear presupuesto"):
        data, preview = _build_budget_proposal(db, fields)
        return "create_budget_draft", data, preview, "Propuesta de presupuesto borrador"
    if normalized.startswith("agregar capitulo") or normalized.startswith("crear capitulo"):
        data, preview = _build_budget_chapter_proposal(db, fields)
        return "add_budget_chapter", data, preview, "Propuesta de capitulo de presupuesto"
    if normalized.startswith("crear solicitud de compra") or normalized.startswith("crear compra"):
        data, preview = _build_purchase_request_proposal(db, user, fields)
        return "create_purchase_request_draft", data, preview, "Propuesta de solicitud de compra borrador"
    raise AssistantError("No reconoci una accion segura soportada.")


def _process_tool_command(db: Session, conversation: models.AssistantConversation, user: models.User, prompt: str) -> dict[str, Any]:
    match = re.match(r"^(?:/tool|tool|ejecutar tool)\s+([A-Za-z0-9._-]+)(?:\s+(.*))?$", prompt.strip(), flags=re.IGNORECASE | re.DOTALL)
    intent_label = "Ejecucion de tool via asistente"
    if not match:
        message = create_message(
            db,
            conversation,
            role="assistant",
            kind="error",
            content="No pude interpretar la instruccion de tool. Usa /tool clave {json} o /tool clave campo=valor.",
            meta_json={"intent_label": intent_label},
        )
        return {"assistant_message": message, "kind": "error", "intent_label": intent_label}

    missing_permissions = _assistant_missing_permissions(user, ["assistant.execute", "tools.use"])
    if missing_permissions:
        return _blocked_response(db, conversation, intent_label, missing_permissions)

    tool_key = match.group(1).strip()
    raw_payload = (match.group(2) or "").strip()
    if raw_payload.startswith("{"):
        try:
            payload = json.loads(raw_payload)
        except json.JSONDecodeError:
            message = create_message(
                db,
                conversation,
                role="assistant",
                kind="error",
                content="El payload JSON del tool no es valido.",
                meta_json={"intent_label": intent_label, "tool_key": tool_key},
            )
            return {"assistant_message": message, "kind": "error", "intent_label": intent_label}
    else:
        payload = _assistant_parse_fields(raw_payload) if raw_payload else {}

    tool = (
        db.query(models.Tool)
        .filter(func.lower(models.Tool.key) == tool_key.lower(), models.Tool.is_enabled.is_(True))
        .first()
    )
    if tool is None:
        message = create_message(
            db,
            conversation,
            role="assistant",
            kind="error",
            content=f"La tool '{tool_key}' no esta disponible.",
            meta_json={"intent_label": intent_label, "tool_key": tool_key},
        )
        return {"assistant_message": message, "kind": "error", "intent_label": intent_label}
    if tool.required_permission_key and not _assistant_has_permission(user, tool.required_permission_key):
        return _blocked_response(db, conversation, intent_label, [tool.required_permission_key])

    effective_payload = payload if isinstance(payload, dict) else {"payload": payload}
    action_run = create_action_run(
        db,
        conversation,
        requested_by_user_id=user.id,
        action_key=tool.key,
        action_mode="tool_execution",
        status="running",
        input_json=effective_payload,
        preview_json={
            "tool_id": tool.id,
            "tool_name": tool.name,
            "tool_key": tool.key,
            "tool_path": tool.n8n_webhook_path,
        },
        target_entity="tool",
        target_entity_id=tool.id,
    )
    execution = crud.execute_tool(db, tool, user, effective_payload)
    action_run.status = execution.status
    action_run.result_json = {
        "tool_execution_id": execution.id,
        "tool_status": execution.status,
        "duration_ms": execution.duration_ms,
        "output": execution.output_json,
        "error": execution.error_message,
    }
    action_run.error_message = execution.error_message
    action_run.confirmed_by_user_id = user.id
    action_run.confirmed_at = _assistant_now()
    action_run.executed_at = _assistant_now()
    db.commit()
    db.refresh(action_run)

    success = execution.status == "success"
    content = _assistant_summary_text(
        [
            f"Tool ejecutada: {tool.name} ({tool.key}).",
            f"- Estado: {execution.status}",
            f"- Duracion: {execution.duration_ms} ms",
            f"- Webhook: {tool.n8n_webhook_path}",
            f"- Resultado: {'Se recibio respuesta.' if success else execution.error_message or 'Sin detalle'}",
        ]
    )
    message = create_message(
        db,
        conversation,
        role="assistant",
        kind="execution" if success else "error",
        content=content,
        meta_json={
            "intent_label": intent_label,
            "action_run_id": action_run.id,
            "tool_id": tool.id,
            "tool_execution_id": execution.id,
            "payload": effective_payload,
            "output": execution.output_json,
            "error": execution.error_message,
        },
    )
    return {
        "assistant_message": message,
        "action_run": action_run,
        "tool_execution": execution,
        "kind": "execution" if success else "error",
        "intent_label": intent_label,
    }


def process_prompt(db: Session, user: models.User, conversation: models.AssistantConversation, prompt: str) -> dict[str, Any]:
    clean_prompt = (prompt or "").strip()
    if not clean_prompt:
        message = create_message(
            db,
            conversation,
            role="assistant",
            kind="warning",
            content="Escribe una consulta, una propuesta segura o una tool para continuar.",
            meta_json={"intent_label": "Prompt vacio"},
        )
        return {"assistant_message": message, "kind": "warning", "intent_label": "Prompt vacio"}

    create_message(
        db,
        conversation,
        role="user",
        kind="request",
        content=clean_prompt,
        user_id=user.id,
        meta_json={"requested_at": _assistant_now().isoformat()},
    )
    _assistant_set_title_from_prompt(db, conversation, clean_prompt)

    normalized = _assistant_normalize(clean_prompt)
    if normalized.startswith("/tool ") or normalized.startswith("tool ") or normalized.startswith("ejecutar tool "):
        return _process_tool_command(db, conversation, user, clean_prompt)
    if normalized.startswith("crear ") or normalized.startswith("agregar capitulo"):
        try:
            action_key, input_json, preview_json, intent_label = _build_safe_action(db, user, clean_prompt)
        except AssistantError as exc:
            message = create_message(
                db,
                conversation,
                role="assistant",
                kind="error",
                content=str(exc),
                meta_json={"intent_label": "Validacion de propuesta"},
            )
            return {"assistant_message": message, "kind": "error", "intent_label": "Validacion de propuesta"}
        return _proposal_response(db, conversation, user, action_key, input_json, preview_json, intent_label)
    return _query_response(db, conversation, user, clean_prompt)


def confirm_action_run(db: Session, user: models.User, action_run: models.AssistantActionRun) -> dict[str, Any]:
    conversation = get_conversation(db, action_run.conversation_id, user.id)
    if conversation is None:
        raise AssistantError("No pude abrir la conversacion asociada a esa accion.")

    intent_label = assistant_action_label(action_run.action_key)
    required_permissions = ASSISTANT_SAFE_ACTION_PERMISSIONS.get(action_run.action_key, ("assistant.execute",))
    missing_permissions = _assistant_missing_permissions(user, required_permissions)
    if missing_permissions:
        return _blocked_response(db, conversation, intent_label, missing_permissions)

    if action_run.status != "preview":
        message = create_message(
            db,
            conversation,
            role="assistant",
            kind="warning",
            content=f"La accion '{intent_label}' ya no esta en preview. Estado actual: {action_run.status}.",
            meta_json={"intent_label": intent_label, "action_run_id": action_run.id},
        )
        return {"assistant_message": message, "kind": "warning", "intent_label": intent_label}

    payload = action_run.input_json if isinstance(action_run.input_json, dict) else {}
    created_item: Any = None
    redirect_path = "/assistant"
    target_entity = None
    try:
        if action_run.action_key == "create_client":
            created_item = crud.create_client(db, payload)
            redirect_path = f"/clients/{created_item.id}/edit"
            target_entity = "client"
        elif action_run.action_key == "create_project":
            created_item = crud.create_project(db, payload)
            redirect_path = f"/projects/{created_item.id}"
            target_entity = "project"
        elif action_run.action_key == "create_budget_draft":
            project = crud.get_project(db, int(payload["project_id"]))
            if project is None:
                raise AssistantError("El proyecto de este presupuesto ya no existe.")
            created_item = crud.create_budget(db, project, str(payload["title"]))
            redirect_path = f"/budgets/{created_item.id}"
            target_entity = "budget"
        elif action_run.action_key == "add_budget_chapter":
            budget = crud.get_budget(db, int(payload["budget_id"]))
            if budget is None:
                raise AssistantError("El presupuesto asociado al capitulo ya no existe.")
            chapter_payload = {key: value for key, value in payload.items() if key != "budget_id"}
            created_item = crud.create_budget_chapter(db, budget, chapter_payload)
            redirect_path = f"/chapters/{created_item.id}"
            target_entity = "budget_chapter"
        elif action_run.action_key == "create_purchase_request_draft":
            created_item = crud.create_purchase_request(db, payload)
            redirect_path = f"/purchases/{created_item.id}"
            target_entity = "purchase_request"
        else:
            raise AssistantError("La accion solicitada no esta soportada en esta version.")
    except Exception as exc:
        action_run.status = "error"
        action_run.error_message = str(exc)
        action_run.confirmed_by_user_id = user.id
        action_run.confirmed_at = _assistant_now()
        action_run.executed_at = _assistant_now()
        db.commit()
        db.refresh(action_run)
        message = create_message(
            db,
            conversation,
            role="assistant",
            kind="error",
            content=f"No pude ejecutar la accion segura: {exc}",
            meta_json={"intent_label": intent_label, "action_run_id": action_run.id},
        )
        return {"assistant_message": message, "kind": "error", "intent_label": intent_label, "action_run": action_run}

    action_run.status = "executed"
    action_run.target_entity = target_entity
    action_run.target_entity_id = created_item.id if created_item else None
    action_run.result_json = {
        "redirect_path": redirect_path,
        "entity": target_entity,
        "entity_id": created_item.id if created_item else None,
        "label": getattr(created_item, "name", None) or getattr(created_item, "title", None) or getattr(created_item, "description", None),
    }
    action_run.confirmed_by_user_id = user.id
    action_run.confirmed_at = _assistant_now()
    action_run.executed_at = _assistant_now()
    db.commit()
    db.refresh(action_run)

    label = action_run.result_json.get("label") if isinstance(action_run.result_json, dict) else None
    content = _assistant_summary_text(
        [
            f"Accion ejecutada: {intent_label}.",
            f"- Entidad: {target_entity}",
            f"- ID creado: {created_item.id if created_item else '-'}",
            f"- Referencia: {label or '-'}",
            f"- Ruta sugerida: {redirect_path}",
        ]
    )
    message = create_message(
        db,
        conversation,
        role="assistant",
        kind="execution",
        content=content,
        meta_json={"intent_label": intent_label, "action_run_id": action_run.id, "result": action_run.result_json},
    )
    return {
        "assistant_message": message,
        "kind": "execution",
        "intent_label": intent_label,
        "action_run": action_run,
        "created_item": created_item,
    }

