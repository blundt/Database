from __future__ import annotations

import json

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import HTMLResponse
from sqlalchemy.orm import Session

from app import crud
from app.auth import create_audit_log, flash, require_permission
from app.db import get_db
from app.routers.web_shared import checked, go, render, text_or_none


router = APIRouter()


@router.get("/tools", response_class=HTMLResponse)
def tools_list(request: Request, db: Session = Depends(get_db)):
    user = require_permission(request, db, "tools.use")
    items = [tool for tool in crud.list_tools(db, only_enabled=True) if not tool.required_permission_key or tool.required_permission_key in user.permission_keys]
    return render(request, db, "tools/list.html", user=user, items=items)


@router.get("/tools/admin", response_class=HTMLResponse)
def tools_admin(request: Request, db: Session = Depends(get_db)):
    user = require_permission(request, db, "tools.manage")
    return render(request, db, "tools/admin.html", user=user, items=crud.list_tools(db))


@router.get("/tools/admin/new", response_class=HTMLResponse)
def tools_new(request: Request, db: Session = Depends(get_db)):
    user = require_permission(request, db, "tools.manage")
    return render(request, db, "tools/form.html", user=user, item=None)


@router.post("/tools/admin/new")
def tools_create(request: Request, key: str = Form(...), name: str = Form(...), description: str | None = Form(None), category: str | None = Form(None), is_enabled: str | None = Form(None), required_permission_key: str | None = Form(None), n8n_webhook_path: str = Form(...), input_schema_json: str | None = Form(None), output_render_mode: str = Form("json"), db: Session = Depends(get_db)):
    user = require_permission(request, db, "tools.manage")
    item = crud.create_tool(db, {"key": key.strip(), "name": name.strip(), "description": text_or_none(description), "category": text_or_none(category), "is_enabled": checked(is_enabled) or is_enabled is None, "required_permission_key": text_or_none(required_permission_key), "n8n_webhook_path": n8n_webhook_path.strip(), "input_schema_json": crud.parse_tool_schema(input_schema_json), "output_render_mode": output_render_mode})
    create_audit_log(db, request, user, "create", "tool", item.id, item.name)
    return go("/tools/admin")


@router.get("/tools/admin/{tool_id}/edit", response_class=HTMLResponse)
def tools_edit(request: Request, tool_id: int, db: Session = Depends(get_db)):
    user = require_permission(request, db, "tools.manage")
    return render(request, db, "tools/form.html", user=user, item=crud.get_tool(db, tool_id))


@router.post("/tools/admin/{tool_id}/edit")
def tools_update(request: Request, tool_id: int, key: str = Form(...), name: str = Form(...), description: str | None = Form(None), category: str | None = Form(None), is_enabled: str | None = Form(None), required_permission_key: str | None = Form(None), n8n_webhook_path: str = Form(...), input_schema_json: str | None = Form(None), output_render_mode: str = Form("json"), db: Session = Depends(get_db)):
    user = require_permission(request, db, "tools.manage")
    item = crud.get_tool(db, tool_id)
    if item:
        crud.update_tool(db, item, {"key": key.strip(), "name": name.strip(), "description": text_or_none(description), "category": text_or_none(category), "is_enabled": checked(is_enabled) or is_enabled is None, "required_permission_key": text_or_none(required_permission_key), "n8n_webhook_path": n8n_webhook_path.strip(), "input_schema_json": crud.parse_tool_schema(input_schema_json), "output_render_mode": output_render_mode})
        create_audit_log(db, request, user, "update", "tool", item.id, item.name)
    return go("/tools/admin")


@router.get("/tools/{tool_id}", response_class=HTMLResponse)
def tool_detail(request: Request, tool_id: int, db: Session = Depends(get_db)):
    user = require_permission(request, db, "tools.use")
    item = crud.get_tool(db, tool_id)
    if item is None or (item.required_permission_key and item.required_permission_key not in user.permission_keys):
        flash(request, "Tool no disponible.", "error")
        return go("/tools")
    schema_fields = item.input_schema_json if isinstance(item.input_schema_json, list) else []
    return render(request, db, "tools/detail.html", user=user, item=item, executions=crud.recent_tool_executions(db, tool_id), schema_fields=schema_fields)


@router.post("/tools/{tool_id}/execute")
async def tool_execute(request: Request, tool_id: int, db: Session = Depends(get_db)):
    user = require_permission(request, db, "tools.use")
    item = crud.get_tool(db, tool_id)
    if item is None or (item.required_permission_key and item.required_permission_key not in user.permission_keys):
        return go("/tools")
    form = await request.form()
    payload: dict[str, object] = {}
    schema_fields = item.input_schema_json if isinstance(item.input_schema_json, list) else []
    if schema_fields:
        for field in schema_fields:
            if not isinstance(field, dict):
                continue
            key = str(field.get("name") or "").strip()
            if not key:
                continue
            raw = str(form.get(f"field_{key}", "")).strip()
            field_type = str(field.get("type") or "text")
            if field_type == "number":
                payload[key] = float(raw) if raw else None
            else:
                payload[key] = raw
    else:
        raw_payload = str(form.get("payload_json", "{}"))
        try:
            payload = json.loads(raw_payload or "{}")
        except json.JSONDecodeError:
            flash(request, "Payload JSON invalido.", "error")
            return go(f"/tools/{tool_id}")
    execution = crud.execute_tool(db, item, user, payload)
    create_audit_log(db, request, user, "execute", "tool", item.id, f"Execution {execution.id}: {execution.status}")
    return go(f"/tools/{tool_id}")
