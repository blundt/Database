from __future__ import annotations

from datetime import date
from decimal import Decimal, InvalidOperation

from fastapi import Request
from fastapi.responses import RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy.orm import Session

from app import models
from app.auth import template_context
from app.config import settings


templates = Jinja2Templates(directory=str(settings.templates_dir))


DOCS_FAMILY_LABELS = {
    "planos": "Planos",
    "memorias_calculo": "Memorias de calculo",
    "regulatorio": "Regulatorio / Directemar",
    "cliente_entregables": "Cliente / entregables",
    "taller_ejecucion": "Taller / ejecucion",
    "soporte_respaldo": "Soporte / respaldo",
}

DOCS_DOC_TYPE_LABELS = {
    "arreglo_general": "Arreglo general",
    "electricidad": "Electricidad",
    "estructura": "Estructura",
    "sistemas": "Sistemas",
    "otro": "Otro",
    "estructural": "Estructural",
    "bita": "Bita",
    "estabilidad": "Estabilidad",
    "electrica": "Electrica",
    "requisito": "Requisito",
    "presentacion": "Presentacion",
    "aprobacion": "Aprobacion",
    "observacion": "Observacion",
    "certificado": "Certificado",
    "plano_emitido": "Plano emitido",
    "memoria_emitida": "Memoria emitida",
    "entrega_final": "Entrega final",
    "dossier": "Dossier",
    "plano_vigente_taller": "Plano vigente para taller",
    "documento_operativo": "Documento operativo",
    "instruccion_tecnica": "Instruccion tecnica",
    "anexo": "Anexo",
    "imagen": "Imagen",
    "respaldo_tecnico": "Respaldo tecnico",
    "correspondencia": "Correspondencia",
}

DOCS_STATUS_LABELS = {
    "draft": "Borrador",
    "current": "Vigente",
    "delivered": "Entregado",
    "submitted": "Presentado",
    "approved": "Aprobado",
    "obsolete": "Obsoleto",
}

DOCS_USAGE_LABELS = {
    "internal": "Interno",
    "workshop": "Taller",
    "client": "Cliente",
    "regulatory": "Regulatorio",
    "administrative": "Administrativo",
}

DOCS_FORMAT_LABELS = {
    "pdf": "PDF",
    "dwg": "DWG",
}


def render(request: Request, db: Session, template_name: str, user: models.User | None = None, **context):
    return templates.TemplateResponse(template_name, template_context(request, db, user=user, **context))


def go(path: str) -> RedirectResponse:
    return RedirectResponse(path, status_code=303)


def text_or_none(value: str | None) -> str | None:
    if value is None:
        return None
    value = value.strip()
    return value or None


def int_or_none(value: str | None) -> int | None:
    if value in (None, ""):
        return None
    return int(value)


def decimal_or_none(value: str | None) -> Decimal | None:
    if value in (None, ""):
        return None
    try:
        return Decimal(value)
    except (InvalidOperation, TypeError):
        return None


def date_or_none(value: str | None) -> date | None:
    if not value:
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        return None


def checked(value: str | None) -> bool:
    return value == "on"


def required_text(value: str | None, field_label: str) -> str:
    cleaned = (value or "").strip()
    if not cleaned:
        raise ValueError(f"{field_label} es obligatorio.")
    return cleaned


def parse_non_negative_decimal(value: str | None, field_label: str, allow_blank: bool = False) -> Decimal | None:
    if value in (None, ""):
        if allow_blank:
            return None
        raise ValueError(f"{field_label} es obligatorio.")
    amount = decimal_or_none(value)
    if amount is None:
        raise ValueError(f"{field_label} no es valido.")
    if amount < 0:
        raise ValueError(f"{field_label} no puede ser negativo.")
    return amount


def parse_positive_decimal(value: str | None, field_label: str) -> Decimal:
    amount = parse_non_negative_decimal(value, field_label, allow_blank=False)
    if amount is None or amount <= 0:
        raise ValueError(f"{field_label} debe ser mayor que cero.")
    return amount


def parse_non_negative_int(value: str | None, field_label: str, allow_blank: bool = False, minimum: int = 0) -> int | None:
    if value in (None, ""):
        if allow_blank:
            return None
        raise ValueError(f"{field_label} es obligatorio.")
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        raise ValueError(f"{field_label} no es valido.") from None
    if parsed < minimum:
        comparator = "mayor que cero" if minimum == 1 else f"mayor o igual a {minimum}"
        raise ValueError(f"{field_label} debe ser {comparator}.")
    return parsed
