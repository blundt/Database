from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal

from sqlalchemy.orm import Session, joinedload, selectinload

from app import models

from .shared import ONE_HUNDRED, ZERO, as_float, decimalize
from .core import BUDGET_STATUSES, _pct, _status_breakdown, get_settings_row


def list_clients(db: Session, include_inactive: bool = True) -> list[models.Client]:

    query = db.query(models.Client)

    if not include_inactive:

        query = query.filter(models.Client.is_active.is_(True))

    return query.order_by(models.Client.name).all()

def create_client(db: Session, data: dict[str, object]) -> models.Client:

    client = models.Client(**data)

    db.add(client)

    db.commit()

    db.refresh(client)

    return client

def update_client(db: Session, client: models.Client, data: dict[str, object]) -> models.Client:

    for key, value in data.items():

        setattr(client, key, value)

    db.commit()

    db.refresh(client)

    return client

def toggle_client(db: Session, client: models.Client) -> models.Client:

    client.is_active = not client.is_active

    db.commit()

    db.refresh(client)

    return client

def list_projects(db: Session, include_archived: bool = True) -> list[models.Project]:

    query = db.query(models.Project).options(joinedload(models.Project.client)).order_by(models.Project.name)

    if not include_archived:

        query = query.filter(models.Project.archived_at.is_(None))

    return query.all()

def create_project(db: Session, data: dict[str, object]) -> models.Project:

    project = models.Project(**data)

    db.add(project)

    db.commit()

    db.refresh(project)

    return project

def update_project(db: Session, project: models.Project, data: dict[str, object]) -> models.Project:

    for key, value in data.items():

        setattr(project, key, value)

    db.commit()

    db.refresh(project)

    return project

def archive_project(db: Session, project: models.Project) -> models.Project:

    project.archived_at = None if project.archived_at else datetime.now(timezone.utc)

    project.is_active = False if project.archived_at else True

    db.commit()

    db.refresh(project)

    return project

def budget_query(db: Session):

    return db.query(models.Budget).options(

        joinedload(models.Budget.project).joinedload(models.Project.client),

        selectinload(models.Budget.chapters).selectinload(models.BudgetChapter.materials),

        selectinload(models.Budget.chapters).selectinload(models.BudgetChapter.labor_items),

        selectinload(models.Budget.chapters).selectinload(models.BudgetChapter.services),

        selectinload(models.Budget.chapters).selectinload(models.BudgetChapter.subcontracts),

        selectinload(models.Budget.chapters).selectinload(models.BudgetChapter.logistics_items),

        selectinload(models.Budget.chapters).selectinload(models.BudgetChapter.other_costs),

        selectinload(models.Budget.snapshots),

    )

def list_budgets(db: Session) -> list[models.Budget]:

    return budget_query(db).order_by(models.Budget.created_at.desc()).all()

def get_budget(db: Session, budget_id: int) -> models.Budget | None:

    return budget_query(db).filter(models.Budget.id == budget_id).first()

def create_budget(db: Session, project: models.Project, title: str) -> models.Budget:

    budget = models.Budget(project_id=project.id, title=title.strip(), status="draft")

    db.add(budget)

    db.commit()

    db.refresh(budget)

    create_budget_snapshot(db, get_budget(db, budget.id), get_settings_row(db))

    return budget

def update_budget(db: Session, budget: models.Budget, title: str, status: str) -> models.Budget:

    budget.title = title.strip()

    budget.status = status

    db.commit()

    db.refresh(budget)

    create_budget_snapshot(db, get_budget(db, budget.id), get_settings_row(db))

    return budget

def create_budget_chapter(db: Session, budget: models.Budget, data: dict[str, object]) -> models.BudgetChapter:

    chapter = models.BudgetChapter(budget_id=budget.id, **data)

    db.add(chapter)

    db.commit()

    db.refresh(chapter)

    return chapter

def update_budget_chapter(db: Session, chapter: models.BudgetChapter, data: dict[str, object]) -> models.BudgetChapter:

    for key, value in data.items():

        setattr(chapter, key, value)

    db.commit()

    db.refresh(chapter)

    return chapter

def delete_budget_chapter(db: Session, chapter: models.BudgetChapter) -> models.BudgetChapter:

    chapter.is_deleted = True

    chapter.deleted_at = datetime.now(timezone.utc)

    db.commit()

    db.refresh(chapter)

    return chapter

BUDGET_ITEM_MODELS: dict[str, type] = {

    "materials": models.ChapterMaterial,

    "labor": models.ChapterLabor,

    "services": models.ChapterService,

    "subcontracts": models.ChapterSubcontract,

    "logistics": models.ChapterLogistics,

    "other": models.ChapterOtherCost,

}

BUDGET_CATEGORY_LABELS = {

    "materials": "Materiales",

    "labor": "Mano de obra",

    "services": "Servicios",

    "subcontracts": "Subcontratos",

    "logistics": "Logistica",

    "other": "Otros costos",

}

def get_budget_item_model(category: str):

    if category not in BUDGET_ITEM_MODELS:

        raise ValueError(f"Categoria invalida: {category}")

    return BUDGET_ITEM_MODELS[category]

def create_budget_item(db: Session, chapter: models.BudgetChapter, category: str, data: dict[str, object]):

    model = get_budget_item_model(category)

    item = model(chapter_id=chapter.id, **data)

    db.add(item)

    db.commit()

    db.refresh(item)

    return item

def update_budget_item(db: Session, item, data: dict[str, object]):

    for key, value in data.items():

        setattr(item, key, value)

    db.commit()

    db.refresh(item)

    return item

def delete_budget_item(db: Session, item) -> None:

    db.delete(item)

    db.commit()

def _material_total(item: models.ChapterMaterial) -> Decimal:

    return decimalize(item.qty) * decimalize(item.unit_cost)

def _labor_total(item: models.ChapterLabor, project_rate: Decimal | None, base_rate: Decimal) -> Decimal:

    rate = decimalize(item.hh_rate) if item.hh_rate else decimalize(project_rate) if project_rate else decimalize(base_rate)

    return decimalize(item.hours) * decimalize(item.factor or Decimal("1.00")) * rate

def _service_total(item: models.ChapterService) -> Decimal:

    return decimalize(item.qty) * decimalize(item.unit_cost)

def calculate_chapter_totals(

    chapter: models.BudgetChapter,

    project_rate: Decimal | None,

    base_rate: Decimal,

) -> dict[str, Decimal | list[dict[str, object]]]:

    materials_total = sum((_material_total(item) for item in chapter.materials), ZERO)

    labor_total = sum((_labor_total(item, project_rate, base_rate) for item in chapter.labor_items), ZERO)

    services_total = sum((_service_total(item) for item in chapter.services), ZERO)

    subcontracts_total = sum((decimalize(item.amount) for item in chapter.subcontracts), ZERO)

    logistics_total = sum((decimalize(item.amount) for item in chapter.logistics_items), ZERO)

    other_total = sum((decimalize(item.amount) for item in chapter.other_costs), ZERO)

    total_base = materials_total + labor_total + services_total + subcontracts_total + logistics_total + other_total

    overhead_amount = total_base * (decimalize(chapter.overhead_pct) / ONE_HUNDRED)

    profit_amount = total_base * (decimalize(chapter.profit_pct) / ONE_HUNDRED)

    contingency_amount = total_base * (decimalize(chapter.contingency_pct) / ONE_HUNDRED)

    markup_total = overhead_amount + profit_amount + contingency_amount

    pct_sum = decimalize(chapter.overhead_pct) + decimalize(chapter.profit_pct) + decimalize(chapter.contingency_pct)

    total_final = total_base + markup_total

    return {

        "materials_total": materials_total,

        "labor_total": labor_total,

        "services_total": services_total,

        "subcontracts_total": subcontracts_total,

        "logistics_total": logistics_total,

        "other_total": other_total,

        "overhead_amount": overhead_amount.quantize(Decimal("0.01")),

        "profit_amount": profit_amount.quantize(Decimal("0.01")),

        "contingency_amount": contingency_amount.quantize(Decimal("0.01")),

        "markup_total": markup_total.quantize(Decimal("0.01")),

        "markup_pct": pct_sum.quantize(Decimal("0.01")),

        "total_base": total_base.quantize(Decimal("0.01")),

        "total_final": total_final.quantize(Decimal("0.01")),

    }

def calculate_budget_totals(budget: models.Budget, setting: models.Settings) -> dict[str, object]:

    chapters = []

    grand_total = ZERO

    grand_base = ZERO

    category_totals = {key: ZERO for key in BUDGET_CATEGORY_LABELS}

    for chapter in [c for c in budget.chapters if not c.is_deleted]:

        totals = calculate_chapter_totals(chapter, budget.project.hh_rate, setting.hh_base_rate)

        chapters.append({"chapter": chapter, "totals": totals})

        grand_total += totals["total_final"]

        grand_base += totals["total_base"]

        for key in category_totals:

            category_totals[key] += decimalize(totals[f"{key}_total"])

    grand_markup = grand_total - grand_base

    markup_pct = ((grand_markup / grand_base) * ONE_HUNDRED) if grand_base else ZERO

    return {

        "chapters": chapters,

        "grand_total": grand_total.quantize(Decimal("0.01")),

        "grand_base": grand_base.quantize(Decimal("0.01")),

        "grand_markup": grand_markup.quantize(Decimal("0.01")),

        "markup_pct": markup_pct.quantize(Decimal("0.01")),

        "category_totals": {key: value.quantize(Decimal("0.01")) for key, value in category_totals.items()},

        "currency": setting.currency_default,

    }

def serialize_budget(budget: models.Budget, setting: models.Settings) -> dict[str, object]:

    totals = calculate_budget_totals(budget, setting)

    return {

        "budget_id": budget.id,

        "project": budget.project.name,

        "client": budget.project.client.name,

        "title": budget.title,

        "status": budget.status,

        "created_at": budget.created_at.isoformat(),

        "chapters": [

            {

                "id": item["chapter"].id,

                "name": item["chapter"].name,

                "order_no": item["chapter"].order_no,

                "duration_days": item["chapter"].duration_days,

                "crew_size": item["chapter"].crew_size,

                "notes": item["chapter"].notes,

                "overhead_pct": as_float(item["chapter"].overhead_pct),

                "profit_pct": as_float(item["chapter"].profit_pct),

                "contingency_pct": as_float(item["chapter"].contingency_pct),

                "totals": {key: as_float(value) for key, value in item["totals"].items()},

            }

            for item in totals["chapters"]

        ],

        "grand_total": as_float(totals["grand_total"]),

        "grand_base": as_float(totals["grand_base"]),

        "currency": setting.currency_default,

    }

def create_budget_snapshot(db: Session, budget: models.Budget | None, setting: models.Settings) -> models.BudgetSnapshot | None:

    if budget is None:

        return None

    snapshot = models.BudgetSnapshot(budget_id=budget.id, snapshot_json=serialize_budget(budget, setting))

    db.add(snapshot)

    db.commit()

    db.refresh(snapshot)

    return snapshot

def duplicate_budget(db: Session, budget: models.Budget) -> models.Budget:

    new_budget = models.Budget(

        project_id=budget.project_id,

        title=f"{budget.title} (copia)",

        status="draft",

    )

    db.add(new_budget)

    db.flush()

    chapter_map: dict[int, models.BudgetChapter] = {}

    for chapter in [c for c in budget.chapters if not c.is_deleted]:

        new_chapter = models.BudgetChapter(

            budget_id=new_budget.id,

            name=chapter.name,

            order_no=chapter.order_no,

            duration_days=chapter.duration_days,

            crew_size=chapter.crew_size,

            notes=chapter.notes,

            overhead_pct=chapter.overhead_pct,

            profit_pct=chapter.profit_pct,

            contingency_pct=chapter.contingency_pct,

        )

        db.add(new_chapter)

        db.flush()

        chapter_map[chapter.id] = new_chapter

        for item in chapter.materials:

            db.add(models.ChapterMaterial(

                chapter_id=new_chapter.id,

                material_id=item.material_id,

                description=item.description,

                unit=item.unit,

                qty=item.qty,

                unit_cost=item.unit_cost,

                notes=item.notes,

            ))

        for item in chapter.labor_items:

            db.add(models.ChapterLabor(

                chapter_id=new_chapter.id,

                description=item.description,

                hours=item.hours,

                hh_rate=item.hh_rate,

                factor=item.factor,

                notes=item.notes,

            ))

        for item in chapter.services:

            db.add(models.ChapterService(

                chapter_id=new_chapter.id,

                description=item.description,

                unit=item.unit,

                qty=item.qty,

                unit_cost=item.unit_cost,

                notes=item.notes,

            ))

        for item in chapter.subcontracts:

            db.add(models.ChapterSubcontract(chapter_id=new_chapter.id, description=item.description, amount=item.amount, notes=item.notes))

        for item in chapter.logistics_items:

            db.add(models.ChapterLogistics(chapter_id=new_chapter.id, description=item.description, amount=item.amount, notes=item.notes))

        for item in chapter.other_costs:

            db.add(models.ChapterOtherCost(chapter_id=new_chapter.id, description=item.description, amount=item.amount, notes=item.notes))

    db.commit()

    db.refresh(new_budget)

    create_budget_snapshot(db, get_budget(db, new_budget.id), get_settings_row(db))

    return new_budget

def _chapter_line_count(chapter: models.BudgetChapter) -> int:

    return (

        len(chapter.materials)

        + len(chapter.labor_items)

        + len(chapter.services)

        + len(chapter.subcontracts)

        + len(chapter.logistics_items)

        + len(chapter.other_costs)

    )

def _chapter_item_total(

    category: str,

    item: object,

    project_rate: Decimal | None,

    base_rate: Decimal,

) -> Decimal:

    if category == "materials":

        return _material_total(item)

    if category == "labor":

        return _labor_total(item, project_rate, base_rate)

    if category == "services":

        return _service_total(item)

    return decimalize(getattr(item, "amount", ZERO))

def _chapter_section_counts(chapter: models.BudgetChapter) -> dict[str, int]:

    return {

        "materials": len(chapter.materials),

        "labor": len(chapter.labor_items),

        "services": len(chapter.services),

        "subcontracts": len(chapter.subcontracts),

        "logistics": len(chapter.logistics_items),

        "other": len(chapter.other_costs),

    }

def _sorted_snapshots(budget: models.Budget) -> list[models.BudgetSnapshot]:

    return sorted(budget.snapshots, key=lambda item: item.created_at)

def _budget_composition_rows(category_totals: dict[str, Decimal], total_base: Decimal) -> list[dict[str, object]]:

    rows: list[dict[str, object]] = []

    for key, label in BUDGET_CATEGORY_LABELS.items():

        subtotal = decimalize(category_totals.get(key))

        rows.append(

            {

                "key": key,

                "label": label,

                "subtotal": subtotal.quantize(Decimal("0.01")),

                "share_pct": _pct(subtotal, total_base),

            }

        )

    return rows

def budgets_index_context(db: Session) -> dict[str, object]:

    setting = get_settings_row(db)

    budgets = list_budgets(db)

    rows: list[dict[str, object]] = []

    pipeline_total = ZERO

    accepted_total = ZERO

    snapshot_total = 0

    status_counts = _status_breakdown([item.status for item in budgets], BUDGET_STATUSES)

    for budget in budgets:

        totals = calculate_budget_totals(budget, setting)

        active_chapters = [chapter for chapter in budget.chapters if not chapter.is_deleted]

        line_count = sum((_chapter_line_count(chapter) for chapter in active_chapters), 0)

        empty_chapters = [chapter.name for chapter in active_chapters if _chapter_line_count(chapter) == 0]

        snapshots = _sorted_snapshots(budget)

        latest_snapshot = snapshots[-1] if snapshots else None

        if budget.status in {"draft", "sent"}:

            pipeline_total += decimalize(totals["grand_total"])

        if budget.status == "accepted":

            accepted_total += decimalize(totals["grand_total"])

        snapshot_total += len(snapshots)

        attention_label = "Listo para revision"

        attention_detail = "El presupuesto ya tiene estructura, costo base y valor final visibles."

        if not active_chapters:

            attention_label = "Falta estructura"

            attention_detail = "Crea capitulos para separar alcance, costos y futuras importaciones."

        elif decimalize(totals["grand_base"]) <= ZERO:

            attention_label = "Falta costo tecnico"

            attention_detail = "Carga materiales, HH o servicios para obtener un costo base util."

        elif empty_chapters:

            attention_label = "Capitulos incompletos"

            attention_detail = f"Completa costos en: {', '.join(empty_chapters[:2])}{'...' if len(empty_chapters) > 2 else ''}"

        elif budget.status == "sent":

            attention_label = "Seguimiento comercial"

            attention_detail = "El total ya esta enviado; ahora importa el seguimiento y cierre."

        elif budget.status == "accepted":

            attention_label = "Listo para ejecutar"

            attention_detail = "Usa proyecto, produccion y compras para bajar este presupuesto a operacion."

        rows.append(

            {

                "budget": budget,

                "totals": totals,

                "chapter_count": len(active_chapters),

                "line_count": line_count,

                "snapshot_count": len(snapshots),

                "latest_snapshot": latest_snapshot,

                "attention_label": attention_label,

                "attention_detail": attention_detail,

            }

        )



    projects = (

        db.query(models.Project)

        .options(joinedload(models.Project.client), selectinload(models.Project.budgets))

        .filter(models.Project.archived_at.is_(None))

        .order_by(models.Project.created_at.desc())

        .limit(8)

        .all()

    )

    project_rows: list[dict[str, object]] = []

    for project in projects:

        latest_budget = max(project.budgets, key=lambda item: item.created_at, default=None)

        latest_budget_totals = calculate_budget_totals(latest_budget, setting) if latest_budget else None

        project_rows.append(

            {

                "project": project,

                "budget_count": len(project.budgets),

                "latest_budget": latest_budget,

                "latest_budget_totals": latest_budget_totals,

            }

        )



    return {

        "rows": rows,

        "project_rows": project_rows,

        "summary": {

            "count": len(rows),

            "pipeline_total": pipeline_total.quantize(Decimal("0.01")),

            "accepted_total": accepted_total.quantize(Decimal("0.01")),

            "snapshot_total": snapshot_total,

            "status_counts": status_counts,

        },

    }

def budget_detail_context(db: Session, budget: models.Budget) -> dict[str, object]:

    setting = get_settings_row(db)

    totals = calculate_budget_totals(budget, setting)

    snapshots = _sorted_snapshots(budget)

    latest_snapshot = snapshots[-1] if snapshots else None

    chapter_rows: list[dict[str, object]] = []

    total_items = 0

    empty_chapters: list[str] = []

    for row in totals["chapters"]:

        chapter = row["chapter"]

        chapter_totals = row["totals"]

        line_count = _chapter_line_count(chapter)

        total_items += line_count

        section_counts = _chapter_section_counts(chapter)

        empty_categories = [key for key, count in section_counts.items() if count == 0]

        if line_count == 0:

            empty_chapters.append(chapter.name)

        chapter_rows.append(

            {

                "chapter": chapter,

                "totals": chapter_totals,

                "line_count": line_count,

                "markup_amount": decimalize(chapter_totals["markup_total"]),

                "markup_pct": decimalize(chapter_totals["markup_pct"]),

                "share_pct": _pct(decimalize(chapter_totals["total_final"]), decimalize(totals["grand_total"])),

                "next_cost_category": empty_categories[0] if empty_categories else "materials",

                "action_label": "Cargar costos" if line_count == 0 else "Abrir costos",

                "empty_categories": [BUDGET_CATEGORY_LABELS[key] for key in empty_categories],

            }

        )



    composition_rows = _budget_composition_rows(totals["category_totals"], decimalize(totals["grand_base"]))

    readiness_checks = [

        {

            "label": "Estructura por capitulos",

            "done": bool(chapter_rows),

            "detail": "Cada presupuesto debe quedar separado en capitulos que luego puedan importarse o automatizarse.",

        },

        {

            "label": "Costo tecnico base",

            "done": decimalize(totals["grand_base"]) > ZERO,

            "detail": "Materiales, HH, servicios y otros costos deben generar un total base visible.",

        },

        {

            "label": "Margen comercial",

            "done": decimalize(totals["grand_markup"]) > ZERO,

            "detail": "Overhead, utilidad o contingencia deben diferenciar costo tecnico y valor final.",

        },

        {

            "label": "Salida exportable",

            "done": bool(chapter_rows) and decimalize(totals["grand_total"]) > ZERO,

            "detail": "Con estructura y total final claros, el presupuesto ya se puede compartir por PDF/XLSX.",

        },

    ]

    next_steps: list[str] = []

    if not chapter_rows:

        next_steps.append("Agrega el primer capitulo para convertir el alcance comercial en una estructura cotizable y futura candidata a importacion.")

    if empty_chapters:

        next_steps.append(f"Completa costos en los capitulos vacios: {', '.join(empty_chapters[:3])}{'...' if len(empty_chapters) > 3 else ''}.")

    if decimalize(totals["grand_base"]) <= ZERO:

        next_steps.append("Todavia no hay costo tecnico base; carga materiales, HH o servicios antes de tomar decisiones comerciales.")

    if decimalize(totals["grand_markup"]) <= ZERO:

        next_steps.append("Revisa overhead, utilidad o contingencia para expresar el valor final del presupuesto, no solo el costo base.")

    if budget.status == "draft" and chapter_rows and decimalize(totals["grand_total"]) > ZERO:

        next_steps.append("El presupuesto ya tiene base suficiente para revision comercial y eventual envio al cliente.")

    elif budget.status == "sent":

        next_steps.append("Haz seguimiento comercial y registra el resultado en accepted o archived para cerrar el ciclo de cotizacion.")

    elif budget.status == "accepted":

        next_steps.append("Usa el proyecto para bajar este presupuesto a tareas, compras y control de ejecucion.")

    elif budget.status == "archived":

        next_steps.append("Mantelo como referencia historica y duplica este presupuesto solo si necesitas partir desde una base conocida.")

    if not snapshots:

        next_steps.append("Aun no hay snapshots registrados para este presupuesto.")

    snapshot_rows: list[dict[str, object]] = []

    previous_total = None

    for snapshot in snapshots:

        snapshot_total = decimalize(snapshot.snapshot_json.get("grand_total"))

        snapshot_rows.append(

            {

                "snapshot": snapshot,

                "total": snapshot_total.quantize(Decimal("0.01")),

                "base_total": decimalize(snapshot.snapshot_json.get("grand_base")).quantize(Decimal("0.01")),

                "status": snapshot.snapshot_json.get("status") or budget.status,

                "chapter_count": len(snapshot.snapshot_json.get("chapters") or []),

                "delta": (snapshot_total - previous_total).quantize(Decimal("0.01")) if previous_total is not None else None,

            }

        )

        previous_total = snapshot_total

    related_budget_rows: list[dict[str, object]] = []

    related_budgets = (

        budget_query(db)

        .filter(models.Budget.project_id == budget.project_id, models.Budget.id != budget.id)

        .order_by(models.Budget.created_at.desc())

        .limit(5)

        .all()

    )

    for sibling in related_budgets:

        sibling_totals = calculate_budget_totals(sibling, setting)

        related_budget_rows.append(

            {

                "budget": sibling,

                "totals": sibling_totals,

                "chapter_count": len([chapter for chapter in sibling.chapters if not chapter.is_deleted]),

            }

        )



    return {

        "totals": totals,

        "chapter_rows": chapter_rows,

        "latest_snapshot": latest_snapshot,

        "snapshot_rows": list(reversed(snapshot_rows[-5:])),

        "related_budget_rows": related_budget_rows,

        "category_totals": totals["category_totals"],

        "composition_rows": composition_rows,

        "readiness_checks": readiness_checks,

        "summary": {

            "chapter_count": len(chapter_rows),

            "item_count": total_items,

            "snapshot_count": len(snapshots),

            "budget_count_in_project": len(related_budget_rows) + 1,

            "currency": setting.currency_default,

        },

        "next_steps": next_steps,

    }

def chapter_detail_context(db: Session, chapter: models.BudgetChapter) -> dict[str, object]:

    setting = get_settings_row(db)

    base_rate = setting.hh_base_rate

    project_rate = chapter.budget.project.hh_rate

    totals = calculate_chapter_totals(chapter, project_rate, base_rate)

    budget_totals = calculate_budget_totals(chapter.budget, setting)

    section_specs = [

        ("materials", "Materiales", chapter.materials),

        ("labor", "Mano de obra", chapter.labor_items),

        ("services", "Servicios", chapter.services),

        ("subcontracts", "Subcontratos", chapter.subcontracts),

        ("logistics", "Logistica", chapter.logistics_items),

        ("other", "Otros costos", chapter.other_costs),

    ]

    sections: list[dict[str, object]] = []

    section_nav: list[dict[str, object]] = []

    empty_sections: list[str] = []

    for key, label, items in section_specs:

        section_rows = []

        subtotal = decimalize(totals[f"{key}_total"])

        for item in items:

            detail = ""

            if key == "materials":

                detail = f"{item.qty} {item.unit} x {item.unit_cost}"

            elif key == "labor":

                rate = decimalize(item.hh_rate) if item.hh_rate else decimalize(project_rate) if project_rate else decimalize(base_rate)

                rate_source = "tarifa propia" if item.hh_rate else "tarifa del proyecto" if project_rate else "tarifa base"

                detail = f"{item.hours} HH x factor {item.factor} x tarifa {rate} ({rate_source})"

            elif key == "services":

                detail = f"{item.qty} {item.unit} x {item.unit_cost}"

            else:

                detail = f"Monto {item.amount}"

            section_rows.append(

                {

                    "item": item,

                    "detail": detail,

                    "total": _chapter_item_total(key, item, project_rate, base_rate).quantize(Decimal("0.01")),

                }

            )

        if not section_rows:

            empty_sections.append(label)

        sections.append(

            {

                "key": key,

                "label": label,

                "items": section_rows,

                "subtotal": subtotal.quantize(Decimal("0.01")),

                "count": len(section_rows),

                "share_pct": _pct(subtotal, decimalize(totals["total_base"])),

                "empty_hint": f"Sin items de {label.lower()} todavia.",

            }

        )

        section_nav.append({"key": key, "label": label, "count": len(section_rows)})



    margin_rows = [

        {

            "label": "Overhead",

            "pct": decimalize(chapter.overhead_pct),

            "amount": decimalize(totals["overhead_amount"]),

        },

        {

            "label": "Utilidad",

            "pct": decimalize(chapter.profit_pct),

            "amount": decimalize(totals["profit_amount"]),

        },

        {

            "label": "Contingencia",

            "pct": decimalize(chapter.contingency_pct),

            "amount": decimalize(totals["contingency_amount"]),

        },

    ]

    next_actions: list[str] = []

    if _chapter_line_count(chapter) == 0:

        next_actions.append("Carga materiales, HH o servicios para construir el costo tecnico del capitulo.")

    if empty_sections and _chapter_line_count(chapter) > 0:

        next_actions.append(f"Si aplica, completa tambien estas categorias: {', '.join(empty_sections)}.")

    if decimalize(totals["markup_total"]) <= ZERO:

        next_actions.append("Revisa overhead, utilidad o contingencia para separar costo base y valor final.")

    if decimalize(totals["total_final"]) > ZERO and chapter.budget.status == "draft":

        next_actions.append("Este capitulo ya aporta base suficiente para la revision comercial del presupuesto.")

    ordered_chapters = [item for item in chapter.budget.chapters if not item.is_deleted]

    previous_chapter = None

    next_chapter = None

    for index, current in enumerate(ordered_chapters):

        if current.id == chapter.id:

            previous_chapter = ordered_chapters[index - 1] if index > 0 else None

            next_chapter = ordered_chapters[index + 1] if index + 1 < len(ordered_chapters) else None

            break



    return {

        "totals": totals,

        "sections": sections,

        "section_nav": section_nav,

        "margin_rows": margin_rows,

        "next_actions": next_actions,

        "previous_chapter": previous_chapter,

        "next_chapter": next_chapter,

        "summary": {

            "line_count": _chapter_line_count(chapter),

            "crew_size": chapter.crew_size,

            "duration_days": chapter.duration_days,

            "currency": setting.currency_default,

            "share_of_budget_pct": _pct(decimalize(totals["total_final"]), decimalize(budget_totals["grand_total"])),

            "section_count": sum(1 for section in sections if section["count"]),

        },

    }

def budget_item_form_context(db: Session, chapter: models.BudgetChapter | None, category: str, item: object | None = None) -> dict[str, object]:

    helper = {

        "materials": {

            "formula": "cantidad x costo unitario",

            "tips": [

                "Usa el catalogo de materiales si ya existe para mantener nombres y costos de referencia.",

                "Describe formato, espesor o especificacion cuando el nombre del material no alcance.",

            ],

        },

        "labor": {

            "formula": "horas x factor x tarifa HH",

            "tips": [

                "Deja HH rate vacio si quieres heredar la tarifa del proyecto o la tarifa base del sistema.",

                "Usa factor para reflejar complejidad, turnos o condiciones especiales del trabajo.",

            ],

        },

        "services": {

            "formula": "cantidad x costo unitario",

            "tips": [

                "Separa servicios distintos cuando cambie proveedor, unidad de cobro o alcance.",

                "Usa notas para dejar condiciones comerciales relevantes del servicio.",

            ],

        },

        "subcontracts": {

            "formula": "monto directo",

            "tips": [

                "Registra aqui trabajos externos cerrados por monto global.",

                "Si luego se necesita detalle operativo, podra abrirse en una fase posterior sin cambiar el capitulo.",

            ],

        },

        "logistics": {

            "formula": "monto directo",

            "tips": [

                "Incluye fletes, movilizacion, gruas u otros costos logisticos del capitulo.",

                "Usa descripciones que permitan luego importacion o agrupacion automatica.",

            ],

        },

        "other": {

            "formula": "monto directo",

            "tips": [

                "Reserva esta categoria para costos reales que no calcen mejor en otra familia.",

                "Si aparecen muchos items aqui, conviene revisar si la estructura del capitulo necesita ordenarse mejor.",

            ],

        },

    }.get(category, {"formula": "monto", "tips": []})

    if chapter is None:

        return {

            "helper": helper,

            "chapter_snapshot": None,

            "item_current_total": None,

            "return_href": "/budgets",

        }

    setting = get_settings_row(db)

    project_rate = chapter.budget.project.hh_rate

    totals = calculate_chapter_totals(chapter, project_rate, setting.hh_base_rate)

    section_counts = _chapter_section_counts(chapter)

    item_total = None

    if item is not None:

        item_total = _chapter_item_total(category, item, project_rate, setting.hh_base_rate).quantize(Decimal("0.01"))

    return {

        "helper": helper,

        "chapter_snapshot": {

            "category_total": decimalize(totals.get(f"{category}_total")).quantize(Decimal("0.01")),

            "category_count": section_counts.get(category, 0),

            "total_base": decimalize(totals["total_base"]).quantize(Decimal("0.01")),

            "markup_total": decimalize(totals["markup_total"]).quantize(Decimal("0.01")),

            "total_final": decimalize(totals["total_final"]).quantize(Decimal("0.01")),

            "project_rate": decimalize(project_rate).quantize(Decimal("0.01")) if project_rate else None,

            "base_rate": decimalize(setting.hh_base_rate).quantize(Decimal("0.01")),

        },

        "item_current_total": item_total,

        "return_href": f"/chapters/{chapter.id}#section-{category}",

    }

__all__ = [
    "list_clients",
    "create_client",
    "update_client",
    "toggle_client",
    "list_projects",
    "create_project",
    "update_project",
    "archive_project",
    "budget_query",
    "list_budgets",
    "get_budget",
    "create_budget",
    "update_budget",
    "create_budget_chapter",
    "update_budget_chapter",
    "delete_budget_chapter",
    "BUDGET_CATEGORY_LABELS",
    "get_budget_item_model",
    "create_budget_item",
    "update_budget_item",
    "delete_budget_item",
    "calculate_chapter_totals",
    "calculate_budget_totals",
    "serialize_budget",
    "create_budget_snapshot",
    "duplicate_budget",
    "budgets_index_context",
    "budget_detail_context",
    "chapter_detail_context",
    "budget_item_form_context",
]
