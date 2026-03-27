from __future__ import annotations

from datetime import date
from io import BytesIO

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import HTMLResponse, StreamingResponse
from openpyxl import Workbook
from sqlalchemy.orm import Session

from app import crud
from app.auth import create_audit_log, flash, require_permission
from app.db import get_db
from app.routers.web_shared import go, render, required_text


router = APIRouter()


def attendance_return_path(year: int | None = None, month: int | None = None) -> str:
    if year and month:
        return f"/attendance?year={year}&month={month}"
    return "/attendance"


def attendance_excel_response(events, year: int, month: int) -> StreamingResponse:
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Asistencia"
    sheet.append(["Usuario", "Timestamp", "Tipo", "Origen", "Dispositivo", "Anulada", "Motivo"])
    for event in events:
        if event.ts.year == year and event.ts.month == month:
            sheet.append([event.user.username, event.ts.isoformat(), event.event_type, event.source, event.device_label, "Si" if event.is_voided else "No", event.void_reason])
    output = BytesIO()
    workbook.save(output)
    output.seek(0)
    return StreamingResponse(output, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", headers={"Content-Disposition": f'attachment; filename="attendance_{year}_{month:02d}.xlsx"'})


@router.get("/attendance", response_class=HTMLResponse)
def attendance_index(request: Request, db: Session = Depends(get_db), year: int | None = None, month: int | None = None):
    user = require_permission(request, db, "attendance.manage")
    today = date.today()
    selected_year = year or today.year
    selected_month = month or today.month
    return render(request, db, "attendance/index.html", user=user, selected_year=selected_year, selected_month=selected_month, **crud.attendance_overview_context(db, today, selected_year, selected_month))


@router.get("/attendance/kiosk", response_class=HTMLResponse)
def attendance_kiosk(request: Request, db: Session = Depends(get_db)):
    return render(request, db, "attendance/kiosk.html", **crud.attendance_kiosk_context(db, date.today()))


@router.post("/attendance/kiosk/punch")
def attendance_kiosk_punch(request: Request, username: str = Form(...), password: str = Form(...), event_type: str = Form(...), device_label: str | None = Form(None), note: str | None = Form(None), db: Session = Depends(get_db)):
    user = crud.authenticate_user(db, username, password)
    if user is None:
        crud.create_attendance_kiosk_log(db, None, "failed", "bad_credentials", {"username": username}, request.client.host if request.client else None, request.headers.get("user-agent"), device_label)
        flash(request, "No pudimos validar tu usuario o clave. Revisa los datos e intenta otra vez.", "error")
        return go("/attendance/kiosk")
    if user.must_change_password:
        crud.create_attendance_kiosk_log(db, user.id, "blocked", "must_change_password", None, request.client.host if request.client else None, request.headers.get("user-agent"), device_label)
        flash(request, "Debe cambiar su clave antes de usar el kiosk. Primero ingresa a la aplicacion y actualizala.", "error")
        return go("/attendance/kiosk")
    last_event = crud.last_attendance_event_for_user(db, user.id)
    if last_event and last_event.event_type == event_type:
        crud.create_attendance_kiosk_log(db, user.id, "blocked", "duplicate_punch", {"event_type": event_type}, request.client.host if request.client else None, request.headers.get("user-agent"), device_label)
        expected_event = "salida" if event_type == "IN" else "entrada"
        flash(request, f"La ultima marcacion activa ya es {event_type}. Si ya marcaste, tu siguiente paso es registrar la {expected_event}. Si fue un error, avisa a administracion.", "error")
        return go("/attendance/kiosk")
    event = crud.create_attendance_event(db, user.id, event_type, "kiosk", device_label, note)
    crud.create_attendance_kiosk_log(db, user.id, "punch", event_type.lower(), {"event_id": event.id}, request.client.host if request.client else None, request.headers.get("user-agent"), device_label)
    create_audit_log(db, request, user, "create", "attendance_event", event.id, event_type)
    next_step = "salida" if event_type == "IN" else "retiro del kiosk"
    flash(request, f"Marcacion {event_type} registrada para {user.username}. Registrada a las {event.ts.strftime('%H:%M')}. Siguiente paso esperado: {next_step}.", "success")
    return go("/attendance/kiosk")


@router.post("/attendance/{event_id}/void")
def attendance_void(request: Request, event_id: int, reason: str | None = Form(None), year: int | None = Form(None), month: int | None = Form(None), db: Session = Depends(get_db)):
    user = require_permission(request, db, "attendance.manage")
    redirect_path = attendance_return_path(year, month)
    try:
        clean_reason = required_text(reason, "El motivo de anulacion")
    except ValueError as exc:
        flash(request, str(exc), "error")
        return go(redirect_path)
    event = crud.get_attendance_event(db, event_id)
    if event:
        crud.void_attendance_event(db, event, user.id, clean_reason)
        create_audit_log(db, request, user, "void", "attendance_event", event.id, clean_reason)
        flash(request, "Marcacion anulada. El motivo quedo visible para futuras revisiones del periodo.", "success")
    return go(redirect_path)


@router.post("/attendance/closures")
def attendance_closure_create(request: Request, year: int = Form(...), month: int = Form(...), notes: str | None = Form(None), db: Session = Depends(get_db)):
    user = require_permission(request, db, "attendance.manage")
    closure = crud.close_attendance_month(db, year, month, user.id, notes)
    create_audit_log(db, request, user, "close", "attendance_month_closure", closure.id, f"{year}-{month}")
    flash(request, "Periodo de asistencia cerrado. Ya puedes exportarlo o revisar su historial sin perder el contexto.", "success")
    return go(attendance_return_path(year, month))


@router.get("/attendance/export")
def attendance_export(request: Request, year: int, month: int, db: Session = Depends(get_db)):
    user = require_permission(request, db, "attendance.manage")
    create_audit_log(db, request, user, "export", "attendance", None, f"{year}-{month}")
    return attendance_excel_response(crud.attendance_period_events(db, year, month), year, month)
