from __future__ import annotations

import json

from datetime import datetime, timezone

import httpx
from sqlalchemy.orm import Session, joinedload, selectinload

from app import models
from app.config import settings


def list_tools(db: Session, only_enabled: bool = False) -> list[models.Tool]:

    query = db.query(models.Tool).order_by(models.Tool.category, models.Tool.name)

    if only_enabled:

        query = query.filter(models.Tool.is_enabled.is_(True))

    return query.all()

def get_tool(db: Session, tool_id: int) -> models.Tool | None:

    return db.query(models.Tool).options(selectinload(models.Tool.executions).joinedload(models.ToolExecution.user)).filter(models.Tool.id == tool_id).first()

def create_tool(db: Session, data: dict[str, object]) -> models.Tool:

    tool = models.Tool(**data)

    db.add(tool)

    db.commit()

    db.refresh(tool)

    return tool

def update_tool(db: Session, tool: models.Tool, data: dict[str, object]) -> models.Tool:

    for key, value in data.items():

        setattr(tool, key, value)

    db.commit()

    db.refresh(tool)

    return tool

def parse_tool_schema(raw_value: str | None) -> list[dict[str, object]] | dict | None:

    if not raw_value:

        return None

    try:

        return json.loads(raw_value)

    except json.JSONDecodeError:

        return None

def _tool_request_url(webhook_path: str) -> str:

    clean_path = (webhook_path or "").strip()

    if clean_path.startswith(("http://", "https://")):

        return clean_path

    if not clean_path.startswith("/"):

        clean_path = f"/{clean_path}"

    return f"{settings.n8n_base_url.rstrip('/')}{clean_path}"

def _tool_error_message(exc: Exception, request_url: str) -> str:

    if isinstance(exc, httpx.HTTPStatusError):

        status_code = exc.response.status_code

        body = exc.response.text.strip()

        body_excerpt = body[:280] + ("..." if len(body) > 280 else "")

        if status_code in {401, 403}:

            detail = "n8n rechazo la autenticacion o la automation key."

        elif status_code == 404:

            detail = "el webhook no existe en n8n o la path configurada no coincide."

        elif status_code >= 500:

            detail = "n8n respondio con error interno."

        else:

            detail = "n8n rechazo el request."

        return f"HTTP {status_code} en {request_url}: {detail} Body={body_excerpt or '<vacio>'}"

    if isinstance(exc, (httpx.ConnectTimeout, httpx.ReadTimeout, httpx.WriteTimeout, httpx.PoolTimeout)):

        return f"Timeout llamando a n8n en {request_url}. Revisa disponibilidad del webhook y tiempo de respuesta."

    if isinstance(exc, httpx.ConnectError):

        raw_detail = str(exc.__cause__ or exc).strip() or str(exc)

        normalized = raw_detail.lower()

        if "no address associated with hostname" in normalized or "name or service not known" in normalized or "getaddrinfo failed" in normalized:

            return f"No pude resolver el host de n8n para {request_url}. Revisa N8N_BASE_URL y la red disponible. Detalle: {raw_detail}"

        if "connection refused" in normalized:

            return f"n8n no acepto la conexion en {request_url}. Revisa que el servicio este levantado y escuchando. Detalle: {raw_detail}"

        return f"No pude conectar con n8n en {request_url}. Detalle: {raw_detail}"

    if isinstance(exc, httpx.RequestError):

        return f"Fallo la llamada HTTP hacia n8n en {request_url}. Detalle: {str(exc).strip() or exc.__class__.__name__}"

    return str(exc)

def execute_tool(db: Session, tool: models.Tool, user: models.User, payload: dict[str, object]) -> models.ToolExecution:

    execution = models.ToolExecution(tool_id=tool.id, user_id=user.id, status="pending", input_json=payload)

    db.add(execution)

    db.commit()

    db.refresh(execution)



    started_at = datetime.now(timezone.utc)

    request_url = _tool_request_url(tool.n8n_webhook_path)

    try:

        response = httpx.post(

            request_url,

            headers={

                "Content-Type": "application/json",

                "X-CONAVRE-AUTOMATION-KEY": settings.n8n_automation_key,

                "X-CONAVRE-USER": user.username,

            },

            json=payload,

            timeout=30.0,

        )

        response.raise_for_status()

        output: dict | list | None

        try:

            output = response.json()

        except ValueError:

            output = {"text": response.text}

        execution.status = "success"

        execution.output_json = output

        execution.error_message = None

    except Exception as exc:

        execution.status = "error"

        execution.error_message = _tool_error_message(exc, request_url)

        execution.output_json = None

    execution.duration_ms = int((datetime.now(timezone.utc) - started_at).total_seconds() * 1000)

    db.commit()

    db.refresh(execution)

    return execution

def recent_tool_executions(db: Session, tool_id: int, limit: int = 20) -> list[models.ToolExecution]:

    return db.query(models.ToolExecution).options(joinedload(models.ToolExecution.user)).filter(models.ToolExecution.tool_id == tool_id).order_by(models.ToolExecution.created_at.desc()).limit(limit).all()

__all__ = [
    "list_tools",
    "get_tool",
    "create_tool",
    "update_tool",
    "parse_tool_schema",
    "execute_tool",
    "recent_tool_executions",
]
