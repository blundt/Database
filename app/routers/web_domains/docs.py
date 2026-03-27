from __future__ import annotations

from datetime import datetime
from urllib.parse import urlencode

from fastapi import APIRouter, Depends, File, Form, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse
from sqlalchemy.orm import Session

from app import crud
from app.auth import create_audit_log, flash, require_permission
from app.config import settings
from app.db import get_db
from app.routers.web_shared import (
    DOCS_DOC_TYPE_LABELS,
    DOCS_FAMILY_LABELS,
    DOCS_FORMAT_LABELS,
    DOCS_STATUS_LABELS,
    DOCS_USAGE_LABELS,
    checked,
    go,
    int_or_none,
    render,
    required_text,
    text_or_none,
)


router = APIRouter()


@router.get("/docs", response_class=HTMLResponse)
def docs_list(request: Request, db: Session = Depends(get_db)):
    user = require_permission(request, db, "docs.manage")
    projects = crud.active_projects(db)
    selected_project_id = int_or_none(request.query_params.get("project_id"))
    selected_family = text_or_none(request.query_params.get("family"))
    selected_status = text_or_none(request.query_params.get("status"))
    selected_usage = text_or_none(request.query_params.get("usage"))
    selected_q = text_or_none(request.query_params.get("q"))
    selected_sort = text_or_none(request.query_params.get("sort")) or "date"
    if selected_family and selected_family not in crud.DOCS_FAMILIES:
        selected_family = None
    if selected_status and selected_status not in crud.DOC_STATUSES:
        selected_status = None
    if selected_usage and selected_usage not in crud.DOC_USAGES:
        selected_usage = None
    if selected_sort not in {"date", "project", "status"}:
        selected_sort = "date"

    items = crud.list_docs_files(db, project_id=selected_project_id, family=selected_family, status=selected_status, usage=selected_usage)
    if selected_q:
        q_lower = selected_q.lower()
        items = [item for item in items if q_lower in (item.title or "").lower()]

    if selected_sort == "project":
        items = sorted(items, key=lambda item: ((item.project.name.lower() if item.project else "zzzz"), item.title.lower(), item.created_at), reverse=False)
    elif selected_sort == "status":
        items = sorted(items, key=lambda item: (DOCS_STATUS_LABELS.get(item.status, item.status), item.title.lower(), item.created_at), reverse=False)
    else:
        items = sorted(items, key=lambda item: (item.created_at or datetime.min), reverse=True)

    current_query = {
        "project_id": str(selected_project_id) if selected_project_id is not None else None,
        "family": selected_family,
        "status": selected_status,
        "usage": selected_usage,
        "q": selected_q,
        "sort": selected_sort if selected_sort != "date" else None,
    }

    def docs_query_url(**overrides: str | None) -> str:
        params = current_query.copy()
        for key, value in overrides.items():
            params[key] = value
        encoded = urlencode([(key, value) for key, value in params.items() if value not in (None, "")])
        return f"/docs?{encoded}" if encoded else "/docs"

    selected_project = next((project for project in projects if project.id == selected_project_id), None)
    active_filters: list[dict[str, str]] = []
    if selected_project:
        active_filters.append({"label": "Proyecto", "value": selected_project.name, "remove_url": docs_query_url(project_id=None)})
    if selected_family:
        active_filters.append({"label": "Familia", "value": DOCS_FAMILY_LABELS.get(selected_family, selected_family), "remove_url": docs_query_url(family=None)})
    if selected_status:
        active_filters.append({"label": "Estado", "value": DOCS_STATUS_LABELS.get(selected_status, selected_status), "remove_url": docs_query_url(status=None)})
    if selected_usage:
        active_filters.append({"label": "Uso", "value": DOCS_USAGE_LABELS.get(selected_usage, selected_usage), "remove_url": docs_query_url(usage=None)})
    if selected_q:
        active_filters.append({"label": "Busqueda", "value": selected_q, "remove_url": docs_query_url(q=None)})

    return render(
        request,
        db,
        "docs/list.html",
        user=user,
        items=items,
        projects=projects,
        selected_project_id=selected_project_id,
        selected_family=selected_family,
        selected_status=selected_status,
        selected_usage=selected_usage,
        selected_q=selected_q,
        selected_sort=selected_sort,
        active_filters=active_filters,
        clear_filters_url=docs_query_url(project_id=None, family=None, status=None, usage=None, q=None),
        sort_date_url=docs_query_url(sort=None),
        sort_project_url=docs_query_url(sort="project"),
        sort_status_url=docs_query_url(sort="status"),
        family_options=crud.DOCS_FAMILIES,
        family_labels=DOCS_FAMILY_LABELS,
        doc_type_options=crud.DOCS_DOC_TYPES,
        doc_type_labels=DOCS_DOC_TYPE_LABELS,
        status_options=crud.DOC_STATUSES,
        status_labels=DOCS_STATUS_LABELS,
        usage_options=crud.DOC_USAGES,
        usage_labels=DOCS_USAGE_LABELS,
        format_labels=DOCS_FORMAT_LABELS,
    )


@router.get("/docs/models", response_class=HTMLResponse)
def docs_models(request: Request, db: Session = Depends(get_db)):
    user = require_permission(request, db, "docs.manage")
    return render(request, db, "docs/models.html", user=user, items=crud.list_docs_models(db))


@router.post("/docs/models")
def docs_models_create(request: Request, name: str = Form(...), description: str | None = Form(None), db: Session = Depends(get_db)):
    user = require_permission(request, db, "docs.manage")
    item = crud.create_docs_model(db, name, description)
    create_audit_log(db, request, user, "create", "docs_model", item.id, item.name)
    return go("/docs/models")


@router.post("/docs/models/{model_id}/toggle")
def docs_models_toggle(request: Request, model_id: int, db: Session = Depends(get_db)):
    user = require_permission(request, db, "docs.manage")
    item = crud.get_docs_model(db, model_id)
    if item:
        crud.toggle_docs_model(db, item)
        create_audit_log(db, request, user, "toggle", "docs_model", item.id, f"Activo={item.is_active}")
    return go("/docs/models")


@router.post("/docs/upload")
async def docs_upload(
    request: Request,
    project_id: str = Form(...),
    family: str = Form(...),
    doc_type: str = Form(...),
    status: str = Form(...),
    usage: str = Form(...),
    visible_in_workshop: str | None = Form(None),
    title: str = Form(...),
    description: str | None = Form(None),
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
):
    user = require_permission(request, db, "docs.manage")
    project_value = int_or_none(project_id)
    if project_value is None:
        flash(request, "Selecciona un proyecto para el documento.", "error")
        return go("/docs")
    project = crud.get_project(db, project_value)
    if project is None:
        flash(request, "Selecciona un proyecto valido para el documento.", "error")
        return go("/docs")
    try:
        clean_title = required_text(title, "El titulo")
        clean_family = required_text(family, "La familia documental")
        clean_doc_type = required_text(doc_type, "El tipo documental")
        clean_status = required_text(status, "El estado documental")
        clean_usage = required_text(usage, "El uso documental")
    except ValueError as exc:
        flash(request, str(exc), "error")
        return go(f"/docs?project_id={project.id}")
    file_format = crud.docs_detect_file_format(file.filename)
    data = await file.read()
    if file_format is None or len(data) > settings.docs_max_upload_size:
        flash(request, "Solo se admiten PDF o DWG en Docs.", "error")
        return go(f"/docs?project_id={project.id}")
    if file.content_type and file.content_type not in crud.DOCS_ALLOWED_MIME_TYPES:
        flash(request, "El tipo de archivo enviado no es valido para Docs.", "error")
        return go(f"/docs?project_id={project.id}")
    try:
        crud.docs_validate_metadata(clean_family, clean_doc_type, clean_status, file_format, clean_usage)
    except ValueError as exc:
        flash(request, str(exc), "error")
        return go(f"/docs?project_id={project.id}")
    storage_filename = crud.store_upload(settings.docs_upload_dir, file.filename, data)
    item = crud.create_docs_file(
        db,
        project.id,
        clean_title,
        description,
        clean_family,
        clean_doc_type,
        clean_status,
        file_format,
        clean_usage,
        checked(visible_in_workshop),
        file.filename,
        storage_filename,
        file.content_type,
        len(data),
        user.id,
    )
    create_audit_log(db, request, user, "create", "docs_file", item.id, item.original_filename)
    return go(f"/docs/{item.id}")


@router.get("/docs/trash", response_class=HTMLResponse)
def docs_trash(request: Request, db: Session = Depends(get_db)):
    user = require_permission(request, db, "docs.manage")
    return render(
        request,
        db,
        "docs/trash.html",
        user=user,
        items=crud.list_deleted_docs_files(db),
        family_labels=DOCS_FAMILY_LABELS,
        status_labels=DOCS_STATUS_LABELS,
        usage_labels=DOCS_USAGE_LABELS,
        format_labels=DOCS_FORMAT_LABELS,
    )


@router.post("/docs/{file_id}/edit")
def docs_edit(
    request: Request,
    file_id: int,
    title: str = Form(...),
    description: str | None = Form(None),
    status: str = Form(...),
    usage: str = Form(...),
    visible_in_workshop: str | None = Form(None),
    return_to: str | None = Form(None),
    db: Session = Depends(get_db),
):
    user = require_permission(request, db, "docs.manage")
    item = crud.get_docs_file(db, file_id)
    if item is None:
        flash(request, "Documento no encontrado.", "error")
        return go("/docs")
    try:
        clean_title = required_text(title, "El titulo")
        crud.update_docs_file_metadata(db, item, clean_title, description, status, usage, checked(visible_in_workshop))
    except ValueError as exc:
        flash(request, str(exc), "error")
        return go(return_to or f"/docs/{file_id}")
    create_audit_log(db, request, user, "update", "docs_file", item.id, item.original_filename)
    flash(request, "Documento actualizado.", "success")
    return go(return_to or f"/docs/{file_id}")


@router.post("/docs/{file_id}/delete")
def docs_delete(request: Request, file_id: int, return_to: str | None = Form(None), db: Session = Depends(get_db)):
    user = require_permission(request, db, "docs.manage")
    item = crud.get_docs_file(db, file_id)
    if item is None:
        flash(request, "Documento no encontrado.", "error")
        return go("/docs")
    crud.soft_delete_docs_file(db, item)
    create_audit_log(db, request, user, "delete", "docs_file", item.id, item.original_filename)
    flash(request, "Documento enviado a papelera.", "success")
    return go(return_to or "/docs")


@router.post("/docs/{file_id}/restore")
def docs_restore(request: Request, file_id: int, db: Session = Depends(get_db)):
    user = require_permission(request, db, "docs.manage")
    item = crud.get_docs_file(db, file_id, include_deleted=True)
    if item is None or item.deleted_at is None:
        flash(request, "Documento no encontrado en papelera.", "error")
        return go("/docs/trash")
    crud.restore_docs_file(db, item)
    create_audit_log(db, request, user, "restore", "docs_file", item.id, item.original_filename)
    flash(request, "Documento restaurado.", "success")
    return go("/docs/trash")


@router.post("/docs/{file_id}/delete-permanent")
def docs_delete_permanent(request: Request, file_id: int, db: Session = Depends(get_db)):
    user = require_permission(request, db, "docs.manage")
    item = crud.get_docs_file(db, file_id, include_deleted=True)
    if item is None or item.deleted_at is None:
        flash(request, "Documento no encontrado en papelera.", "error")
        return go("/docs/trash")
    original_filename = item.original_filename
    item_id = item.id
    crud.delete_docs_file_permanently(db, item)
    create_audit_log(db, request, user, "delete_permanent", "docs_file", item_id, original_filename)
    flash(request, "Documento eliminado definitivamente.", "success")
    return go("/docs/trash")


@router.get("/docs/{file_id}", response_class=HTMLResponse)
def docs_detail(request: Request, file_id: int, db: Session = Depends(get_db)):
    user = require_permission(request, db, "docs.manage")
    item = crud.get_docs_file(db, file_id)
    if item is None:
        flash(request, "Documento no encontrado.", "error")
        return go("/docs")
    return render(
        request,
        db,
        "docs/detail.html",
        user=user,
        item=item,
        family_labels=DOCS_FAMILY_LABELS,
        doc_type_labels=DOCS_DOC_TYPE_LABELS,
        status_labels=DOCS_STATUS_LABELS,
        usage_labels=DOCS_USAGE_LABELS,
        format_labels=DOCS_FORMAT_LABELS,
    )


@router.get("/docs/{file_id}/preview", response_class=HTMLResponse)
def docs_preview(request: Request, file_id: int, db: Session = Depends(get_db)):
    user = require_permission(request, db, "docs.manage")
    item = crud.get_docs_file(db, file_id)
    if item is None:
        flash(request, "Documento no encontrado.", "error")
        return go("/docs")
    return render(
        request,
        db,
        "docs/preview.html",
        user=user,
        item=item,
        preview_url=f"/docs/{item.id}/file",
        family_labels=DOCS_FAMILY_LABELS,
        doc_type_labels=DOCS_DOC_TYPE_LABELS,
        status_labels=DOCS_STATUS_LABELS,
        usage_labels=DOCS_USAGE_LABELS,
        format_labels=DOCS_FORMAT_LABELS,
    )


@router.get("/docs/{file_id}/file")
def docs_file_inline(request: Request, file_id: int, db: Session = Depends(get_db)):
    user = require_permission(request, db, "docs.manage")
    item = crud.get_docs_file(db, file_id)
    if item is None:
        flash(request, "Documento no encontrado.", "error")
        return go("/docs")
    return FileResponse(
        settings.docs_upload_dir / item.storage_filename,
        media_type=item.content_type,
        filename=item.original_filename,
        headers={"Content-Disposition": f'inline; filename="{item.original_filename}"'},
    )


@router.get("/docs/{file_id}/download")
def docs_download(request: Request, file_id: int, db: Session = Depends(get_db)):
    user = require_permission(request, db, "docs.manage")
    item = crud.get_docs_file(db, file_id)
    if item is None:
        flash(request, "Documento no encontrado.", "error")
        return go("/docs")
    return FileResponse(settings.docs_upload_dir / item.storage_filename, media_type=item.content_type, filename=item.original_filename)
