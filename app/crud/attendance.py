from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

from sqlalchemy.orm import Session, joinedload

from app import models

from .core import _month_bounds, active_users


ATTENDANCE_EVENT_LABELS = {
    "IN": "entrada",
    "OUT": "salida",
    "MEAL_OUT": "salida a colacion",
    "MEAL_IN": "vuelta de colacion",
    "BREAK_START": "inicio de break",
    "BREAK_END": "termino de break",
}

ATTENDANCE_EVENT_TRANSITIONS = {
    None: ("IN",),
    "IN": ("MEAL_OUT", "BREAK_START", "OUT"),
    "MEAL_OUT": ("MEAL_IN",),
    "MEAL_IN": ("BREAK_START", "OUT"),
    "BREAK_START": ("BREAK_END",),
    "BREAK_END": ("MEAL_OUT", "OUT"),
    "OUT": (),
}


ATTENDANCE_STATE_LABELS = {
    None: "Sin iniciar",
    "IN": "En jornada",
    "MEAL_OUT": "En colacion",
    "MEAL_IN": "Vuelta de colacion",
    "BREAK_START": "En break",
    "BREAK_END": "Break terminado",
    "OUT": "Turno cerrado",
}

ATTENDANCE_OUT_UNDO_WINDOW_SECONDS = 15


def _attendance_expected_action_text(allowed_actions: tuple[str, ...]) -> str:

    if not allowed_actions:
        return "Sin acciones disponibles."
    labels = [_attendance_event_label(item) for item in allowed_actions]
    if len(labels) == 1:
        return f"Siguiente accion: {labels[0]}."
    if len(labels) == 2:
        return f"Siguientes acciones: {labels[0]} o {labels[1]}."
    return f"Siguientes acciones: {', '.join(labels[:-1])} o {labels[-1]}."


def _attendance_valid_events_for_scope(events: list[models.AttendanceEvent]) -> tuple[list[models.AttendanceEvent], list[models.AttendanceEvent]]:

    ordered_events = sorted(events, key=lambda item: item.ts)
    valid_events = [event for event in ordered_events if not event.is_voided]
    voided_events = [event for event in ordered_events if event.is_voided]
    return valid_events, voided_events


def attendance_sequence_state(events: list[models.AttendanceEvent]) -> dict[str, object]:

    valid_events, voided_events = _attendance_valid_events_for_scope(events)
    first_valid = valid_events[0] if valid_events else None
    last_valid = valid_events[-1] if valid_events else None

    if not valid_events:
        issue_code = "voided_only" if voided_events else "missing"
        detail = (
            "Las marcaciones de hoy fueron anuladas y conviene revisar la correcta."
            if voided_events
            else "Todavia no hay marcaciones validas para hoy."
        )
        allowed_actions = ATTENDANCE_EVENT_TRANSITIONS.get(None, ())
        return {
            "status": ATTENDANCE_STATE_LABELS[None],
            "tone": "warning" if voided_events else "muted",
            "detail": detail,
            "next_action": _attendance_expected_action_text(allowed_actions),
            "issue_code": issue_code,
            "valid_events": valid_events,
            "voided_events": voided_events,
            "first_valid": first_valid,
            "last_valid": last_valid,
            "current_state": None,
            "current_state_label": ATTENDANCE_STATE_LABELS[None],
            "allowed_next_actions": list(allowed_actions),
            "expected_next_action_text": _attendance_expected_action_text(allowed_actions),
            "is_transition_blocked": False,
        }

    if first_valid and first_valid.event_type == "OUT":
        return {
            "status": "Secuencia invalida",
            "tone": "danger",
            "detail": f"La jornada empieza con salida a las {_attendance_time_label(first_valid)}.",
            "next_action": "Secuencia bloqueada hasta revision.",
            "issue_code": "starts_with_out",
            "valid_events": valid_events,
            "voided_events": voided_events,
            "first_valid": first_valid,
            "last_valid": last_valid,
            "current_state": last_valid.event_type if last_valid else None,
            "current_state_label": "Secuencia invalida",
            "allowed_next_actions": [],
            "expected_next_action_text": "Secuencia bloqueada hasta revision.",
            "is_transition_blocked": True,
        }

    expected_events = ATTENDANCE_EVENT_TRANSITIONS.get(None, ())
    for event in valid_events:
        if event.event_type not in expected_events:
            return {
                "status": "Secuencia invalida",
                "tone": "danger",
                "detail": f"La marcacion {_attendance_event_label(event.event_type)} no corresponde al estado actual.",
                "next_action": "Secuencia bloqueada hasta revision.",
                "issue_code": "invalid_sequence",
                "valid_events": valid_events,
                "voided_events": voided_events,
                "first_valid": first_valid,
                "last_valid": last_valid,
                "current_state": last_valid.event_type if last_valid else None,
                "current_state_label": "Secuencia invalida",
                "allowed_next_actions": [],
                "expected_next_action_text": "Secuencia bloqueada hasta revision.",
                "is_transition_blocked": True,
            }
        expected_events = ATTENDANCE_EVENT_TRANSITIONS.get(event.event_type, ())

    current_state = last_valid.event_type if last_valid else None
    allowed_actions = ATTENDANCE_EVENT_TRANSITIONS.get(current_state, ())
    current_state_label = ATTENDANCE_STATE_LABELS.get(current_state, _attendance_event_label(current_state))

    if current_state == "OUT":
        detail = f"La jornada quedo cerrada a las {_attendance_time_label(last_valid)}."
        next_action = "Turno cerrado."
        issue_code = "closed"
        tone = "success"
    else:
        detail = f"Ultima accion: {_attendance_event_label(current_state)} a las {_attendance_time_label(last_valid)}."
        next_action = _attendance_expected_action_text(allowed_actions)
        issue_code = f"state_{current_state.lower()}" if current_state else "missing"
        tone = "info"

    return {
        "status": current_state_label,
        "tone": tone,
        "detail": detail,
        "next_action": next_action,
        "issue_code": issue_code,
        "valid_events": valid_events,
        "voided_events": voided_events,
        "first_valid": first_valid,
        "last_valid": last_valid,
        "current_state": current_state,
        "current_state_label": current_state_label,
        "allowed_next_actions": list(allowed_actions),
        "expected_next_action_text": next_action,
        "is_transition_blocked": False,
    }


def attendance_current_state(db: Session, user_id: int, work_date: date) -> dict[str, object]:

    events = [item for item in list_attendance_events(db, work_date, work_date) if item.user_id == user_id]
    return attendance_sequence_state(events)


def attendance_transition_is_allowed(current_state: str | None, event_type: str) -> bool:

    return event_type in ATTENDANCE_EVENT_TRANSITIONS.get(current_state, ())


def validate_attendance_transition(db: Session, user_id: int, work_date: date, event_type: str) -> dict[str, object]:

    state = attendance_current_state(db, user_id, work_date)
    if state["is_transition_blocked"]:
        raise ValueError("La jornada tiene una secuencia invalida y necesita revision antes de seguir marcando.")
    if not attendance_transition_is_allowed(state["current_state"], event_type):
        raise ValueError(state["expected_next_action_text"])
    return state


def _attendance_event_ts_utc(event: models.AttendanceEvent) -> datetime:

    if event.ts.tzinfo is not None:
        return event.ts.astimezone(timezone.utc)
    return event.ts.replace(tzinfo=timezone.utc)


def attendance_out_undo_state(db: Session, user_id: int, now: datetime | None = None) -> dict[str, object]:

    current_time = now or datetime.now(timezone.utc)
    last_event = last_attendance_event_for_user(db, user_id)
    if last_event is None:
        return {
            "can_undo": False,
            "show_banner": False,
            "event_id": None,
            "seconds_left": 0,
            "message": "Sin salida reciente para deshacer.",
        }
    if last_event.event_type != "OUT":
        return {
            "can_undo": False,
            "show_banner": False,
            "event_id": None,
            "seconds_left": 0,
            "message": "La ultima accion ya no corresponde a una salida.",
        }
    event_ts = _attendance_event_ts_utc(last_event)
    undo_deadline = event_ts + timedelta(seconds=ATTENDANCE_OUT_UNDO_WINDOW_SECONDS)
    seconds_left = max(0, int((undo_deadline - current_time).total_seconds()))
    can_undo = current_time < undo_deadline
    return {
        "can_undo": can_undo,
        "show_banner": can_undo,
        "event_id": last_event.id,
        "seconds_left": seconds_left,
        "window_seconds": ATTENDANCE_OUT_UNDO_WINDOW_SECONDS,
        "deadline_at": undo_deadline,
        "message": (
            "Salida registrada. Puedes deshacerla por unos segundos."
            if can_undo
            else "La salida ya no se puede deshacer desde kiosk."
        ),
    }


def undo_attendance_out_event(
    db: Session,
    user_id: int,
    event_id: int,
    voided_by_user_id: int,
    reason: str | None,
) -> models.AttendanceEvent:

    event = get_attendance_event(db, event_id)
    if event is None or event.user_id != user_id or event.is_voided:
        raise ValueError("La salida solicitada ya no se puede deshacer.")
    if event.event_type != "OUT":
        raise ValueError("Solo se puede deshacer una salida final.")
    last_event = last_attendance_event_for_user(db, user_id)
    if last_event is None or last_event.id != event.id or last_event.event_type != "OUT":
        raise ValueError("La salida ya no es la ultima marcacion del usuario.")
    undo_state = attendance_out_undo_state(db, user_id)
    if not undo_state["can_undo"] or undo_state["event_id"] != event.id:
        raise ValueError("La ventana para deshacer la salida ya expiro.")
    return void_attendance_event(db, event, voided_by_user_id, reason)


def last_attendance_event_for_user(db: Session, user_id: int) -> models.AttendanceEvent | None:

    return db.query(models.AttendanceEvent).filter(

        models.AttendanceEvent.user_id == user_id,

        models.AttendanceEvent.is_voided.is_(False),

    ).order_by(models.AttendanceEvent.ts.desc()).first()

def create_attendance_event(db: Session, user_id: int, event_type: str, source: str, device_label: str | None, note: str | None) -> models.AttendanceEvent:

    event = models.AttendanceEvent(

        user_id=user_id,

        event_type=event_type,

        source=source,

        device_label=(device_label or "").strip() or None,

        note=(note or "").strip() or None,

    )

    db.add(event)

    db.commit()

    db.refresh(event)

    return event

def void_attendance_event(db: Session, event: models.AttendanceEvent, voided_by_user_id: int, reason: str | None) -> models.AttendanceEvent:

    event.is_voided = True

    event.voided_at = datetime.now(timezone.utc)

    event.voided_by_user_id = voided_by_user_id

    event.void_reason = (reason or "").strip() or None

    db.commit()

    db.refresh(event)

    return event

def create_attendance_kiosk_log(

    db: Session,

    user_id: int | None,

    action: str,

    reason_code: str | None,

    details_json: dict | None,

    ip: str | None,

    user_agent: str | None,

    device_label: str | None,

) -> models.AttendanceKioskLog:

    log = models.AttendanceKioskLog(

        user_id=user_id,

        action=action,

        reason_code=reason_code,

        details_json=details_json,

        ip=ip,

        user_agent=user_agent,

        device_label=device_label,

    )

    db.add(log)

    db.commit()

    db.refresh(log)

    return log

def list_attendance_events(db: Session, start_date: date | None = None, end_date: date | None = None) -> list[models.AttendanceEvent]:

    query = db.query(models.AttendanceEvent).options(joinedload(models.AttendanceEvent.user), joinedload(models.AttendanceEvent.voided_by_user))

    if start_date:

        query = query.filter(models.AttendanceEvent.ts >= datetime.combine(start_date, datetime.min.time(), tzinfo=timezone.utc))

    if end_date:

        query = query.filter(models.AttendanceEvent.ts <= datetime.combine(end_date, datetime.max.time(), tzinfo=timezone.utc))

    return query.order_by(models.AttendanceEvent.ts.desc()).all()

def attendance_period_events(db: Session, year: int, month: int) -> list[models.AttendanceEvent]:

    month_start, month_end = _month_bounds(year, month)

    return list_attendance_events(db, month_start, month_end)

def attendance_anomalies(db: Session) -> list[dict[str, object]]:

    rows: list[dict[str, object]] = []

    events = list_attendance_events(db)

    grouped: dict[tuple[int, date], list[models.AttendanceEvent]] = {}

    for event in events:

        key = (event.user_id, event.ts.date())

        grouped.setdefault(key, []).append(event)

    for (_user_id, day), day_events in grouped.items():

        valid_events = [event for event in sorted(day_events, key=lambda item: item.ts) if not event.is_voided]

        if not valid_events:

            continue

        if len(valid_events) % 2 != 0 or valid_events[0].event_type == "OUT":

            rows.append({"user": valid_events[0].user, "day": day, "events": day_events})

    return rows



def attendance_reference_map(
    db: Session,
    start_date: date,
    end_date: date,
) -> dict[tuple[int, date], dict[str, object]]:

    events = list_attendance_events(db, start_date, end_date)
    grouped: dict[tuple[int, date], list[models.AttendanceEvent]] = {}
    for event in events:
        grouped.setdefault((event.user_id, event.ts.date()), []).append(event)

    rows: dict[tuple[int, date], dict[str, object]] = {}
    for (user_id, work_date), day_events in grouped.items():
        state = _attendance_day_state(day_events)
        valid_events = state["valid_events"]
        rows[(user_id, work_date)] = {
            "user": day_events[0].user if day_events else None,
            "work_date": work_date,
            "has_attendance": bool(valid_events),
            "status": state["status"],
            "tone": state["tone"],
            "detail": state["detail"],
            "issue_code": state["issue_code"],
            "first_time": _attendance_time_label(state["first_valid"]),
            "last_time": _attendance_time_label(state["last_valid"]),
            "valid_count": len(valid_events),
            "voided_count": len(state["voided_events"]),
            "has_entry": any(item.event_type == "IN" for item in valid_events),
            "has_exit": any(item.event_type == "OUT" for item in valid_events),
            "is_complete": state["issue_code"] == "ok",
        }
    return rows

def list_attendance_kiosk_logs(db: Session, limit: int = 10, start_date: date | None = None, end_date: date | None = None) -> list[models.AttendanceKioskLog]:

    query = db.query(models.AttendanceKioskLog).options(joinedload(models.AttendanceKioskLog.user))

    if start_date:

        query = query.filter(models.AttendanceKioskLog.ts >= datetime.combine(start_date, datetime.min.time(), tzinfo=timezone.utc))

    if end_date:

        query = query.filter(models.AttendanceKioskLog.ts <= datetime.combine(end_date, datetime.max.time(), tzinfo=timezone.utc))

    return query.order_by(models.AttendanceKioskLog.ts.desc()).limit(limit).all()

def close_attendance_month(db: Session, year: int, month: int, closed_by_user_id: int, notes: str | None) -> models.AttendanceMonthClosure:

    closure = db.query(models.AttendanceMonthClosure).filter(

        models.AttendanceMonthClosure.year == year,

        models.AttendanceMonthClosure.month == month,

    ).first()

    if closure is None:

        closure = models.AttendanceMonthClosure(year=year, month=month)

        db.add(closure)

    closure.is_locked = True

    closure.closed_by_user_id = closed_by_user_id

    closure.closed_at = datetime.now(timezone.utc)

    closure.notes = (notes or "").strip() or None

    db.commit()

    db.refresh(closure)

    return closure

def list_attendance_closures(db: Session) -> list[models.AttendanceMonthClosure]:

    return db.query(models.AttendanceMonthClosure).options(joinedload(models.AttendanceMonthClosure.closed_by_user)).order_by(models.AttendanceMonthClosure.year.desc(), models.AttendanceMonthClosure.month.desc()).all()

def get_attendance_event(db: Session, event_id: int) -> models.AttendanceEvent | None:

    return db.query(models.AttendanceEvent).options(joinedload(models.AttendanceEvent.user)).filter(models.AttendanceEvent.id == event_id).first()

def _attendance_period_meta(today: date, year: int, month: int) -> dict[str, object]:

    month_start, month_end = _month_bounds(year, month)

    prev_month = month_start - timedelta(days=1)

    next_month = month_end + timedelta(days=1)

    month_names = [
        "enero",
        "febrero",
        "marzo",
        "abril",
        "mayo",
        "junio",
        "julio",
        "agosto",
        "septiembre",
        "octubre",
        "noviembre",
        "diciembre",
    ]

    return {
        "label": f"{month_names[month - 1].capitalize()} {year}",
        "month_start": month_start,
        "month_end": month_end,
        "is_current_period": today.year == year and today.month == month,
        "prev_year": prev_month.year,
        "prev_month": prev_month.month,
        "next_year": next_month.year,
        "next_month": next_month.month,
        "today": today,
    }

def _attendance_time_label(event: models.AttendanceEvent | None) -> str | None:

    if event is None:

        return None

    return event.ts.strftime("%H:%M")

def _attendance_event_label(event_type: str | None) -> str:

    return ATTENDANCE_EVENT_LABELS.get(event_type or "", event_type or "sin dato")


def _attendance_next_labels(event_type: str | None) -> list[str]:

    return [_attendance_event_label(item) for item in ATTENDANCE_EVENT_TRANSITIONS.get(event_type, ())]

def _attendance_day_state(events: list[models.AttendanceEvent]) -> dict[str, object]:

    state = attendance_sequence_state(events)
    current_state = state["current_state"]
    allowed_actions = tuple(state["allowed_next_actions"])

    if state["issue_code"] == "missing":
        state["status"] = "Sin marcacion"
        state["tone"] = "muted"
        state["detail"] = "No hay marcaciones validas registradas para ese dia."
        state["next_action"] = _attendance_expected_action_text(allowed_actions)
    elif state["issue_code"] == "voided_only":
        state["status"] = "Solo anuladas"
        state["tone"] = "warning"
        state["detail"] = "Las marcaciones cargadas ese dia fueron anuladas y conviene confirmar si falta registrar la correcta."
        state["next_action"] = _attendance_expected_action_text(allowed_actions)
    elif state["issue_code"] == "starts_with_out":
        state["status"] = "Comienza con salida"
        state["tone"] = "danger"
        state["detail"] = f"La primera marcacion valida fue una salida a las {_attendance_time_label(state['first_valid'])}."
        state["next_action"] = "Revisar si falta la entrada o si corresponde anular la salida."
    elif state["issue_code"] == "invalid_sequence":
        state["status"] = "Secuencia invalida"
        state["tone"] = "danger"
    elif current_state == "OUT":
        state["status"] = "Jornada equilibrada"
        state["tone"] = "success"
        state["detail"] = f"Secuencia completa entre {_attendance_time_label(state['first_valid'])} y {_attendance_time_label(state['last_valid'])}."
        state["next_action"] = "Sin accion inmediata."
        state["issue_code"] = "ok"
    else:
        state["status"] = "Secuencia incompleta"
        state["tone"] = "warning"
        state["detail"] = f"La ultima marcacion valida fue una {_attendance_event_label(current_state)} a las {_attendance_time_label(state['last_valid'])}."
        state["next_action"] = _attendance_expected_action_text(allowed_actions)
        state["issue_code"] = "odd_count"

    return state

def _attendance_review_row(user: models.User, events: list[models.AttendanceEvent]) -> dict[str, object]:

    state = _attendance_day_state(events)

    ordered_events = sorted(events, key=lambda item: item.ts)

    return {
        "user": user,
        "status": state["status"],
        "tone": state["tone"],
        "detail": state["detail"],
        "next_action": state["next_action"],
        "issue_code": state["issue_code"],
        "event_count": len(ordered_events),
        "valid_count": len(state["valid_events"]),
        "voided_count": len(state["voided_events"]),
        "first_time": _attendance_time_label(ordered_events[0]) if ordered_events else None,
        "last_time": _attendance_time_label(ordered_events[-1]) if ordered_events else None,
        "last_event_type": ordered_events[-1].event_type if ordered_events else None,
        "has_voided": bool(state["voided_events"]),
    }

def attendance_overview_context(db: Session, today: date, year: int, month: int) -> dict[str, object]:

    period = _attendance_period_meta(today, year, month)

    today_events = list_attendance_events(db, today, today)

    month_events = attendance_period_events(db, year, month)

    closures = list_attendance_closures(db)

    selected_closure = next((item for item in closures if item.year == year and item.month == month), None)

    today_by_user: dict[int, list[models.AttendanceEvent]] = {}

    for event in today_events:

        today_by_user.setdefault(event.user_id, []).append(event)

    review_rows = [_attendance_review_row(user, today_by_user.get(user.id, [])) for user in active_users(db)]

    attention_rows = [row for row in review_rows if row["issue_code"] not in {"ok", "missing"}]

    missing_rows = [row for row in review_rows if row["issue_code"] == "missing"]

    ok_rows = [row for row in review_rows if row["issue_code"] == "ok"]

    anomaly_rows = []

    for row in attendance_anomalies(db):

        if not (period["month_start"] <= row["day"] <= period["month_end"]):

            continue

        state = _attendance_day_state(row["events"])

        valid_events = state["valid_events"]

        anomaly_rows.append({
            "user": row["user"],
            "day": row["day"],
            "status": state["status"],
            "detail": state["detail"],
            "next_action": state["next_action"],
            "valid_count": len(valid_events),
            "voided_count": len(state["voided_events"]),
            "first_time": _attendance_time_label(valid_events[0]) if valid_events else None,
            "last_time": _attendance_time_label(valid_events[-1]) if valid_events else None,
        })

    anomaly_rows.sort(key=lambda item: (item["day"], item["user"].username), reverse=True)

    recent_voided_events = [event for event in month_events if event.is_voided][:10]

    recent_period_events = month_events[:12]

    return {
        "period": period,
        "events": today_events,
        "recent_period_events": recent_period_events,
        "anomalies": anomaly_rows,
        "closures": closures,
        "recent_voided_events": recent_voided_events,
        "review": {
            "attention_rows": attention_rows,
            "missing_rows": missing_rows,
            "ok_rows": ok_rows[:8],
        },
        "summary": {
            "today_count": len(today_events),
            "today_in": sum(1 for item in today_events if item.event_type == "IN" and not item.is_voided),
            "today_out": sum(1 for item in today_events if item.event_type == "OUT" and not item.is_voided),
            "today_voided": sum(1 for item in today_events if item.is_voided),
            "today_marked_users": sum(1 for row in review_rows if row["valid_count"] > 0),
            "today_missing_users": len(missing_rows),
            "today_review_count": len(attention_rows),
            "month_count": len(month_events),
            "month_voided": sum(1 for item in month_events if item.is_voided),
            "anomaly_count": len(anomaly_rows),
            "selected_closure": selected_closure,
        },
    }

def attendance_kiosk_context(db: Session, today: date) -> dict[str, object]:

    today_events = list_attendance_events(db, today, today)

    recent_kiosk_events = [event for event in today_events if event.source == "kiosk"][:8]

    recent_logs = list_attendance_kiosk_logs(db, limit=8, start_date=today, end_date=today)

    activity_rows = []

    for row in recent_logs:

        if row.action == "punch":

            message = f"{row.user.username if row.user else 'Usuario'} registro {_attendance_event_label((row.reason_code or "").upper())}"

        elif row.reason_code == "bad_credentials":

            message = "Intento rechazado por usuario o clave incorrectos"

        elif row.reason_code == "must_change_password":

            message = f"{row.user.username if row.user else 'Usuario'} debe cambiar su clave antes de marcar"

        elif row.reason_code == "duplicate_punch":

            message = f"{row.user.username if row.user else 'Usuario'} intento repetir la misma marcacion"

        else:

            message = row.reason_code or row.action

        activity_rows.append({
            "time": row.ts.strftime("%H:%M"),
            "user_label": row.user.username if row.user else "Sin validar",
            "message": message,
            "device_label": row.device_label or "Sin terminal",
        })

    return {
        "kiosk_summary": {
            "today_in": sum(1 for item in today_events if item.event_type == "IN" and not item.is_voided),
            "today_out": sum(1 for item in today_events if item.event_type == "OUT" and not item.is_voided),
            "today_voided": sum(1 for item in today_events if item.is_voided),
            "today_kiosk": len(recent_kiosk_events),
        },
        "recent_kiosk_events": recent_kiosk_events,
        "recent_kiosk_activity": activity_rows,
        "today": today,
    }

__all__ = [
    "ATTENDANCE_EVENT_LABELS",
    "ATTENDANCE_STATE_LABELS",
    "attendance_sequence_state",
    "attendance_current_state",
    "attendance_transition_is_allowed",
    "validate_attendance_transition",
    "attendance_out_undo_state",
    "undo_attendance_out_event",
    "last_attendance_event_for_user",
    "create_attendance_event",
    "void_attendance_event",
    "create_attendance_kiosk_log",
    "list_attendance_events",
    "attendance_period_events",
    "attendance_anomalies",
    "list_attendance_kiosk_logs",
    "close_attendance_month",
    "list_attendance_closures",
    "get_attendance_event",
    "attendance_overview_context",
    "attendance_kiosk_context",
]
