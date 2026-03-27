from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy.orm import Session, joinedload

from app import models
from app.config import settings


DOCS_ALLOWED_MIME_TYPES = {
    "application/pdf",
    "application/x-pdf",
    "application/dwg",
    "application/x-dwg",
    "image/vnd.dwg",
    "image/x-dwg",
    "drawing/x-dwg",
    "application/acad",
    "application/x-acad",
    "application/autocad_dwg",
    "application/octet-stream",
}

DOCS_FAMILIES = [
    "planos",
    "memorias_calculo",
    "regulatorio",
    "cliente_entregables",
    "taller_ejecucion",
    "soporte_respaldo",
]

DOCS_DOC_TYPES = {
    "planos": ["arreglo_general", "electricidad", "estructura", "sistemas", "otro"],
    "memorias_calculo": ["estructural", "bita", "estabilidad", "electrica", "otro"],
    "regulatorio": ["requisito", "presentacion", "aprobacion", "observacion", "certificado", "otro"],
    "cliente_entregables": ["plano_emitido", "memoria_emitida", "entrega_final", "dossier", "otro"],
    "taller_ejecucion": ["plano_vigente_taller", "documento_operativo", "instruccion_tecnica", "otro"],
    "soporte_respaldo": ["anexo", "imagen", "respaldo_tecnico", "correspondencia", "otro"],
}

DOC_STATUSES = ["draft", "current", "delivered", "submitted", "approved", "obsolete"]

DOC_FILE_FORMATS = ["pdf", "dwg"]

DOC_USAGES = ["internal", "workshop", "client", "regulatory", "administrative"]

def docs_detect_file_format(filename: str | None) -> str | None:
    suffix = Path(filename or "").suffix.lower()
    if suffix == ".pdf":
        return "pdf"
    if suffix == ".dwg":
        return "dwg"
    return None

def docs_content_type_for_format(file_format: str, content_type: str | None = None) -> str:
    if content_type and content_type in DOCS_ALLOWED_MIME_TYPES:
        return content_type
    if file_format == "pdf":
        return "application/pdf"
    if file_format == "dwg":
        return "application/acad"
    return content_type or "application/octet-stream"

def docs_doc_types_for_family(family: str) -> list[str]:
    return DOCS_DOC_TYPES.get(family, ["otro"])

def docs_validate_metadata(family: str, doc_type: str, status: str, file_format: str, usage: str) -> None:
    if family not in DOCS_FAMILIES:
        raise ValueError("La familia documental no es valida.")
    if doc_type not in docs_doc_types_for_family(family):
        raise ValueError("El tipo documental no es valido para la familia elegida.")
    if status not in DOC_STATUSES:
        raise ValueError("El estado documental no es valido.")
    if file_format not in DOC_FILE_FORMATS:
        raise ValueError("El formato documental no es valido.")
    if usage not in DOC_USAGES:
        raise ValueError("El uso documental no es valido.")

def list_docs_models(db: Session) -> list[models.DocsModel]:

    return db.query(models.DocsModel).order_by(models.DocsModel.name).all()

def create_docs_model(db: Session, name: str, description: str | None) -> models.DocsModel:

    item = models.DocsModel(name=name.strip(), description=(description or "").strip() or None)

    db.add(item)

    db.commit()

    db.refresh(item)

    return item

def toggle_docs_model(db: Session, item: models.DocsModel) -> models.DocsModel:

    item.is_active = not item.is_active

    db.commit()

    db.refresh(item)

    return item

def list_docs_files(
    db: Session,
    project_id: int | None = None,
    family: str | None = None,
    status: str | None = None,
    usage: str | None = None,
    include_deleted: bool = False,
) -> list[models.DocsFile]:
    query = db.query(models.DocsFile).options(
        joinedload(models.DocsFile.project),
        joinedload(models.DocsFile.model),
        joinedload(models.DocsFile.uploaded_by_user),
    )
    if not include_deleted:
        query = query.filter(models.DocsFile.deleted_at.is_(None))
    if project_id is not None:
        query = query.filter(models.DocsFile.project_id == project_id)
    if family:
        query = query.filter(models.DocsFile.family == family)
    if status:
        query = query.filter(models.DocsFile.status == status)
    if usage:
        query = query.filter(models.DocsFile.usage == usage)
    return query.order_by(models.DocsFile.created_at.desc()).all()

def list_deleted_docs_files(db: Session) -> list[models.DocsFile]:
    return db.query(models.DocsFile).options(
        joinedload(models.DocsFile.project),
        joinedload(models.DocsFile.uploaded_by_user),
    ).filter(models.DocsFile.deleted_at.is_not(None)).order_by(models.DocsFile.deleted_at.desc(), models.DocsFile.created_at.desc()).all()

def get_docs_file(db: Session, file_id: int, include_deleted: bool = False) -> models.DocsFile | None:
    query = db.query(models.DocsFile).options(
        joinedload(models.DocsFile.project),
        joinedload(models.DocsFile.model),
        joinedload(models.DocsFile.uploaded_by_user),
    ).filter(models.DocsFile.id == file_id)
    if not include_deleted:
        query = query.filter(models.DocsFile.deleted_at.is_(None))
    return query.first()

def create_docs_file(
    db: Session,
    project_id: int,
    title: str,
    description: str | None,
    family: str,
    doc_type: str,
    status: str,
    file_format: str,
    usage: str,
    visible_in_workshop: bool,
    original_filename: str,
    storage_filename: str,
    content_type: str | None,
    size_bytes: int,
    uploaded_by_user_id: int | None,
) -> models.DocsFile:
    docs_validate_metadata(family, doc_type, status, file_format, usage)
    file = models.DocsFile(
        project_id=project_id,
        model_id=None,
        title=title.strip(),
        description=(description or "").strip() or None,
        family=family,
        doc_type=doc_type,
        status=status,
        file_format=file_format,
        usage=usage,
        visible_in_workshop=visible_in_workshop,
        original_filename=original_filename,
        storage_filename=storage_filename,
        content_type=docs_content_type_for_format(file_format, content_type),
        size_bytes=size_bytes,
        uploaded_by_user_id=uploaded_by_user_id,
    )
    db.add(file)
    db.commit()
    db.refresh(file)
    return file

def update_docs_file_metadata(
    db: Session,
    item: models.DocsFile,
    title: str,
    description: str | None,
    status: str,
    usage: str,
    visible_in_workshop: bool,
) -> models.DocsFile:
    docs_validate_metadata(item.family, item.doc_type, status, item.file_format, usage)
    item.title = title.strip()
    item.description = (description or "").strip() or None
    item.status = status
    item.usage = usage
    item.visible_in_workshop = visible_in_workshop
    db.commit()
    db.refresh(item)
    return item

def soft_delete_docs_file(db: Session, item: models.DocsFile) -> models.DocsFile:
    item.deleted_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(item)
    return item

def restore_docs_file(db: Session, item: models.DocsFile) -> models.DocsFile:
    item.deleted_at = None
    db.commit()
    db.refresh(item)
    return item

def delete_docs_file_permanently(db: Session, item: models.DocsFile) -> None:
    file_path = settings.docs_upload_dir / item.storage_filename
    if file_path.exists():
        file_path.unlink()
    db.delete(item)
    db.commit()

def get_docs_model(db: Session, model_id: int) -> models.DocsModel | None:

    return db.query(models.DocsModel).filter(models.DocsModel.id == model_id).first()

__all__ = [
    "DOCS_ALLOWED_MIME_TYPES",
    "DOCS_FAMILIES",
    "DOCS_DOC_TYPES",
    "DOC_STATUSES",
    "DOC_FILE_FORMATS",
    "DOC_USAGES",
    "docs_detect_file_format",
    "docs_content_type_for_format",
    "docs_doc_types_for_family",
    "docs_validate_metadata",
    "list_docs_models",
    "create_docs_model",
    "toggle_docs_model",
    "list_docs_files",
    "list_deleted_docs_files",
    "get_docs_file",
    "create_docs_file",
    "update_docs_file_metadata",
    "soft_delete_docs_file",
    "restore_docs_file",
    "delete_docs_file_permanently",
    "get_docs_model",
]
