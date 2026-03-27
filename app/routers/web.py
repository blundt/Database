from __future__ import annotations



from datetime import date, datetime, timedelta

from decimal import Decimal, InvalidOperation

from io import BytesIO
from types import SimpleNamespace

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile, status

from fastapi.responses import FileResponse, HTMLResponse, StreamingResponse

from openpyxl import Workbook

from reportlab.lib.pagesizes import A4

from reportlab.pdfgen import canvas

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session



from app import assistant_service, crud, models

from app.auth import (
    create_audit_log,
    flash,
    get_current_kiosk_user,
    has_any_permission,
    login_kiosk_user,
    login_user,
    logout_kiosk_user,
    logout_user,
    require_kiosk_user,
    require_login,
    require_permission,
)

from app.config import settings

from app.db import get_db
from app.crud.finance_purchases import create_purchase_request_from_budget_chapter
from app.routers.web_domains import attendance as attendance_router_module
from app.routers.web_domains import docs as docs_router_module
from app.routers.web_domains import inventory as inventory_router_module
from app.routers.web_domains import maintenance as maintenance_router_module
from app.routers.web_domains import tools as tools_router_module
from app.routers.web_shared import (
    checked,
    date_or_none,
    decimal_or_none,
    go,
    int_or_none,
    parse_non_negative_decimal,
    parse_non_negative_int,
    parse_positive_decimal,
    render,
    required_text,
    text_or_none,
)





router = APIRouter()
router.include_router(attendance_router_module.router)
router.include_router(docs_router_module.router)
router.include_router(inventory_router_module.router)
router.include_router(maintenance_router_module.router)
router.include_router(tools_router_module.router)


ADMIN_PERMISSION_KEYS = tuple(sorted(crud.ADMIN_ALL_PERMISSION_KEYS))
KIOSK_DEVICE_LABEL = "KIOSK-PRODUCTION"
KIOSK_ATTENDANCE_ACTIONS = [
    {"value": "IN", "label": "ENTRADA", "hint": "IN"},
    {"value": "OUT", "label": "SALIDA", "hint": "OUT"},
    {"value": "MEAL_OUT", "label": "SALIR A COLACION", "hint": "COLACION"},
    {"value": "MEAL_IN", "label": "VOLVER DE COLACION", "hint": "REGRESO"},
    {"value": "BREAK_START", "label": "INICIAR BREAK", "hint": "BREAK"},
    {"value": "BREAK_END", "label": "TERMINAR BREAK", "hint": "FIN BREAK"},
]
KIOSK_ATTENDANCE_GROUPS = [
    {
        "label": "Jornada",
        "tone": "shift",
        "actions": [
            {"value": "IN", "label": "ENTRADA", "hint": "IN", "position": "top"},
            {"value": "OUT", "label": "SALIDA", "hint": "OUT", "position": "bottom"},
        ],
    },
    {
        "label": "Colacion",
        "tone": "meal",
        "actions": [
            {"value": "MEAL_OUT", "label": "SALIR A COLACION", "hint": "SALIR", "position": "top"},
            {"value": "MEAL_IN", "label": "VOLVER DE COLACION", "hint": "VOLVER", "position": "bottom"},
        ],
    },
    {
        "label": "Break",
        "tone": "break",
        "actions": [
            {"value": "BREAK_START", "label": "INICIAR BREAK", "hint": "INICIO", "position": "top"},
            {"value": "BREAK_END", "label": "TERMINAR BREAK", "hint": "TERMINO", "position": "bottom"},
        ],
    },
]
KIOSK_EVENT_LABELS = {item["value"]: item["label"] for item in KIOSK_ATTENDANCE_ACTIONS}
KIOSK_IDLE_TIMEOUT_SECONDS = 30


def require_admin_module_access(request: Request, db: Session) -> models.User:

    user = require_login(request, db)
    if not has_any_permission(user, ADMIN_PERMISSION_KEYS):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Sin permisos suficientes.")
    return user

def _kiosk_active_date(active_date: str | None = None) -> date:

    return date_or_none(active_date) or date.today()


def _kiosk_allowed_project_ids(db: Session, user: models.User, active_date: date) -> set[int]:

    week_start = active_date - timedelta(days=active_date.weekday())
    week_end = week_start + timedelta(days=6)
    return {
        item.project_id
        for item in crud.list_work_plan_entries(db, week_start, week_end)
        if item.user_id == user.id and item.project_id is not None
    }


def _kiosk_docs_for_user(db: Session, user: models.User, active_date: date) -> list[models.DocsFile]:

    allowed_project_ids = _kiosk_allowed_project_ids(db, user, active_date)
    rows = [
        item
        for item in crud.list_docs_files(db, usage="workshop")
        if item.visible_in_workshop and (item.project_id is None or item.project_id in allowed_project_ids)
    ]
    rows.sort(key=lambda item: (item.created_at, item.title.lower()), reverse=True)
    return rows[:8]


def _kiosk_personal_context(db: Session, user: models.User, active_date: date) -> dict[str, object]:

    context = crud.production_kiosk_today_context(db, user, active_date)
    attendance_rows = [
        item
        for item in crud.list_attendance_events(db, active_date, active_date)
        if item.user_id == user.id and not item.is_voided
    ]
    attendance_rows.sort(key=lambda item: item.ts, reverse=True)

    weekday_names = ["Lunes", "Martes", "Miercoles", "Jueves", "Viernes", "Sabado", "Domingo"]
    human_week_days = []
    for day in context["week_days"]:
        if day["assignment_count"] <= 0:
            status_label = "Sin carga"
        elif day["planned_hours"] > 0:
            status_label = f"{day['planned_hours']} HH"
        else:
            status_label = "Con tareas"
        human_week_days.append(
            {
                **day,
                "weekday_label": weekday_names[day["date"].weekday()],
                "date_label": day["date"].strftime("%d/%m"),
                "status_label": status_label,
            }
        )

    attendance_state = crud.attendance_current_state(db, user.id, active_date)
    undo_out_state = crud.attendance_out_undo_state(db, user.id)
    allowed_actions = set(attendance_state["allowed_next_actions"])
    kiosk_attendance_groups = []
    for group in KIOSK_ATTENDANCE_GROUPS:
        kiosk_attendance_groups.append(
            {
                **group,
                "actions": [
                    {
                        **action,
                        "is_enabled": action["value"] in allowed_actions and not attendance_state["is_transition_blocked"],
                    }
                    for action in group["actions"]
                ],
            }
        )

    return {
        **context,
        "week_days": human_week_days,
        "active_date": active_date,
        "kiosk_actions": KIOSK_ATTENDANCE_ACTIONS,
        "kiosk_attendance_groups": kiosk_attendance_groups,
        "kiosk_event_labels": KIOSK_EVENT_LABELS,
        "kiosk_docs": _kiosk_docs_for_user(db, user, active_date),
        "recent_attendance_events": attendance_rows[:6],
        "attendance_state": attendance_state,
        "undo_out_state": undo_out_state,
        "kiosk_idle_timeout_seconds": KIOSK_IDLE_TIMEOUT_SECONDS,
        "current_time_label": datetime.now().strftime("%H:%M"),
    }


CATEGORY_LABELS = {

    "materials": "Materiales",

    "labor": "Mano de obra",

    "services": "Servicios",

    "subcontracts": "Subcontratos",

    "logistics": "Logistica",

    "other": "Otros costos",

}





def normalized_currency(value: str | None) -> str:

    return required_text(value, "La moneda").upper()



def task_matches_project(db: Session, task_id: int | None, project_id: int) -> bool:

    if task_id is None:

        return True

    task = crud.get_project_task(db, task_id)

    return bool(task and task.project_id == project_id)



def chapter_matches_project(db: Session, chapter_id: int | None, project_id: int) -> bool:

    if chapter_id is None:

        return True

    chapter = crud.get_chapter(db, chapter_id)

    return bool(chapter and chapter.budget and chapter.budget.project_id == project_id)





def chapter_form_data(name: str, order_no: str, duration_days: str | None, crew_size: str | None, notes: str | None, overhead_pct: str | None, profit_pct: str | None, contingency_pct: str | None) -> dict[str, object]:

    return {

        "name": name.strip(),

        "order_no": int(order_no or 1),

        "duration_days": int_or_none(duration_days),

        "crew_size": int_or_none(crew_size),

        "notes": text_or_none(notes),

        "overhead_pct": crud.decimalize(overhead_pct),

        "profit_pct": crud.decimalize(profit_pct),

        "contingency_pct": crud.decimalize(contingency_pct),

    }





def material_budget_item_payload(db: Session, description: str, unit: str | None, qty: str | None, unit_cost: str | None, notes: str | None, material_id: str | None) -> dict[str, object]:

    material = crud.get_material(db, int_or_none(material_id)) if int_or_none(material_id) else None

    unit_cost_value = decimal_or_none(unit_cost)

    return {

        "material_id": int_or_none(material_id),

        "description": (text_or_none(description) or (material.name if material else "") or "").strip(),

        "unit": (text_or_none(unit) or (material.unit if material else "un") or "un").strip(),

        "qty": crud.decimalize(qty),

        "unit_cost": unit_cost_value if unit_cost_value is not None else crud.decimalize(material.unit_cost if material else None),

        "notes": text_or_none(notes) or (material.notes if material and material.notes else None),

    }



def budget_item_payload(category: str, description: str, unit: str | None, qty: str | None, unit_cost: str | None, hours: str | None, hh_rate: str | None, factor: str | None, amount: str | None, notes: str | None, material_id: str | None) -> dict[str, object]:

    if category == "materials":

        return {

            "material_id": int_or_none(material_id),

            "description": description.strip(),

            "unit": (unit or "un").strip(),

            "qty": crud.decimalize(qty),

            "unit_cost": crud.decimalize(unit_cost),

            "notes": text_or_none(notes),

        }

    if category == "labor":

        return {

            "description": description.strip(),

            "hours": crud.decimalize(hours),

            "hh_rate": decimal_or_none(hh_rate),

            "factor": crud.decimalize(factor or "1"),

            "notes": text_or_none(notes),

        }

    if category == "services":

        return {

            "description": description.strip(),

            "unit": (unit or "serv").strip(),

            "qty": crud.decimalize(qty),

            "unit_cost": crud.decimalize(unit_cost),

            "notes": text_or_none(notes),

        }

    return {"description": description.strip(), "amount": crud.decimalize(amount), "notes": text_or_none(notes)}



def get_budget_item(db: Session, category: str, item_id: int):

    model = crud.get_budget_item_model(category)

    return db.query(model).filter(model.id == item_id).first()



def chapter_section_path(chapter_id: int, category: str) -> str:

    return f"/chapters/{chapter_id}#section-{category}"





def budget_pdf_response(budget: models.Budget, totals: dict[str, object]) -> StreamingResponse:

    buffer = BytesIO()

    pdf = canvas.Canvas(buffer, pagesize=A4)

    _, height = A4

    y = height - 40

    def ensure_space(lines: int = 1) -> None:

        nonlocal y

        if y < 60 + (lines * 12):

            pdf.showPage()

            y = height - 40

    pdf.setFont("Helvetica-Bold", 16)

    pdf.drawString(40, y, f"Presupuesto #{budget.id} - {budget.title}")

    y -= 22

    pdf.setFont("Helvetica", 10)

    for label, value in [

        ("Cliente", budget.project.client.name),

        ("Proyecto", budget.project.name),

        ("Estado", budget.status),

        ("Fecha", budget.created_at.strftime("%Y-%m-%d")),

        ("Total base", f"{totals['grand_base']} {totals['currency']}"),

        ("Margen comercial", f"{totals['grand_markup']} {totals['currency']} ({totals['markup_pct']}%)"),

        ("Total final", f"{totals['grand_total']} {totals['currency']}"),

    ]:

        pdf.drawString(40, y, f"{label}: {value}")

        y -= 14

    y -= 6

    pdf.setFont("Helvetica-Bold", 11)

    pdf.drawString(40, y, "Composicion del costo base")

    y -= 16

    pdf.setFont("Helvetica", 9)

    for key, label in crud.BUDGET_CATEGORY_LABELS.items():

        ensure_space()

        subtotal = totals['category_totals'][key]

        share = crud.decimalize(subtotal / totals['grand_base'] * Decimal('100')) if totals['grand_base'] else crud.ZERO

        pdf.drawString(52, y, f"{label}: {subtotal} {totals['currency']} ({share}%)")

        y -= 12

    y -= 8

    for item in totals["chapters"]:

        chapter = item["chapter"]

        chapter_totals = item["totals"]

        line_count = len(chapter.materials) + len(chapter.labor_items) + len(chapter.services) + len(chapter.subcontracts) + len(chapter.logistics_items) + len(chapter.other_costs)

        ensure_space(10)

        pdf.setFont("Helvetica-Bold", 11)

        pdf.drawString(40, y, f"{chapter.order_no}. {chapter.name}")

        y -= 14

        pdf.setFont("Helvetica", 9)

        pdf.drawString(52, y, f"Items: {line_count} | Base: {chapter_totals['total_base']} | Margen: {chapter_totals['markup_total']} ({chapter_totals['markup_pct']}%) | Final: {chapter_totals['total_final']}")

        y -= 12

        for label, key in [("Materiales", "materials_total"), ("HH", "labor_total"), ("Servicios", "services_total"), ("Subcontratos", "subcontracts_total"), ("Logistica", "logistics_total"), ("Otros", "other_total")]:

            pdf.drawString(64, y, f"{label}: {chapter_totals[key]}")

            y -= 11

        y -= 6

    ensure_space(2)

    pdf.setFont("Helvetica-Bold", 12)

    pdf.drawString(40, y, f"Total final presupuesto: {totals['grand_total']} {totals['currency']}")

    pdf.save()

    buffer.seek(0)

    return StreamingResponse(buffer, media_type="application/pdf", headers={"Content-Disposition": f'inline; filename="budget_{budget.id}.pdf"'})



def budget_excel_response(budget: models.Budget, totals: dict[str, object]) -> StreamingResponse:

    workbook = Workbook()

    summary_sheet = workbook.active

    summary_sheet.title = "Resumen"

    summary_sheet.append(["Cliente", budget.project.client.name])

    summary_sheet.append(["Proyecto", budget.project.name])

    summary_sheet.append(["Presupuesto", budget.title])

    summary_sheet.append(["Estado", budget.status])

    summary_sheet.append(["Fecha", budget.created_at.strftime("%Y-%m-%d")])

    summary_sheet.append([])

    summary_sheet.append(["Concepto", "Monto", "Moneda"])

    summary_sheet.append(["Total base", float(totals["grand_base"]), totals["currency"]])

    summary_sheet.append(["Margen comercial", float(totals["grand_markup"]), totals["currency"]])

    summary_sheet.append(["Margen %", float(totals["markup_pct"]), "%"])

    summary_sheet.append(["Total final", float(totals["grand_total"]), totals["currency"]])

    summary_sheet.append([])

    summary_sheet.append(["Categoria", "Subtotal", "% del costo base"])

    for key, label in crud.BUDGET_CATEGORY_LABELS.items():

        share = float((crud.decimalize(totals["category_totals"][key]) / totals["grand_base"] * Decimal("100.00")) if totals["grand_base"] else crud.ZERO)

        summary_sheet.append([label, float(totals["category_totals"][key]), share])



    chapters_sheet = workbook.create_sheet("Capitulos")

    chapters_sheet.append(["Orden", "Capitulo", "Items", "Materiales", "HH", "Servicios", "Subcontratos", "Logistica", "Otros", "Total base", "% margenes", "Margen", "Total final"])

    for item in totals["chapters"]:

        chapter = item["chapter"]

        chapter_totals = item["totals"]

        line_count = len(chapter.materials) + len(chapter.labor_items) + len(chapter.services) + len(chapter.subcontracts) + len(chapter.logistics_items) + len(chapter.other_costs)

        chapters_sheet.append([chapter.order_no, chapter.name, line_count, float(chapter_totals["materials_total"]), float(chapter_totals["labor_total"]), float(chapter_totals["services_total"]), float(chapter_totals["subcontracts_total"]), float(chapter_totals["logistics_total"]), float(chapter_totals["other_total"]), float(chapter_totals["total_base"]), float(chapter_totals["markup_pct"]), float(chapter_totals["markup_total"]), float(chapter_totals["total_final"])])

    output = BytesIO()

    workbook.save(output)

    output.seek(0)

    return StreamingResponse(output, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", headers={"Content-Disposition": f'attachment; filename="budget_{budget.id}.xlsx"'})



def finance_excel_response(rows: list[models.FinanceTransaction]) -> StreamingResponse:

    workbook = Workbook()

    sheet = workbook.active

    sheet.title = "Finanzas"

    sheet.append(["Fecha", "Tipo", "Estado", "Monto", "Moneda", "Proveedor", "Categoria", "Proyecto", "Descripcion"])

    for row in rows:

        sheet.append([row.date.isoformat(), row.type, row.status, float(row.amount), row.currency, row.vendor_name, row.category, row.project.name if row.project else "", row.description])

    output = BytesIO()

    workbook.save(output)

    output.seek(0)

    return StreamingResponse(output, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", headers={"Content-Disposition": 'attachment; filename="finance_report.xlsx"'})





@router.get("/login", response_class=HTMLResponse)

def login_page(request: Request, db: Session = Depends(get_db)):

    return render(request, db, "login.html")





@router.post("/login")

def login_submit(request: Request, username: str = Form(...), password: str = Form(...), db: Session = Depends(get_db)):

    user = crud.authenticate_user(db, username, password)

    if user is None:

        flash(request, "Credenciales invalidas.", "error")

        return go("/login")

    login_user(request, user)

    create_audit_log(db, request, user, "login", "user", user.id, "Inicio de sesion")

    flash(request, f"{user.username}, listo para marcar.", "success")

    return go("/")





@router.post("/logout")

def logout_submit(request: Request, db: Session = Depends(get_db)):

    current = None

    try:

        current = require_login(request, db)

    except Exception:

        current = None

    if current:

        create_audit_log(db, request, current, "logout", "user", current.id, "Cierre de sesion")

    logout_user(request)

    flash(request, "Sesion cerrada.", "success")

    return go("/login")





@router.get("/profile/password", response_class=HTMLResponse)

def password_change_page(request: Request, db: Session = Depends(get_db)):

    user = require_login(request, db)

    return render(request, db, "password_change.html", user=user)





@router.post("/profile/password")

def password_change_submit(request: Request, current_password: str = Form(...), new_password: str = Form(...), confirm_password: str = Form(...), db: Session = Depends(get_db)):

    user = require_login(request, db)

    fresh_user = crud.authenticate_user(db, user.username, current_password)

    if fresh_user is None:

        flash(request, "La clave actual no es valida.", "error")

        return go("/profile/password")

    if new_password != confirm_password:

        flash(request, "Las nuevas claves no coinciden.", "error")

        return go("/profile/password")

    crud.change_user_password(db, user, new_password, must_change_password=False)

    create_audit_log(db, request, user, "update", "user_password", user.id, "Cambio de contrasena")

    flash(request, "Clave actualizada correctamente.", "success")

    return go("/")





# === Shell and shared helpers ===



@router.get("/kiosk", response_class=HTMLResponse)
def kiosk_landing(request: Request, db: Session = Depends(get_db)):

    return render(request, db, "kiosk/landing.html", kiosk_users=crud.list_kiosk_users(db))


@router.get("/kiosk/users/{user_id}", response_class=HTMLResponse)
def kiosk_pin_page(request: Request, user_id: int, db: Session = Depends(get_db)):

    item = crud.get_user(db, user_id)
    if item is None or not item.is_active or not item.kiosk_enabled:
        flash(request, "El usuario seleccionado no esta disponible en kiosk.", "error")
        return go("/kiosk")
    return render(request, db, "kiosk/pin.html", kiosk_user=item, kiosk_pin_length=crud.KIOSK_PIN_LENGTH)


@router.post("/kiosk/users/{user_id}/login")
def kiosk_login_submit(request: Request, user_id: int, pin: str = Form(...), db: Session = Depends(get_db)):

    item = crud.get_user(db, user_id)
    if item is None or not item.is_active or not item.kiosk_enabled:
        flash(request, "El usuario seleccionado no esta disponible en kiosk.", "error")
        return go("/kiosk")
    user = crud.authenticate_kiosk_user(db, user_id, pin)
    if user is None:
        crud.create_attendance_kiosk_log(
            db,
            item.id,
            "failed",
            "bad_pin",
            {"user_id": user_id},
            request.client.host if request.client else None,
            request.headers.get("user-agent"),
            KIOSK_DEVICE_LABEL,
        )
        flash(request, "PIN incorrecto.", "error")
        return go(f"/kiosk/users/{user_id}")
    if user.must_change_password:
        crud.create_attendance_kiosk_log(
            db,
            user.id,
            "blocked",
            "must_change_password",
            None,
            request.client.host if request.client else None,
            request.headers.get("user-agent"),
            KIOSK_DEVICE_LABEL,
        )
        flash(request, "Usuario bloqueado hasta cambio de clave.", "error")
        return go("/kiosk")
    login_kiosk_user(request, user)
    create_audit_log(db, request, user, "login", "kiosk_session", user.id, "Ingreso a kiosk")
    flash(request, f"{user.username}, listo para marcar.", "success")
    return go("/kiosk/me")


@router.get("/kiosk/me", response_class=HTMLResponse)
def kiosk_home(request: Request, db: Session = Depends(get_db), active_date: str | None = None):

    user = require_kiosk_user(request, db)
    selected_date = _kiosk_active_date(active_date)
    return render(request, db, "kiosk/home.html", kiosk_user=user, **_kiosk_personal_context(db, user, selected_date))


@router.post("/kiosk/me/attendance")
def kiosk_attendance_action(request: Request, event_type: str = Form(...), active_date: str | None = Form(None), db: Session = Depends(get_db)):

    user = require_kiosk_user(request, db)
    selected_date = _kiosk_active_date(active_date)
    if event_type not in KIOSK_EVENT_LABELS:
        flash(request, "Accion no valida.", "error")
        return go(f"/kiosk/me?active_date={selected_date.isoformat()}")
    try:
        state = crud.validate_attendance_transition(db, user.id, selected_date, event_type)
    except ValueError as exc:
        crud.create_attendance_kiosk_log(
            db,
            user.id,
            "blocked",
            "invalid_transition",
            {"event_type": event_type},
            request.client.host if request.client else None,
            request.headers.get("user-agent"),
            KIOSK_DEVICE_LABEL,
        )
        flash(request, str(exc), "error")
        return go(f"/kiosk/me?active_date={selected_date.isoformat()}")
    event = crud.create_attendance_event(db, user.id, event_type, "kiosk", KIOSK_DEVICE_LABEL, None)
    crud.create_attendance_kiosk_log(
        db,
        user.id,
        "punch",
        event_type.lower(),
        {"event_id": event.id},
        request.client.host if request.client else None,
        request.headers.get("user-agent"),
        KIOSK_DEVICE_LABEL,
    )
    create_audit_log(db, request, user, "create", "attendance_event", event.id, event_type)
    flash(request, f"{KIOSK_EVENT_LABELS[event_type]} {event.ts.strftime('%H:%M')}.", "success")
    return go(f"/kiosk/me?active_date={selected_date.isoformat()}")


@router.post("/kiosk/me/attendance/undo-out")
def kiosk_attendance_undo_out(request: Request, event_id: int = Form(...), active_date: str | None = Form(None), db: Session = Depends(get_db)):

    user = require_kiosk_user(request, db)
    selected_date = _kiosk_active_date(active_date)
    try:
        event = crud.undo_attendance_out_event(db, user.id, event_id, user.id, "Undo de salida desde kiosk")
    except ValueError as exc:
        crud.create_attendance_kiosk_log(
            db,
            user.id,
            "blocked",
            "undo_out_rejected",
            {"event_id": event_id},
            request.client.host if request.client else None,
            request.headers.get("user-agent"),
            KIOSK_DEVICE_LABEL,
        )
        flash(request, str(exc), "error")
        return go(f"/kiosk/me?active_date={selected_date.isoformat()}")
    crud.create_attendance_kiosk_log(
        db,
        user.id,
        "undo",
        "out",
        {"event_id": event.id},
        request.client.host if request.client else None,
        request.headers.get("user-agent"),
        KIOSK_DEVICE_LABEL,
    )
    create_audit_log(db, request, user, "void", "attendance_event", event.id, "Undo kiosk OUT")
    flash(request, "Salida deshecha. Puedes seguir marcando.", "success")
    return go(f"/kiosk/me?active_date={selected_date.isoformat()}")


@router.get("/kiosk/docs/{file_id}/file")
def kiosk_docs_file(request: Request, file_id: int, db: Session = Depends(get_db), active_date: str | None = None):

    user = require_kiosk_user(request, db)
    selected_date = _kiosk_active_date(active_date)
    item = crud.get_docs_file(db, file_id)
    if item is None or not item.visible_in_workshop:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Plano no encontrado.")
    allowed_project_ids = _kiosk_allowed_project_ids(db, user, selected_date)
    if item.project_id is not None and item.project_id not in allowed_project_ids:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="El plano solicitado no pertenece a tu contexto kiosk.")
    return FileResponse(settings.docs_upload_dir / item.storage_filename, media_type=item.content_type, filename=item.original_filename)


@router.post("/kiosk/logout")
def kiosk_logout_submit(request: Request, reason: str = Form("manual"), db: Session = Depends(get_db)):

    current = get_current_kiosk_user(request, db)
    if current is not None:
        detail = "Sesion finalizada por inactividad" if reason == "inactive" else "Salida de kiosk"
        create_audit_log(db, request, current, "logout", "kiosk_session", current.id, detail)
    logout_kiosk_user(request)
    if reason == "inactive":
        flash(request, "Sesion finalizada por inactividad.", "warning")
    else:
        flash(request, "Kiosk listo para la siguiente persona.", "success")
    return go("/kiosk")


@router.get("/", response_class=HTMLResponse)

def dashboard(request: Request, db: Session = Depends(get_db)):

    user = require_login(request, db)

    return render(request, db, "dashboard.html", user=user, summary=crud.dashboard_summary(db))



# === Admin ===



@router.get("/admin", response_class=HTMLResponse)
@router.get("/admin/summary", response_class=HTMLResponse)
def admin_summary(request: Request, db: Session = Depends(get_db)):

    user = require_admin_module_access(request, db)
    overview = crud.admin_overview_context(db)
    return render(request, db, "admin/summary.html", user=user, **overview)


@router.get("/admin/users", response_class=HTMLResponse)
def admin_users(request: Request, q: str = "", status: str = "all", db: Session = Depends(get_db)):

    user = require_permission(request, db, "admin.users.manage")
    status = status if status in {"all", "active", "inactive"} else "all"
    filters = {"q": q.strip(), "status": status}
    users = crud.list_users(db, search=filters["q"], status=status)
    summary = crud.users_admin_summary(db, search=filters["q"])
    has_filters = bool(filters["q"] or status != "all")
    return render(
        request,
        db,
        "admin/users_list.html",
        user=user,
        users=users,
        filters=filters,
        summary=summary,
        has_filters=has_filters,
    )


@router.get("/admin/users/new", response_class=HTMLResponse)
def admin_user_new(request: Request, db: Session = Depends(get_db)):

    user = require_permission(request, db, "admin.users.manage")

    return render(
        request,
        db,
        "admin/user_form.html",
        user=user,
        roles=crud.list_roles(db),
        item=None,
        min_password_length=crud.MIN_ADMIN_PASSWORD_LENGTH,
        kiosk_pin_length=crud.KIOSK_PIN_LENGTH,
    )


@router.post("/admin/users/new")
def admin_user_create(request: Request, username: str = Form(...), email: str = Form(...), password: str = Form(...), role_id: int = Form(...), is_active: str | None = Form(None), must_change_password: str | None = Form(None), kiosk_enabled: str | None = Form(None), kiosk_pin: str | None = Form(None), db: Session = Depends(get_db)):

    user = require_permission(request, db, "admin.users.manage")

    try:
        item = crud.create_user(db, username, email, password, role_id, checked(is_active) or is_active is None, checked(must_change_password), checked(kiosk_enabled), text_or_none(kiosk_pin))
    except crud.AdminValidationError as exc:
        flash(request, str(exc), "error")
        form_item = SimpleNamespace(
            username=(username or "").strip(),
            email=(email or "").strip(),
            role_id=role_id,
            is_active=checked(is_active) or is_active is None,
            must_change_password=checked(must_change_password),
            kiosk_enabled=checked(kiosk_enabled),
        )
        return render(
            request,
            db,
            "admin/user_form.html",
            user=user,
            roles=crud.list_roles(db),
            item=form_item,
            min_password_length=crud.MIN_ADMIN_PASSWORD_LENGTH,
            kiosk_pin_length=crud.KIOSK_PIN_LENGTH,
        )

    create_audit_log(db, request, user, "create", "user", item.id, f"Usuario {item.username}")

    flash(request, "Usuario creado.", "success")

    return go("/admin/users")


@router.get("/admin/users/{user_id}/edit", response_class=HTMLResponse)
def admin_user_edit(request: Request, user_id: int, db: Session = Depends(get_db)):

    user = require_permission(request, db, "admin.users.manage")
    item = crud.get_user(db, user_id)
    if item is None:
        flash(request, "Usuario no encontrado.", "warning")
        return go("/admin/users")

    return render(
        request,
        db,
        "admin/user_form.html",
        user=user,
        roles=crud.list_roles(db),
        item=item,
        min_password_length=crud.MIN_ADMIN_PASSWORD_LENGTH,
        kiosk_pin_length=crud.KIOSK_PIN_LENGTH,
    )


@router.post("/admin/users/{user_id}/edit")
def admin_user_update(request: Request, user_id: int, username: str = Form(...), email: str = Form(...), password: str | None = Form(None), role_id: int = Form(...), is_active: str | None = Form(None), must_change_password: str | None = Form(None), kiosk_enabled: str | None = Form(None), kiosk_pin: str | None = Form(None), db: Session = Depends(get_db)):

    user = require_permission(request, db, "admin.users.manage")

    item = crud.get_user(db, user_id)
    if item is None:
        flash(request, "Usuario no encontrado.", "warning")
        return go("/admin/users")

    try:
        crud.update_user(
            db,
            item,
            username,
            email,
            role_id,
            checked(is_active) or is_active is None,
            checked(must_change_password),
            text_or_none(password),
            checked(kiosk_enabled),
            text_or_none(kiosk_pin),
            acting_user=user,
        )
    except crud.AdminValidationError as exc:
        flash(request, str(exc), "error")
        form_item = SimpleNamespace(
            id=item.id,
            username=(username or "").strip(),
            email=(email or "").strip(),
            role_id=role_id,
            is_active=checked(is_active) or is_active is None,
            must_change_password=checked(must_change_password),
            kiosk_enabled=checked(kiosk_enabled),
        )
        return render(
            request,
            db,
            "admin/user_form.html",
            user=user,
            roles=crud.list_roles(db),
            item=form_item,
            min_password_length=crud.MIN_ADMIN_PASSWORD_LENGTH,
            kiosk_pin_length=crud.KIOSK_PIN_LENGTH,
        )

    create_audit_log(db, request, user, "update", "user", item.id, f"Usuario {item.username}")

    flash(request, "Usuario actualizado.", "success")

    return go("/admin/users")


@router.post("/admin/users/{user_id}/toggle")
def admin_user_toggle(request: Request, user_id: int, db: Session = Depends(get_db)):

    user = require_permission(request, db, "admin.users.manage")

    item = crud.get_user(db, user_id)
    if item is None:
        flash(request, "Usuario no encontrado.", "warning")
        return go("/admin/users")

    try:
        crud.toggle_user(db, item, acting_user=user)
    except crud.AdminValidationError as exc:
        flash(request, str(exc), "error")
        return go("/admin/users")

    create_audit_log(db, request, user, "toggle", "user", item.id, f"Activo={item.is_active}")
    flash(request, f"Usuario {'activado' if item.is_active else 'desactivado'}.", "success")
    return go("/admin/users")


@router.get("/admin/roles", response_class=HTMLResponse)
def admin_roles(request: Request, q: str = "", status: str = "all", db: Session = Depends(get_db)):

    user = require_permission(request, db, "admin.roles.manage")
    status = status if status in {"all", "active", "inactive"} else "all"
    filters = {"q": q.strip(), "status": status}
    roles = crud.list_roles(db, search=filters["q"], status=status)
    summary = crud.roles_admin_summary(db, search=filters["q"])
    has_filters = bool(filters["q"] or status != "all")
    return render(
        request,
        db,
        "admin/roles_list.html",
        user=user,
        roles=roles,
        filters=filters,
        summary=summary,
        has_filters=has_filters,
    )


@router.get("/admin/roles/new", response_class=HTMLResponse)
def admin_role_new(request: Request, db: Session = Depends(get_db)):

    user = require_permission(request, db, "admin.roles.manage")

    return render(request, db, "admin/role_form.html", user=user, item=None, role_summary={"users_total": 0, "users_active": 0, "permissions_total": 0})


@router.post("/admin/roles/new")
def admin_role_create(request: Request, name: str = Form(...), description: str | None = Form(None), db: Session = Depends(get_db)):

    user = require_permission(request, db, "admin.roles.manage")

    try:
        item = crud.create_role(db, name, description)
    except crud.AdminValidationError as exc:
        flash(request, str(exc), "error")
        return render(request, db, "admin/role_form.html", user=user, item=SimpleNamespace(name=(name or "").strip(), description=(description or "").strip() or None), role_summary={"users_total": 0, "users_active": 0, "permissions_total": 0})

    create_audit_log(db, request, user, "create", "role", item.id, item.name)

    flash(request, "Rol creado.", "success")

    return go("/admin/roles")


@router.get("/admin/roles/{role_id}/edit", response_class=HTMLResponse)
def admin_role_edit(request: Request, role_id: int, db: Session = Depends(get_db)):

    user = require_permission(request, db, "admin.roles.manage")
    item = crud.get_role(db, role_id)
    if item is None:
        flash(request, "Rol no encontrado.", "warning")
        return go("/admin/roles")

    return render(request, db, "admin/role_form.html", user=user, item=item, role_summary=crud.role_usage_summary(item))


@router.post("/admin/roles/{role_id}/edit")
def admin_role_update(request: Request, role_id: int, name: str = Form(...), description: str | None = Form(None), db: Session = Depends(get_db)):

    user = require_permission(request, db, "admin.roles.manage")

    item = crud.get_role(db, role_id)
    if item is None:
        flash(request, "Rol no encontrado.", "warning")
        return go("/admin/roles")

    try:
        crud.update_role(db, item, name, description)
    except crud.AdminValidationError as exc:
        flash(request, str(exc), "error")
        form_item = SimpleNamespace(id=role_id, name=(name or "").strip(), description=(description or "").strip() or None)
        return render(request, db, "admin/role_form.html", user=user, item=form_item, role_summary=crud.role_usage_summary(item))

    create_audit_log(db, request, user, "update", "role", item.id, item.name)

    flash(request, "Rol actualizado.", "success")

    return go("/admin/roles")


@router.post("/admin/roles/{role_id}/toggle")
def admin_role_toggle(request: Request, role_id: int, db: Session = Depends(get_db)):

    user = require_permission(request, db, "admin.roles.manage")

    item = crud.get_role(db, role_id)
    if item is None:
        flash(request, "Rol no encontrado.", "warning")
        return go("/admin/roles")

    try:
        crud.toggle_role(db, item)
    except crud.AdminValidationError as exc:
        flash(request, str(exc), "error")
        return go("/admin/roles")

    create_audit_log(db, request, user, "toggle", "role", item.id, f"Activo={item.is_active}")
    flash(request, f"Rol {'activado' if item.is_active else 'desactivado'}.", "success")
    return go("/admin/roles")


@router.get("/admin/roles/{role_id}/permissions", response_class=HTMLResponse)
def admin_role_permissions(request: Request, role_id: int, db: Session = Depends(get_db)):

    user = require_permission(request, db, "admin.roles.manage")

    role = crud.get_role(db, role_id)
    if role is None:
        flash(request, "Rol no encontrado.", "warning")
        return go("/admin/roles")
    permissions = crud.list_permissions(db)
    selected = {rp.permission_id for rp in role.role_permissions}
    role_summary = crud.role_usage_summary(role)
    return render(
        request,
        db,
        "admin/role_permissions.html",
        user=user,
        role=role,
        permissions=permissions,
        permission_groups=crud.grouped_permissions_for_admin(permissions),
        selected=selected,
        role_summary=role_summary,
        is_current_role=(user.role_id == role.id),
    )


@router.post("/admin/roles/{role_id}/permissions")
def admin_role_permissions_update(request: Request, role_id: int, permission_ids: list[int] = Form(default=[]), db: Session = Depends(get_db)):

    user = require_permission(request, db, "admin.roles.manage")

    role = crud.get_role(db, role_id)
    if role is None:
        flash(request, "Rol no encontrado.", "warning")
        return go("/admin/roles")

    try:
        crud.assign_permissions_to_role(db, role, permission_ids, protect_manage_access=(user.role_id == role.id))
    except crud.AdminValidationError as exc:
        flash(request, str(exc), "error")
        permissions = crud.list_permissions(db)
        return render(
            request,
            db,
            "admin/role_permissions.html",
            user=user,
            role=role,
            permissions=permissions,
            permission_groups=crud.grouped_permissions_for_admin(permissions),
            selected=set(permission_ids),
            role_summary=crud.role_usage_summary(role),
            is_current_role=(user.role_id == role.id),
        )

    create_audit_log(db, request, user, "update", "role_permissions", role.id, f"Permisos={len(set(permission_ids))}")

    flash(request, "Permisos actualizados.", "success")

    return go(f"/admin/roles/{role_id}/permissions")


@router.get("/admin/audit", response_class=HTMLResponse)
def admin_audit(request: Request, actor: str = "", action: str = "", entity: str = "", date_from: str = "", date_to: str = "", db: Session = Depends(get_db)):

    user = require_permission(request, db, "admin.audit.view")
    filters = {
        "actor": actor.strip(),
        "action": action.strip(),
        "entity": entity.strip(),
        "date_from": date_from.strip(),
        "date_to": date_to.strip(),
    }
    parsed_date_from = date_or_none(filters["date_from"])
    parsed_date_to = date_or_none(filters["date_to"])
    if filters["date_from"] and parsed_date_from is None:
        flash(request, "Fecha desde invalida.", "error")
        filters["date_from"] = ""
    if filters["date_to"] and parsed_date_to is None:
        flash(request, "Fecha hasta invalida.", "error")
        filters["date_to"] = ""
    if parsed_date_from and parsed_date_to and parsed_date_from > parsed_date_to:
        flash(request, "La fecha desde no puede ser mayor que la fecha hasta.", "error")
        parsed_date_from, parsed_date_to = parsed_date_to, parsed_date_from
        filters["date_from"] = parsed_date_from.isoformat()
        filters["date_to"] = parsed_date_to.isoformat()
    options = crud.audit_filter_options(db)
    logs = crud.list_audit_logs(
        db,
        actor=filters["actor"],
        action=filters["action"],
        entity=filters["entity"],
        date_from=parsed_date_from,
        date_to=parsed_date_to,
    )
    has_filters = any(filters.values())
    return render(
        request,
        db,
        "admin/audit_list.html",
        user=user,
        logs=logs,
        filters=filters,
        filter_options=options,
        has_filters=has_filters,
    )


@router.get("/admin/settings", response_class=HTMLResponse)
def admin_settings(request: Request, db: Session = Depends(get_db)):

    user = require_permission(request, db, "admin.settings.manage")

    return render(request, db, "admin/settings.html", user=user, setting=crud.get_settings_row(db))


@router.post("/admin/settings")
def admin_settings_update(request: Request, hh_base_rate: str = Form(...), currency_default: str = Form(...), db: Session = Depends(get_db)):

    user = require_permission(request, db, "admin.settings.manage")

    setting = crud.get_settings_row(db)

    try:
        crud.update_settings(db, setting, hh_base_rate, currency_default)
    except InvalidOperation:
        flash(request, "HH base rate debe ser un numero valido.", "error")
        form_setting = SimpleNamespace(hh_base_rate=(hh_base_rate or "").strip(), currency_default=(currency_default or "").strip())
        return render(request, db, "admin/settings.html", user=user, setting=form_setting)
    except crud.AdminValidationError as exc:
        flash(request, str(exc), "error")
        form_setting = SimpleNamespace(hh_base_rate=(hh_base_rate or "").strip(), currency_default=(currency_default or "").strip())
        return render(request, db, "admin/settings.html", user=user, setting=form_setting)

    create_audit_log(db, request, user, "update", "settings", setting.id, "Parametros base actualizados")

    flash(request, "Parametros actualizados.", "success")

    return go("/admin/settings")


# === Clients / Projects / Materials ===



@router.get("/clients", response_class=HTMLResponse)

def clients_list(request: Request, db: Session = Depends(get_db)):

    user = require_permission(request, db, "clients.manage")

    return render(request, db, "clients/list.html", user=user, items=crud.list_clients(db))





@router.get("/clients/new", response_class=HTMLResponse)

def clients_new(request: Request, db: Session = Depends(get_db)):

    user = require_permission(request, db, "clients.manage")

    return render(request, db, "clients/form.html", user=user, item=None)





@router.post("/clients/new")

def clients_create(request: Request, name: str = Form(...), rut: str | None = Form(None), contact_name: str | None = Form(None), email: str | None = Form(None), phone: str | None = Form(None), notes: str | None = Form(None), db: Session = Depends(get_db)):

    user = require_permission(request, db, "clients.manage")

    item = crud.create_client(db, {"name": name.strip(), "rut": text_or_none(rut), "contact_name": text_or_none(contact_name), "email": text_or_none(email), "phone": text_or_none(phone), "notes": text_or_none(notes), "is_active": True})

    create_audit_log(db, request, user, "create", "client", item.id, item.name)

    flash(request, "Cliente creado.", "success")

    return go("/clients")





@router.get("/clients/{client_id}/edit", response_class=HTMLResponse)

def clients_edit(request: Request, client_id: int, db: Session = Depends(get_db)):

    user = require_permission(request, db, "clients.manage")

    return render(request, db, "clients/form.html", user=user, item=crud.get_client(db, client_id))





@router.post("/clients/{client_id}/edit")

def clients_update(request: Request, client_id: int, name: str = Form(...), rut: str | None = Form(None), contact_name: str | None = Form(None), email: str | None = Form(None), phone: str | None = Form(None), notes: str | None = Form(None), db: Session = Depends(get_db)):

    user = require_permission(request, db, "clients.manage")

    item = crud.get_client(db, client_id)

    if item:

        crud.update_client(db, item, {"name": name.strip(), "rut": text_or_none(rut), "contact_name": text_or_none(contact_name), "email": text_or_none(email), "phone": text_or_none(phone), "notes": text_or_none(notes)})

        create_audit_log(db, request, user, "update", "client", item.id, item.name)

    flash(request, "Cliente actualizado.", "success")

    return go("/clients")





@router.post("/clients/{client_id}/toggle")

def clients_toggle(request: Request, client_id: int, db: Session = Depends(get_db)):

    user = require_permission(request, db, "clients.manage")

    item = crud.get_client(db, client_id)

    if item:

        crud.toggle_client(db, item)

        create_audit_log(db, request, user, "toggle", "client", item.id, f"Activo={item.is_active}")

    return go("/clients")



@router.get("/projects", response_class=HTMLResponse)

def projects_list(request: Request, db: Session = Depends(get_db)):

    user = require_permission(request, db, "projects.manage")

    return render(request, db, "projects/list.html", user=user, items=crud.list_projects(db))





@router.get("/projects/new", response_class=HTMLResponse)

def projects_new(request: Request, db: Session = Depends(get_db)):

    user = require_permission(request, db, "projects.manage")

    clients = crud.active_clients(db)
    if not clients:
        flash(request, "Primero crea un cliente activo para poder abrir un proyecto.", "error")
        return go("/clients/new")
    return render(request, db, "projects/form.html", user=user, item=None, clients=clients)





@router.post("/projects/new")

def projects_create(request: Request, client_id: int = Form(...), name: str = Form(...), notes: str | None = Form(None), hh_rate: str | None = Form(None), db: Session = Depends(get_db)):

    user = require_permission(request, db, "projects.manage")

    try:

        clean_name = required_text(name, "El nombre del proyecto")

        hh_rate_value = parse_non_negative_decimal(hh_rate, "La tarifa HH", allow_blank=True)

    except ValueError as exc:

        flash(request, str(exc), "error")

        return go("/projects/new")

    client = crud.get_client(db, client_id)
    if client is None or not client.is_active:
        flash(request, "El cliente seleccionado no existe o no esta activo.", "error")
        return go("/projects/new")

    try:
        item = crud.create_project(
            db,
            {
                "client_id": client_id,
                "name": clean_name,
                "notes": text_or_none(notes),
                "hh_rate": hh_rate_value,
                "is_active": True,
            },
        )
    except IntegrityError:
        db.rollback()
        flash(request, "No se pudo crear el proyecto por un conflicto de datos. Revisa el cliente seleccionado.", "error")
        return go("/projects/new")

    create_audit_log(db, request, user, "create", "project", item.id, item.name)

    flash(request, "Proyecto creado.", "success")

    return go("/projects")





@router.get("/projects/{project_id}", response_class=HTMLResponse)

def projects_detail(request: Request, project_id: int, db: Session = Depends(get_db)):

    user = require_permission(request, db, "projects.manage")

    project = crud.get_project(db, project_id)

    if project is None:

        flash(request, "Proyecto no encontrado.", "error")

        return go("/projects")

    budgets = db.query(models.Budget).filter(models.Budget.project_id == project_id).order_by(models.Budget.created_at.desc()).limit(6).all()

    tasks = (

        db.query(models.ProjectTask)

        .filter(models.ProjectTask.project_id == project_id)

        .order_by(models.ProjectTask.created_at.desc())

        .limit(6)

        .all()

    )

    prs = (

        db.query(models.PurchaseRequest)

        .filter(models.PurchaseRequest.project_id == project_id)

        .order_by(models.PurchaseRequest.created_at.desc())

        .limit(6)

        .all()

    )

    txns = (

        db.query(models.FinanceTransaction)

        .filter(models.FinanceTransaction.project_id == project_id)

        .order_by(models.FinanceTransaction.created_at.desc())

        .limit(6)

        .all()

    )

    summary = {

        "budget_count": db.query(models.Budget).filter(models.Budget.project_id == project_id).count(),

        "task_count": db.query(models.ProjectTask).filter(models.ProjectTask.project_id == project_id).count(),

        "open_task_count": db.query(models.ProjectTask).filter(models.ProjectTask.project_id == project_id, models.ProjectTask.status.in_(["open", "in_progress"])).count(),

        "purchase_count": db.query(models.PurchaseRequest).filter(models.PurchaseRequest.project_id == project_id).count(),

        "active_purchase_count": db.query(models.PurchaseRequest).filter(models.PurchaseRequest.project_id == project_id, models.PurchaseRequest.status.in_(["draft", "submitted", "approved"])).count(),

        "finance_count": db.query(models.FinanceTransaction).filter(models.FinanceTransaction.project_id == project_id).count(),

        "unpaid_finance_count": db.query(models.FinanceTransaction).filter(models.FinanceTransaction.project_id == project_id, models.FinanceTransaction.payment_status == "unpaid", models.FinanceTransaction.status != "void").count(),

    }

    return render(request, db, "projects/detail.html", user=user, item=project, budgets=budgets, tasks=tasks, purchase_requests=prs, finance_transactions=txns, summary=summary)





@router.get("/projects/{project_id}/edit", response_class=HTMLResponse)

def projects_edit(request: Request, project_id: int, db: Session = Depends(get_db)):

    user = require_permission(request, db, "projects.manage")

    return render(request, db, "projects/form.html", user=user, item=crud.get_project(db, project_id), clients=crud.active_clients(db))





@router.post("/projects/{project_id}/edit")

def projects_update(request: Request, project_id: int, client_id: int = Form(...), name: str = Form(...), notes: str | None = Form(None), hh_rate: str | None = Form(None), db: Session = Depends(get_db)):

    user = require_permission(request, db, "projects.manage")

    item = crud.get_project(db, project_id)

    try:

        clean_name = required_text(name, "El nombre del proyecto")

        hh_rate_value = parse_non_negative_decimal(hh_rate, "La tarifa HH", allow_blank=True)

    except ValueError as exc:

        flash(request, str(exc), "error")

        return go(f"/projects/{project_id}/edit")

    if item:

        crud.update_project(db, item, {"client_id": client_id, "name": clean_name, "notes": text_or_none(notes), "hh_rate": hh_rate_value})

        create_audit_log(db, request, user, "update", "project", item.id, item.name)

    flash(request, "Proyecto actualizado.", "success")

    return go(f"/projects/{project_id}")





@router.post("/projects/{project_id}/archive")

def projects_archive(request: Request, project_id: int, db: Session = Depends(get_db)):

    user = require_permission(request, db, "projects.manage")

    item = crud.get_project(db, project_id)

    if item:

        crud.archive_project(db, item)

        create_audit_log(db, request, user, "toggle", "project", item.id, f"Archivado={bool(item.archived_at)}")

    return go("/projects")





@router.get("/materials", response_class=HTMLResponse)

def materials_list(request: Request, db: Session = Depends(get_db)):

    user = require_permission(request, db, "materials.manage")

    return render(request, db, "materials/list.html", user=user, items=crud.list_materials(db))





@router.get("/materials/new", response_class=HTMLResponse)

def materials_new(request: Request, db: Session = Depends(get_db)):

    user = require_permission(request, db, "materials.manage")

    return render(request, db, "materials/form.html", user=user, item=None)





@router.post("/materials/new")

def materials_create(request: Request, name: str = Form(...), unit: str = Form(...), unit_cost: str = Form(...), notes: str | None = Form(None), is_stock_item: str | None = Form(None), min_stock: str | None = Form(None), reorder_point: str | None = Form(None), db: Session = Depends(get_db)):

    user = require_permission(request, db, "materials.manage")

    try:
        inventory_settings = crud.normalize_material_inventory_settings(checked(is_stock_item), min_stock, reorder_point)
    except crud.InventoryValidationError as exc:
        flash(request, str(exc), "error")
        return go("/materials/new")

    item = crud.create_material(db, {"name": name.strip(), "unit": unit.strip(), "unit_cost": crud.decimalize(unit_cost), "notes": text_or_none(notes), "is_active": True, **inventory_settings})

    create_audit_log(db, request, user, "create", "material", item.id, item.name)

    flash(request, "Material creado.", "success")

    return go("/materials")





@router.get("/materials/{material_id}/edit", response_class=HTMLResponse)

def materials_edit(request: Request, material_id: int, db: Session = Depends(get_db)):

    user = require_permission(request, db, "materials.manage")

    return render(request, db, "materials/form.html", user=user, item=crud.get_material(db, material_id))





@router.post("/materials/{material_id}/edit")

def materials_update(request: Request, material_id: int, name: str = Form(...), unit: str = Form(...), unit_cost: str = Form(...), notes: str | None = Form(None), is_stock_item: str | None = Form(None), min_stock: str | None = Form(None), reorder_point: str | None = Form(None), db: Session = Depends(get_db)):

    user = require_permission(request, db, "materials.manage")

    item = crud.get_material(db, material_id)

    if item:
        try:
            inventory_settings = crud.normalize_material_inventory_settings(checked(is_stock_item), min_stock, reorder_point)
        except crud.InventoryValidationError as exc:
            flash(request, str(exc), "error")
            return go(f"/materials/{material_id}/edit")

        crud.update_material(db, item, {"name": name.strip(), "unit": unit.strip(), "unit_cost": crud.decimalize(unit_cost), "notes": text_or_none(notes), **inventory_settings})

        create_audit_log(db, request, user, "update", "material", item.id, item.name)

    flash(request, "Material actualizado.", "success")

    return go("/materials")





@router.post("/materials/{material_id}/toggle")

def materials_toggle(request: Request, material_id: int, db: Session = Depends(get_db)):

    user = require_permission(request, db, "materials.manage")

    item = crud.get_material(db, material_id)

    if item:

        crud.toggle_material(db, item)

        create_audit_log(db, request, user, "toggle", "material", item.id, f"Activo={item.is_active}")

    return go("/materials")





# === Budgets ===



@router.get("/budgets", response_class=HTMLResponse)

def budgets_list(request: Request, db: Session = Depends(get_db)):

    user = require_permission(request, db, "budgets.manage")

    return render(request, db, "budgets/list.html", user=user, **crud.budgets_index_context(db))





@router.get("/projects/{project_id}/budgets/new", response_class=HTMLResponse)

def budgets_new(request: Request, project_id: int, db: Session = Depends(get_db)):

    user = require_permission(request, db, "budgets.manage")

    project = crud.get_project(db, project_id)

    if project is None:

        flash(request, "Proyecto no encontrado.", "error")

        return go("/budgets")

    return render(request, db, "budgets/form.html", user=user, project=project, item=None, statuses=crud.BUDGET_STATUSES)





@router.post("/projects/{project_id}/budgets/new")

def budgets_create(request: Request, project_id: int, title: str = Form(...), db: Session = Depends(get_db)):

    user = require_permission(request, db, "budgets.manage")

    project = crud.get_project(db, project_id)

    if project is None:

        flash(request, "Proyecto no encontrado.", "error")

        return go("/budgets")

    try:

        clean_title = required_text(title, "El nombre del presupuesto")

    except ValueError as exc:

        flash(request, str(exc), "error")

        return go(f"/projects/{project_id}/budgets/new")

    item = crud.create_budget(db, project, clean_title)

    create_audit_log(db, request, user, "create", "budget", item.id, item.title)

    flash(request, "Presupuesto creado.", "success")

    return go(f"/budgets/{item.id}")





@router.get("/budgets/{budget_id}", response_class=HTMLResponse)

def budgets_detail(request: Request, budget_id: int, db: Session = Depends(get_db)):

    user = require_permission(request, db, "budgets.manage")

    budget = crud.get_budget(db, budget_id)

    if budget is None:

        flash(request, "Presupuesto no encontrado.", "error")

        return go("/budgets")

    return render(request, db, "budgets/detail.html", user=user, item=budget, **crud.budget_detail_context(db, budget))





@router.get("/budgets/{budget_id}/edit", response_class=HTMLResponse)

def budgets_edit(request: Request, budget_id: int, db: Session = Depends(get_db)):

    user = require_permission(request, db, "budgets.manage")

    budget = crud.get_budget(db, budget_id)

    if budget is None:

        flash(request, "Presupuesto no encontrado.", "error")

        return go("/budgets")

    return render(request, db, "budgets/form.html", user=user, project=budget.project, item=budget, statuses=crud.BUDGET_STATUSES)





@router.post("/budgets/{budget_id}/edit")

def budgets_update(request: Request, budget_id: int, title: str = Form(...), status: str = Form(...), db: Session = Depends(get_db)):

    user = require_permission(request, db, "budgets.manage")

    budget = crud.get_budget(db, budget_id)

    try:

        clean_title = required_text(title, "El nombre del presupuesto")

        if status not in crud.BUDGET_STATUSES:

            raise ValueError("El estado del presupuesto no es valido.")

    except ValueError as exc:

        flash(request, str(exc), "error")

        return go(f"/budgets/{budget_id}/edit")

    if budget:

        crud.update_budget(db, budget, clean_title, status)

        create_audit_log(db, request, user, "update", "budget", budget.id, f"Estado={status}")

    flash(request, "Presupuesto actualizado.", "success")

    return go(f"/budgets/{budget_id}")





@router.post("/budgets/{budget_id}/duplicate")

def budgets_duplicate(request: Request, budget_id: int, db: Session = Depends(get_db)):

    user = require_permission(request, db, "budgets.manage")

    budget = crud.get_budget(db, budget_id)

    if budget is None:

        return go("/budgets")

    new_budget = crud.duplicate_budget(db, budget)

    create_audit_log(db, request, user, "create", "budget_duplicate", new_budget.id, f"Desde presupuesto {budget.id}")

    flash(request, "Presupuesto duplicado.", "success")

    return go(f"/budgets/{new_budget.id}")





@router.get("/budgets/{budget_id}/export/pdf")

def budgets_export_pdf(request: Request, budget_id: int, db: Session = Depends(get_db)):

    user = require_permission(request, db, "budgets.manage")

    budget = crud.get_budget(db, budget_id)

    if budget is None:

        return go("/budgets")

    create_audit_log(db, request, user, "export", "budget_pdf", budget.id, budget.title)

    return budget_pdf_response(budget, crud.calculate_budget_totals(budget, crud.get_settings_row(db)))





@router.get("/budgets/{budget_id}/export/xlsx")

def budgets_export_excel(request: Request, budget_id: int, db: Session = Depends(get_db)):

    user = require_permission(request, db, "budgets.manage")

    budget = crud.get_budget(db, budget_id)

    if budget is None:

        return go("/budgets")

    create_audit_log(db, request, user, "export", "budget_xlsx", budget.id, budget.title)

    return budget_excel_response(budget, crud.calculate_budget_totals(budget, crud.get_settings_row(db)))



@router.get("/budgets/{budget_id}/chapters/new", response_class=HTMLResponse)

def chapters_new(request: Request, budget_id: int, db: Session = Depends(get_db)):

    user = require_permission(request, db, "budgets.manage")

    budget = crud.get_budget(db, budget_id)

    if budget is None:

        flash(request, "Presupuesto no encontrado.", "error")

        return go("/budgets")

    return render(request, db, "budgets/chapter_form.html", user=user, budget=budget, item=None)





@router.post("/budgets/{budget_id}/chapters/new")

def chapters_create(request: Request, budget_id: int, name: str = Form(...), order_no: str = Form(...), duration_days: str | None = Form(None), crew_size: str | None = Form(None), notes: str | None = Form(None), overhead_pct: str | None = Form(None), profit_pct: str | None = Form(None), contingency_pct: str | None = Form(None), db: Session = Depends(get_db)):

    user = require_permission(request, db, "budgets.manage")

    budget = crud.get_budget(db, budget_id)

    if budget is None:

        return go("/budgets")

    try:

        chapter_data = {

            "name": required_text(name, "El nombre del capitulo"),

            "order_no": parse_non_negative_int(order_no, "El orden", minimum=1),

            "duration_days": parse_non_negative_int(duration_days, "La duracion", allow_blank=True),

            "crew_size": parse_non_negative_int(crew_size, "La dotacion", allow_blank=True),

            "notes": text_or_none(notes),

            "overhead_pct": parse_non_negative_decimal(overhead_pct, "El overhead", allow_blank=True) or crud.ZERO,

            "profit_pct": parse_non_negative_decimal(profit_pct, "La utilidad", allow_blank=True) or crud.ZERO,

            "contingency_pct": parse_non_negative_decimal(contingency_pct, "La contingencia", allow_blank=True) or crud.ZERO,

        }

    except ValueError as exc:

        flash(request, str(exc), "error")

        return go(f"/budgets/{budget_id}/chapters/new")

    chapter = crud.create_budget_chapter(db, budget, chapter_data)

    create_audit_log(db, request, user, "create", "budget_chapter", chapter.id, chapter.name)

    flash(request, "Capitulo creado.", "success")

    return go(f"/chapters/{chapter.id}")





@router.get("/chapters/{chapter_id}", response_class=HTMLResponse)

def chapters_detail(request: Request, chapter_id: int, db: Session = Depends(get_db)):

    user = require_permission(request, db, "budgets.manage")

    chapter = crud.get_chapter(db, chapter_id)

    if chapter is None:

        return go("/budgets")

    return render(request, db, "budgets/chapter_detail.html", user=user, item=chapter, materials=crud.active_materials(db), category_labels=CATEGORY_LABELS, **crud.chapter_detail_context(db, chapter))





@router.post("/chapters/{chapter_id}/purchase-request")

def chapters_create_purchase_request(request: Request, chapter_id: int, db: Session = Depends(get_db)):

    user = require_permission(request, db, "budgets.manage")

    require_permission(request, db, "purchases.manage")

    chapter = crud.get_chapter(db, chapter_id)

    if chapter is None:

        flash(request, "Capitulo no encontrado.", "error")

        return go("/budgets")

    try:

        purchase, created = create_purchase_request_from_budget_chapter(db, chapter, user.id)

    except ValueError as exc:

        flash(request, str(exc), "error")

        return go(f"/chapters/{chapter_id}")

    if created:

        create_audit_log(db, request, user, "create", "purchase_request", purchase.id, f"Auto desde capitulo {chapter.id}")

        flash(request, "Se creo una solicitud de compra borrador con los materiales del capitulo.", "success")

    else:

        flash(request, "Ya existe una solicitud borrador para este capitulo. Se abrio esa solicitud.", "info")

    return go(f"/purchases/{purchase.id}")



@router.post("/chapters/{chapter_id}/production-tasks")

def chapters_create_production_tasks(request: Request, chapter_id: int, db: Session = Depends(get_db)):

    user = require_permission(request, db, "budgets.manage")

    require_permission(request, db, "production.manage")

    chapter = crud.get_chapter(db, chapter_id)

    if chapter is None:

        flash(request, "Capitulo no encontrado.", "error")

        return go("/budgets")

    if chapter.budget.status != "accepted":

        flash(request, "Solo puedes pasar a Produccion capitulos de presupuestos aceptados.", "error")

        return go(f"/chapters/{chapter_id}")

    labor_items = [row for row in chapter.labor_items if crud.decimalize(row.hours) > crud.ZERO]

    if not labor_items:

        flash(request, "Este capitulo no tiene HH de mano de obra para convertir en tareas.", "warning")

        return go(f"/chapters/{chapter_id}")

    existing_titles = {
        row.title.strip().lower()
        for row in db.query(models.ProjectTask)
        .filter(
            models.ProjectTask.project_id == chapter.budget.project_id,
            models.ProjectTask.budget_chapter_id == chapter.id,
        )
        .all()
    }

    created_count = 0
    skipped_count = 0

    for labor in labor_items:

        title = (labor.description or "").strip()
        if not title:
            skipped_count += 1
            continue

        if title.lower() in existing_titles:
            skipped_count += 1
            continue

        planned_hours = (crud.decimalize(labor.hours) * crud.decimalize(labor.factor)).quantize(Decimal("0.01"))
        description_parts = [f"Generada automaticamente desde el capitulo {chapter.order_no}. {chapter.name}."]
        if labor.notes:
            description_parts.append(labor.notes.strip())
        description_parts.append("Pendiente de planificacion diaria y ejecucion en Produccion.")
        task = crud.create_project_task(
            db,
            {
                "project_id": chapter.budget.project_id,
                "task_template_id": None,
                "title": title,
                "description": " \n".join(description_parts),
                "planned_hours": planned_hours,
                "due_date": None,
                "created_by_user_id": user.id,
                "assigned_to_user_id": None,
                "budget_chapter_id": chapter.id,
                "status": "open",
            },
        )
        existing_titles.add(title.lower())
        created_count += 1
        create_audit_log(db, request, user, "create", "project_task", task.id, f"Auto desde capitulo {chapter.id}")

    if created_count:

        flash(request, f"Se crearon {created_count} tareas de Produccion para este capitulo. {skipped_count} ya existian o se omitieron.", "success")

        return go("/production/tasks")

    flash(request, "No se crearon tareas nuevas: ya existian tareas para estas HH o faltaba descripcion utilizable.", "info")

    return go(f"/chapters/{chapter_id}")





@router.get("/chapters/{chapter_id}/edit", response_class=HTMLResponse)

def chapters_edit(request: Request, chapter_id: int, db: Session = Depends(get_db)):

    user = require_permission(request, db, "budgets.manage")

    chapter = crud.get_chapter(db, chapter_id)

    if chapter is None:

        flash(request, "Capitulo no encontrado.", "error")

        return go("/budgets")

    return render(request, db, "budgets/chapter_form.html", user=user, budget=chapter.budget, item=chapter)





@router.post("/chapters/{chapter_id}/edit")

def chapters_update(request: Request, chapter_id: int, name: str = Form(...), order_no: str = Form(...), duration_days: str | None = Form(None), crew_size: str | None = Form(None), notes: str | None = Form(None), overhead_pct: str | None = Form(None), profit_pct: str | None = Form(None), contingency_pct: str | None = Form(None), db: Session = Depends(get_db)):

    user = require_permission(request, db, "budgets.manage")

    chapter = crud.get_chapter(db, chapter_id)

    try:

        chapter_data = {

            "name": required_text(name, "El nombre del capitulo"),

            "order_no": parse_non_negative_int(order_no, "El orden", minimum=1),

            "duration_days": parse_non_negative_int(duration_days, "La duracion", allow_blank=True),

            "crew_size": parse_non_negative_int(crew_size, "La dotacion", allow_blank=True),

            "notes": text_or_none(notes),

            "overhead_pct": parse_non_negative_decimal(overhead_pct, "El overhead", allow_blank=True) or crud.ZERO,

            "profit_pct": parse_non_negative_decimal(profit_pct, "La utilidad", allow_blank=True) or crud.ZERO,

            "contingency_pct": parse_non_negative_decimal(contingency_pct, "La contingencia", allow_blank=True) or crud.ZERO,

        }

    except ValueError as exc:

        flash(request, str(exc), "error")

        return go(f"/chapters/{chapter_id}/edit")

    if chapter:

        crud.update_budget_chapter(db, chapter, chapter_data)

        create_audit_log(db, request, user, "update", "budget_chapter", chapter.id, chapter.name)

    flash(request, "Capitulo actualizado.", "success")

    return go(f"/chapters/{chapter_id}")





@router.post("/chapters/{chapter_id}/delete")

def chapters_delete(request: Request, chapter_id: int, db: Session = Depends(get_db)):

    user = require_permission(request, db, "budgets.manage")

    chapter = crud.get_chapter(db, chapter_id)

    budget_id = chapter.budget_id if chapter else None

    if chapter:

        crud.delete_budget_chapter(db, chapter)

        create_audit_log(db, request, user, "toggle", "budget_chapter", chapter.id, "Eliminado logicamente")

    return go(f"/budgets/{budget_id}" if budget_id else "/budgets")





@router.get("/chapters/{chapter_id}/items/{category}/new", response_class=HTMLResponse)

def budget_item_new(request: Request, chapter_id: int, category: str, db: Session = Depends(get_db)):

    user = require_permission(request, db, "budgets.manage")

    chapter = crud.get_chapter(db, chapter_id)

    if chapter is None:

        flash(request, "Capitulo no encontrado.", "error")

        return go("/budgets")

    try:

        crud.get_budget_item_model(category)

    except ValueError as exc:

        flash(request, str(exc), "error")

        return go(f"/chapters/{chapter_id}")

    return render(request, db, "budgets/item_form.html", user=user, chapter=chapter, category=category, category_label=CATEGORY_LABELS.get(category, category), item=None, materials=crud.active_materials(db), **crud.budget_item_form_context(db, chapter, category))





@router.post("/chapters/{chapter_id}/items/{category}/new")

def budget_item_create(request: Request, chapter_id: int, category: str, description: str = Form(...), unit: str | None = Form(None), qty: str | None = Form(None), unit_cost: str | None = Form(None), hours: str | None = Form(None), hh_rate: str | None = Form(None), factor: str | None = Form(None), amount: str | None = Form(None), notes: str | None = Form(None), material_id: str | None = Form(None), db: Session = Depends(get_db)):

    user = require_permission(request, db, "budgets.manage")

    chapter = crud.get_chapter(db, chapter_id)

    if chapter is None:

        flash(request, "Capitulo no encontrado.", "error")

        return go("/budgets")

    try:

        crud.get_budget_item_model(category)

        payload = material_budget_item_payload(db, description, unit, qty, unit_cost, notes, material_id) if category == "materials" else budget_item_payload(category, description, unit, qty, unit_cost, hours, hh_rate, factor, amount, notes, material_id)

    except ValueError as exc:

        flash(request, str(exc), "error")

        return go(f"/chapters/{chapter_id}/items/{category}/new")

    item = crud.create_budget_item(db, chapter, category, payload)

    create_audit_log(db, request, user, "create", f"budget_item_{category}", item.id, description)

    flash(request, "Item agregado.", "success")

    return go(chapter_section_path(chapter_id, category))





@router.get("/chapters/{chapter_id}/items/{category}/{item_id}/edit", response_class=HTMLResponse)

def budget_item_edit(request: Request, chapter_id: int, category: str, item_id: int, db: Session = Depends(get_db)):

    user = require_permission(request, db, "budgets.manage")

    chapter = crud.get_chapter(db, chapter_id)

    if chapter is None:

        flash(request, "Capitulo no encontrado.", "error")

        return go("/budgets")

    try:

        crud.get_budget_item_model(category)

        item = get_budget_item(db, category, item_id)

    except ValueError as exc:

        flash(request, str(exc), "error")

        return go(f"/chapters/{chapter_id}")

    if item is None or item.chapter_id != chapter_id:

        flash(request, "Item no encontrado para esta categoria.", "error")

        return go(chapter_section_path(chapter_id, category))

    return render(request, db, "budgets/item_form.html", user=user, chapter=chapter, category=category, category_label=CATEGORY_LABELS.get(category, category), item=item, materials=crud.active_materials(db), **crud.budget_item_form_context(db, chapter, category, item))





@router.post("/chapters/{chapter_id}/items/{category}/{item_id}/edit")

def budget_item_update(request: Request, chapter_id: int, category: str, item_id: int, description: str = Form(...), unit: str | None = Form(None), qty: str | None = Form(None), unit_cost: str | None = Form(None), hours: str | None = Form(None), hh_rate: str | None = Form(None), factor: str | None = Form(None), amount: str | None = Form(None), notes: str | None = Form(None), material_id: str | None = Form(None), db: Session = Depends(get_db)):

    user = require_permission(request, db, "budgets.manage")

    try:

        crud.get_budget_item_model(category)

        item = get_budget_item(db, category, item_id)

        payload = material_budget_item_payload(db, description, unit, qty, unit_cost, notes, material_id) if category == "materials" else budget_item_payload(category, description, unit, qty, unit_cost, hours, hh_rate, factor, amount, notes, material_id)

    except ValueError as exc:

        flash(request, str(exc), "error")

        return go(chapter_section_path(chapter_id, category))

    if item is None or item.chapter_id != chapter_id:

        flash(request, "Item no encontrado para esta categoria.", "error")

        return go(chapter_section_path(chapter_id, category))

    crud.update_budget_item(db, item, payload)

    create_audit_log(db, request, user, "update", f"budget_item_{category}", item.id, description)

    flash(request, "Item actualizado.", "success")

    return go(chapter_section_path(chapter_id, category))





@router.post("/chapters/{chapter_id}/items/{category}/{item_id}/delete")

def budget_item_delete(request: Request, chapter_id: int, category: str, item_id: int, db: Session = Depends(get_db)):

    user = require_permission(request, db, "budgets.manage")

    try:

        crud.get_budget_item_model(category)

        item = get_budget_item(db, category, item_id)

    except ValueError as exc:

        flash(request, str(exc), "error")

        return go(chapter_section_path(chapter_id, category))

    if item is None or item.chapter_id != chapter_id:

        flash(request, "Item no encontrado para esta categoria.", "error")

        return go(chapter_section_path(chapter_id, category))

    crud.delete_budget_item(db, item)

    create_audit_log(db, request, user, "toggle", f"budget_item_{category}", item_id, "Eliminado")

    flash(request, "Item eliminado.", "success")

    return go(chapter_section_path(chapter_id, category))



# === Production setup ===



@router.get("/production/task-templates", response_class=HTMLResponse)

def task_templates_list(request: Request, db: Session = Depends(get_db)):

    user = require_permission(request, db, "production.manage")

    return render(request, db, "production/task_templates.html", user=user, items=crud.list_task_templates(db))





@router.get("/production/task-templates/new", response_class=HTMLResponse)

def task_templates_new(request: Request, db: Session = Depends(get_db)):

    user = require_permission(request, db, "production.manage")

    return render(request, db, "production/task_template_form.html", user=user, item=None)





@router.post("/production/task-templates/new")

def task_templates_create(request: Request, name: str = Form(...), description: str | None = Form(None), default_unit: str | None = Form(None), db: Session = Depends(get_db)):

    user = require_permission(request, db, "production.manage")

    item = crud.create_task_template(db, {"name": name.strip(), "description": text_or_none(description), "default_unit": text_or_none(default_unit), "is_active": True})

    create_audit_log(db, request, user, "create", "task_template", item.id, item.name)

    return go("/production/task-templates")





@router.get("/production/task-templates/{template_id}/edit", response_class=HTMLResponse)

def task_templates_edit(request: Request, template_id: int, db: Session = Depends(get_db)):

    user = require_permission(request, db, "production.manage")

    return render(request, db, "production/task_template_form.html", user=user, item=crud.get_task_template(db, template_id))





@router.post("/production/task-templates/{template_id}/edit")

def task_templates_update(request: Request, template_id: int, name: str = Form(...), description: str | None = Form(None), default_unit: str | None = Form(None), db: Session = Depends(get_db)):

    user = require_permission(request, db, "production.manage")

    item = crud.get_task_template(db, template_id)

    if item:

        crud.update_task_template(db, item, {"name": name.strip(), "description": text_or_none(description), "default_unit": text_or_none(default_unit)})

        create_audit_log(db, request, user, "update", "task_template", item.id, item.name)

    return go("/production/task-templates")





@router.post("/production/task-templates/{template_id}/toggle")

def task_templates_toggle(request: Request, template_id: int, db: Session = Depends(get_db)):

    user = require_permission(request, db, "production.manage")

    item = crud.get_task_template(db, template_id)

    if item:

        crud.toggle_task_template(db, item)

        create_audit_log(db, request, user, "toggle", "task_template", item.id, f"Activo={item.is_active}")

    return go("/production/task-templates")





# === Production ===



def _production_return_path(value: str | None, fallback: str) -> str:

    clean_value = (value or "").strip()
    if clean_value.startswith("/production") or clean_value.startswith("/projects/"):
        return clean_value
    return fallback


def _task_assignable_user_ids(task: models.ProjectTask) -> set[int]:
    ids = {row.id for row in task.operative_users}
    if task.assigned_to_user_id is not None:
        ids.add(task.assigned_to_user_id)
    return ids


def _task_assignable_users(task: models.ProjectTask) -> list[models.User]:
    users: list[models.User] = []
    seen: set[int] = set()
    if task.assigned_to_user is not None:
        users.append(task.assigned_to_user)
        seen.add(task.assigned_to_user.id)
    for row in task.operative_users:
        if row.id not in seen:
            users.append(row)
            seen.add(row.id)
    return users


def _validated_project_subtask_id(db: Session, task_id: int | None, subtask_id: str | None) -> int | None:
    clean_subtask_id = int_or_none(subtask_id)
    if clean_subtask_id is None:
        return None
    if task_id is None:
        raise ValueError("La subtarea operativa requiere una tarea macro asociada.")
    subtask = crud.get_project_subtask(db, clean_subtask_id)
    if subtask is None or subtask.project_task_id != task_id:
        raise ValueError("La subtarea operativa seleccionada no pertenece a la tarea macro indicada.")
    return clean_subtask_id


def _distinct_int_list(values: list[str]) -> list[int]:
    ids: list[int] = []
    seen: set[int] = set()
    for raw in values:
        value = int_or_none(raw)
        if value is None or value in seen:
            continue
        ids.append(value)
        seen.add(value)
    return ids


def _split_hours_evenly(total_hours: Decimal, count: int) -> list[Decimal]:
    if count <= 0:
        return []
    quant = Decimal("0.01")
    total = total_hours.quantize(quant)
    base = (total / Decimal(count)).quantize(quant)
    shares = [base for _ in range(count)]
    difference = total - sum(shares, Decimal("0.00"))
    index = 0
    while difference != Decimal("0.00"):
        step = quant if difference > Decimal("0.00") else -quant
        shares[index] = (shares[index] + step).quantize(quant)
        difference = (difference - step).quantize(quant)
        index = (index + 1) % count
    return shares



def _scope_time_entries(db: Session, project_id: int, task_id: int | None, user_id: int | None, work_date: date) -> list[models.TimeEntry]:
    if user_id is None:
        return []
    query = db.query(models.TimeEntry).filter(
        models.TimeEntry.project_id == project_id,
        models.TimeEntry.user_id == user_id,
        models.TimeEntry.date == work_date,
    )
    if task_id is None:
        query = query.filter(models.TimeEntry.project_task_id.is_(None))
    else:
        query = query.filter(models.TimeEntry.project_task_id == task_id)
    return query.order_by(models.TimeEntry.created_at.desc()).all()


def _scope_is_locked_for_weekly(db: Session, project_id: int, task_id: int | None, user_id: int | None, work_date: date) -> bool:
    return any(row.status in {"submitted", "approved"} for row in _scope_time_entries(db, project_id, task_id, user_id, work_date))


@router.get("/production/tasks", response_class=HTMLResponse)

def production_tasks_list(request: Request, db: Session = Depends(get_db)):

    user = require_permission(request, db, "production.manage")

    return render(request, db, "production/tasks_list.html", user=user, **crud.production_tasks_context(db))





@router.get("/production/tasks/new", response_class=HTMLResponse)

def production_tasks_new(request: Request, db: Session = Depends(get_db), project_id: int | None = None, return_to: str | None = None):

    user = require_permission(request, db, "production.manage")

    return render(request, db, "production/task_form.html", user=user, item=None, selected_project_id=project_id, return_to=_production_return_path(return_to, "/production/tasks"), projects=crud.active_projects(db), templates_list=crud.active_task_templates(db), users=crud.active_users(db), chapters=db.query(models.BudgetChapter).filter(models.BudgetChapter.is_deleted.is_(False)).order_by(models.BudgetChapter.name).all(), statuses=crud.TASK_STATUSES)





@router.post("/production/tasks/new")

def production_tasks_create(request: Request, project_id: int = Form(...), task_template_id: str | None = Form(None), title: str = Form(...), description: str | None = Form(None), planned_hours: str | None = Form(None), start_date: str | None = Form(None), end_date: str | None = Form(None), due_date: str | None = Form(None), assigned_to_user_id: str | None = Form(None), crew_user_ids: list[str] = Form([]), budget_chapter_id: str | None = Form(None), status: str = Form(...), return_to: str | None = Form(None), db: Session = Depends(get_db)):

    user = require_permission(request, db, "production.manage")

    try:

        task_id = int_or_none(task_template_id)

        chapter_id = int_or_none(budget_chapter_id)

        if status not in crud.TASK_STATUSES:

            raise ValueError("El estado de la tarea no es valido.")

        if not chapter_matches_project(db, chapter_id, project_id):

            raise ValueError("El capitulo seleccionado no pertenece al proyecto indicado.")

        start = date_or_none(start_date)
        end = date_or_none(end_date)
        if start and end and start > end:
            raise ValueError("La fecha de inicio no puede ser posterior a la fecha de termino.")

        item = crud.create_project_task(db, {"project_id": project_id, "task_template_id": task_id, "title": required_text(title, "El titulo de la tarea"), "description": text_or_none(description), "planned_hours": parse_non_negative_decimal(planned_hours, "Las HH planificadas", allow_blank=True), "start_date": start, "end_date": end, "due_date": date_or_none(due_date), "created_by_user_id": user.id, "assigned_to_user_id": int_or_none(assigned_to_user_id), "operative_user_ids": crew_user_ids, "budget_chapter_id": chapter_id, "status": status})
        distribution_result = crud.sync_preliminary_task_distribution(db, item, user.id)

    except ValueError as exc:

        flash(request, str(exc), "error")

        return go(f"/production/tasks/new?project_id={project_id}")

    create_audit_log(db, request, user, "create", "project_task", item.id, item.title)

    flash(request, "Tarea creada.", "success")
    if distribution_result.get("applied") and distribution_result.get("generated_count"):
        flash(request, f"Se genero una base preliminar de {distribution_result['generated_count']} dias habiles para la tarea.", "info")

    return go(_production_return_path(return_to, "/production/tasks"))





@router.get("/production/tasks/{task_id}", response_class=HTMLResponse)

def production_task_detail(request: Request, task_id: int, db: Session = Depends(get_db)):

    user = require_permission(request, db, "production.manage")

    item = crud.get_project_task(db, task_id)

    if item is None:

        flash(request, "Tarea no encontrada.", "error")

        return go("/production/tasks")

    return render(request, db, "production/task_detail.html", user=user, item=item, users=crud.active_users(db), assignable_users=_task_assignable_users(item), statuses=crud.TASK_STATUSES, subtask_statuses=crud.SUBTASK_STATUSES, return_to=f"/production/tasks/{task_id}", **crud.production_task_detail_context(db, item))





@router.get("/production/tasks/{task_id}/edit", response_class=HTMLResponse)

def production_tasks_edit(request: Request, task_id: int, db: Session = Depends(get_db), return_to: str | None = None):

    user = require_permission(request, db, "production.manage")

    return render(request, db, "production/task_form.html", user=user, item=crud.get_project_task(db, task_id), return_to=_production_return_path(return_to, f"/production/tasks/{task_id}"), projects=crud.active_projects(db), templates_list=crud.active_task_templates(db), users=crud.active_users(db), chapters=db.query(models.BudgetChapter).filter(models.BudgetChapter.is_deleted.is_(False)).order_by(models.BudgetChapter.name).all(), statuses=crud.TASK_STATUSES)





@router.post("/production/tasks/{task_id}/edit")

def production_tasks_update(request: Request, task_id: int, project_id: int = Form(...), task_template_id: str | None = Form(None), title: str = Form(...), description: str | None = Form(None), planned_hours: str | None = Form(None), start_date: str | None = Form(None), end_date: str | None = Form(None), due_date: str | None = Form(None), assigned_to_user_id: str | None = Form(None), crew_user_ids: list[str] = Form([]), budget_chapter_id: str | None = Form(None), status: str = Form(...), return_to: str | None = Form(None), db: Session = Depends(get_db)):

    user = require_permission(request, db, "production.manage")

    item = crud.get_project_task(db, task_id)

    try:

        template_id = int_or_none(task_template_id)

        chapter_id = int_or_none(budget_chapter_id)

        if status not in crud.TASK_STATUSES:

            raise ValueError("El estado de la tarea no es valido.")

        if not chapter_matches_project(db, chapter_id, project_id):

            raise ValueError("El capitulo seleccionado no pertenece al proyecto indicado.")

        start = date_or_none(start_date)
        end = date_or_none(end_date)
        if start and end and start > end:
            raise ValueError("La fecha de inicio no puede ser posterior a la fecha de termino.")

        payload = {"project_id": project_id, "task_template_id": template_id, "title": required_text(title, "El titulo de la tarea"), "description": text_or_none(description), "planned_hours": parse_non_negative_decimal(planned_hours, "Las HH planificadas", allow_blank=True), "start_date": start, "end_date": end, "due_date": date_or_none(due_date), "assigned_to_user_id": int_or_none(assigned_to_user_id), "operative_user_ids": crew_user_ids, "budget_chapter_id": chapter_id, "status": status}

    except ValueError as exc:

        flash(request, str(exc), "error")

        return go(f"/production/tasks/{task_id}/edit")

    if item:

        crud.update_project_task(db, item, payload)
        distribution_result = crud.sync_preliminary_task_distribution(db, item, user.id)

        create_audit_log(db, request, user, "update", "project_task", item.id, item.title)

    flash(request, "Tarea actualizada.", "success")
    if item:
        if distribution_result.get("applied") and distribution_result.get("generated_count"):
            flash(request, f"Se sincronizo la base preliminar en {distribution_result['generated_count']} dias habiles.", "info")
        elif distribution_result.get("cleared"):
            flash(request, "Se limpio la base preliminar automatica porque la tarea ya no tiene rango u HH suficientes.", "info")
        elif distribution_result.get("skipped_manual"):
            flash(request, "La base diaria ya tiene ajustes manuales; no se sobreescribio la distribucion automatica.", "info")

    return go(_production_return_path(return_to, f"/production/tasks/{task_id}"))


@router.post("/production/tasks/{task_id}/subtasks")
def production_subtask_create(request: Request, task_id: int, title: str = Form(...), description: str | None = Form(None), sequence_order: str | None = Form(None), status: str = Form(...), planned_hours: str | None = Form(None), area_or_zone: str | None = Form(None), is_active: str | None = Form(None), return_to: str | None = Form(None), db: Session = Depends(get_db)):
    user = require_permission(request, db, "production.manage")
    task = crud.get_project_task(db, task_id)
    if task is None:
        flash(request, "Tarea no encontrada.", "error")
        return go("/production/tasks")

    try:
        if status not in crud.SUBTASK_STATUSES:
            raise ValueError("El estado de la subtarea no es valido.")
        order_value = int_or_none(sequence_order)
        if order_value is None:
            order_value = len(task.subtasks) + 1
        item = crud.create_project_subtask(db, {
            "project_task_id": task.id,
            "title": required_text(title, "El titulo de la subtarea"),
            "description": text_or_none(description),
            "sequence_order": max(order_value, 1),
            "status": status,
            "planned_hours": parse_non_negative_decimal(planned_hours, "Las HH planificadas de la subtarea", allow_blank=True),
            "area_or_zone": text_or_none(area_or_zone),
            "is_active": bool(is_active),
        })
    except ValueError as exc:
        flash(request, str(exc), "error")
        return go(_production_return_path(return_to, f"/production/tasks/{task_id}"))

    create_audit_log(db, request, user, "create", "project_subtask", item.id, item.title)
    flash(request, "Subtarea operativa creada.", "success")
    return go(_production_return_path(return_to, f"/production/tasks/{task_id}"))


@router.post("/production/tasks/{task_id}/subtasks/{subtask_id}/edit")
def production_subtask_update(request: Request, task_id: int, subtask_id: int, title: str = Form(...), description: str | None = Form(None), sequence_order: str | None = Form(None), status: str = Form(...), planned_hours: str | None = Form(None), area_or_zone: str | None = Form(None), is_active: str | None = Form(None), return_to: str | None = Form(None), db: Session = Depends(get_db)):
    user = require_permission(request, db, "production.manage")
    task = crud.get_project_task(db, task_id)
    subtask = crud.get_project_subtask(db, subtask_id)
    if task is None or subtask is None or subtask.project_task_id != task_id:
        flash(request, "Subtarea no encontrada.", "error")
        return go("/production/tasks")

    try:
        if status not in crud.SUBTASK_STATUSES:
            raise ValueError("El estado de la subtarea no es valido.")
        order_value = int_or_none(sequence_order)
        crud.update_project_subtask(db, subtask, {
            "title": required_text(title, "El titulo de la subtarea"),
            "description": text_or_none(description),
            "sequence_order": max(order_value or 1, 1),
            "status": status,
            "planned_hours": parse_non_negative_decimal(planned_hours, "Las HH planificadas de la subtarea", allow_blank=True),
            "area_or_zone": text_or_none(area_or_zone),
            "is_active": bool(is_active),
        })
    except ValueError as exc:
        flash(request, str(exc), "error")
        return go(_production_return_path(return_to, f"/production/tasks/{task_id}"))

    create_audit_log(db, request, user, "update", "project_subtask", subtask.id, subtask.title)
    flash(request, "Subtarea operativa actualizada.", "success")
    return go(_production_return_path(return_to, f"/production/tasks/{task_id}"))


@router.post("/production/tasks/{task_id}/daily-assignments")
def production_task_daily_assignment_create(request: Request, task_id: int, assign_date: str = Form(...), user_id: str = Form(...), project_subtask_id: str | None = Form(None), planned_hours: str = Form(...), notes: str | None = Form(None), return_to: str | None = Form(None), db: Session = Depends(get_db)):
    user = require_permission(request, db, "planning.manage")
    item = crud.get_project_task(db, task_id)
    if item is None:
        flash(request, "Tarea no encontrada.", "error")
        return go("/production/tasks")

    try:
        operative_user_id = int_or_none(user_id)
        if operative_user_id is None:
            raise ValueError("Selecciona un usuario operativo para la asignacion diaria.")
        assignable_ids = _task_assignable_user_ids(item)
        if operative_user_id not in assignable_ids:
            raise ValueError("La asignacion diaria solo puede cargarse para personas del crew operativo o el encargado de la tarea.")
        plan_date = date_or_none(assign_date)
        if plan_date is None:
            raise ValueError("La fecha de asignacion diaria no es valida.")
        subtask_id = _validated_project_subtask_id(db, item.id, project_subtask_id)
        if _scope_is_locked_for_weekly(db, item.project_id, item.id, operative_user_id, plan_date):
            raise ValueError("La carga ya tiene HH enviada o aprobada para esa tarea, persona y fecha. No puedes agregar otra asignacion desde la tarea.")
        crud.create_work_plan_entry(db, {
            "project_id": item.project_id,
            "project_task_id": item.id,
            "user_id": operative_user_id,
            "date": plan_date,
            "project_subtask_id": subtask_id,
            "planned_hours": parse_non_negative_decimal(planned_hours, "Las HH planificadas"),
            "notes": text_or_none(notes),
            "created_by_user_id": user.id,
        })
    except ValueError as exc:
        flash(request, str(exc), "error")
        return go(_production_return_path(return_to, f"/production/tasks/{task_id}"))

    create_audit_log(db, request, user, "create", "work_plan_entry", item.id, f"Asignacion diaria en {assign_date}")
    flash(request, "Asignacion diaria guardada.", "success")
    return go(_production_return_path(return_to, f"/production/tasks/{task_id}"))


@router.post("/production/tasks/{task_id}/daily-assignments/{entry_id}/edit")
def production_task_daily_assignment_update(request: Request, task_id: int, entry_id: int, assign_date: str = Form(...), user_id: str = Form(...), project_subtask_id: str | None = Form(None), planned_hours: str = Form(...), notes: str | None = Form(None), return_to: str | None = Form(None), db: Session = Depends(get_db)):
    user = require_permission(request, db, "planning.manage")
    item = crud.get_project_task(db, task_id)
    entry = crud.get_work_plan_entry(db, entry_id)
    if item is None or entry is None or entry.project_task_id != task_id:
        flash(request, "Asignacion diaria no encontrada.", "error")
        return go("/production/tasks")

    try:
        operative_user_id = int_or_none(user_id)
        if operative_user_id is None:
            raise ValueError("Selecciona un usuario operativo para la asignacion diaria.")
        assignable_ids = _task_assignable_user_ids(item)
        if operative_user_id not in assignable_ids:
            raise ValueError("La asignacion diaria solo puede cargarse para personas del crew operativo o el encargado de la tarea.")
        plan_date = date_or_none(assign_date)
        if plan_date is None:
            raise ValueError("La fecha de asignacion diaria no es valida.")
        subtask_id = _validated_project_subtask_id(db, item.id, project_subtask_id)
        if _scope_is_locked_for_weekly(db, entry.project_id, entry.project_task_id, entry.user_id, entry.date):
            raise ValueError("La asignacion ya fue enviada o aprobada en HH. Espera decision antes de ajustarla desde la tarea.")
        if (
            entry.user_id != operative_user_id
            or entry.date != plan_date
            or entry.project_id != item.project_id
            or entry.project_task_id != item.id
        ) and _scope_is_locked_for_weekly(db, item.project_id, item.id, operative_user_id, plan_date):
            raise ValueError("La tarea, persona y fecha elegidas ya tienen HH enviada o aprobada. No puedes mover esta asignacion a ese alcance.")
        crud.update_work_plan_entry(db, entry, {
            "user_id": operative_user_id,
            "date": plan_date,
            "project_subtask_id": subtask_id,
            "planned_hours": parse_non_negative_decimal(planned_hours, "Las HH planificadas"),
            "notes": text_or_none(notes),
        })
    except ValueError as exc:
        flash(request, str(exc), "error")
        return go(_production_return_path(return_to, f"/production/tasks/{task_id}"))

    create_audit_log(db, request, user, "update", "work_plan_entry", entry.id, f"Asignacion diaria en {assign_date}")
    flash(request, "Asignacion diaria actualizada.", "success")
    return go(_production_return_path(return_to, f"/production/tasks/{task_id}"))


@router.post("/production/tasks/{task_id}/daily-assignments/{entry_id}/delete")
def production_task_daily_assignment_delete(request: Request, task_id: int, entry_id: int, return_to: str | None = Form(None), db: Session = Depends(get_db)):
    user = require_permission(request, db, "planning.manage")
    entry = crud.get_work_plan_entry(db, entry_id)
    if entry is None or entry.project_task_id != task_id:
        flash(request, "Asignacion diaria no encontrada.", "error")
        return go("/production/tasks")

    if _scope_is_locked_for_weekly(db, entry.project_id, entry.project_task_id, entry.user_id, entry.date):
        flash(request, "La asignacion ya fue enviada o aprobada en HH. No puedes eliminarla desde la tarea hasta que se resuelva.", "error")
        return go(_production_return_path(return_to, f"/production/tasks/{task_id}"))

    crud.delete_work_plan_entry(db, entry)
    create_audit_log(db, request, user, "delete", "work_plan_entry", entry_id, f"Asignacion diaria tarea {task_id}")
    flash(request, "Asignacion diaria eliminada.", "success")
    return go(_production_return_path(return_to, f"/production/tasks/{task_id}"))



@router.get("/production/time-entries", response_class=HTMLResponse)

def time_entries_list(request: Request, db: Session = Depends(get_db)):

    user = require_login(request, db)

    is_manager = "time.approve" in user.permission_keys or "production.manage" in user.permission_keys

    context = crud.time_entries_context(db, user_id=None if is_manager else user.id)

    return render(request, db, "production/time_entries.html", user=user, can_approve=("time.approve" in user.permission_keys), **context)





@router.get("/production/time-entries/new", response_class=HTMLResponse)

def time_entries_new(request: Request, db: Session = Depends(get_db), project_id: int | None = None, task_id: int | None = None, return_to: str | None = None):

    user = require_login(request, db)

    selected_task = crud.get_project_task(db, task_id) if task_id else None

    return render(request, db, "production/time_entry_form.html", user=user, item=None, selected_project_id=project_id, selected_task_id=task_id, selected_task=selected_task, return_to=_production_return_path(return_to, "/production/time-entries"), projects=crud.active_projects(db), tasks=crud.list_project_tasks(db))





@router.post("/production/time-entries/new")

def time_entries_create(request: Request, project_id: int = Form(...), project_task_id: str | None = Form(None), work_date: str = Form(...), hours: str = Form(...), notes: str | None = Form(None), return_to: str | None = Form(None), db: Session = Depends(get_db)):

    user = require_login(request, db)

    try:

        task_id = int_or_none(project_task_id)

        if not task_matches_project(db, task_id, project_id):

            raise ValueError("La tarea seleccionada no pertenece al proyecto indicado.")

        item = crud.create_time_entry(db, {"project_id": project_id, "project_task_id": task_id, "user_id": user.id, "date": date.fromisoformat(work_date), "hours": parse_positive_decimal(hours, "Las horas trabajadas"), "notes": text_or_none(notes), "status": "draft"})

    except ValueError as exc:

        flash(request, str(exc), "error")

        return go(f"/production/time-entries/new?project_id={project_id}")

    create_audit_log(db, request, user, "create", "time_entry", item.id, f"{item.hours} HH")

    flash(request, "HH guardada en borrador.", "success")

    target = _production_return_path(return_to, "/production/time-entries")

    return go(target)





@router.get("/production/time-entries/{entry_id}/edit", response_class=HTMLResponse)

def time_entries_edit(request: Request, entry_id: int, db: Session = Depends(get_db), return_to: str | None = None):

    user = require_login(request, db)

    item = crud.get_time_entry(db, entry_id)

    return render(request, db, "production/time_entry_form.html", user=user, item=item, selected_task=item.project_task if item else None, return_to=_production_return_path(return_to, "/production/time-entries"), projects=crud.active_projects(db), tasks=crud.list_project_tasks(db))





@router.post("/production/time-entries/{entry_id}/edit")

def time_entries_update(request: Request, entry_id: int, project_id: int = Form(...), project_task_id: str | None = Form(None), work_date: str = Form(...), hours: str = Form(...), notes: str | None = Form(None), return_to: str | None = Form(None), db: Session = Depends(get_db)):

    user = require_login(request, db)

    item = crud.get_time_entry(db, entry_id)

    try:

        task_id = int_or_none(project_task_id)

        if not task_matches_project(db, task_id, project_id):

            raise ValueError("La tarea seleccionada no pertenece al proyecto indicado.")

        payload = {"project_id": project_id, "project_task_id": task_id, "date": date.fromisoformat(work_date), "hours": parse_positive_decimal(hours, "Las horas trabajadas"), "notes": text_or_none(notes)}

    except ValueError as exc:

        flash(request, str(exc), "error")

        return go(f"/production/time-entries/{entry_id}/edit")

    if item and (item.user_id == user.id or "production.manage" in user.permission_keys):

        crud.update_time_entry(db, item, payload)

        create_audit_log(db, request, user, "update", "time_entry", item.id, f"{payload['hours']} HH")

    flash(request, "HH actualizada.", "success")

    target = _production_return_path(return_to, "/production/time-entries")

    return go(target)





@router.post("/production/time-entries/{entry_id}/submit")

def time_entries_submit(request: Request, entry_id: int, db: Session = Depends(get_db)):

    user = require_login(request, db)

    item = crud.get_time_entry(db, entry_id)

    if item and item.user_id == user.id:

        crud.submit_time_entry(db, item)

        create_audit_log(db, request, user, "submit", "time_entry", item.id, f"HH submit {item.hours}")

        flash(request, "HH enviada a revision.", "success")

    return go("/production/time-entries")





@router.get("/production/time-entries/pending", response_class=HTMLResponse)

def time_entries_pending(request: Request, db: Session = Depends(get_db)):

    user = require_permission(request, db, "time.approve")

    return render(request, db, "production/pending_approvals.html", user=user, **crud.production_pending_approvals_context(db))





@router.post("/production/time-entries/{entry_id}/approve")

def time_entries_approve(request: Request, entry_id: int, decision_note: str | None = Form(None), review_confirmed: str | None = Form(None), db: Session = Depends(get_db)):

    user = require_permission(request, db, "time.approve")

    item = crud.get_time_entry(db, entry_id)

    if item:
        operational_comment = crud.operational_comment_for_time_entry(db, item)
        if operational_comment and operational_comment.requires_review and review_confirmed != "yes":
            flash(request, "Esta HH tiene novedad operativa y requiere confirmacion explicita antes de aprobarse.", "error")
            return go("/production/time-entries/pending")

        final_note = decision_note
        if operational_comment and operational_comment.requires_review:
            final_note = (decision_note or "").strip() or "Revision operativa confirmada antes de aprobar."

        crud.approve_time_entry(db, item, user, final_note)

        create_audit_log(db, request, user, "approve", "time_entry", item.id, final_note)

        flash(request, "HH aprobada.", "success")

    return go("/production/time-entries/pending")





@router.post("/production/time-entries/{entry_id}/reject")

def time_entries_reject(request: Request, entry_id: int, decision_note: str | None = Form(None), db: Session = Depends(get_db)):

    user = require_permission(request, db, "time.approve")

    item = crud.get_time_entry(db, entry_id)

    try:

        clean_note = required_text(decision_note, "El motivo de rechazo")

    except ValueError as exc:

        flash(request, str(exc), "error")

        return go("/production/time-entries/pending")

    if item:

        crud.reject_time_entry(db, item, user, clean_note)

        create_audit_log(db, request, user, "reject", "time_entry", item.id, clean_note)

        flash(request, "HH rechazada.", "success")

    return go("/production/time-entries/pending")



@router.get("/production/planning", response_class=HTMLResponse)

def production_planning(request: Request, db: Session = Depends(get_db), project_id: int | None = None, task_id: int | None = None, user_id: int | None = None, active_date: str | None = None):

    user = require_permission(request, db, "planning.manage")

    selected_date = date_or_none(active_date) or date.today()

    selected_task = crud.get_project_task(db, task_id) if task_id else None

    return render(request, db, "production/planning.html", user=user, projects=crud.active_projects(db), tasks=crud.list_project_tasks(db), subtasks=crud.list_project_subtasks(db), users=crud.active_users(db), active_date=selected_date, prev_date=selected_date - timedelta(days=1), next_date=selected_date + timedelta(days=1), selected_project_id=project_id, selected_task_id=task_id, selected_user_id=user_id, selected_task=selected_task, return_to=_production_return_path(f"/production/tasks/{task_id}" if task_id else None, f"/production/planning?active_date={selected_date}"), **crud.production_planning_context(db, selected_date, project_id=project_id, task_id=task_id, user_id=user_id))





@router.post("/production/planning")

def production_planning_create(request: Request, project_id: int = Form(...), project_task_id: str | None = Form(None), project_subtask_id: str | None = Form(None), user_id: str | None = Form(None), plan_date: str = Form(...), planned_hours: str = Form(...), notes: str | None = Form(None), return_to: str | None = Form(None), db: Session = Depends(get_db)):

    user = require_permission(request, db, "planning.manage")

    try:

        task_id = int_or_none(project_task_id)
        operative_user_id = int_or_none(user_id)

        if not task_matches_project(db, task_id, project_id):

            raise ValueError("La tarea seleccionada no pertenece al proyecto indicado.")

        task = crud.get_project_task(db, task_id) if task_id else None
        subtask_id = _validated_project_subtask_id(db, task_id, project_subtask_id)
        if task and operative_user_id is not None and operative_user_id not in _task_assignable_user_ids(task):
            raise ValueError("La persona asignada debe pertenecer al crew operativo o ser el encargado de la tarea seleccionada.")
        parsed_date = date.fromisoformat(plan_date)
        if _scope_is_locked_for_weekly(db, project_id, task_id, operative_user_id, parsed_date):
            raise ValueError("La carga ya tiene HH enviada o aprobada para ese alcance. No puedes agregar otra asignacion desde el dia.")

        item = crud.create_work_plan_entry(db, {"project_id": project_id, "project_task_id": task_id, "project_subtask_id": subtask_id, "user_id": operative_user_id, "date": parsed_date, "planned_hours": parse_positive_decimal(planned_hours, "Las HH planificadas"), "notes": text_or_none(notes), "created_by_user_id": user.id})

    except ValueError as exc:

        flash(request, str(exc), "error")

        return go(_production_return_path(return_to, f"/production/tasks/{task_id}" if task_id else f"/production/planning?active_date={plan_date}"))

    create_audit_log(db, request, user, "create", "work_plan_entry", item.id, f"{item.planned_hours} HH")

    flash(request, "Plan diario guardado.", "success")

    return go(_production_return_path(return_to, f"/production/tasks/{task_id}" if task_id else f"/production/planning?active_date={plan_date}"))





@router.post("/production/planning/{entry_id}/edit")
def production_planning_assignment_update(request: Request, entry_id: int, project_id: int = Form(...), project_task_id: str | None = Form(None), project_subtask_id: str | None = Form(None), user_id: str | None = Form(None), plan_date: str = Form(...), planned_hours: str = Form(...), notes: str | None = Form(None), return_to: str | None = Form(None), db: Session = Depends(get_db)):

    user = require_permission(request, db, "planning.manage")
    entry = crud.get_work_plan_entry(db, entry_id)
    if entry is None:
        flash(request, "Asignacion diaria no encontrada.", "error")
        return go("/production/planning")

    try:
        task_id = int_or_none(project_task_id)
        operative_user_id = int_or_none(user_id)
        if not task_matches_project(db, task_id, project_id):
            raise ValueError("La tarea seleccionada no pertenece al proyecto indicado.")
        task = crud.get_project_task(db, task_id) if task_id else None
        subtask_id = _validated_project_subtask_id(db, task_id, project_subtask_id)
        if task and operative_user_id is not None and operative_user_id not in _task_assignable_user_ids(task):
            raise ValueError("La persona asignada debe pertenecer al crew operativo o ser el encargado de la tarea seleccionada.")
        parsed_date = date.fromisoformat(plan_date)
        if _scope_is_locked_for_weekly(db, entry.project_id, entry.project_task_id, entry.user_id, entry.date):
            raise ValueError("La asignacion ya fue enviada o aprobada en HH. Espera decision antes de ajustarla desde el dia.")
        if (
            entry.project_id != project_id
            or entry.project_task_id != task_id
            or entry.user_id != operative_user_id
            or entry.date != parsed_date
        ) and _scope_is_locked_for_weekly(db, project_id, task_id, operative_user_id, parsed_date):
            raise ValueError("La tarea, persona y fecha elegidas ya tienen HH enviada o aprobada. No puedes mover esta asignacion a ese alcance.")
        crud.update_work_plan_entry(db, entry, {"project_id": project_id, "project_task_id": task_id, "project_subtask_id": subtask_id, "user_id": operative_user_id, "date": parsed_date, "planned_hours": parse_positive_decimal(planned_hours, "Las HH planificadas"), "notes": text_or_none(notes)})
    except ValueError as exc:
        flash(request, str(exc), "error")
        return go(_production_return_path(return_to, f"/production/planning?active_date={plan_date}"))

    create_audit_log(db, request, user, "update", "work_plan_entry", entry.id, f"{entry.planned_hours} HH")
    flash(request, "Asignacion diaria actualizada.", "success")
    return go(_production_return_path(return_to, f"/production/planning?active_date={plan_date}"))


@router.post("/production/planning/{entry_id}/delete")
def production_planning_assignment_delete(request: Request, entry_id: int, active_date: str = Form(...), return_to: str | None = Form(None), db: Session = Depends(get_db)):

    user = require_permission(request, db, "planning.manage")
    entry = crud.get_work_plan_entry(db, entry_id)
    if entry is None:
        flash(request, "Asignacion diaria no encontrada.", "error")
        return go("/production/planning")

    if _scope_is_locked_for_weekly(db, entry.project_id, entry.project_task_id, entry.user_id, entry.date):
        flash(request, "La asignacion ya fue enviada o aprobada en HH. No puedes eliminarla desde el dia hasta que se resuelva.", "error")
        return go(_production_return_path(return_to, f"/production/planning?active_date={active_date}"))

    crud.delete_work_plan_entry(db, entry)
    create_audit_log(db, request, user, "delete", "work_plan_entry", entry_id, "Asignacion diaria eliminada")
    flash(request, "Asignacion diaria eliminada.", "success")
    return go(_production_return_path(return_to, f"/production/planning?active_date={active_date}"))


@router.post("/production/operational-comments")
def production_operational_comment_create(request: Request, task_id: int = Form(...), user_id: int = Form(...), work_date: str = Form(...), comment: str = Form(...), return_to: str | None = Form(None), db: Session = Depends(get_db)):

    user = require_permission(request, db, "planning.manage")
    task = crud.get_project_task(db, task_id)
    if task is None:
        flash(request, "Tarea no encontrada.", "error")
        return go("/production/tasks")

    try:
        note_date = date_or_none(work_date)
        if note_date is None:
            raise ValueError("La fecha del comentario operativo no es valida.")
        if user_id not in _task_assignable_user_ids(task):
            raise ValueError("El comentario operativo debe quedar asociado a una persona del crew operativo o al encargado de la tarea.")
        if crud.has_approved_time_entry_for_scope(db, task_id, user_id, note_date):
            raise ValueError("Ya existen HH aprobadas para esta ejecucion diaria. No puedes editar ni crear comentario operativo en esta fase.")
        existing = crud.get_operational_comment_for_scope(db, task_id, user_id, note_date)
        clean_comment = required_text(comment, "El comentario operativo")
        if existing:
            crud.update_operational_comment(db, existing, {"comment": clean_comment, "requires_review": True})
            item = existing
        else:
            item = crud.create_operational_comment(db, {"project_task_id": task_id, "user_id": user_id, "work_date": note_date, "comment": clean_comment, "requires_review": True, "created_by_user_id": user.id})
    except ValueError as exc:
        flash(request, str(exc), "error")
        return go(_production_return_path(return_to, f"/production/tasks/{task_id}"))

    create_audit_log(db, request, user, "create", "production_operational_comment", item.id, item.comment[:80])
    flash(request, "Comentario operativo guardado y marcado para revision.", "success")
    return go(_production_return_path(return_to, f"/production/tasks/{task_id}"))


@router.post("/production/operational-comments/{comment_id}/edit")
def production_operational_comment_update(request: Request, comment_id: int, comment: str = Form(...), return_to: str | None = Form(None), db: Session = Depends(get_db)):

    user = require_permission(request, db, "planning.manage")
    item = crud.get_operational_comment(db, comment_id)
    if item is None:
        flash(request, "Comentario operativo no encontrado.", "error")
        return go("/production/tasks")

    try:
        if crud.has_approved_time_entry_for_scope(db, item.project_task_id, item.user_id, item.work_date):
            raise ValueError("La ejecucion ya tiene HH aprobadas. El comentario operativo queda bloqueado para edicion.")
        crud.update_operational_comment(db, item, {"comment": required_text(comment, "El comentario operativo"), "requires_review": True})
    except ValueError as exc:
        flash(request, str(exc), "error")
        return go(_production_return_path(return_to, f"/production/tasks/{item.project_task_id}"))

    create_audit_log(db, request, user, "update", "production_operational_comment", item.id, item.comment[:80])
    flash(request, "Comentario operativo actualizado.", "success")
    return go(_production_return_path(return_to, f"/production/tasks/{item.project_task_id}"))


@router.post("/production/operational-comments/{comment_id}/delete")
def production_operational_comment_delete(request: Request, comment_id: int, return_to: str | None = Form(None), db: Session = Depends(get_db)):

    user = require_permission(request, db, "planning.manage")
    item = crud.get_operational_comment(db, comment_id)
    if item is None:
        flash(request, "Comentario operativo no encontrado.", "error")
        return go("/production/tasks")

    try:
        if crud.has_approved_time_entry_for_scope(db, item.project_task_id, item.user_id, item.work_date):
            raise ValueError("La ejecucion ya tiene HH aprobadas. El comentario operativo queda bloqueado para borrado.")
        task_id = item.project_task_id
        crud.delete_operational_comment(db, item)
    except ValueError as exc:
        flash(request, str(exc), "error")
        return go(_production_return_path(return_to, f"/production/tasks/{item.project_task_id}"))

    create_audit_log(db, request, user, "delete", "production_operational_comment", comment_id, "Comentario operativo eliminado")
    flash(request, "Comentario operativo eliminado.", "success")
    return go(_production_return_path(return_to, f"/production/tasks/{task_id}"))



@router.get("/production/kiosk", response_class=HTMLResponse)
def production_kiosk(request: Request, db: Session = Depends(get_db), active_date: str | None = None):

    user = require_login(request, db)
    selected_date = date_or_none(active_date) or date.today()
    return render(
        request,
        db,
        "production/kiosk.html",
        user=user,
        active_date=selected_date,
        prev_date=selected_date - timedelta(days=1),
        next_date=selected_date + timedelta(days=1),
        **crud.production_kiosk_today_context(db, user, selected_date),
    )


@router.get("/production/kiosk/assignments/{entry_id}", response_class=HTMLResponse)
def production_kiosk_assignment_detail(request: Request, entry_id: int, db: Session = Depends(get_db)):

    user = require_login(request, db)
    entry = crud.get_work_plan_entry(db, entry_id)
    if entry is None:
        flash(request, "La asignacion solicitada no existe.", "error")
        return go("/production/kiosk")
    if entry.user_id != user.id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="La asignacion solicitada no pertenece a tu contexto operativo.")

    if entry.project_task_id is None:
        flash(request, "Esta asignacion no tiene tarea asociada y todavia no admite comentario operativo desde kiosk.", "error")
        return go(f"/production/kiosk?active_date={entry.date}")

    return render(
        request,
        db,
        "production/kiosk_assignment.html",
        user=user,
        entry=entry,
        return_to=f"/production/kiosk?active_date={entry.date}",
        **crud.production_kiosk_assignment_context(db, user, entry),
    )


@router.post("/production/kiosk/assignments/{entry_id}/comment")
def production_kiosk_assignment_comment(request: Request, entry_id: int, comment: str = Form(...), return_to: str | None = Form(None), db: Session = Depends(get_db)):

    user = require_login(request, db)
    entry = crud.get_work_plan_entry(db, entry_id)
    if entry is None:
        flash(request, "La asignacion solicitada no existe.", "error")
        return go("/production/kiosk")
    if entry.user_id != user.id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="La asignacion solicitada no pertenece a tu contexto operativo.")

    if entry.project_task_id is None or entry.user_id is None:
        flash(request, "La asignacion no tiene alcance suficiente para comentario operativo.", "error")
        return go(return_to or f"/production/kiosk?active_date={entry.date}")

    try:
        if crud.has_approved_time_entry_for_scope(db, entry.project_task_id, entry.user_id, entry.date):
            raise ValueError("La ejecucion ya tiene HH aprobadas. La novedad operativa queda bloqueada para edicion.")
        clean_comment = required_text(comment, "El comentario operativo")
        existing = crud.get_operational_comment_for_scope(db, entry.project_task_id, entry.user_id, entry.date)
        if existing:
            crud.update_operational_comment(db, existing, {"comment": clean_comment, "requires_review": True})
            item = existing
            action = "update"
            detail = "Comentario operativo actualizado desde kiosk"
        else:
            item = crud.create_operational_comment(db, {
                "project_task_id": entry.project_task_id,
                "user_id": entry.user_id,
                "work_date": entry.date,
                "comment": clean_comment,
                "requires_review": True,
                "created_by_user_id": user.id,
            })
            action = "create"
            detail = "Comentario operativo creado desde kiosk"
    except ValueError as exc:
        flash(request, str(exc), "error")
        return go(return_to or f"/production/kiosk/assignments/{entry_id}")

    create_audit_log(db, request, user, action, "production_operational_comment", item.id, detail)
    flash(request, "Novedad operativa guardada y marcada para revision.", "success")
    return go(return_to or f"/production/kiosk/assignments/{entry_id}")


@router.get("/production/weekly", response_class=HTMLResponse)

def production_weekly(request: Request, db: Session = Depends(get_db), week_start: str | None = None, project_id: int | None = None, task_id: int | None = None, user_id: int | None = None):

    user = require_permission(request, db, "planning.manage")

    base_week = date_or_none(week_start) or (date.today() - timedelta(days=date.today().weekday()))

    selected_task = crud.get_project_task(db, task_id) if task_id else None

    return render(request, db, "production/weekly_plans.html", user=user, projects=crud.active_projects(db), tasks=crud.list_project_tasks(db), subtasks=crud.list_project_subtasks(db), users=crud.active_users(db), work_plan_entry_subtask_categories=crud.WORK_PLAN_ENTRY_SUBTASK_CATEGORIES, week_start=base_week, week_end=base_week + timedelta(days=6), prev_week=base_week - timedelta(days=7), next_week=base_week + timedelta(days=7), today=date.today(), selected_project_id=project_id, selected_task_id=task_id, selected_user_id=user_id, selected_task=selected_task, return_to=_production_return_path(f"/production/tasks/{task_id}" if task_id else None, f"/production/weekly?week_start={base_week}"), **crud.production_weekly_context(db, base_week, project_id=project_id, task_id=task_id, user_id=user_id))





@router.post("/production/weekly")

def production_weekly_create(request: Request, project_id: int = Form(...), project_task_id: str | None = Form(None), project_subtask_id: str | None = Form(None), user_id: str | None = Form(None), week_start: str = Form(...), day_date: str = Form(...), planned_hours: str = Form(...), notes: str | None = Form(None), return_to: str | None = Form(None), db: Session = Depends(get_db)):

    user = require_permission(request, db, "planning.manage")

    try:

        task_id = int_or_none(project_task_id)
        operative_user_id = int_or_none(user_id)

        if not task_matches_project(db, task_id, project_id):

            raise ValueError("La tarea seleccionada no pertenece al proyecto indicado.")

        task = crud.get_project_task(db, task_id) if task_id else None
        subtask_id = _validated_project_subtask_id(db, task_id, project_subtask_id)
        if task and operative_user_id is not None and operative_user_id not in _task_assignable_user_ids(task):
            raise ValueError("La persona asignada debe pertenecer al crew operativo o ser el encargado de la tarea seleccionada.")

        plan_date = date_or_none(day_date)
        if plan_date is None:
            raise ValueError("El dia de ejecucion no es valido.")
        if _scope_is_locked_for_weekly(db, project_id, task_id, operative_user_id, plan_date):
            raise ValueError("La carga ya tiene HH enviada o aprobada para ese alcance. No puedes agregar otra asignacion desde la semana.")

        item = crud.create_work_plan_entry(db, {"project_id": project_id, "project_task_id": task_id, "project_subtask_id": subtask_id, "user_id": operative_user_id, "date": plan_date, "planned_hours": parse_positive_decimal(planned_hours, "Las HH planificadas"), "notes": text_or_none(notes), "created_by_user_id": user.id})

    except ValueError as exc:

        flash(request, str(exc), "error")

        return go(_production_return_path(return_to, f"/production/tasks/{task_id}" if task_id else f"/production/weekly?week_start={week_start}"))

    create_audit_log(db, request, user, "create", "work_plan_entry", item.id, f"{item.planned_hours} HH")

    flash(request, "Asignacion semanal guardada.", "success")

    return go(_production_return_path(return_to, f"/production/tasks/{task_id}" if task_id else f"/production/weekly?week_start={week_start}"))





@router.post("/production/weekly/{entry_id}/edit")
def production_weekly_assignment_update(request: Request, entry_id: int, project_id: int = Form(...), project_task_id: str | None = Form(None), project_subtask_id: str | None = Form(None), user_id: str | None = Form(None), user_ids: list[str] = Form([]), week_start: str = Form(...), day_date: str = Form(...), planned_hours: str = Form(...), notes: str | None = Form(None), return_to: str | None = Form(None), db: Session = Depends(get_db)):

    user = require_permission(request, db, "planning.manage")
    entry = crud.get_work_plan_entry(db, entry_id)
    if entry is None:
        flash(request, "Asignacion semanal no encontrada.", "error")
        return go("/production/weekly")

    extra_entries: list[models.WorkPlanEntry] = []
    try:
        task_id = int_or_none(project_task_id)
        operative_user_id = int_or_none(user_id)
        if not task_matches_project(db, task_id, project_id):
            raise ValueError("La tarea seleccionada no pertenece al proyecto indicado.")
        task = crud.get_project_task(db, task_id) if task_id else None
        subtask_id = _validated_project_subtask_id(db, task_id, project_subtask_id)
        plan_date = date_or_none(day_date)
        if plan_date is None:
            raise ValueError("El dia de ejecucion no es valido.")
        if _scope_is_locked_for_weekly(db, project_id, task_id, entry.user_id, entry.date):
            raise ValueError("La asignacion ya fue enviada o aprobada en HH. Espera decision antes de ajustarla desde la semana.")
        clean_notes = text_or_none(notes)
        total_hours = parse_positive_decimal(planned_hours, "Las HH planificadas")

        if task:
            assignable_ids = _task_assignable_user_ids(task)
            selected_user_ids = _distinct_int_list(user_ids)
            if selected_user_ids:
                invalid_ids = [value for value in selected_user_ids if value not in assignable_ids]
                if invalid_ids:
                    raise ValueError("Las personas elegidas deben pertenecer al crew operativo o ser el encargado de la tarea seleccionada.")
                locked_target_ids = [
                    selected_id
                    for selected_id in selected_user_ids
                    if (selected_id != entry.user_id or plan_date != entry.date or project_id != entry.project_id or task_id != entry.project_task_id)
                    and _scope_is_locked_for_weekly(db, project_id, task_id, selected_id, plan_date)
                ]
                if locked_target_ids:
                    raise ValueError("Al menos una persona elegida ya tiene HH enviada o aprobada para esa tarea y fecha. Revisa aprobaciones antes de volver a repartir.")
                shares = _split_hours_evenly(total_hours, len(selected_user_ids))
                existing_by_user: dict[int, models.WorkPlanEntry] = {}
                for sibling in crud.list_task_work_plan_entries(db, task_id, plan_date, plan_date):
                    if sibling.id == entry.id or sibling.project_id != project_id or sibling.user_id is None:
                        continue
                    existing_by_user.setdefault(sibling.user_id, sibling)
                crud.update_work_plan_entry(db, entry, {"project_id": project_id, "project_task_id": task_id, "project_subtask_id": subtask_id, "user_id": selected_user_ids[0], "date": plan_date, "planned_hours": shares[0], "notes": clean_notes})
                for index, selected_id in enumerate(selected_user_ids[1:], start=1):
                    existing = existing_by_user.get(selected_id)
                    if existing is not None:
                        crud.update_work_plan_entry(db, existing, {"project_id": project_id, "project_task_id": task_id, "project_subtask_id": subtask_id, "user_id": selected_id, "date": plan_date, "planned_hours": shares[index], "notes": clean_notes})
                        continue
                    extra_entries.append(
                        crud.create_work_plan_entry(
                            db,
                            {
                                "project_id": project_id,
                                "project_task_id": task_id,
                                "user_id": selected_id,
                                "date": plan_date,
                                "project_subtask_id": subtask_id,
                                "planned_hours": shares[index],
                                "notes": clean_notes,
                                "created_by_user_id": user.id,
                            },
                        )
                    )
            else:
                if operative_user_id is not None and operative_user_id not in assignable_ids:
                    raise ValueError("La persona asignada debe pertenecer al crew operativo o ser el encargado de la tarea seleccionada.")
                if (
                    operative_user_id != entry.user_id
                    or plan_date != entry.date
                    or project_id != entry.project_id
                    or task_id != entry.project_task_id
                ) and _scope_is_locked_for_weekly(db, project_id, task_id, operative_user_id, plan_date):
                    raise ValueError("La tarea, persona y fecha elegidas ya tienen HH enviada o aprobada. No puedes mover esta asignacion a ese alcance.")
                crud.update_work_plan_entry(db, entry, {"project_id": project_id, "project_task_id": task_id, "project_subtask_id": subtask_id, "user_id": operative_user_id, "date": plan_date, "planned_hours": total_hours, "notes": clean_notes})
        else:
            if (
                operative_user_id != entry.user_id
                or plan_date != entry.date
                or project_id != entry.project_id
                or task_id != entry.project_task_id
            ) and _scope_is_locked_for_weekly(db, project_id, task_id, operative_user_id, plan_date):
                raise ValueError("La tarea, persona y fecha elegidas ya tienen HH enviada o aprobada. No puedes mover esta asignacion a ese alcance.")
            crud.update_work_plan_entry(db, entry, {"project_id": project_id, "project_task_id": task_id, "project_subtask_id": subtask_id, "user_id": operative_user_id, "date": plan_date, "planned_hours": total_hours, "notes": clean_notes})

    except ValueError as exc:

        flash(request, str(exc), "error")

        return go(_production_return_path(return_to, f"/production/weekly?week_start={week_start}"))

    create_audit_log(db, request, user, "update", "work_plan_entry", entry.id, f"{entry.planned_hours} HH")
    for extra in extra_entries:
        create_audit_log(db, request, user, "create", "work_plan_entry", extra.id, f"{extra.planned_hours} HH desde ajuste semanal")

    if extra_entries:
        flash(request, f"La carga se repartio entre {len(extra_entries) + 1} personas validas.", "success")
    else:
        flash(request, "Asignacion semanal actualizada.", "success")

    return go(_production_return_path(return_to, f"/production/weekly?week_start={week_start}"))


@router.post("/production/weekly/{entry_id}/delete")
def production_weekly_assignment_delete(request: Request, entry_id: int, week_start: str = Form(...), return_to: str | None = Form(None), db: Session = Depends(get_db)):

    user = require_permission(request, db, "planning.manage")
    entry = crud.get_work_plan_entry(db, entry_id)
    if entry is None:
        flash(request, "Asignacion semanal no encontrada.", "error")
        return go("/production/weekly")

    if _scope_is_locked_for_weekly(db, entry.project_id, entry.project_task_id, entry.user_id, entry.date):
        flash(request, "La asignacion ya fue enviada o aprobada en HH. No puedes eliminarla desde la semana hasta que se resuelva.", "error")
        return go(_production_return_path(return_to, f"/production/weekly?week_start={week_start}"))

    crud.delete_work_plan_entry(db, entry)
    create_audit_log(db, request, user, "delete", "work_plan_entry", entry_id, "Asignacion semanal eliminada")
    flash(request, "Asignacion semanal eliminada.", "success")
    return go(_production_return_path(return_to, f"/production/weekly?week_start={week_start}"))


@router.post("/production/weekly/{entry_id}/detail")
def production_weekly_operational_detail_update(request: Request, entry_id: int, week_start: str = Form(...), notes: str | None = Form(None), return_to: str | None = Form(None), db: Session = Depends(get_db)):

    user = require_permission(request, db, "planning.manage")
    entry = crud.get_work_plan_entry(db, entry_id)
    if entry is None:
        flash(request, "Asignacion semanal no encontrada.", "error")
        return go("/production/weekly")

    if _scope_is_locked_for_weekly(db, entry.project_id, entry.project_task_id, entry.user_id, entry.date):
        flash(request, "La asignacion ya fue enviada o aprobada en HH. No puedes cambiar el detalle operativo desde la semana hasta que se resuelva.", "error")
        return go(_production_return_path(return_to, f"/production/weekly?week_start={week_start}"))

    crud.update_work_plan_entry(db, entry, {"notes": text_or_none(notes)})
    create_audit_log(db, request, user, "update", "work_plan_entry", entry.id, "Detalle operativo general actualizado")
    flash(request, "Nota operativa general actualizada.", "success")
    return go(_production_return_path(return_to, f"/production/weekly?week_start={week_start}"))


@router.post("/production/weekly/{entry_id}/subtasks")
def production_weekly_entry_subtask_create(request: Request, entry_id: int, week_start: str = Form(...), title: str = Form(...), category: str = Form(...), planned_hours: str = Form(...), notes: str | None = Form(None), sequence_order: str | None = Form(None), return_to: str | None = Form(None), db: Session = Depends(get_db)):

    user = require_permission(request, db, "planning.manage")
    entry = crud.get_work_plan_entry(db, entry_id)
    if entry is None:
        flash(request, "Asignacion semanal no encontrada.", "error")
        return go("/production/weekly")

    try:
        if _scope_is_locked_for_weekly(db, entry.project_id, entry.project_task_id, entry.user_id, entry.date):
            raise ValueError("La asignacion ya fue enviada o aprobada en HH. No puedes agregar subtareas desde la semana hasta que se resuelva.")
        if category not in crud.WORK_PLAN_ENTRY_SUBTASK_CATEGORIES:
            raise ValueError("La categoria de la subtarea no es valida.")
        order_value = int_or_none(sequence_order)
        if order_value is None:
            order_value = len(entry.operational_subtasks) + 1
        item = crud.create_work_plan_entry_subtask(db, {
            "work_plan_entry_id": entry.id,
            "title": required_text(title, "El titulo de la subtarea"),
            "category": category,
            "planned_hours": parse_positive_decimal(planned_hours, "Las HH de la subtarea"),
            "notes": text_or_none(notes),
            "sequence_order": max(order_value, 1),
        })
    except ValueError as exc:
        flash(request, str(exc), "error")
        return go(_production_return_path(return_to, f"/production/weekly?week_start={week_start}"))

    create_audit_log(db, request, user, "create", "work_plan_entry_subtask", item.id, item.title)
    flash(request, "Subtarea operativa agregada a la asignacion.", "success")
    return go(_production_return_path(return_to, f"/production/weekly?week_start={week_start}"))


@router.post("/production/weekly/{entry_id}/subtasks/{subtask_id}/edit")
def production_weekly_entry_subtask_update(request: Request, entry_id: int, subtask_id: int, week_start: str = Form(...), title: str = Form(...), category: str = Form(...), planned_hours: str = Form(...), notes: str | None = Form(None), sequence_order: str | None = Form(None), return_to: str | None = Form(None), db: Session = Depends(get_db)):

    user = require_permission(request, db, "planning.manage")
    entry = crud.get_work_plan_entry(db, entry_id)
    item = crud.get_work_plan_entry_subtask(db, subtask_id)
    if entry is None or item is None or item.work_plan_entry_id != entry_id:
        flash(request, "Subtarea operativa no encontrada.", "error")
        return go("/production/weekly")

    try:
        if _scope_is_locked_for_weekly(db, entry.project_id, entry.project_task_id, entry.user_id, entry.date):
            raise ValueError("La asignacion ya fue enviada o aprobada en HH. No puedes editar subtareas desde la semana hasta que se resuelva.")
        if category not in crud.WORK_PLAN_ENTRY_SUBTASK_CATEGORIES:
            raise ValueError("La categoria de la subtarea no es valida.")
        crud.update_work_plan_entry_subtask(db, item, {
            "title": required_text(title, "El titulo de la subtarea"),
            "category": category,
            "planned_hours": parse_positive_decimal(planned_hours, "Las HH de la subtarea"),
            "notes": text_or_none(notes),
            "sequence_order": max(int_or_none(sequence_order) or 1, 1),
        })
    except ValueError as exc:
        flash(request, str(exc), "error")
        return go(_production_return_path(return_to, f"/production/weekly?week_start={week_start}"))

    create_audit_log(db, request, user, "update", "work_plan_entry_subtask", item.id, item.title)
    flash(request, "Subtarea operativa actualizada.", "success")
    return go(_production_return_path(return_to, f"/production/weekly?week_start={week_start}"))


@router.post("/production/weekly/{entry_id}/subtasks/{subtask_id}/delete")
def production_weekly_entry_subtask_delete(request: Request, entry_id: int, subtask_id: int, week_start: str = Form(...), return_to: str | None = Form(None), db: Session = Depends(get_db)):

    user = require_permission(request, db, "planning.manage")
    entry = crud.get_work_plan_entry(db, entry_id)
    item = crud.get_work_plan_entry_subtask(db, subtask_id)
    if entry is None or item is None or item.work_plan_entry_id != entry_id:
        flash(request, "Subtarea operativa no encontrada.", "error")
        return go("/production/weekly")

    if _scope_is_locked_for_weekly(db, entry.project_id, entry.project_task_id, entry.user_id, entry.date):
        flash(request, "La asignacion ya fue enviada o aprobada en HH. No puedes eliminar subtareas desde la semana hasta que se resuelva.", "error")
        return go(_production_return_path(return_to, f"/production/weekly?week_start={week_start}"))

    crud.delete_work_plan_entry_subtask(db, item)
    create_audit_log(db, request, user, "delete", "work_plan_entry_subtask", subtask_id, "Subtarea operativa eliminada")
    flash(request, "Subtarea operativa eliminada.", "success")
    return go(_production_return_path(return_to, f"/production/weekly?week_start={week_start}"))


@router.post("/production/weekly/{entry_id}/log-time")
def production_weekly_assignment_log_time(request: Request, entry_id: int, week_start: str = Form(...), return_to: str | None = Form(None), db: Session = Depends(get_db)):

    user = require_permission(request, db, "planning.manage")
    entry = crud.get_work_plan_entry(db, entry_id)
    if entry is None:
        flash(request, "Asignacion semanal no encontrada.", "error")
        return go("/production/weekly")

    target = _production_return_path(return_to, f"/production/weekly?week_start={week_start}")
    if entry.user_id is None:
        flash(request, "Primero define una persona operativa para registrar HH ejecutada.", "error")
        return go(target)
    if entry.date > date.today():
        flash(request, "Solo puedes registrar ejecucion para hoy o dias ya transcurridos.", "error")
        return go(target)
    if _scope_is_locked_for_weekly(db, entry.project_id, entry.project_task_id, entry.user_id, entry.date):
        flash(request, "Esta carga ya esta enviada o aprobada en HH. Espera decision antes de volver a moverla desde la semana.", "error")
        return go(target)

    existing_entries = _scope_time_entries(db, entry.project_id, entry.project_task_id, entry.user_id, entry.date)

    approved_entry = next((row for row in existing_entries if row.status == "approved"), None)
    if approved_entry is not None:
        flash(request, "Ya existe HH aprobada para esta tarea, persona y fecha. Ajustala desde HH si necesitas corregirla.", "info")
        return go(target)

    clean_notes = text_or_none(entry.notes)
    if clean_notes == crud.PRELIMINARY_PLAN_NOTE:
        clean_notes = None
    final_note = clean_notes or "Registrada desde plan semanal"

    working_entry = next((row for row in existing_entries if row.status in {"draft", "rejected", "submitted"}), None)
    if working_entry is None:
        working_entry = crud.create_time_entry(db, {
            "project_id": entry.project_id,
            "project_task_id": entry.project_task_id,
            "user_id": entry.user_id,
            "date": entry.date,
            "hours": entry.planned_hours,
            "notes": final_note,
            "status": "draft",
        })
        create_audit_log(db, request, user, "create", "time_entry", working_entry.id, f"{working_entry.hours} HH desde weekly")
    else:
        crud.update_time_entry(db, working_entry, {
            "project_id": entry.project_id,
            "project_task_id": entry.project_task_id,
            "date": entry.date,
            "hours": entry.planned_hours,
            "notes": final_note,
        })
        create_audit_log(db, request, user, "update", "time_entry", working_entry.id, f"{working_entry.hours} HH desde weekly")

    crud.submit_time_entry(db, working_entry)
    create_audit_log(db, request, user, "submit", "time_entry", working_entry.id, f"HH enviada desde weekly {working_entry.hours}")
    flash(request, "La carga semanal se paso a HH ejecutada y quedo enviada a revision.", "success")
    return go(target)


@router.get("/production/closures", response_class=HTMLResponse)

def production_closures(request: Request, db: Session = Depends(get_db)):

    user = require_permission(request, db, "production.manage")

    return render(request, db, "production/closures_list.html", user=user, projects=crud.active_projects(db), **crud.production_closures_context(db))





@router.post("/production/closures")

def production_closures_create(request: Request, project_id: int = Form(...), week_start: str = Form(...), note: str | None = Form(None), db: Session = Depends(get_db)):

    user = require_permission(request, db, "production.manage")

    project = crud.get_project(db, project_id)

    if project:

        closure = crud.close_week(db, project, date.fromisoformat(week_start), user.id, note)

        create_audit_log(db, request, user, "close_week", "production_week_closure", closure.id, f"Semana {closure.week_start}")

    return go("/production/closures")





@router.get("/production/closures/{closure_id}", response_class=HTMLResponse)

def production_closure_detail(request: Request, closure_id: int, db: Session = Depends(get_db)):

    user = require_permission(request, db, "production.manage")

    closure = crud.get_week_closure_detail(db, closure_id)

    if closure is None:

        return go("/production/closures")

    context = crud.production_closure_context(db, closure)

    return render(request, db, "production/closure_detail.html", user=user, item=closure, cause_codes=crud.DEVIATION_CAUSE_CODES, hh_rate=context["summary"]["hh_rate"], currency=context["summary"]["currency"], **context)





@router.post("/production/closures/{closure_id}/reopen")

def production_closure_reopen(request: Request, closure_id: int, note: str | None = Form(None), db: Session = Depends(get_db)):

    user = require_permission(request, db, "production.manage")

    closure = crud.get_week_closure_detail(db, closure_id)

    try:

        clean_note = required_text(note, "El motivo de reapertura")

    except ValueError as exc:

        flash(request, str(exc), "error")

        return go(f"/production/closures/{closure_id}")

    if closure:

        crud.reopen_week(db, closure, user.id, clean_note)

        create_audit_log(db, request, user, "reopen_week", "production_week_closure", closure.id, clean_note)

        flash(request, "Cierre reabierto.", "success")

    return go(f"/production/closures/{closure_id}")





@router.post("/production/closures/{closure_id}/deviations")

def production_deviation_create(request: Request, closure_id: int, cause_code: str = Form(...), note: str | None = Form(None), plan_hours: str = Form(...), real_hours: str = Form(...), hh_rate: str = Form(...), currency: str = Form(...), db: Session = Depends(get_db)):

    user = require_permission(request, db, "production.manage")

    closure = crud.get_week_closure_detail(db, closure_id)

    try:

        clean_currency = normalized_currency(currency)

        plan_value = parse_non_negative_decimal(plan_hours, "Las HH planificadas") or crud.ZERO

        real_value = parse_non_negative_decimal(real_hours, "Las HH reales") or crud.ZERO

        rate_value = parse_non_negative_decimal(hh_rate, "La tarifa HH") or crud.ZERO

    except ValueError as exc:

        flash(request, str(exc), "error")

        return go(f"/production/closures/{closure_id}")

    if closure:

        item = crud.create_deviation_cause(db, closure.project, closure.week_start, cause_code, note or "", user.id, plan_value, real_value, rate_value, clean_currency)

        create_audit_log(db, request, user, "create", "production_week_deviation", item.id, item.cause_code)

        flash(request, "Causa de desviacion registrada.", "success")

    return go(f"/production/closures/{closure_id}")





# === Purchases and Finance ===



@router.get("/purchases", response_class=HTMLResponse)

def purchases_list(request: Request, db: Session = Depends(get_db)):

    user = require_permission(request, db, "purchases.manage")

    status_filter = request.query_params.get("status") or None

    if status_filter not in crud.PURCHASE_STATUSES:

        status_filter = None

    project_id = int_or_none(request.query_params.get("project_id"))

    return render(

        request,

        db,

        "purchases/list.html",

        user=user,

        projects=crud.active_projects(db),

        selected_status=status_filter,

        selected_project_id=project_id,

        purchase_statuses=crud.PURCHASE_STATUSES,

        **crud.purchases_index_context(db, status_filter=status_filter, project_id=project_id),

    )





@router.get("/purchases/new", response_class=HTMLResponse)

def purchases_new(request: Request, db: Session = Depends(get_db), project_id: int | None = None):

    user = require_permission(request, db, "purchases.manage")

    return render(request, db, "purchases/form.html", user=user, item=None, selected_project_id=project_id, projects=crud.active_projects(db))





@router.post("/purchases/new")

def purchases_create(request: Request, project_id: str | None = Form(None), title: str = Form(...), description: str | None = Form(None), supplier_suggested: str | None = Form(None), currency: str = Form("CLP"), db: Session = Depends(get_db)):

    user = require_permission(request, db, "purchases.manage")

    try:

        clean_title = required_text(title, "El titulo de la solicitud")

        clean_currency = normalized_currency(currency)

    except ValueError as exc:

        flash(request, str(exc), "error")

        redirect_path = f"/purchases/new?project_id={project_id}" if project_id else "/purchases/new"

        return go(redirect_path)

    item = crud.create_purchase_request(db, {"project_id": int_or_none(project_id), "requested_by_user_id": user.id, "title": clean_title, "description": text_or_none(description), "supplier_suggested": text_or_none(supplier_suggested), "estimated_amount": Decimal("0.00"), "currency": clean_currency, "status": "draft"})

    create_audit_log(db, request, user, "create", "purchase_request", item.id, item.title)

    flash(request, "Solicitud creada.", "success")

    return go(f"/purchases/{item.id}")





@router.get("/purchases/{request_id}", response_class=HTMLResponse)

def purchases_detail(request: Request, request_id: int, db: Session = Depends(get_db)):

    user = require_permission(request, db, "purchases.manage")

    item = crud.get_purchase_request(db, request_id)

    if item is None:

        flash(request, "Solicitud no encontrada.", "error")

        return go("/purchases")

    return render(request, db, "purchases/detail.html", user=user, item=item, materials=crud.active_materials(db), can_approve=("purchases.approve" in user.permission_keys), **crud.purchase_detail_context(db, item))





@router.get("/purchases/{request_id}/edit", response_class=HTMLResponse)

def purchases_edit(request: Request, request_id: int, db: Session = Depends(get_db)):

    user = require_permission(request, db, "purchases.manage")

    return render(request, db, "purchases/form.html", user=user, item=crud.get_purchase_request(db, request_id), projects=crud.active_projects(db))





@router.post("/purchases/{request_id}/edit")

def purchases_update(request: Request, request_id: int, project_id: str | None = Form(None), title: str = Form(...), description: str | None = Form(None), supplier_suggested: str | None = Form(None), currency: str = Form("CLP"), db: Session = Depends(get_db)):

    user = require_permission(request, db, "purchases.manage")

    item = crud.get_purchase_request(db, request_id)

    try:

        clean_title = required_text(title, "El titulo de la solicitud")

        clean_currency = normalized_currency(currency)

    except ValueError as exc:

        flash(request, str(exc), "error")

        return go(f"/purchases/{request_id}/edit")

    if item:

        crud.update_purchase_request(db, item, {"project_id": int_or_none(project_id), "title": clean_title, "description": text_or_none(description), "supplier_suggested": text_or_none(supplier_suggested), "currency": clean_currency})

        create_audit_log(db, request, user, "update", "purchase_request", item.id, item.title)

    flash(request, "Solicitud actualizada.", "success")

    return go(f"/purchases/{request_id}")





@router.post("/purchases/{request_id}/items")

def purchases_add_item(request: Request, request_id: int, material_id: str | None = Form(None), item_name: str = Form(...), qty: str = Form(...), unit: str = Form(...), unit_price: str = Form(...), note: str | None = Form(None), db: Session = Depends(get_db)):

    user = require_permission(request, db, "purchases.manage")

    item = crud.get_purchase_request(db, request_id)

    try:

        payload = {"material_id": int_or_none(material_id), "item_name": required_text(item_name, "El nombre del item"), "qty": parse_positive_decimal(qty, "La cantidad"), "unit": required_text(unit, "La unidad"), "unit_price": parse_non_negative_decimal(unit_price, "El precio unitario") or crud.ZERO, "note": text_or_none(note)}

    except ValueError as exc:

        flash(request, str(exc), "error")

        return go(f"/purchases/{request_id}")

    if item:

        created = crud.add_purchase_request_item(db, item, payload)

        create_audit_log(db, request, user, "create", "purchase_request_item", created.id, created.item_name)

        flash(request, "Item agregado a la solicitud.", "success")

    return go(f"/purchases/{request_id}")





@router.post("/purchases/items/{item_id}/receive")
def purchases_receive_item(request: Request, item_id: int, qty: str = Form(...), note: str | None = Form(None), db: Session = Depends(get_db)):

    user = require_permission(request, db, "purchases.manage")

    item = crud.get_purchase_request_item(db, item_id)

    if item is None:

        flash(request, "Item de compra no encontrado.", "error")

        return go("/purchases")

    try:

        receipt = crud.receive_purchase_request_item(

            db,

            item,

            parse_positive_decimal(qty, "La cantidad a recepcionar"),

            note=text_or_none(note),

            received_by_user_id=user.id,

        )

    except (ValueError, crud.InventoryValidationError) as exc:

        flash(request, str(exc), "error")

        return go(f"/purchases/{item.purchase_request.id}")

    create_audit_log(db, request, user, "create", "purchase_receipt", receipt.id, f"PR {item.purchase_request.id} item {item.id} qty {receipt.qty}")

    flash(request, "Recepcion registrada en inventario.", "success")

    return go(f"/purchases/{item.purchase_request.id}")





@router.post("/purchases/{request_id}/submit")

def purchases_submit(request: Request, request_id: int, db: Session = Depends(get_db)):

    user = require_permission(request, db, "purchases.manage")

    item = crud.get_purchase_request(db, request_id)

    if item:

        if not item.items:

            flash(request, "Agrega al menos un item antes de enviar la solicitud.", "error")

            return go(f"/purchases/{request_id}")

        crud.submit_purchase_request(db, item)

        create_audit_log(db, request, user, "submit", "purchase_request", item.id, item.title)

        flash(request, "Solicitud enviada a revision.", "success")

    return go(f"/purchases/{request_id}")





@router.post("/purchases/{request_id}/approve")

def purchases_approve(request: Request, request_id: int, decision_note: str | None = Form(None), db: Session = Depends(get_db)):

    user = require_permission(request, db, "purchases.approve")

    item = crud.get_purchase_request(db, request_id)

    if item:

        crud.approve_purchase_request(db, item, user, decision_note)

        create_audit_log(db, request, user, "approve", "purchase_request", item.id, decision_note)

        flash(request, "Solicitud aprobada.", "success")

    return go(f"/purchases/{request_id}")





@router.post("/purchases/{request_id}/reject")

def purchases_reject(request: Request, request_id: int, decision_note: str | None = Form(None), db: Session = Depends(get_db)):

    user = require_permission(request, db, "purchases.approve")

    item = crud.get_purchase_request(db, request_id)

    try:

        clean_note = required_text(decision_note, "El motivo de rechazo")

    except ValueError as exc:

        flash(request, str(exc), "error")

        return go(f"/purchases/{request_id}")

    if item:

        crud.reject_purchase_request(db, item, user, clean_note)

        create_audit_log(db, request, user, "reject", "purchase_request", item.id, clean_note)

        flash(request, "Solicitud rechazada.", "success")

    return go(f"/purchases/{request_id}")





@router.post("/purchases/{request_id}/convert")

def purchases_convert(request: Request, request_id: int, db: Session = Depends(get_db)):

    user = require_permission(request, db, "finance.manage")

    item = crud.get_purchase_request(db, request_id)

    if item:

        if item.status not in {"approved", "converted"}:

            flash(request, "Solo las solicitudes aprobadas pueden convertirse a gasto.", "error")

            return go(f"/purchases/{request_id}")

        txn = crud.convert_purchase_request_to_finance(db, item, user)

        create_audit_log(db, request, user, "convert", "purchase_request", item.id, f"Finanza {txn.id}")

        flash(request, f"Solicitud convertida a finanzas como movimiento #{txn.id}.", "success")

        return go(f"/finance/{txn.id}")

    return go("/purchases")



@router.get("/finance", response_class=HTMLResponse)

def finance_list(request: Request, db: Session = Depends(get_db)):

    user = require_permission(request, db, "finance.manage")

    status_filter = request.query_params.get("status") or None

    if status_filter not in crud.FINANCE_STATUSES:

        status_filter = None

    payment_filter = request.query_params.get("payment_status") or None

    if payment_filter not in crud.PAYMENT_STATUSES:

        payment_filter = None

    project_id = int_or_none(request.query_params.get("project_id"))

    return render(

        request,

        db,

        "finance/list.html",

        user=user,

        projects=crud.active_projects(db),

        selected_status=status_filter,

        selected_payment_status=payment_filter,

        selected_project_id=project_id,

        finance_statuses=crud.FINANCE_STATUSES,

        payment_statuses=crud.PAYMENT_STATUSES,

        **crud.finance_index_context(db, status_filter=status_filter, project_id=project_id, payment_filter=payment_filter),

    )





@router.get("/finance/export/xlsx")

def finance_export(request: Request, db: Session = Depends(get_db)):

    user = require_permission(request, db, "finance.manage")

    create_audit_log(db, request, user, "export", "finance_transactions", None, "Exportacion XLSX")

    return finance_excel_response(crud.finance_export_rows(db))





@router.get("/finance/categories", response_class=HTMLResponse)

def finance_categories(request: Request, db: Session = Depends(get_db)):

    user = require_permission(request, db, "finance.manage")

    return render(request, db, "finance/categories.html", user=user, items=crud.list_finance_categories(db))





@router.post("/finance/categories")

def finance_categories_create(request: Request, name: str = Form(...), db: Session = Depends(get_db)):

    user = require_permission(request, db, "finance.manage")

    item = crud.create_finance_category(db, name, user.id)

    create_audit_log(db, request, user, "create", "finance_category", item.id, item.name)

    return go("/finance/categories")





@router.post("/finance/categories/{category_id}/toggle")

def finance_categories_toggle(request: Request, category_id: int, db: Session = Depends(get_db)):

    user = require_permission(request, db, "finance.manage")

    item = crud.get_finance_category(db, category_id)

    if item:

        crud.toggle_finance_category(db, item)

        create_audit_log(db, request, user, "toggle", "finance_category", item.id, f"Activo={item.is_active}")

    return go("/finance/categories")





@router.get("/finance/new", response_class=HTMLResponse)

def finance_new(request: Request, db: Session = Depends(get_db), project_id: int | None = None, type: str | None = None):

    user = require_permission(request, db, "finance.manage")

    selected_type = type if type in crud.FINANCE_TYPES else None

    return render(request, db, "finance/form.html", user=user, item=None, selected_project_id=project_id, selected_type=selected_type, projects=crud.active_projects(db), categories=crud.active_finance_categories(db), finance_types=crud.FINANCE_TYPES, finance_statuses=crud.FINANCE_STATUSES, payment_statuses=crud.PAYMENT_STATUSES)





@router.post("/finance/new")

def finance_create(request: Request, type: str = Form(...), status: str = Form(...), txn_date: str = Form(...), amount: str = Form(...), currency: str = Form(...), vendor_name: str | None = Form(None), description: str | None = Form(None), category: str | None = Form(None), payment_status: str = Form(...), paid_at: str | None = Form(None), payment_reference: str | None = Form(None), is_reconciled: str | None = Form(None), project_id: str | None = Form(None), db: Session = Depends(get_db)):

    user = require_permission(request, db, "finance.manage")

    try:

        if type not in crud.FINANCE_TYPES:

            raise ValueError("El tipo de movimiento no es valido.")

        if status not in crud.FINANCE_STATUSES:

            raise ValueError("El estado del movimiento no es valido.")

        if payment_status not in crud.PAYMENT_STATUSES:

            raise ValueError("El estado de pago no es valido.")

        item = crud.create_finance_transaction(db, {"type": type, "status": status, "date": date.fromisoformat(txn_date), "amount": parse_positive_decimal(amount, "El monto"), "currency": normalized_currency(currency), "vendor_name": text_or_none(vendor_name), "description": text_or_none(description), "category": text_or_none(category), "payment_status": payment_status, "paid_at": datetime.fromisoformat(paid_at) if paid_at else None, "payment_reference": text_or_none(payment_reference), "is_reconciled": checked(is_reconciled), "reconciled_at": datetime.now() if checked(is_reconciled) else None, "project_id": int_or_none(project_id), "created_by_user_id": user.id})

    except ValueError as exc:

        flash(request, str(exc), "error")

        redirect_path = f"/finance/new?project_id={project_id}&type={type}" if project_id else f"/finance/new?type={type}"

        return go(redirect_path)

    create_audit_log(db, request, user, "create", "finance_transaction", item.id, item.description)

    flash(request, "Movimiento creado.", "success")

    return go(f"/finance/{item.id}")





@router.get("/finance/{transaction_id}", response_class=HTMLResponse)

def finance_detail(request: Request, transaction_id: int, db: Session = Depends(get_db)):

    user = require_permission(request, db, "finance.manage")

    item = crud.get_finance_transaction(db, transaction_id)

    if item is None:

        flash(request, "Movimiento no encontrado.", "error")

        return go("/finance")

    return render(request, db, "finance/detail.html", user=user, item=item, **crud.finance_detail_context(db, item))





@router.get("/finance/{transaction_id}/edit", response_class=HTMLResponse)

def finance_edit(request: Request, transaction_id: int, db: Session = Depends(get_db)):

    user = require_permission(request, db, "finance.manage")

    return render(request, db, "finance/form.html", user=user, item=crud.get_finance_transaction(db, transaction_id), projects=crud.active_projects(db), categories=crud.active_finance_categories(db), finance_types=crud.FINANCE_TYPES, finance_statuses=crud.FINANCE_STATUSES, payment_statuses=crud.PAYMENT_STATUSES)





@router.post("/finance/{transaction_id}/edit")

def finance_update(request: Request, transaction_id: int, type: str = Form(...), status: str = Form(...), txn_date: str = Form(...), amount: str = Form(...), currency: str = Form(...), vendor_name: str | None = Form(None), description: str | None = Form(None), category: str | None = Form(None), payment_status: str = Form(...), paid_at: str | None = Form(None), payment_reference: str | None = Form(None), is_reconciled: str | None = Form(None), project_id: str | None = Form(None), db: Session = Depends(get_db)):

    user = require_permission(request, db, "finance.manage")

    item = crud.get_finance_transaction(db, transaction_id)

    try:

        if type not in crud.FINANCE_TYPES:

            raise ValueError("El tipo de movimiento no es valido.")

        if status not in crud.FINANCE_STATUSES:

            raise ValueError("El estado del movimiento no es valido.")

        if payment_status not in crud.PAYMENT_STATUSES:

            raise ValueError("El estado de pago no es valido.")

        payload = {"type": type, "status": status, "date": date.fromisoformat(txn_date), "amount": parse_positive_decimal(amount, "El monto"), "currency": normalized_currency(currency), "vendor_name": text_or_none(vendor_name), "description": text_or_none(description), "category": text_or_none(category), "payment_status": payment_status, "paid_at": datetime.fromisoformat(paid_at) if paid_at else None, "payment_reference": text_or_none(payment_reference), "is_reconciled": checked(is_reconciled), "reconciled_at": datetime.now() if checked(is_reconciled) else None, "project_id": int_or_none(project_id)}

    except ValueError as exc:

        flash(request, str(exc), "error")

        return go(f"/finance/{transaction_id}/edit")

    if item:

        crud.update_finance_transaction(db, item, payload)

        create_audit_log(db, request, user, "update", "finance_transaction", item.id, item.description)

    flash(request, "Movimiento actualizado.", "success")

    return go(f"/finance/{transaction_id}")





@router.post("/finance/{transaction_id}/post")

def finance_post(request: Request, transaction_id: int, db: Session = Depends(get_db)):

    user = require_permission(request, db, "finance.manage")

    item = crud.get_finance_transaction(db, transaction_id)

    if item:

        crud.post_finance_transaction(db, item)

        create_audit_log(db, request, user, "approve", "finance_transaction", item.id, "Posted")

        flash(request, "Movimiento contabilizado.", "success")

    return go(f"/finance/{transaction_id}")





@router.post("/finance/{transaction_id}/void")

def finance_void(request: Request, transaction_id: int, db: Session = Depends(get_db)):

    user = require_permission(request, db, "finance.manage")

    item = crud.get_finance_transaction(db, transaction_id)

    if item:

        crud.void_finance_transaction(db, item)

        create_audit_log(db, request, user, "void", "finance_transaction", item.id, "Void")

        flash(request, "Movimiento anulado.", "success")

    return go(f"/finance/{transaction_id}")





@router.post("/finance/{transaction_id}/attachments")

async def finance_attachment_upload(request: Request, transaction_id: int, file: UploadFile = File(...), db: Session = Depends(get_db)):

    user = require_permission(request, db, "finance.manage")

    txn = crud.get_finance_transaction(db, transaction_id)

    if txn is None:

        return go("/finance")

    data = await file.read()

    if file.content_type not in crud.FINANCE_ALLOWED_MIME_TYPES or len(data) > settings.finance_max_upload_size:

        flash(request, "Archivo invalido para finanzas.", "error")

        return go(f"/finance/{transaction_id}")

    storage_filename = crud.store_upload(settings.finance_upload_dir, file.filename, data)

    attachment = crud.create_finance_attachment(db, txn, file.filename, storage_filename, file.content_type, len(data), user.id)

    create_audit_log(db, request, user, "create", "finance_attachment", attachment.id, attachment.original_filename)

    return go(f"/finance/{transaction_id}")





@router.get("/finance/attachments/{attachment_id}/download")

def finance_attachment_download(request: Request, attachment_id: int, db: Session = Depends(get_db)):

    user = require_permission(request, db, "finance.manage")

    attachment = db.query(models.FinanceAttachment).filter(models.FinanceAttachment.id == attachment_id).first()

    if attachment is None:

        return go("/finance")

    path = settings.finance_upload_dir / attachment.storage_filename

    return FileResponse(path, media_type=attachment.content_type, filename=attachment.original_filename)





# === Assistant / IA v1 ===


@router.get("/assistant", response_class=HTMLResponse)
def assistant_panel(request: Request, conversation_id: int | None = None, db: Session = Depends(get_db)):
    user = require_permission(request, db, "assistant.use")
    return render(request, db, "assistant/index.html", user=user, **assistant_service.workspace_context(db, user, conversation_id))


@router.post("/assistant/conversations/new")
def assistant_conversation_new(request: Request, db: Session = Depends(get_db)):
    user = require_permission(request, db, "assistant.use")
    conversation = assistant_service.create_conversation(db, user)
    create_audit_log(db, request, user, "create", "assistant_conversation", conversation.id, conversation.title)
    return go(f"/assistant?conversation_id={conversation.id}")


@router.post("/assistant/message")
def assistant_message_submit(request: Request, prompt: str = Form(...), conversation_id: str | None = Form(None), db: Session = Depends(get_db)):
    user = require_permission(request, db, "assistant.use")
    conversation = assistant_service.get_conversation(db, int_or_none(conversation_id), user.id) if conversation_id else None
    if conversation is None:
        conversation = assistant_service.create_conversation(db, user)
    result = assistant_service.process_prompt(db, user, conversation, prompt)
    kind = str(result.get("kind") or "info")
    intent_label = str(result.get("intent_label") or "Interaccion asistente")
    audit_action = "read" if kind == "query" else "propose" if kind == "proposal" else "execute" if kind == "execution" else "note"
    create_audit_log(db, request, user, audit_action, "assistant_conversation", conversation.id, intent_label)
    return go(f"/assistant?conversation_id={conversation.id}")


@router.post("/assistant/actions/{action_run_id}/confirm")
def assistant_action_confirm(request: Request, action_run_id: int, db: Session = Depends(get_db)):
    user = require_permission(request, db, "assistant.use")
    action_run = assistant_service.get_action_run(db, action_run_id, user.id)
    if action_run is None:
        flash(request, "Accion del asistente no encontrada.", "error")
        return go("/assistant")
    result = assistant_service.confirm_action_run(db, user, action_run)
    kind = str(result.get("kind") or "info")
    intent_label = str(result.get("intent_label") or action_run.action_key)
    audit_action = "execute" if kind == "execution" else "note"
    create_audit_log(db, request, user, audit_action, "assistant_action", action_run.id, intent_label)
    if kind == "execution":
        flash(request, "Accion del asistente ejecutada y auditada.", "success")
    elif kind == "error":
        flash(request, "La accion del asistente fallo y quedo registrada.", "error")
    return go(f"/assistant?conversation_id={action_run.conversation_id}")


