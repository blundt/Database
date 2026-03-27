from __future__ import annotations

from datetime import date, datetime, timezone
from decimal import Decimal

from sqlalchemy import (
    JSON,
    Boolean,
    Date,
    DateTime,
    ForeignKey,
    Column,
    Integer,
    Numeric,
    String,
    Table,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


class Base(DeclarativeBase):
    pass


class Role(Base):
    __tablename__ = "roles"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(100), unique=True, nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)

    users: Mapped[list[User]] = relationship(back_populates="role")
    role_permissions: Mapped[list[RolePermission]] = relationship(
        back_populates="role",
        cascade="all, delete-orphan",
    )


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    username: Mapped[str] = mapped_column(String(100), unique=True, nullable=False)
    email: Mapped[str] = mapped_column(String(255), unique=True, nullable=False)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    role_id: Mapped[int] = mapped_column(ForeignKey("roles.id"), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    must_change_password: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    kiosk_pin_hash: Mapped[str | None] = mapped_column(String(255))
    kiosk_enabled: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)

    role: Mapped[Role] = relationship(back_populates="users")
    audit_logs: Mapped[list[AuditLog]] = relationship(back_populates="user")

    @property
    def permission_keys(self) -> set[str]:
        if self.role is None:
            return set()
        return {
            role_permission.permission.key
            for role_permission in self.role.role_permissions
            if role_permission.permission is not None
        }


class Permission(Base):
    __tablename__ = "permissions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    key: Mapped[str] = mapped_column(String(120), unique=True, nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)

    role_permissions: Mapped[list[RolePermission]] = relationship(back_populates="permission")


class RolePermission(Base):
    __tablename__ = "role_permissions"
    __table_args__ = (UniqueConstraint("role_id", "permission_id", name="uq_role_permission"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    role_id: Mapped[int] = mapped_column(ForeignKey("roles.id"), nullable=False)
    permission_id: Mapped[int] = mapped_column(ForeignKey("permissions.id"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)

    role: Mapped[Role] = relationship(back_populates="role_permissions")
    permission: Mapped[Permission] = relationship(back_populates="role_permissions")


class AuditLog(Base):
    __tablename__ = "audit_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    action: Mapped[str] = mapped_column(String(60), nullable=False)
    entity: Mapped[str] = mapped_column(String(120), nullable=False)
    entity_id: Mapped[int | None] = mapped_column(Integer)
    ip: Mapped[str | None] = mapped_column(String(100))
    user_agent: Mapped[str | None] = mapped_column(String(255))
    detail: Mapped[str | None] = mapped_column(Text)

    user: Mapped[User | None] = relationship(back_populates="audit_logs")


class Settings(Base):
    __tablename__ = "settings"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    hh_base_rate: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=Decimal("0.00"), nullable=False)
    currency_default: Mapped[str] = mapped_column(String(10), default="CLP", nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False)

class Client(Base):
    __tablename__ = "clients"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    rut: Mapped[str | None] = mapped_column(String(50))
    contact_name: Mapped[str | None] = mapped_column(String(255))
    email: Mapped[str | None] = mapped_column(String(255))
    phone: Mapped[str | None] = mapped_column(String(100))
    notes: Mapped[str | None] = mapped_column(Text)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)

    projects: Mapped[list[Project]] = relationship(back_populates="client")


class Project(Base):
    __tablename__ = "projects"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    client_id: Mapped[int] = mapped_column(ForeignKey("clients.id"), nullable=False)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    notes: Mapped[str | None] = mapped_column(Text)
    hh_rate: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)

    client: Mapped[Client] = relationship(back_populates="projects")
    budgets: Mapped[list[Budget]] = relationship(back_populates="project")
    tasks: Mapped[list[ProjectTask]] = relationship(back_populates="project")
    docs_files: Mapped[list[DocsFile]] = relationship(back_populates="project")


class Budget(Base):
    __tablename__ = "budgets"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id"), nullable=False)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    status: Mapped[str] = mapped_column(String(30), default="draft", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)

    project: Mapped[Project] = relationship(back_populates="budgets")
    snapshots: Mapped[list[BudgetSnapshot]] = relationship(
        back_populates="budget",
        cascade="all, delete-orphan",
    )
    chapters: Mapped[list[BudgetChapter]] = relationship(
        back_populates="budget",
        cascade="all, delete-orphan",
        order_by="BudgetChapter.order_no",
    )


class BudgetSnapshot(Base):
    __tablename__ = "budget_snapshots"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    budget_id: Mapped[int] = mapped_column(ForeignKey("budgets.id"), nullable=False)
    snapshot_json: Mapped[dict] = mapped_column(JSON, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)

    budget: Mapped[Budget] = relationship(back_populates="snapshots")


class BudgetChapter(Base):
    __tablename__ = "budget_chapters"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    budget_id: Mapped[int] = mapped_column(ForeignKey("budgets.id"), nullable=False)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    order_no: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    duration_days: Mapped[int | None] = mapped_column(Integer)
    crew_size: Mapped[int | None] = mapped_column(Integer)
    notes: Mapped[str | None] = mapped_column(Text)
    overhead_pct: Mapped[Decimal] = mapped_column(Numeric(5, 2), default=Decimal("0.00"), nullable=False)
    profit_pct: Mapped[Decimal] = mapped_column(Numeric(5, 2), default=Decimal("0.00"), nullable=False)
    contingency_pct: Mapped[Decimal] = mapped_column(Numeric(5, 2), default=Decimal("0.00"), nullable=False)
    is_deleted: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)

    budget: Mapped[Budget] = relationship(back_populates="chapters")
    materials: Mapped[list[ChapterMaterial]] = relationship(back_populates="chapter", cascade="all, delete-orphan")
    labor_items: Mapped[list[ChapterLabor]] = relationship(back_populates="chapter", cascade="all, delete-orphan")
    services: Mapped[list[ChapterService]] = relationship(back_populates="chapter", cascade="all, delete-orphan")
    subcontracts: Mapped[list[ChapterSubcontract]] = relationship(back_populates="chapter", cascade="all, delete-orphan")
    logistics_items: Mapped[list[ChapterLogistics]] = relationship(back_populates="chapter", cascade="all, delete-orphan")
    other_costs: Mapped[list[ChapterOtherCost]] = relationship(back_populates="chapter", cascade="all, delete-orphan")


class Material(Base):
    __tablename__ = "materials"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    unit: Mapped[str] = mapped_column(String(50), nullable=False)
    unit_cost: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=Decimal("0.00"), nullable=False)
    notes: Mapped[str | None] = mapped_column(Text)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    is_stock_item: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    min_stock: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=Decimal("0.00"), nullable=False)
    reorder_point: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=Decimal("0.00"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False)

    chapter_materials: Mapped[list[ChapterMaterial]] = relationship(back_populates="material")
    inventory_movements: Mapped[list[InventoryMovement]] = relationship(
        back_populates="material",
        cascade="all, delete-orphan",
        order_by="InventoryMovement.occurred_at.desc(), InventoryMovement.id.desc()",
    )


class InventoryMovement(Base):
    __tablename__ = "inventory_movements"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    material_id: Mapped[int] = mapped_column(ForeignKey("materials.id"), nullable=False)
    project_id: Mapped[int | None] = mapped_column(ForeignKey("projects.id"))
    movement_type: Mapped[str] = mapped_column(String(40), nullable=False)
    qty: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=Decimal("0.00"), nullable=False)
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
    reference_note: Mapped[str | None] = mapped_column(Text)
    created_by_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)

    material: Mapped[Material] = relationship(back_populates="inventory_movements")
    project: Mapped[Project | None] = relationship(foreign_keys=[project_id])
    created_by_user: Mapped[User | None] = relationship(foreign_keys=[created_by_user_id])


class ChapterMaterial(Base):
    __tablename__ = "chapter_materials"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    chapter_id: Mapped[int] = mapped_column(ForeignKey("budget_chapters.id"), nullable=False)
    material_id: Mapped[int | None] = mapped_column(ForeignKey("materials.id"))
    description: Mapped[str] = mapped_column(String(255), nullable=False)
    unit: Mapped[str] = mapped_column(String(50), nullable=False)
    qty: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=Decimal("0.00"), nullable=False)
    unit_cost: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=Decimal("0.00"), nullable=False)
    notes: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)

    chapter: Mapped[BudgetChapter] = relationship(back_populates="materials")
    material: Mapped[Material | None] = relationship(back_populates="chapter_materials")


class ChapterLabor(Base):
    __tablename__ = "chapter_labor"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    chapter_id: Mapped[int] = mapped_column(ForeignKey("budget_chapters.id"), nullable=False)
    description: Mapped[str] = mapped_column(String(255), nullable=False)
    hours: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=Decimal("0.00"), nullable=False)
    hh_rate: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    factor: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=Decimal("1.00"), nullable=False)
    notes: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)

    chapter: Mapped[BudgetChapter] = relationship(back_populates="labor_items")


class ChapterService(Base):
    __tablename__ = "chapter_services"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    chapter_id: Mapped[int] = mapped_column(ForeignKey("budget_chapters.id"), nullable=False)
    description: Mapped[str] = mapped_column(String(255), nullable=False)
    unit: Mapped[str] = mapped_column(String(50), nullable=False)
    qty: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=Decimal("0.00"), nullable=False)
    unit_cost: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=Decimal("0.00"), nullable=False)
    notes: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)

    chapter: Mapped[BudgetChapter] = relationship(back_populates="services")


class ChapterSubcontract(Base):
    __tablename__ = "chapter_subcontracts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    chapter_id: Mapped[int] = mapped_column(ForeignKey("budget_chapters.id"), nullable=False)
    description: Mapped[str] = mapped_column(String(255), nullable=False)
    amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=Decimal("0.00"), nullable=False)
    notes: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)

    chapter: Mapped[BudgetChapter] = relationship(back_populates="subcontracts")


class ChapterLogistics(Base):
    __tablename__ = "chapter_logistics"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    chapter_id: Mapped[int] = mapped_column(ForeignKey("budget_chapters.id"), nullable=False)
    description: Mapped[str] = mapped_column(String(255), nullable=False)
    amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=Decimal("0.00"), nullable=False)
    notes: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)

    chapter: Mapped[BudgetChapter] = relationship(back_populates="logistics_items")


class ChapterOtherCost(Base):
    __tablename__ = "chapter_other_costs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    chapter_id: Mapped[int] = mapped_column(ForeignKey("budget_chapters.id"), nullable=False)
    description: Mapped[str] = mapped_column(String(255), nullable=False)
    amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=Decimal("0.00"), nullable=False)
    notes: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)

    chapter: Mapped[BudgetChapter] = relationship(back_populates="other_costs")

project_task_operatives = Table(
    "project_task_operatives",
    Base.metadata,
    Column("project_task_id", ForeignKey("project_tasks.id"), primary_key=True),
    Column("user_id", ForeignKey("users.id"), primary_key=True),
    UniqueConstraint("project_task_id", "user_id", name="uq_project_task_operatives"),
)


class TaskTemplate(Base):
    __tablename__ = "task_templates"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    default_unit: Mapped[str | None] = mapped_column(String(50))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False)

    project_tasks: Mapped[list[ProjectTask]] = relationship(back_populates="task_template")


class ProjectTask(Base):
    __tablename__ = "project_tasks"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id"), nullable=False)
    task_template_id: Mapped[int | None] = mapped_column(ForeignKey("task_templates.id"))
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    planned_hours: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    start_date: Mapped[date | None] = mapped_column(Date)
    end_date: Mapped[date | None] = mapped_column(Date)
    due_date: Mapped[date | None] = mapped_column(Date)
    created_by_user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    assigned_to_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    budget_chapter_id: Mapped[int | None] = mapped_column(ForeignKey("budget_chapters.id"))
    status: Mapped[str] = mapped_column(String(30), default="open", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False)

    project: Mapped[Project] = relationship(back_populates="tasks", foreign_keys=[project_id])
    task_template: Mapped[TaskTemplate | None] = relationship(back_populates="project_tasks")
    created_by_user: Mapped[User] = relationship(foreign_keys=[created_by_user_id])
    assigned_to_user: Mapped[User | None] = relationship(foreign_keys=[assigned_to_user_id])
    operative_users: Mapped[list[User]] = relationship(secondary=project_task_operatives)
    budget_chapter: Mapped[BudgetChapter | None] = relationship(foreign_keys=[budget_chapter_id])
    subtasks: Mapped[list[ProjectSubtask]] = relationship(
        back_populates="project_task",
        cascade="all, delete-orphan",
        order_by="ProjectSubtask.sequence_order, ProjectSubtask.id",
    )
    time_entries: Mapped[list[TimeEntry]] = relationship(back_populates="project_task")
    operational_comments: Mapped[list[ProductionOperationalComment]] = relationship(back_populates="project_task", cascade="all, delete-orphan")


class ProjectSubtask(Base):
    __tablename__ = "project_subtasks"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    project_task_id: Mapped[int] = mapped_column(ForeignKey("project_tasks.id"), nullable=False)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    sequence_order: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    status: Mapped[str] = mapped_column(String(30), default="planned", nullable=False)
    planned_hours: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    area_or_zone: Mapped[str | None] = mapped_column(String(255))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False)

    project_task: Mapped[ProjectTask] = relationship(back_populates="subtasks")
    work_plan_entries: Mapped[list[WorkPlanEntry]] = relationship(back_populates="project_subtask")


class TimeEntry(Base):
    __tablename__ = "time_entries"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id"), nullable=False)
    project_task_id: Mapped[int | None] = mapped_column(ForeignKey("project_tasks.id"))
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    date: Mapped[date] = mapped_column(Date, nullable=False)
    hours: Mapped[Decimal] = mapped_column(Numeric(10, 2), default=Decimal("0.00"), nullable=False)
    notes: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(30), default="draft", nullable=False)
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    rejected_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    approved_by_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    rejected_by_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    decision_note: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False)

    project: Mapped[Project] = relationship(foreign_keys=[project_id])
    project_task: Mapped[ProjectTask | None] = relationship(back_populates="time_entries")
    user: Mapped[User] = relationship(foreign_keys=[user_id])
    approved_by_user: Mapped[User | None] = relationship(foreign_keys=[approved_by_user_id])
    rejected_by_user: Mapped[User | None] = relationship(foreign_keys=[rejected_by_user_id])


class WorkPlanEntry(Base):
    __tablename__ = "work_plan_entries"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id"), nullable=False)
    project_task_id: Mapped[int | None] = mapped_column(ForeignKey("project_tasks.id"))
    project_subtask_id: Mapped[int | None] = mapped_column(ForeignKey("project_subtasks.id"))
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    date: Mapped[date] = mapped_column(Date, nullable=False)
    planned_hours: Mapped[Decimal] = mapped_column(Numeric(10, 2), default=Decimal("0.00"), nullable=False)
    notes: Mapped[str | None] = mapped_column(Text)
    created_by_user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False)

    project: Mapped[Project] = relationship(foreign_keys=[project_id])
    project_task: Mapped[ProjectTask | None] = relationship(foreign_keys=[project_task_id])
    project_subtask: Mapped[ProjectSubtask | None] = relationship(back_populates="work_plan_entries", foreign_keys=[project_subtask_id])
    user: Mapped[User | None] = relationship(foreign_keys=[user_id])
    created_by_user: Mapped[User] = relationship(foreign_keys=[created_by_user_id])
    operational_subtasks: Mapped[list[WorkPlanEntrySubtask]] = relationship(
        back_populates="work_plan_entry",
        cascade="all, delete-orphan",
        order_by="WorkPlanEntrySubtask.sequence_order, WorkPlanEntrySubtask.id",
    )


class WorkPlanEntrySubtask(Base):
    __tablename__ = "work_plan_entry_subtasks"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    work_plan_entry_id: Mapped[int] = mapped_column(ForeignKey("work_plan_entries.id"), nullable=False)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    category: Mapped[str] = mapped_column(String(80), nullable=False)
    planned_hours: Mapped[Decimal] = mapped_column(Numeric(10, 2), default=Decimal("0.00"), nullable=False)
    notes: Mapped[str | None] = mapped_column(Text)
    sequence_order: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False)

    work_plan_entry: Mapped[WorkPlanEntry] = relationship(back_populates="operational_subtasks")


class ProductionOperationalComment(Base):
    __tablename__ = "production_operational_comments"
    __table_args__ = (
        UniqueConstraint("project_task_id", "user_id", "work_date", name="uq_production_operational_comment_scope"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    project_task_id: Mapped[int] = mapped_column(ForeignKey("project_tasks.id"), nullable=False)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    work_date: Mapped[date] = mapped_column(Date, nullable=False)
    comment: Mapped[str] = mapped_column(Text, nullable=False)
    requires_review: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_by_user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False)

    project_task: Mapped[ProjectTask] = relationship(back_populates="operational_comments", foreign_keys=[project_task_id])
    user: Mapped[User] = relationship(foreign_keys=[user_id])
    created_by_user: Mapped[User] = relationship(foreign_keys=[created_by_user_id])


class ProductionWeekPlan(Base):
    __tablename__ = "production_week_plans"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id"), nullable=False)
    week_start: Mapped[date] = mapped_column(Date, nullable=False)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    project_task_id: Mapped[int | None] = mapped_column(ForeignKey("project_tasks.id"))
    day_date: Mapped[date] = mapped_column(Date, nullable=False)
    planned_hours: Mapped[Decimal] = mapped_column(Numeric(10, 2), default=Decimal("0.00"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False)

    project: Mapped[Project] = relationship(foreign_keys=[project_id])
    user: Mapped[User | None] = relationship(foreign_keys=[user_id])
    project_task: Mapped[ProjectTask | None] = relationship(foreign_keys=[project_task_id])


class ProductionWeekClosure(Base):
    __tablename__ = "production_week_closures"
    __table_args__ = (UniqueConstraint("project_id", "week_start", name="uq_project_week_closure"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id"), nullable=False)
    week_start: Mapped[date] = mapped_column(Date, nullable=False)
    week_end: Mapped[date] = mapped_column(Date, nullable=False)
    closed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
    closed_by_user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    note: Mapped[str | None] = mapped_column(Text)
    reopened_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    reopened_by_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    reopened_note: Mapped[str | None] = mapped_column(Text)

    project: Mapped[Project] = relationship(foreign_keys=[project_id])
    closed_by_user: Mapped[User] = relationship(foreign_keys=[closed_by_user_id])
    reopened_by_user: Mapped[User | None] = relationship(foreign_keys=[reopened_by_user_id])


class ProductionWeekDeviationCause(Base):
    __tablename__ = "production_week_deviation_causes"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id"), nullable=False)
    week_start: Mapped[date] = mapped_column(Date, nullable=False)
    cause_code: Mapped[str] = mapped_column(String(50), nullable=False)
    note: Mapped[str | None] = mapped_column(Text)
    plan_hours: Mapped[Decimal] = mapped_column(Numeric(10, 2), default=Decimal("0.00"), nullable=False)
    real_hours: Mapped[Decimal] = mapped_column(Numeric(10, 2), default=Decimal("0.00"), nullable=False)
    diff_hours: Mapped[Decimal] = mapped_column(Numeric(10, 2), default=Decimal("0.00"), nullable=False)
    percent: Mapped[Decimal] = mapped_column(Numeric(10, 2), default=Decimal("0.00"), nullable=False)
    hh_rate: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=Decimal("0.00"), nullable=False)
    plan_cost: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=Decimal("0.00"), nullable=False)
    real_cost: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=Decimal("0.00"), nullable=False)
    diff_cost: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=Decimal("0.00"), nullable=False)
    currency: Mapped[str] = mapped_column(String(10), default="CLP", nullable=False)
    created_by_user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False)

    project: Mapped[Project] = relationship(foreign_keys=[project_id])
    created_by_user: Mapped[User] = relationship(foreign_keys=[created_by_user_id])


class PurchaseRequest(Base):
    __tablename__ = "purchase_requests"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    project_id: Mapped[int | None] = mapped_column(ForeignKey("projects.id"))
    requested_by_user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    supplier_suggested: Mapped[str | None] = mapped_column(String(255))
    estimated_amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=Decimal("0.00"), nullable=False)
    currency: Mapped[str] = mapped_column(String(10), default="CLP", nullable=False)
    status: Mapped[str] = mapped_column(String(30), default="draft", nullable=False)
    approved_by_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    rejected_by_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    rejected_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    decision_note: Mapped[str | None] = mapped_column(Text)
    converted_finance_txn_id: Mapped[int | None] = mapped_column(ForeignKey("finance_transactions.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False)

    project: Mapped[Project | None] = relationship(foreign_keys=[project_id])
    requested_by_user: Mapped[User] = relationship(foreign_keys=[requested_by_user_id])
    approved_by_user: Mapped[User | None] = relationship(foreign_keys=[approved_by_user_id])
    rejected_by_user: Mapped[User | None] = relationship(foreign_keys=[rejected_by_user_id])
    items: Mapped[list[PurchaseRequestItem]] = relationship(back_populates="purchase_request", cascade="all, delete-orphan")


class PurchaseRequestItem(Base):
    __tablename__ = "purchase_request_items"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    pr_id: Mapped[int] = mapped_column(ForeignKey("purchase_requests.id"), nullable=False)
    material_id: Mapped[int | None] = mapped_column(ForeignKey("materials.id"))
    item_name: Mapped[str] = mapped_column(String(255), nullable=False)
    qty: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=Decimal("0.00"), nullable=False)
    unit: Mapped[str] = mapped_column(String(50), nullable=False)
    unit_price: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=Decimal("0.00"), nullable=False)
    note: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)

    purchase_request: Mapped[PurchaseRequest] = relationship(back_populates="items")
    material: Mapped[Material | None] = relationship(foreign_keys=[material_id])
    receipts: Mapped[list[PurchaseReceipt]] = relationship(
        back_populates="purchase_request_item",
        cascade="all, delete-orphan",
        order_by="PurchaseReceipt.received_at.desc(), PurchaseReceipt.id.desc()",
    )


class PurchaseReceipt(Base):
    __tablename__ = "purchase_receipts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    purchase_request_item_id: Mapped[int] = mapped_column(ForeignKey("purchase_request_items.id"), nullable=False)
    inventory_movement_id: Mapped[int] = mapped_column(ForeignKey("inventory_movements.id"), nullable=False, unique=True)
    qty: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=Decimal("0.00"), nullable=False)
    note: Mapped[str | None] = mapped_column(Text)
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
    received_by_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)

    purchase_request_item: Mapped[PurchaseRequestItem] = relationship(back_populates="receipts")
    inventory_movement: Mapped[InventoryMovement] = relationship(foreign_keys=[inventory_movement_id])
    received_by_user: Mapped[User | None] = relationship(foreign_keys=[received_by_user_id])


class MaintenanceEquipment(Base):
    __tablename__ = "maintenance_equipment"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    code: Mapped[str | None] = mapped_column(String(80), unique=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    category: Mapped[str | None] = mapped_column(String(120))
    location: Mapped[str | None] = mapped_column(String(255))
    brand: Mapped[str | None] = mapped_column(String(120))
    model: Mapped[str | None] = mapped_column(String(120))
    serial_no: Mapped[str | None] = mapped_column(String(120))
    asset_type: Mapped[str] = mapped_column(String(30), default="equipment", nullable=False)
    maintenance_strategy: Mapped[str] = mapped_column(String(30), default="date", nullable=False)
    uses_hourmeter: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    current_hourmeter: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    notes: Mapped[str | None] = mapped_column(Text)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False)

    requests: Mapped[list["MaintenanceRequest"]] = relationship(
        back_populates="equipment",
        cascade="all, delete-orphan",
        order_by="MaintenanceRequest.reported_at.desc(), MaintenanceRequest.id.desc()",
    )
    events: Mapped[list["MaintenanceEvent"]] = relationship(
        back_populates="equipment",
        cascade="all, delete-orphan",
        order_by="MaintenanceEvent.occurred_at.desc(), MaintenanceEvent.id.desc()",
    )
    hourmeter_readings: Mapped[list["MaintenanceHourmeterReading"]] = relationship(
        back_populates="equipment",
        cascade="all, delete-orphan",
        order_by="MaintenanceHourmeterReading.recorded_at.desc(), MaintenanceHourmeterReading.id.desc()",
    )
    plans: Mapped[list["MaintenancePlan"]] = relationship(
        back_populates="equipment",
        cascade="all, delete-orphan",
        order_by="MaintenancePlan.created_at.desc(), MaintenancePlan.id.desc()",
    )


class MaintenanceRequest(Base):
    __tablename__ = "maintenance_requests"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    equipment_id: Mapped[int] = mapped_column(ForeignKey("maintenance_equipment.id"), nullable=False)
    created_by_user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    assigned_to_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    problem_description: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(30), default="open", nullable=False)
    service_mode: Mapped[str] = mapped_column(String(30), default="internal", nullable=False)
    priority: Mapped[str] = mapped_column(String(20), default="medium", nullable=False)
    target_date: Mapped[date | None] = mapped_column(Date)
    external_vendor_name: Mapped[str | None] = mapped_column(String(255))
    reported_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    resolution_summary: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False)

    equipment: Mapped[MaintenanceEquipment] = relationship(back_populates="requests")
    created_by_user: Mapped[User] = relationship(foreign_keys=[created_by_user_id])
    assigned_to_user: Mapped[User | None] = relationship(foreign_keys=[assigned_to_user_id])
    events: Mapped[list["MaintenanceEvent"]] = relationship(
        back_populates="request",
        cascade="all, delete-orphan",
        order_by="MaintenanceEvent.occurred_at.desc(), MaintenanceEvent.id.desc()",
    )


class MaintenanceEvent(Base):
    __tablename__ = "maintenance_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    equipment_id: Mapped[int] = mapped_column(ForeignKey("maintenance_equipment.id"), nullable=False)
    request_id: Mapped[int | None] = mapped_column(ForeignKey("maintenance_requests.id"))
    event_type: Mapped[str] = mapped_column(String(50), nullable=False)
    detail: Mapped[str] = mapped_column(Text, nullable=False)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)

    equipment: Mapped[MaintenanceEquipment] = relationship(back_populates="events")
    request: Mapped[MaintenanceRequest | None] = relationship(back_populates="events")
    user: Mapped[User | None] = relationship(foreign_keys=[user_id])


class MaintenanceHourmeterReading(Base):
    __tablename__ = "maintenance_hourmeter_readings"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    equipment_id: Mapped[int] = mapped_column(ForeignKey("maintenance_equipment.id"), nullable=False)
    reading_value: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    note: Mapped[str | None] = mapped_column(Text)
    recorded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)

    equipment: Mapped[MaintenanceEquipment] = relationship(back_populates="hourmeter_readings")
    user: Mapped[User | None] = relationship(foreign_keys=[user_id])


class MaintenancePlan(Base):
    __tablename__ = "maintenance_plans"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    equipment_id: Mapped[int] = mapped_column(ForeignKey("maintenance_equipment.id"), nullable=False)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    plan_type: Mapped[str] = mapped_column(String(30), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    interval_days: Mapped[int | None] = mapped_column(Integer)
    interval_hours: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    last_service_date: Mapped[date | None] = mapped_column(Date)
    last_service_hourmeter: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    next_due_date: Mapped[date | None] = mapped_column(Date)
    next_due_hourmeter: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    notes: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False)

    equipment: Mapped[MaintenanceEquipment] = relationship(back_populates="plans")


class FinanceCategory(Base):
    __tablename__ = "finance_categories"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(120), unique=True, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_by_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False)

    created_by_user: Mapped[User | None] = relationship(foreign_keys=[created_by_user_id])


class FinanceTransaction(Base):
    __tablename__ = "finance_transactions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    type: Mapped[str] = mapped_column(String(20), nullable=False)
    status: Mapped[str] = mapped_column(String(20), default="draft", nullable=False)
    date: Mapped[date] = mapped_column(Date, nullable=False)
    amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=Decimal("0.00"), nullable=False)
    currency: Mapped[str] = mapped_column(String(10), default="CLP", nullable=False)
    vendor_name: Mapped[str | None] = mapped_column(String(255))
    description: Mapped[str | None] = mapped_column(Text)
    category: Mapped[str | None] = mapped_column(String(120))
    payment_status: Mapped[str] = mapped_column(String(20), default="unpaid", nullable=False)
    paid_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    payment_reference: Mapped[str | None] = mapped_column(String(255))
    is_reconciled: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    reconciled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    project_id: Mapped[int | None] = mapped_column(ForeignKey("projects.id"))
    created_by_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False)

    project: Mapped[Project | None] = relationship(foreign_keys=[project_id])
    created_by_user: Mapped[User | None] = relationship(foreign_keys=[created_by_user_id])
    attachments: Mapped[list[FinanceAttachment]] = relationship(back_populates="transaction", cascade="all, delete-orphan")


class FinanceAttachment(Base):
    __tablename__ = "finance_attachments"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    txn_id: Mapped[int] = mapped_column(ForeignKey("finance_transactions.id"), nullable=False)
    original_filename: Mapped[str] = mapped_column(String(255), nullable=False)
    storage_filename: Mapped[str] = mapped_column(String(255), nullable=False)
    content_type: Mapped[str] = mapped_column(String(100), nullable=False)
    size_bytes: Mapped[int] = mapped_column(Integer, nullable=False)
    uploaded_by_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    uploaded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)

    transaction: Mapped[FinanceTransaction] = relationship(back_populates="attachments")
    uploaded_by_user: Mapped[User | None] = relationship(foreign_keys=[uploaded_by_user_id])


class AttendanceEvent(Base):
    __tablename__ = "attendance_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    ts: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
    event_type: Mapped[str] = mapped_column(String(20), nullable=False)
    source: Mapped[str] = mapped_column(String(50), nullable=False)
    device_label: Mapped[str | None] = mapped_column(String(100))
    note: Mapped[str | None] = mapped_column(Text)
    is_voided: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    voided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    voided_by_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    void_reason: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)

    user: Mapped[User] = relationship(foreign_keys=[user_id])
    voided_by_user: Mapped[User | None] = relationship(foreign_keys=[voided_by_user_id])


class AttendanceKioskLog(Base):
    __tablename__ = "attendance_kiosk_log"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    ts: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    action: Mapped[str] = mapped_column(String(30), nullable=False)
    reason_code: Mapped[str | None] = mapped_column(String(50))
    details_json: Mapped[dict | None] = mapped_column(JSON)
    ip: Mapped[str | None] = mapped_column(String(100))
    user_agent: Mapped[str | None] = mapped_column(String(255))
    device_label: Mapped[str | None] = mapped_column(String(100))

    user: Mapped[User | None] = relationship(foreign_keys=[user_id])


class AttendanceMonthClosure(Base):
    __tablename__ = "attendance_month_closures"
    __table_args__ = (UniqueConstraint("year", "month", name="uq_attendance_year_month"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    year: Mapped[int] = mapped_column(Integer, nullable=False)
    month: Mapped[int] = mapped_column(Integer, nullable=False)
    is_locked: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    closed_by_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    notes: Mapped[str | None] = mapped_column(Text)

    closed_by_user: Mapped[User | None] = relationship(foreign_keys=[closed_by_user_id])


class DocsModel(Base):
    __tablename__ = "docs_models"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(255), unique=True, nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False)

    files: Mapped[list[DocsFile]] = relationship(back_populates="model", cascade="all, delete-orphan")


class DocsFile(Base):
    __tablename__ = "docs_files"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    project_id: Mapped[int | None] = mapped_column(ForeignKey("projects.id"))
    model_id: Mapped[int | None] = mapped_column(ForeignKey("docs_models.id"))
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    family: Mapped[str] = mapped_column(String(60), nullable=False)
    doc_type: Mapped[str] = mapped_column(String(80), nullable=False)
    status: Mapped[str] = mapped_column(String(30), nullable=False)
    file_format: Mapped[str] = mapped_column(String(10), nullable=False)
    usage: Mapped[str] = mapped_column(String(30), nullable=False)
    visible_in_workshop: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    original_filename: Mapped[str] = mapped_column(String(255), nullable=False)
    storage_filename: Mapped[str] = mapped_column(String(255), nullable=False)
    content_type: Mapped[str] = mapped_column(String(100), nullable=False)
    size_bytes: Mapped[int] = mapped_column(Integer, nullable=False)
    uploaded_by_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    project: Mapped[Project | None] = relationship(back_populates="docs_files", foreign_keys=[project_id])
    model: Mapped[DocsModel | None] = relationship(back_populates="files")
    uploaded_by_user: Mapped[User | None] = relationship(foreign_keys=[uploaded_by_user_id])


class Tool(Base):
    __tablename__ = "tools"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    key: Mapped[str] = mapped_column(String(120), unique=True, nullable=False)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    category: Mapped[str | None] = mapped_column(String(120))
    is_enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    required_permission_key: Mapped[str | None] = mapped_column(String(120))
    n8n_webhook_path: Mapped[str] = mapped_column(String(255), nullable=False)
    input_schema_json: Mapped[list | dict | None] = mapped_column(JSON)
    output_render_mode: Mapped[str] = mapped_column(String(30), default="json", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False)

    executions: Mapped[list[ToolExecution]] = relationship(back_populates="tool", cascade="all, delete-orphan")


class ToolExecution(Base):
    __tablename__ = "tool_executions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    tool_id: Mapped[int] = mapped_column(ForeignKey("tools.id"), nullable=False)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    status: Mapped[str] = mapped_column(String(30), default="pending", nullable=False)
    input_json: Mapped[dict | list | None] = mapped_column(JSON)
    output_json: Mapped[dict | list | None] = mapped_column(JSON)
    error_message: Mapped[str | None] = mapped_column(Text)
    duration_ms: Mapped[int | None] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)

    tool: Mapped[Tool] = relationship(back_populates="executions")
    user: Mapped[User | None] = relationship(foreign_keys=[user_id])



class AssistantConversation(Base):
    __tablename__ = "assistant_conversations"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    status: Mapped[str] = mapped_column(String(30), default="open", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False)

    user: Mapped[User] = relationship(foreign_keys=[user_id])
    messages: Mapped[list["AssistantMessage"]] = relationship(
        back_populates="conversation",
        cascade="all, delete-orphan",
        order_by="AssistantMessage.created_at",
    )
    action_runs: Mapped[list["AssistantActionRun"]] = relationship(
        back_populates="conversation",
        cascade="all, delete-orphan",
        order_by="AssistantActionRun.created_at",
    )


class AssistantMessage(Base):
    __tablename__ = "assistant_messages"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    conversation_id: Mapped[int] = mapped_column(ForeignKey("assistant_conversations.id"), nullable=False)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    role: Mapped[str] = mapped_column(String(20), nullable=False)
    kind: Mapped[str] = mapped_column(String(30), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    meta_json: Mapped[dict | list | None] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)

    conversation: Mapped[AssistantConversation] = relationship(back_populates="messages")
    user: Mapped[User | None] = relationship(foreign_keys=[user_id])


class AssistantActionRun(Base):
    __tablename__ = "assistant_action_runs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    conversation_id: Mapped[int] = mapped_column(ForeignKey("assistant_conversations.id"), nullable=False)
    requested_by_user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    confirmed_by_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    action_key: Mapped[str] = mapped_column(String(120), nullable=False)
    action_mode: Mapped[str] = mapped_column(String(30), nullable=False)
    status: Mapped[str] = mapped_column(String(30), default="preview", nullable=False)
    input_json: Mapped[dict | list | None] = mapped_column(JSON)
    preview_json: Mapped[dict | list | None] = mapped_column(JSON)
    result_json: Mapped[dict | list | None] = mapped_column(JSON)
    target_entity: Mapped[str | None] = mapped_column(String(120))
    target_entity_id: Mapped[int | None] = mapped_column(Integer)
    error_message: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    executed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    conversation: Mapped[AssistantConversation] = relationship(back_populates="action_runs")
    requested_by_user: Mapped[User] = relationship(foreign_keys=[requested_by_user_id])
    confirmed_by_user: Mapped[User | None] = relationship(foreign_keys=[confirmed_by_user_id])

