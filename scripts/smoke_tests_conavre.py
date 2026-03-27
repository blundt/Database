#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from http.cookiejar import CookieJar
from pathlib import Path
from typing import Any, Callable, Iterable


VALID_MODULES = [
    "admin_shell",
    "budgets",
    "production",
    "purchases_finance",
    "inventory",
    "maintenance",
    "attendance",
    "docs_tools",
    "security",
]


@dataclass(slots=True)
class SmokeFailure(Exception):
    module: str
    step: str
    category: str
    message: str

    def __str__(self) -> str:
        return f"[{self.module}.{self.step}/{self.category}] {self.message}"


@dataclass(slots=True)
class HttpClient:
    base_url: str
    opener: urllib.request.OpenerDirector

    @classmethod
    def build(cls, base_url: str) -> "HttpClient":
        jar = CookieJar()
        opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))
        return cls(base_url=base_url.rstrip("/"), opener=opener)

    def request(
        self,
        path: str,
        data: dict[str, object] | bytes | None = None,
        headers: dict[str, str] | None = None,
        method: str | None = None,
    ) -> urllib.response.addinfourl:
        if isinstance(data, (bytes, bytearray)):
            payload = bytes(data)
        elif data is None:
            payload = None
        else:
            payload = urllib.parse.urlencode(data, doseq=True).encode("utf-8")
        request = urllib.request.Request(
            f"{self.base_url}{path}",
            data=payload,
            headers=headers or {},
            method=method,
        )
        return self.opener.open(request, timeout=60)

    def text(
        self,
        path: str,
        data: dict[str, object] | bytes | None = None,
        headers: dict[str, str] | None = None,
        method: str | None = None,
    ) -> tuple[str, urllib.response.addinfourl]:
        response = self.request(path, data=data, headers=headers, method=method)
        body = response.read().decode("utf-8", errors="replace")
        return body, response

    def expect_status(self, path: str, status_code: int) -> None:
        try:
            self.request(path)
        except urllib.error.HTTPError as exc:
            ok(exc.code == status_code, f"Expected HTTP {status_code} for {path}, got {exc.code}")
        else:
            raise AssertionError(f"Expected HTTP {status_code} for {path}, got 200")


@dataclass(slots=True)
class SmokeContext:
    base_url: str
    username: str
    password: str
    report_path: Path | None
    selected_modules: list[str]
    summary: dict[str, str] = field(default_factory=dict)
    completed_modules: list[str] = field(default_factory=list)
    module_results: dict[str, dict[str, object]] = field(default_factory=dict)
    fixtures: dict[str, Any] = field(default_factory=dict)
    started_at: float = field(default_factory=time.perf_counter)
    started_at_iso: str = field(default_factory=lambda: datetime.now().isoformat(timespec="seconds"))

    def write_report(self, status: str, failure: SmokeFailure | None = None) -> None:
        if self.report_path is None:
            return
        payload: dict[str, object] = {
            "status": status,
            "started_at": self.started_at_iso,
            "finished_at": datetime.now().isoformat(timespec="seconds"),
            "duration_seconds": round(time.perf_counter() - self.started_at, 3),
            "base_url": self.base_url,
            "username": self.username,
            "selected_modules": self.selected_modules,
            "completed_modules": self.completed_modules,
            "modules": self.module_results,
            "summary": self.summary,
        }
        if failure is not None:
            payload["failure"] = {
                "module": failure.module,
                "step": failure.step,
                "category": failure.category,
                "message": failure.message,
            }
        self.report_path.parent.mkdir(parents=True, exist_ok=True)
        self.report_path.write_text(json.dumps(payload, indent=2, ensure_ascii=True), encoding="utf-8")


def ok(condition: bool, message: str) -> None:
    if not condition:
        raise AssertionError(message)


def multipart(fields: dict[str, object], files: Iterable[tuple[str, str, str, bytes]]) -> tuple[str, bytes]:
    boundary = f"----CodexBoundary{uuid.uuid4().hex}"
    body = bytearray()
    for name, value in fields.items():
        body.extend(f"--{boundary}\r\n".encode("utf-8"))
        body.extend(f'Content-Disposition: form-data; name="{name}"\r\n\r\n'.encode("utf-8"))
        body.extend(str(value).encode("utf-8"))
        body.extend(b"\r\n")
    for name, filename, content_type, content in files:
        body.extend(f"--{boundary}\r\n".encode("utf-8"))
        body.extend(
            f'Content-Disposition: form-data; name="{name}"; filename="{filename}"\r\n'.encode("utf-8")
        )
        body.extend(f"Content-Type: {content_type}\r\n\r\n".encode("utf-8"))
        body.extend(content)
        body.extend(b"\r\n")
    body.extend(f"--{boundary}--\r\n".encode("utf-8"))
    return boundary, bytes(body)


def wait_for_login(base_url: str, timeout_seconds: int) -> None:
    deadline = time.time() + timeout_seconds
    last_error: str | None = None
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(f"{base_url.rstrip('/')}/login", timeout=5) as response:
                if response.status == 200:
                    return
        except Exception as exc:
            last_error = str(exc)
        time.sleep(1)
    raise SmokeFailure(
        "prerequisites",
        "wait_for_login",
        "connectivity",
        f"No fue posible alcanzar {base_url}/login dentro de {timeout_seconds}s. Ultimo error: {last_error}",
    )


def extract(pattern: str, text: str, label: str, flags: int = re.S) -> str:
    match = re.search(pattern, text, flags)
    ok(match is not None, f"No se pudo extraer {label}")
    return match.group(1)


def extract_table_edit_id(text: str, row_text: str, path_prefix: str, label: str) -> str:
    return extract(
        rf"<tr\b[^>]*>.*?{re.escape(row_text)}.*?href=[\"']/{re.escape(path_prefix)}/(\d+)/edit[\"']",
        text,
        label,
    )


def extract_table_link_id(text: str, link_text: str, path_prefix: str, label: str) -> str:
    return extract(
        rf"href=[\"']/{re.escape(path_prefix)}/(\d+)[\"'][^>]*>\s*{re.escape(link_text)}\s*</a>",
        text,
        label,
    )


def extract_purchase_item_id(text: str, item_name: str, label: str) -> str:
    return extract(
        rf"<strong>\s*{re.escape(item_name)}\s*</strong>.*?<div class=\"muted\">\s*Item #(\d+)\s*</div>",
        text,
        label,
    )


def print_section(name: str) -> None:
    print(f"[SMOKE] {name}")


def classify_exception(module: str, step: str, exc: Exception) -> SmokeFailure:
    if isinstance(exc, SmokeFailure):
        return exc
    if isinstance(exc, urllib.error.HTTPError):
        category = "app" if exc.code >= 500 else "flow"
        return SmokeFailure(module, step, category, f"HTTP {exc.code} en {exc.url}")
    if isinstance(exc, urllib.error.URLError):
        return SmokeFailure(module, step, "connectivity", f"No fue posible conectar con la app: {exc.reason}")
    if isinstance(exc, TimeoutError):
        return SmokeFailure(module, step, "connectivity", f"Timeout en paso {step}: {exc}")
    if isinstance(exc, AssertionError):
        return SmokeFailure(module, step, "flow", str(exc))
    return SmokeFailure(module, step, "app", str(exc) or exc.__class__.__name__)


def run_step(module: str, step: str, label: str, fn: Callable[[], Any]) -> Any:
    print(f"[SMOKE][{module}.{step}] {label}")
    try:
        result = fn()
    except Exception as exc:
        raise classify_exception(module, step, exc) from exc
    print(f"[SMOKE][{module}.{step}] OK")
    return result


def run_module(ctx: SmokeContext, module: str, label: str, fn: Callable[[SmokeContext], None]) -> None:
    started = time.perf_counter()
    print_section(label)
    try:
        fn(ctx)
    except SmokeFailure as exc:
        ctx.module_results[module] = {
            "status": "error",
            "duration_seconds": round(time.perf_counter() - started, 3),
            "failed_step": exc.step,
            "failure_category": exc.category,
            "message": exc.message,
        }
        ctx.write_report("error", exc)
        raise
    ctx.completed_modules.append(module)
    ctx.module_results[module] = {
        "status": "ok",
        "duration_seconds": round(time.perf_counter() - started, 3),
    }
    ctx.write_report("running")


def parse_modules(raw_modules: str | None) -> list[str]:
    if not raw_modules:
        return VALID_MODULES.copy()
    selected = [item.strip() for item in raw_modules.split(",") if item.strip()]
    invalid = sorted(set(selected) - set(VALID_MODULES))
    if invalid:
        raise SystemExit(f"Modulos invalidos: {', '.join(invalid)}. Validos: {', '.join(VALID_MODULES)}")
    return selected


def ensure_admin_client(ctx: SmokeContext) -> HttpClient:
    admin = ctx.fixtures.get("admin")
    if isinstance(admin, HttpClient):
        return admin
    client = HttpClient.build(ctx.base_url)
    body, _ = client.text("/login")
    ok("Ingresar" in body or "Login" in body, "La pagina de login no cargo correctamente")
    dashboard_body, dashboard_resp = client.text("/login", {"username": ctx.username, "password": ctx.password})
    if not (dashboard_resp.geturl().endswith("/") or "Dashboard" in dashboard_body):
        raise SmokeFailure("prerequisites", "admin_login", "credentials", f"No fue posible iniciar sesion con {ctx.username}")
    ctx.fixtures["admin"] = client
    return client


def ensure_role_and_qa_user(ctx: SmokeContext) -> dict[str, str]:
    if "qa_fixture" in ctx.fixtures:
        return ctx.fixtures["qa_fixture"]

    admin = ensure_admin_client(ctx)
    suffix = str(ctx.fixtures.setdefault("suffix", uuid.uuid4().hex[:8]))
    role_name = f"QA Smoke {suffix}"
    roles_page, _ = admin.text("/admin/roles/new", {"name": role_name, "description": "Rol para smoke tests"})
    ok(role_name in roles_page, "No se creo el rol de smoke")
    role_id = extract(rf"<tr><td><strong>{re.escape(role_name)}</strong>.*?/admin/roles/(\d+)/edit", roles_page, "role_id")

    permissions_page, _ = admin.text(f"/admin/roles/{role_id}/permissions")
    permission_pairs = re.findall(
        r'name="permission_ids" value="(\d+)".*?>\s*([a-z0-9._-]+)\s*<span',
        permissions_page,
        re.S,
    )
    permission_map = {key: value for value, key in permission_pairs}
    required_permissions = ["dashboard.view", "clients.manage", "production.manage"]
    missing_permissions = [key for key in required_permissions if key not in permission_map]
    ok(not missing_permissions, f"Permisos faltantes en formulario: {missing_permissions}")
    _, perm_resp = admin.text(
        f"/admin/roles/{role_id}/permissions",
        {"permission_ids": [permission_map[key] for key in required_permissions]},
    )
    ok(perm_resp.geturl().endswith(f"/admin/roles/{role_id}/permissions"), "No se guardaron permisos del rol")

    qa_username = f"qa_{suffix}"
    qa_email = f"{qa_username}@local.test"
    qa_password = f"Qa{suffix}!123"
    users_page, _ = admin.text(
        "/admin/users/new",
        {
            "username": qa_username,
            "email": qa_email,
            "password": qa_password,
            "role_id": role_id,
            "is_active": "on",
        },
    )
    ok(qa_username in users_page, "No se creo el usuario QA")
    qa_user_id = extract(rf"<tr><td>{re.escape(qa_username)}</td>.*?/admin/users/(\d+)/edit", users_page, "qa_user_id")

    fixture = {
        "role_id": role_id,
        "qa_user_id": qa_user_id,
        "qa_username": qa_username,
        "qa_email": qa_email,
        "qa_password": qa_password,
    }
    ctx.summary.setdefault("role_id", role_id)
    ctx.summary.setdefault("qa_user_id", qa_user_id)
    ctx.fixtures["qa_fixture"] = fixture
    return fixture


def ensure_qa_client(ctx: SmokeContext) -> HttpClient:
    existing = ctx.fixtures.get("qa_client")
    if isinstance(existing, HttpClient):
        return existing
    fixture = ensure_role_and_qa_user(ctx)
    qa = HttpClient.build(ctx.base_url)
    qa_dashboard, qa_resp = qa.text("/login", {"username": fixture["qa_username"], "password": fixture["qa_password"]})
    ok(qa_resp.geturl().endswith("/") or "Dashboard" in qa_dashboard, "El usuario QA no pudo iniciar sesion")
    ctx.fixtures["qa_client"] = qa
    return qa


def ensure_project_fixture(ctx: SmokeContext) -> dict[str, str]:
    if "project_fixture" in ctx.fixtures:
        return ctx.fixtures["project_fixture"]

    admin = ensure_admin_client(ctx)
    suffix = str(ctx.fixtures.setdefault("suffix", uuid.uuid4().hex[:8]))
    client_name = f"Cliente Smoke {suffix}"
    clients_page, _ = admin.text(
        "/clients/new",
        {
            "name": client_name,
            "rut": f"76.{suffix[:4]}",
            "contact_name": "QA Contact",
            "email": f"cliente.{suffix}@local.test",
            "phone": "555-0101",
            "notes": "cliente smoke",
        },
    )
    ok(client_name in clients_page, "No se creo el cliente")
    client_id = extract_table_edit_id(clients_page, client_name, "clients", "client_id")

    project_name = f"Proyecto Smoke {suffix}"
    projects_page, _ = admin.text(
        "/projects/new",
        {
            "client_id": client_id,
            "name": project_name,
            "notes": "proyecto smoke",
            "hh_rate": "14500",
        },
    )
    ok(project_name in projects_page, "No se creo el proyecto")
    project_id = extract_table_link_id(projects_page, project_name, "projects", "project_id")

    material_name = f"Material Smoke {suffix}"
    materials_page, _ = admin.text(
        "/materials/new",
        {
            "name": material_name,
            "unit": "kg",
            "unit_cost": "2500",
            "notes": "material smoke",
        },
    )
    ok(material_name in materials_page, "No se creo el material")
    material_id = extract_table_edit_id(materials_page, material_name, "materials", "material_id")

    fixture = {
        "client_id": client_id,
        "project_id": project_id,
        "project_name": project_name,
        "material_id": material_id,
        "material_name": material_name,
    }
    ctx.summary.setdefault("project_id", project_id)
    ctx.fixtures["project_fixture"] = fixture
    return fixture


def ensure_budget_fixture(ctx: SmokeContext) -> dict[str, str]:
    if "budget_fixture" in ctx.fixtures:
        return ctx.fixtures["budget_fixture"]

    admin = ensure_admin_client(ctx)
    project = ensure_project_fixture(ctx)
    suffix = str(ctx.fixtures.setdefault("suffix", uuid.uuid4().hex[:8]))

    budget_page, budget_resp = admin.text(
        f"/projects/{project['project_id']}/budgets/new",
        {"title": f"Presupuesto Smoke {suffix}"},
    )
    budget_id = extract(r"/budgets/(\d+)", budget_resp.geturl(), "budget_id", flags=0)
    ok("Presupuesto Smoke" in budget_page, "No se creo el presupuesto")

    chapter_page, chapter_resp = admin.text(
        f"/budgets/{budget_id}/chapters/new",
        {
            "name": f"Capitulo Smoke {suffix}",
            "order_no": "1",
            "duration_days": "5",
            "crew_size": "3",
            "notes": "capitulo smoke",
            "overhead_pct": "10",
            "profit_pct": "12",
            "contingency_pct": "5",
        },
    )
    chapter_id = extract(r"/chapters/(\d+)", chapter_resp.geturl(), "chapter_id", flags=0)
    ok("Capitulo Smoke" in chapter_page, "No se creo el capitulo")

    fixture = {
        "budget_id": budget_id,
        "chapter_id": chapter_id,
    }
    ctx.summary.setdefault("budget_id", budget_id)
    ctx.summary.setdefault("chapter_id", chapter_id)
    ctx.fixtures["budget_fixture"] = fixture
    return fixture

def module_admin_shell(ctx: SmokeContext) -> None:
    admin = run_step("admin_shell", "login", "Login admin y shell base", lambda: ensure_admin_client(ctx))

    def check_base_pages() -> None:
        for path in ("/", "/admin", "/admin/summary", "/admin/users", "/admin/roles", "/admin/settings", "/admin/audit"):
            page, _ = admin.text(path)
            ok(page.strip() != "", f"Respuesta vacia en {path}")

    run_step("admin_shell", "base_pages", "Dashboard y pantallas admin", check_base_pages)

    def create_qa_and_permissions() -> None:
        fixture = ensure_role_and_qa_user(ctx)
        qa = ensure_qa_client(ctx)
        clients_page, _ = qa.text("/clients")
        ok("Clientes" in clients_page, "El usuario QA no puede abrir clientes")
        qa.expect_status("/admin/users", 403)
        ctx.summary["role_id"] = fixture["role_id"]
        ctx.summary["qa_user_id"] = fixture["qa_user_id"]

    run_step("admin_shell", "role_permissions", "Rol QA, permisos y 403 esperado", create_qa_and_permissions)

    def admin_summary_page() -> None:
        summary_page, _ = admin.text("/admin/summary")
        ok("Resumen ADMIN" in summary_page, "No cargo la portada ADMIN")
        ok("Total:" in summary_page and "Activos:" in summary_page and "Inactivos:" in summary_page, "No se muestran metricas basicas en el resumen ADMIN")
        ok('href="/admin/summary">Resumen</a>' in summary_page, "La subnavegacion local no muestra Resumen")
        for href in ("/admin/users", "/admin/roles", "/admin/audit", "/admin/settings"):
            ok(href in summary_page, f"Falta acceso rapido a {href} en el resumen ADMIN")

    run_step("admin_shell", "summary", "Portada y subnavegacion local ADMIN", admin_summary_page)

    def admin_guardrails() -> None:
        suffix = str(ctx.fixtures.setdefault("suffix", uuid.uuid4().hex[:8]))
        roles_page, _ = admin.text("/admin/roles")
        duplicate_role_name = f"Admin Sprint Role {suffix}"
        duplicate_role_page, _ = admin.text(
            "/admin/roles/new",
            {"name": duplicate_role_name, "description": "Rol para validar duplicados admin"},
        )
        ok(duplicate_role_name in duplicate_role_page, "No se pudo crear el rol para validar duplicados")
        role_id = extract(rf"<tr><td><strong>{re.escape(duplicate_role_name)}</strong>.*?/admin/roles/(\d+)/edit", duplicate_role_page, "duplicate_role_id")
        duplicate_role_error_page, _ = admin.text(
            "/admin/roles/new",
            {"name": duplicate_role_name, "description": "Rol repetido"},
        )
        ok("Ya existe un rol con ese nombre." in duplicate_role_error_page, "No se mostro validacion amable para rol duplicado")

        duplicate_username = f"admin_guard_{suffix}"
        duplicate_email = f"{duplicate_username}@local.test"
        created_user_page, _ = admin.text(
            "/admin/users/new",
            {
                "username": duplicate_username,
                "email": duplicate_email,
                "password": f"Temp{suffix}!9",
                "role_id": role_id,
                "is_active": "on",
            },
        )
        ok(duplicate_username in created_user_page, "No se pudo crear el usuario para validar duplicados")
        duplicate_user_page, _ = admin.text(
            "/admin/users/new",
            {
                "username": duplicate_username,
                "email": f"otro_{suffix}@local.test",
                "password": f"Temp{suffix}!9",
                "role_id": role_id,
                "is_active": "on",
            },
        )
        ok("Ya existe un usuario con ese nombre." in duplicate_user_page, "No se valido username duplicado")
        duplicate_email_page, _ = admin.text(
            "/admin/users/new",
            {
                "username": f"otro_{suffix}",
                "email": duplicate_email,
                "password": f"Temp{suffix}!9",
                "role_id": role_id,
                "is_active": "on",
            },
        )
        ok("Ya existe un usuario con ese email." in duplicate_email_page, "No se valido email duplicado")

        invalid_role_page, _ = admin.text(
            "/admin/users/new",
            {
                "username": f"invalid_{suffix}",
                "email": f"invalid_{suffix}@local.test",
                "password": f"Temp{suffix}!9",
                "role_id": 999999,
                "is_active": "on",
            },
        )
        ok("El rol seleccionado no existe." in invalid_role_page, "No se detecto role_id invalido")

        inactive_role_name = f"Admin Inactive Role {suffix}"
        inactive_roles_page, _ = admin.text(
            "/admin/roles/new",
            {"name": inactive_role_name, "description": "Rol para validar rol inactivo"},
        )
        ok(inactive_role_name in inactive_roles_page, "No se pudo crear el rol para probar estado inactivo")
        inactive_role_id = extract(rf"<tr><td><strong>{re.escape(inactive_role_name)}</strong>.*?/admin/roles/(\d+)/edit", inactive_roles_page, "inactive_role_id")
        toggled_roles_page, _ = admin.text(f"/admin/roles/{inactive_role_id}/toggle", {})
        ok("Rol desactivado." in toggled_roles_page, "No se pudo desactivar el rol libre para la prueba")
        inactive_role_user_page, _ = admin.text(
            "/admin/users/new",
            {
                "username": f"inactive_{suffix}",
                "email": f"inactive_{suffix}@local.test",
                "password": f"Temp{suffix}!9",
                "role_id": inactive_role_id,
                "is_active": "on",
            },
        )
        ok("No se puede asignar un rol inactivo." in inactive_role_user_page, "No se bloqueo la asignacion de rol inactivo")

        users_page, _ = admin.text("/admin/users")
        admin_user_id = extract(rf"<tr><td>{re.escape(ctx.username)}.*?</td>.*?/admin/users/(\d+)/edit", users_page, "admin_user_id")
        own_toggle_page, _ = admin.text(f"/admin/users/{admin_user_id}/toggle", {})
        ok("No puedes desactivarte a ti mismo." in own_toggle_page, "No se bloqueo la auto-desactivacion")

        admin_role_name = extract(rf"<tr><td>{re.escape(ctx.username)}.*?</td><td>.*?</td><td>([^<]+)</td>", users_page, "admin_role_name")
        admin_role_id = extract(rf"<tr><td><strong>{re.escape(admin_role_name.strip())}</strong>.*?/admin/roles/(\d+)/edit", roles_page, "admin_role_id")
        permissions_page, _ = admin.text(f"/admin/roles/{admin_role_id}/permissions")
        permission_pairs = re.findall(
            r'name="permission_ids" value="(\d+)".*?>\s*([a-z0-9._-]+)\s*<span',
            permissions_page,
            re.S,
        )
        permission_map = {key: value for value, key in permission_pairs}
        ok("admin.audit.view" in permission_map, "No se encontro permiso admin.audit.view en el rol actual")
        stripped_permissions_page, _ = admin.text(
            f"/admin/roles/{admin_role_id}/permissions",
            {"permission_ids": [permission_map["admin.audit.view"]]},
        )
        ok(
            "Tu rol actual debe conservar al menos un permiso de gestion ADMIN." in stripped_permissions_page,
            "No se bloqueo la perdida de permisos ADMIN del rol actual",
        )

        qa_fixture = ensure_role_and_qa_user(ctx)
        qa_role_toggle_page, _ = admin.text(f"/admin/roles/{qa_fixture['role_id']}/toggle", {})
        ok(
            "No se puede desactivar un rol con usuarios activos asignados." in qa_role_toggle_page,
            "No se bloqueo la desactivacion de un rol con usuarios activos",
        )

    run_step("admin_shell", "guardrails", "Guardrails y validaciones admin del sprint", admin_guardrails)

    def admin_filters() -> None:
        fixture = ensure_role_and_qa_user(ctx)
        users_filtered_page, _ = admin.text(f"/admin/users?q={fixture['qa_username']}&status=active")
        ok(fixture["qa_username"] in users_filtered_page, "La busqueda de usuarios no devolvio el usuario QA")
        ok("Filtros activos:" in users_filtered_page, "La pantalla de usuarios no informa filtros activos")
        users_empty_page, _ = admin.text("/admin/users?q=sin-coincidencias-admin&status=inactive")
        ok("No hay resultados para la busqueda o filtros aplicados." in users_empty_page, "La lista de usuarios no informa vacio por filtros")

        roles_filtered_page, _ = admin.text(f"/admin/roles?q=QA%20Smoke&status=active")
        ok("QA Smoke" in roles_filtered_page, "La busqueda de roles no devolvio el rol QA")
        ok("<th>Usuarios</th>" in roles_filtered_page, "La lista de roles no muestra el conteo de usuarios")
        roles_empty_page, _ = admin.text("/admin/roles?q=sin-coincidencias-admin&status=inactive")
        ok("No hay resultados para la busqueda o filtros aplicados." in roles_empty_page, "La lista de roles no informa vacio por filtros")

        audit_filtered_page, _ = admin.text(f"/admin/audit?actor={ctx.username}&action=create&entity=role")
        ok("Filtros activos:" in audit_filtered_page, "La auditoria no informa filtros activos")
        ok("create" in audit_filtered_page and "role" in audit_filtered_page, "La auditoria filtrada no devolvio registros esperables")
        audit_empty_page, _ = admin.text("/admin/audit?actor=sin-coincidencias-admin&action=create&entity=role")
        ok("No hay registros para los filtros aplicados." in audit_empty_page, "La auditoria no informa vacio por filtros")

    run_step("admin_shell", "filters", "Busqueda y filtros admin del sprint", admin_filters)

    def role_management_flow() -> None:
        suffix = str(ctx.fixtures.setdefault("suffix", uuid.uuid4().hex[:8]))
        role_name = f"Admin Role Flow {suffix}"
        role_desc = "Rol para validar flujo de roles y permisos"
        created_page, _ = admin.text("/admin/roles/new", {"name": role_name, "description": role_desc})
        ok(role_name in created_page, "No se pudo crear el rol del sprint 3")
        role_id = extract(rf"<tr><td><strong>{re.escape(role_name)}</strong>.*?/admin/roles/(\d+)/edit", created_page, "sprint3_role_id")

        edit_page, _ = admin.text(f"/admin/roles/{role_id}/edit")
        ok("Guardar rol" in edit_page, "No se pudo abrir la edicion del rol")
        updated_name = f"{role_name} Editado"
        updated_desc = "Rol actualizado para validar persistencia"
        edited_page, _ = admin.text(f"/admin/roles/{role_id}/edit", {"name": updated_name, "description": updated_desc})
        ok(updated_name in edited_page, "No se persistio la edicion del rol")
        ok(updated_desc in edited_page, "No se persistio la descripcion editada del rol")

        permissions_page, _ = admin.text(f"/admin/roles/{role_id}/permissions")
        ok(updated_name in permissions_page, "La pantalla de permisos no muestra el rol editado")
        ok("usuarios asignados" in permissions_page.lower(), "La pantalla de permisos no informa usuarios asignados")
        permission_pairs = re.findall(
            r'name="permission_ids" value="(\d+)".*?>\s*([a-z0-9._-]+)\s*<span',
            permissions_page,
            re.S,
        )
        permission_map = {key: value for value, key in permission_pairs}
        target_keys = ["dashboard.view", "clients.manage"]
        missing = [key for key in target_keys if key not in permission_map]
        ok(not missing, f"Permisos faltantes en pantalla de roles/permisos: {missing}")

        assigned_page, _ = admin.text(
            f"/admin/roles/{role_id}/permissions",
            {"permission_ids": [permission_map[key] for key in target_keys]},
        )
        ok("Permisos actualizados." in assigned_page, "No se mostro confirmacion al asignar permisos")
        for key in target_keys:
            ok(key in assigned_page, f"No se mantuvo visible el permiso {key} tras guardar")
            ok(f'value="{permission_map[key]}" checked' in assigned_page, f"No quedo marcado el permiso {key}")

        removed_page, _ = admin.text(f"/admin/roles/{role_id}/permissions", {})
        ok("Permisos actualizados." in removed_page, "No se mostro confirmacion al remover permisos")
        for key in target_keys:
            ok(f'value="{permission_map[key]}" checked' not in removed_page, f"El permiso {key} no se removio")

        roles_page_after, _ = admin.text(f"/admin/roles?q={urllib.parse.quote(updated_name)}")
        ok(updated_name in roles_page_after, "La lista de roles no refleja el rol actualizado")
        ok("Gestionar permisos" in roles_page_after, "La lista de roles perdio el acceso a permisos")

    run_step("admin_shell", "roles_flow", "Creacion, edicion y permisos de roles", role_management_flow)

    run_step("admin_shell", "base_pages_post", "Pantallas admin siguen operativas tras el sprint", check_base_pages)


def module_budgets(ctx: SmokeContext) -> None:
    admin = ensure_admin_client(ctx)

    run_step("budgets", "fixtures", "Cliente, proyecto y material base", lambda: ensure_project_fixture(ctx))

    def budget_flow() -> None:
        project = ensure_project_fixture(ctx)
        budget = ensure_budget_fixture(ctx)
        suffix = str(ctx.fixtures.setdefault("suffix", uuid.uuid4().hex[:8]))
        chapter_page, _ = admin.text(
            f"/chapters/{budget['chapter_id']}/items/materials/new",
            {
                "material_id": project["material_id"],
                "description": f"Plancha acero {suffix}",
                "unit": "kg",
                "qty": "12",
                "unit_cost": "2500",
                "notes": "material chapter smoke",
            },
        )
        ok(f"Plancha acero {suffix}" in chapter_page, "No se agrego item de materiales")
        chapter_page, _ = admin.text(
            f"/chapters/{budget['chapter_id']}/items/labor/new",
            {
                "description": f"Soldadura {suffix}",
                "hours": "16",
                "hh_rate": "",
                "factor": "1.20",
                "notes": "labor smoke",
            },
        )
        ok(f"Soldadura {suffix}" in chapter_page, "No se agrego item de mano de obra")
        budget_detail, _ = admin.text(f"/budgets/{budget['budget_id']}")
        ok("Total final" in budget_detail, "El detalle de presupuesto no calculo totales")
        pdf_response = admin.request(f"/budgets/{budget['budget_id']}/export/pdf")
        ok(pdf_response.read().startswith(b"%PDF"), "Exportacion PDF de presupuesto invalida")
        xlsx_response = admin.request(f"/budgets/{budget['budget_id']}/export/xlsx")
        ok(xlsx_response.read().startswith(b"PK"), "Exportacion XLSX de presupuesto invalida")
        duplicate_page, duplicate_resp = admin.text(f"/budgets/{budget['budget_id']}/duplicate", {})
        duplicate_id = extract(r"/budgets/(\d+)", duplicate_resp.geturl(), "duplicate_budget_id", flags=0)
        ok(duplicate_id != budget["budget_id"], "La duplicacion del presupuesto no genero un nuevo id")
        ok("(copia)" in duplicate_page, "El presupuesto duplicado no se renderizo correctamente")

    run_step("budgets", "budget_flow", "Presupuesto, capitulo, items y exportaciones", budget_flow)



def module_production(ctx: SmokeContext) -> None:
    admin = ensure_admin_client(ctx)
    qa = ensure_qa_client(ctx)
    project = ensure_project_fixture(ctx)
    budget = ensure_budget_fixture(ctx)
    fixture = ensure_role_and_qa_user(ctx)
    today = date.today()
    week_start = today - timedelta(days=today.weekday())

    def production_flow() -> None:
        suffix = str(ctx.fixtures["suffix"])
        template_name = f"Template Smoke {suffix}"
        templates_page, _ = admin.text(
            "/production/task-templates/new",
            {"name": template_name, "description": "template smoke", "default_unit": "HH"},
        )
        ok(template_name in templates_page, "No se creo la plantilla de tarea")
        template_id = extract(
            rf"<tr><td>{re.escape(template_name)}</td>.*?/production/task-templates/(\d+)/edit",
            templates_page,
            "task_template_id",
        )

        extra_username = f"prod_extra_{suffix}"
        extra_email = f"{extra_username}@local.test"
        extra_password = f"Prod{suffix}!123"
        extra_users_page, _ = admin.text(
            "/admin/users/new",
            {
                "username": extra_username,
                "email": extra_email,
                "password": extra_password,
                "role_id": fixture["role_id"],
                "is_active": "on",
            },
        )
        ok(extra_username in extra_users_page, "No se creo el usuario operativo extra para casos negativos")
        extra_user_id = extract(rf"<tr><td>{re.escape(extra_username)}</td>.*?/admin/users/(\d+)/edit", extra_users_page, "extra_user_id")

        task_title = f"Tarea Smoke {suffix}"
        tasks_page, _ = admin.text(
            "/production/tasks/new",
            {
                "project_id": project["project_id"],
                "task_template_id": template_id,
                "title": task_title,
                "description": "tarea smoke",
                "planned_hours": "24",
                "start_date": today.isoformat(),
                "end_date": today.isoformat(),
                "due_date": today.isoformat(),
                "assigned_to_user_id": fixture["qa_user_id"],
                "crew_user_ids": fixture["qa_user_id"],
                "budget_chapter_id": budget["chapter_id"],
                "status": "open",
            },
        )
        ok(task_title in tasks_page, "No se creo la tarea")
        task_id = extract(rf'/production/tasks/(\d+)"[^>]*>{re.escape(task_title)}</a>', tasks_page, "task_id")

        task_detail_page, _ = admin.text(f"/production/tasks/{task_id}")
        ok("Encargado / supervisor" in task_detail_page, "La tarea no muestra el encargado con lenguaje consolidado")
        ok("Crew operativo" in task_detail_page and fixture["qa_username"] in task_detail_page, "La tarea no muestra el crew operativo esperado")

        invalid_plan_page, _ = admin.text(
            "/production/planning",
            {
                "project_id": project["project_id"],
                "project_task_id": task_id,
                "user_id": extra_user_id,
                "plan_date": today.isoformat(),
                "planned_hours": "4",
                "notes": "plan invalido smoke",
                "return_to": f"/production/planning?active_date={today.isoformat()}",
            },
        )
        ok("debe pertenecer al crew" in invalid_plan_page, "No se bloqueo asignar un usuario fuera del crew en planning")

        planning_page, _ = admin.text(
            "/production/planning",
            {
                "project_id": project["project_id"],
                "project_task_id": task_id,
                "user_id": fixture["qa_user_id"],
                "plan_date": today.isoformat(),
                "planned_hours": "8",
                "notes": "plan smoke",
                "return_to": f"/production/planning?active_date={today.isoformat()}",
            },
        )
        ok("Trabajo planificado para hoy" in planning_page and task_title in planning_page, "No se creo o mostro correctamente el plan diario")
        ok("Asistencia:" in planning_page, "Planning no muestra la referencia visible de asistencia")

        weekly_page, _ = admin.text(
            "/production/weekly",
            {
                "project_id": project["project_id"],
                "project_task_id": task_id,
                "user_id": fixture["qa_user_id"],
                "week_start": week_start.isoformat(),
                "day_date": today.isoformat(),
                "planned_hours": "8",
                "return_to": f"/production/weekly?week_start={week_start.isoformat()}",
            },
        )
        ok("Semana operativa" in weekly_page and task_title in weekly_page, "Weekly no esta operando sobre la base esperada")

        kiosk_before, _ = qa.text("/production/kiosk")
        ok("Mi jornada operativa" in kiosk_before and task_title in kiosk_before, "El kiosk propio no muestra la asignacion del dia")
        ok("Sin asistencia valida" in kiosk_before, "El kiosk no muestra la ausencia de asistencia antes de marcar")
        assignment_id = extract(r"/production/kiosk/assignments/(\d+)", kiosk_before, "kiosk_assignment_id")

        admin.expect_status(f"/production/kiosk/assignments/{assignment_id}", 403)
        try:
            admin.text(
                f"/production/kiosk/assignments/{assignment_id}/comment",
                {"comment": "comentario ajeno", "return_to": f"/production/kiosk/assignments/{assignment_id}"},
            )
        except urllib.error.HTTPError as exc:
            ok(exc.code == 403, f"Se esperaba 403 al comentar una asignacion ajena, se obtuvo {exc.code}")
        else:
            raise AssertionError("No se bloqueo el comentario kiosk sobre asignacion ajena")

        punch_page, _ = qa.text(
            "/attendance/kiosk/punch",
            {
                "username": fixture["qa_username"],
                "password": fixture["qa_password"],
                "event_type": "IN",
                "device_label": "KIOSK-PROD-SMOKE",
                "note": "marca smoke produccion",
            },
        )
        ok(f"Marcacion IN registrada para {fixture['qa_username']}." in punch_page, "No se pudo registrar asistencia para el cruce operativo")

        kiosk_after, _ = qa.text("/production/kiosk")
        ok("Asistencia de hoy" in kiosk_after, "El kiosk no refleja asistencia visible")
        ok("Secuencia incompleta" in kiosk_after or "Jornada equilibrada" in kiosk_after, "El kiosk no refleja el estado blando de asistencia")

        kiosk_detail, _ = qa.text(f"/production/kiosk/assignments/{assignment_id}")
        ok("Novedad operativa" in kiosk_detail and "Asistencia" in kiosk_detail, "El detalle kiosk no muestra contexto suficiente")
        kiosk_detail, _ = qa.text(
            f"/production/kiosk/assignments/{assignment_id}/comment",
            {
                "comment": f"No se pudo completar completo {suffix}",
                "return_to": f"/production/kiosk/assignments/{assignment_id}",
            },
        )
        ok("Novedad operativa guardada" in kiosk_detail or "Comentario actual" in kiosk_detail, "No se guardo la novedad operativa desde kiosk")

        qa_entries_page, _ = qa.text(
            "/production/time-entries/new",
            {
                "project_id": project["project_id"],
                "project_task_id": task_id,
                "work_date": today.isoformat(),
                "hours": "6",
                "notes": f"HH smoke {suffix}",
            },
        )
        ok(project["project_name"] in qa_entries_page and task_title in qa_entries_page, "No se creo la HH")
        time_entry_id = extract(
            rf"{today.isoformat()}.*?{re.escape(task_title)}.*?/production/time-entries/(\d+)/edit",
            qa_entries_page,
            "time_entry_id",
        )
        qa_entries_page, _ = qa.text(f"/production/time-entries/{time_entry_id}/submit", {})
        ok("submitted" in qa_entries_page, "La HH no paso a submitted")

        pending_page, _ = admin.text("/production/time-entries/pending")
        ok(project["project_name"] in pending_page and fixture["qa_username"] in pending_page, "La HH enviada no aparecio en pendientes")
        ok("Novedad operativa:" in pending_page, "Pending approvals no muestra la novedad operativa")
        ok("Asistencia:" in pending_page, "Pending approvals no muestra la referencia de asistencia")

        blocked_approve_page, _ = admin.text(
            f"/production/time-entries/{time_entry_id}/approve",
            {"decision_note": "Intento sin revision"},
        )
        ok("requiere confirmacion explicita" in blocked_approve_page, "No se bloqueo la aprobacion sin review_confirmed")
        ok(task_title in blocked_approve_page, "La HH no quedo pendiente tras bloquear la aprobacion")

        approved_page, _ = admin.text(
            f"/production/time-entries/{time_entry_id}/approve",
            {"decision_note": "Revision kiosk validada", "review_confirmed": "yes"},
        )
        ok(task_title not in approved_page or "No hay HH pendientes de aprobacion." in approved_page, "La HH no se aprobo tras confirmar la revision")
        qa_entries_page, _ = qa.text("/production/time-entries")
        ok("approved" in qa_entries_page, "La HH no quedo aprobada")

        closures_page, _ = admin.text(
            "/production/closures",
            {
                "project_id": project["project_id"],
                "week_start": week_start.isoformat(),
                "note": "cierre smoke",
            },
        )
        ok(project["project_name"] in closures_page, "No se creo el cierre semanal")
        closure_id = extract(
            rf'/production/closures/(\d+)"[^>]*>{re.escape(project["project_name"])}</a>.*?{week_start.isoformat()}',
            closures_page,
            "closure_id",
        )
        closure_page, _ = admin.text(
            f"/production/closures/{closure_id}/deviations",
            {
                "cause_code": "planificacion",
                "note": "desviacion smoke",
                "plan_hours": "8",
                "real_hours": "6",
                "hh_rate": "14500",
                "currency": "CLP",
            },
        )
        ok("desviacion smoke" in closure_page or "planificacion" in closure_page, "No se guardo la causa de desviacion")

        ctx.summary["task_id"] = task_id
        ctx.summary["time_entry_id"] = time_entry_id
        ctx.summary["closure_id"] = closure_id

    run_step("production", "flow", "Tareas, HH, planning, weekly, kiosk y cierres", production_flow)

def module_purchases_finance(ctx: SmokeContext) -> None:
    admin = ensure_admin_client(ctx)
    project = ensure_project_fixture(ctx)

    def purchases_finance_flow() -> None:
        suffix = str(ctx.fixtures["suffix"])
        purchase_page, purchase_resp = admin.text(
            "/purchases/new",
            {
                "project_id": project["project_id"],
                "title": f"Compra Smoke {suffix}",
                "description": "compra smoke",
                "supplier_suggested": "Proveedor Smoke",
                "currency": "CLP",
            },
        )
        purchase_id = extract(r"/purchases/(\d+)", purchase_resp.geturl(), "purchase_id", flags=0)
        ok("Compra Smoke" in purchase_page, "No se creo la solicitud de compra")
        purchase_page, _ = admin.text(
            f"/purchases/{purchase_id}/items",
            {
                "material_id": "",
                "item_name": f"Item libre {suffix}",
                "qty": "3",
                "unit": "uni",
                "unit_price": "4200",
                "note": "item smoke",
            },
        )
        ok(f"Item libre {suffix}" in purchase_page, "No se agrego el item de compra")
        purchase_page, _ = admin.text(f"/purchases/{purchase_id}/submit", {})
        ok("submitted" in purchase_page or "Estado submitted" in purchase_page, "La solicitud no se envio")
        purchase_page, _ = admin.text(f"/purchases/{purchase_id}/approve", {"decision_note": "Aprobada smoke"})
        ok("approved" in purchase_page or "Estado approved" in purchase_page, "La solicitud no se aprobo")
        finance_page, finance_resp = admin.text(f"/purchases/{purchase_id}/convert", {})
        finance_id = extract(r"/finance/(\d+)", finance_resp.geturl(), "finance_id", flags=0)
        ok("Movimiento #" in finance_page, "La conversion a finanzas no abrio el detalle")
        finance_pdf = b"%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF\n"
        boundary, payload = multipart({}, [("file", f"finance-{suffix}.pdf", "application/pdf", finance_pdf)])
        finance_page, _ = admin.text(
            f"/finance/{finance_id}/attachments",
            data=payload,
            headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
        )
        attachment_id = extract(r"/finance/attachments/(\d+)/download", finance_page, "finance_attachment_id")
        attachment_response = admin.request(f"/finance/attachments/{attachment_id}/download")
        ok(attachment_response.read().startswith(b"%PDF"), "No se pudo descargar el adjunto financiero")
        finance_export = admin.request("/finance/export/xlsx")
        ok(finance_export.read().startswith(b"PK"), "La exportacion financiera XLSX es invalida")
        ctx.summary["purchase_id"] = purchase_id
        ctx.summary["finance_id"] = finance_id

    run_step("purchases_finance", "flow", "Compras, aprobacion, conversion y adjuntos", purchases_finance_flow)


def module_inventory(ctx: SmokeContext) -> None:
    admin = ensure_admin_client(ctx)
    project = ensure_project_fixture(ctx)

    def inventory_flow() -> None:
        suffix = str(ctx.fixtures.setdefault("suffix", uuid.uuid4().hex[:8]))
        stock_name = f"Inventario Smoke {suffix}"
        materials_page, _ = admin.text(
            "/materials/new",
            {
                "name": stock_name,
                "unit": "un",
                "unit_cost": "1500",
                "notes": "inventario smoke",
                "is_stock_item": "on",
                "min_stock": "5",
                "reorder_point": "8",
            },
        )
        ok(stock_name in materials_page, "No se creo el material inventariable")
        stock_material_id = extract_table_edit_id(materials_page, stock_name, "materials", "stock_material_id")

        ok_name = f"Inventario OK {suffix}"
        materials_page, _ = admin.text(
            "/materials/new",
            {
                "name": ok_name,
                "unit": "un",
                "unit_cost": "900",
                "notes": "inventario ok smoke",
                "is_stock_item": "on",
                "min_stock": "2",
                "reorder_point": "5",
            },
        )
        ok(ok_name in materials_page, "No se creo el material inventariable de control")
        ok_material_id = extract_table_edit_id(materials_page, ok_name, "materials", "ok_material_id")

        ok_detail_page, _ = admin.text(
            f"/inventory/{ok_material_id}/movements/in",
            {
                "qty": "6",
                "reference_note": "stock ok smoke",
            },
        )
        ok("Entrada manual registrada." in ok_detail_page, "No se cargo stock al material de control")

        inventory_page, _ = admin.text("/inventory")
        ok(stock_name in inventory_page, "El material inventariable no aparece en el indice de inventario")
        ok(project["material_name"] not in inventory_page, "Un material no inventariable contamina el indice de inventario")
        ok("Bajo stock" in inventory_page or "Stock minimo" in inventory_page, "No se detecta alerta de stock bajo inicial")

        detail_page, _ = admin.text(
            f"/inventory/{stock_material_id}/movements/in",
            {
                "qty": "10",
                "reference_note": "entrada smoke",
            },
        )
        ok("Entrada manual registrada." in detail_page and "entrada smoke" in detail_page, "No se registro la entrada manual")
        ok("10.00" in detail_page or ">10<" in detail_page, "El saldo tras la entrada no es visible")

        detail_page, _ = admin.text(
            f"/inventory/{stock_material_id}/movements/out",
            {
                "qty": "4",
                "reference_note": "salida smoke",
            },
        )
        ok("Salida manual registrada." in detail_page and "salida smoke" in detail_page, "No se registro la salida manual")

        detail_page, _ = admin.text(
            f"/inventory/{stock_material_id}/movements/adjust",
            {
                "adjustment_type": "adjustment_minus",
                "qty": "3",
                "reference_note": "ajuste smoke",
            },
        )
        ok("Ajuste registrado." in detail_page and "ajuste smoke" in detail_page, "No se registro el ajuste")
        ok("Entrada manual" in detail_page and "Salida manual" in detail_page and "Ajuste negativo" in detail_page, "El historial no muestra todos los movimientos")
        ok("3.00" in detail_page or ">3<" in detail_page, "El saldo final esperado no es visible")
        ok("Stock minimo" in detail_page or "Bajo stock" in detail_page, "No aparece la alerta de stock bajo final")

        purchase_page, purchase_resp = admin.text(
            "/purchases/new",
            {
                "project_id": project["project_id"],
                "title": f"Compra Inventario {suffix}",
                "description": "recepcion inventario smoke",
                "supplier_suggested": "Proveedor Inventario",
                "currency": "CLP",
            },
        )
        purchase_id = extract(r"/purchases/(\d+)", purchase_resp.geturl(), "inventory_purchase_id", flags=0)
        ok("Compra Inventario" in purchase_page, "No se creo la compra para recepcion de inventario")

        stock_item_name = f"Item stock {suffix}"
        purchase_page, _ = admin.text(
            f"/purchases/{purchase_id}/items",
            {
                "material_id": stock_material_id,
                "item_name": stock_item_name,
                "qty": "5",
                "unit": "un",
                "unit_price": "1800",
                "note": "item stock smoke",
            },
        )
        stock_item_id = extract_purchase_item_id(purchase_page, stock_item_name, "stock_purchase_item_id")
        ok(stock_item_name in purchase_page, "No se agrego el item inventariable a la compra")

        non_stock_item_name = f"Item no stock {suffix}"
        purchase_page, _ = admin.text(
            f"/purchases/{purchase_id}/items",
            {
                "material_id": project["material_id"],
                "item_name": non_stock_item_name,
                "qty": "1",
                "unit": "kg",
                "unit_price": "2000",
                "note": "item no stock",
            },
        )
        non_stock_item_id = extract_purchase_item_id(purchase_page, non_stock_item_name, "non_stock_item_id")

        free_item_name = f"Item libre recepcion {suffix}"
        purchase_page, _ = admin.text(
            f"/purchases/{purchase_id}/items",
            {
                "material_id": "",
                "item_name": free_item_name,
                "qty": "2",
                "unit": "un",
                "unit_price": "500",
                "note": "item libre",
            },
        )
        ok(free_item_name in purchase_page, "No se agrego el item sin material")
        free_item_id = extract_purchase_item_id(purchase_page, free_item_name, "free_item_id")

        purchase_page, _ = admin.text(f"/purchases/{purchase_id}/submit", {})
        ok("submitted" in purchase_page or "Estado submitted" in purchase_page, "La compra de recepcion no se envio")
        purchase_page, _ = admin.text(f"/purchases/{purchase_id}/approve", {"decision_note": "Aprobada recepcion smoke"})
        ok("approved" in purchase_page or "Estado approved" in purchase_page, "La compra de recepcion no se aprobo")

        purchase_page, _ = admin.text(
            f"/purchases/items/{stock_item_id}/receive",
            {"qty": "2", "note": "recepcion parcial smoke"},
        )
        ok("Recepcion registrada en inventario." in purchase_page, "No se registro la recepcion parcial")
        ok("Recepcion parcial" in purchase_page, "La compra no refleja estado parcial de recepcion")
        ok("2.00 un" in purchase_page or "2 un" in purchase_page, "La recepcion parcial no se ve en compras")

        inventory_detail, _ = admin.text(f"/inventory/{stock_material_id}")
        ok("Recepcion de compra" in inventory_detail and f"Compra #{purchase_id}" in inventory_detail, "La recepcion no aparece en el historial de inventario")
        ok("5.00" in inventory_detail or ">5<" in inventory_detail, "El saldo no se actualizo tras la recepcion parcial")

        over_page, _ = admin.text(
            f"/purchases/items/{stock_item_id}/receive",
            {"qty": "4", "note": "sobre recepcion smoke"},
        )
        ok("No se puede recepcionar mas cantidad que la pendiente." in over_page, "No se bloqueo la sobre-recepcion")

        blocked_page, _ = admin.text(
            f"/purchases/items/{non_stock_item_id}/receive",
            {"qty": "1", "note": "bloqueo no stock"},
        )
        ok("El material no es inventariable" in blocked_page, "No se bloqueo la recepcion de material no inventariable")

        free_block_page, _ = admin.text(
            f"/purchases/items/{free_item_id}/receive",
            {"qty": "1", "note": "bloqueo sin material"},
        )
        ok("Solo los items vinculados a un material" in free_block_page, "No se bloqueo la recepcion del item sin material")

        purchase_page, _ = admin.text(
            f"/purchases/items/{stock_item_id}/receive",
            {"qty": "3", "note": "recepcion final smoke"},
        )
        ok("Recepcion registrada en inventario." in purchase_page, "No se registro la recepcion final")
        ok("Recepcion total" in purchase_page, "La compra no refleja recepcion total")
        ok("0.00 un" in purchase_page or "0 un" in purchase_page, "No se ve pendiente cero tras completar recepcion")

        inventory_detail, _ = admin.text(
            f"/inventory/{stock_material_id}/movements/issue",
            {
                "movement_type": "project_issue",
                "qty": "2",
                "project_id": project["project_id"],
                "reference_note": "salida proyecto smoke",
            },
        )
        ok("Salida operativa registrada." in inventory_detail, "No se registro la salida a proyecto")
        ok(project["project_name"] in inventory_detail and "Salida a proyecto" in inventory_detail, "La salida a proyecto no quedo visible en historial")

        inventory_detail, _ = admin.text(
            f"/inventory/{stock_material_id}/movements/issue",
            {
                "movement_type": "internal_issue",
                "qty": "1",
                "project_id": "",
                "reference_note": "salida interna smoke",
            },
        )
        ok("Salida operativa registrada." in inventory_detail and "Salida interna" in inventory_detail, "No se registro la salida interna")

        inventory_detail, _ = admin.text(
            f"/inventory/{stock_material_id}/movements/issue",
            {
                "movement_type": "loss",
                "qty": "1",
                "project_id": "",
                "reference_note": "merma smoke",
            },
        )
        ok("Salida operativa registrada." in inventory_detail and "Merma / perdida" in inventory_detail, "No se registro la merma o perdida")

        invalid_project_page, _ = admin.text(
            f"/inventory/{stock_material_id}/movements/issue",
            {
                "movement_type": "project_issue",
                "qty": "1",
                "project_id": "999999",
                "reference_note": "proyecto invalido smoke",
            },
        )
        ok("El proyecto seleccionado no es valido o no esta activo." in invalid_project_page, "No se valido el proyecto invalido")

        negative_block_page, _ = admin.text(
            f"/inventory/{stock_material_id}/movements/issue",
            {
                "movement_type": "internal_issue",
                "qty": "5",
                "project_id": "",
                "reference_note": "saldo negativo smoke",
            },
        )
        ok("La salida o ajuste no puede dejar stock negativo." in negative_block_page, "No se bloqueo la salida con saldo negativo")

        inventory_page, _ = admin.text("/inventory")
        ok(stock_name in inventory_page, "El material inventariable desaparecio del indice")
        ok("4.00" in inventory_page or ">4<" in inventory_page, "El saldo final no aparece en el indice tras salidas operativas")

        reorder_page, _ = admin.text("/inventory/reorder")
        ok(stock_name in reorder_page, "El material bajo umbral no aparece en reposicion")
        ok("Stock minimo" in reorder_page, "El material bajo minimo no aparece correctamente senalado")
        ok("4.00" in reorder_page or "4.00 un" in reorder_page, "El saldo actual no aparece en reposicion")
        ok("4.00" in reorder_page or "4" in reorder_page, "La sugerencia de compra no aparece como esperada")

        reorder_all_page, _ = admin.text("/inventory/reorder?show=all")
        ok(ok_name in reorder_all_page, "Un material inventariable sin necesidad no aparece en vista completa")
        ok(ok_name not in reorder_page, "La vista acotada de reposicion incluye materiales OK")
        ok("Normal" in reorder_all_page, "La vista completa no muestra estado OK")

        purchase_from_reorder_page, purchase_from_reorder_resp = admin.text(
            f"/inventory/reorder/{stock_material_id}/purchase-draft",
            {"suggested_qty": "4"},
        )
        reorder_purchase_id = extract(r"/purchases/(\d+)", purchase_from_reorder_resp.geturl(), "reorder_purchase_id", flags=0)
        ok("Reposicion stock" in purchase_from_reorder_page and stock_name in purchase_from_reorder_page, "No se creo el borrador de compra desde reposicion")
        ok("4.00 un" in purchase_from_reorder_page or "4 un" in purchase_from_reorder_page, "La cantidad sugerida no llego al borrador de compra")
        ctx.summary["inventory_material_id"] = stock_material_id
        ctx.summary["inventory_purchase_id"] = purchase_id
        ctx.summary["reorder_purchase_id"] = reorder_purchase_id

    run_step("inventory", "flow", "Material inventariable, movimientos manuales y recepcion de compras", inventory_flow)


def module_attendance(ctx: SmokeContext) -> None:
    admin = ensure_admin_client(ctx)
    fixture = ensure_role_and_qa_user(ctx)
    today = date.today()

    def attendance_flow() -> None:
        kiosk_client = HttpClient.build(ctx.base_url)
        kiosk_page, _ = kiosk_client.text(
            "/attendance/kiosk/punch",
            {
                "username": fixture["qa_username"],
                "password": fixture["qa_password"],
                "event_type": "IN",
                "device_label": "KIOSK-SMOKE",
                "note": "ingreso smoke",
            },
        )
        ok(f"Marcacion IN registrada para {fixture['qa_username']}." in kiosk_page, "El kiosk no registro la marcacion")
        attendance_page, _ = admin.text(
            "/attendance/closures",
            {"year": str(today.year), "month": str(today.month), "notes": "cierre smoke"},
        )
        ok("Asistencia hoy" in attendance_page, "El cierre mensual de asistencia no respondio")
        attendance_export = admin.request(f"/attendance/export?year={today.year}&month={today.month}")
        ok(attendance_export.read().startswith(b"PK"), "La exportacion mensual de asistencia es invalida")

    run_step("attendance", "flow", "Kiosk, cierre mensual y exportacion", attendance_flow)


def module_docs_tools(ctx: SmokeContext) -> None:
    admin = ensure_admin_client(ctx)

    def docs_and_tools_flow() -> None:
        suffix = str(ctx.fixtures.setdefault("suffix", uuid.uuid4().hex[:8]))
        project = ensure_project_fixture(ctx)
        docs_page, _ = admin.text("/docs")
        ok("Base documental minima por proyecto" in docs_page and "swagger" not in docs_page.lower(), "/docs no muestra la UI esperada")
        project_page, _ = admin.text(f"/projects/{project['project_id']}")
        ok(f'/docs?project_id={project["project_id"]}' in project_page, "El proyecto no enlaza al modulo Docs")

        docs_pdf = b"%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF\n"
        pdf_title = f"Documento PDF Smoke {suffix}"
        boundary, payload = multipart(
            {
                "project_id": project["project_id"],
                "family": "planos",
                "doc_type": "arreglo_general",
                "status": "current",
                "usage": "internal",
                "visible_in_workshop": "on",
                "title": pdf_title,
                "description": "documento pdf smoke",
            },
            [("file", f"doc-{suffix}.pdf", "application/pdf", docs_pdf)],
        )
        pdf_detail, pdf_resp = admin.text(
            "/docs/upload",
            data=payload,
            headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
        )
        pdf_doc_id = extract(r"/docs/(\d+)", pdf_resp.geturl(), "pdf_doc_id", flags=0)
        ok(pdf_title in pdf_detail and "Planos" in pdf_detail and "Previsualizar" in pdf_detail, "No se creo el documento PDF")
        pdf_preview, _ = admin.text(f"/docs/{pdf_doc_id}/preview")
        ok("iframe" in pdf_preview and f"/docs/{pdf_doc_id}/file" in pdf_preview, "El preview PDF no quedo embebido en el sistema")
        pdf_inline = admin.request(f"/docs/{pdf_doc_id}/file")
        ok(pdf_inline.read().startswith(b"%PDF"), "La ruta inline del PDF es invalida")
        pdf_download = admin.request(f"/docs/{pdf_doc_id}/download")
        ok(pdf_download.read().startswith(b"%PDF"), "La descarga PDF del documento es invalida")

        docs_dwg = b"AC1027\nDWGSMOKE\n"
        dwg_title = f"Documento DWG Smoke {suffix}"
        boundary, payload = multipart(
            {
                "project_id": project["project_id"],
                "family": "taller_ejecucion",
                "doc_type": "plano_vigente_taller",
                "status": "current",
                "usage": "workshop",
                "visible_in_workshop": "on",
                "title": dwg_title,
                "description": "documento dwg smoke",
            },
            [("file", f"doc-{suffix}.dwg", "application/acad", docs_dwg)],
        )
        dwg_detail, dwg_resp = admin.text(
            "/docs/upload",
            data=payload,
            headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
        )
        dwg_doc_id = extract(r"/docs/(\d+)", dwg_resp.geturl(), "dwg_doc_id", flags=0)
        ok(dwg_title in dwg_detail and "DWG" in dwg_detail and "Previsualizar" in dwg_detail, "No se creo el documento DWG")
        dwg_preview, _ = admin.text(f"/docs/{dwg_doc_id}/preview")
        ok("Previsualizacion CAD no disponible en esta etapa" in dwg_preview and dwg_title in dwg_preview, "La vista DWG no quedo clara para el usuario")
        dwg_download = admin.request(f"/docs/{dwg_doc_id}/download")
        ok(dwg_download.read() == docs_dwg, "La descarga DWG del documento es invalida")

        docs_page, _ = admin.text("/docs")
        ok(pdf_title in docs_page and dwg_title in docs_page and project["project_name"] in docs_page and "Previsualizar" in docs_page, "El listado global de Docs no refleja los documentos cargados")
        project_docs_page, _ = admin.text(f"/docs?project_id={project['project_id']}")
        ok(pdf_title in project_docs_page and dwg_title in project_docs_page, "El filtro por proyecto en Docs no funciona")
        ok("Plano vigente para taller" in project_docs_page or "plano_vigente_taller" in project_docs_page, "El tipo documental no aparece en el listado filtrado")

        edited_pdf_title = f"Documento PDF Editado {suffix}"
        edited_pdf_detail, _ = admin.text(
            f"/docs/{pdf_doc_id}/edit",
            {
                "title": edited_pdf_title,
                "description": "documento pdf editado",
                "status": "delivered",
                "usage": "client",
                "return_to": f"/docs/{pdf_doc_id}",
            },
        )
        ok(edited_pdf_title in edited_pdf_detail and "Entregado" in edited_pdf_detail, "La edicion del documento no se reflejo en el detalle")

        docs_page_after_delete, _ = admin.text(
            f"/docs/{pdf_doc_id}/delete",
            {"return_to": "/docs"},
        )
        ok(edited_pdf_title not in docs_page_after_delete, "El documento eliminado sigue apareciendo en el listado principal")
        trash_page, _ = admin.text("/docs/trash")
        ok(edited_pdf_title in trash_page and "Restaurar" in trash_page, "El documento eliminado no aparece en la papelera")

        restore_page, _ = admin.text(f"/docs/{pdf_doc_id}/restore", {})
        ok("Papelera Docs" in restore_page, "La restauracion no volvio a la papelera")
        docs_page_restored, _ = admin.text("/docs")
        ok(edited_pdf_title in docs_page_restored, "El documento restaurado no volvio al listado principal")

        admin.text(f"/docs/{dwg_doc_id}/delete", {"return_to": "/docs"})
        trash_page, _ = admin.text("/docs/trash")
        ok(dwg_title in trash_page, "El DWG eliminado no llego a la papelera")
        trash_after_permanent, _ = admin.text(f"/docs/{dwg_doc_id}/delete-permanent", {})
        ok(dwg_title not in trash_after_permanent, "El DWG sigue apareciendo tras eliminacion definitiva")
        docs_page_final, _ = admin.text("/docs")
        ok(dwg_title not in docs_page_final, "El DWG eliminado definitivamente sigue apareciendo en Docs")

        docs_models_page, _ = admin.text("/docs/models")
        ok("legacy" in docs_models_page.lower(), "La pantalla legacy de modelos no quedo marcada como transicional")
        tool_name = f"Tool Smoke {suffix}"
        tool_key = f"tool_smoke_{suffix}"
        tool_schema = json.dumps(
            [
                {"name": "mensaje", "label": "Mensaje", "type": "text"},
                {"name": "horas", "label": "Horas", "type": "number"},
                {"name": "modo", "label": "Modo", "type": "select", "options": ["normal", "rapido"]},
            ]
        )
        tools_admin_page, _ = admin.text(
            "/tools/admin/new",
            {
                "key": tool_key,
                "name": tool_name,
                "description": "tool smoke",
                "category": "QA",
                "is_enabled": "on",
                "required_permission_key": "",
                "n8n_webhook_path": "/webhook/qa-smoke",
                "input_schema_json": tool_schema,
                "output_render_mode": "json",
            },
        )
        ok(tool_key in tools_admin_page, "No se creo el tool")
        tool_id = extract(
            rf"<tr><td>{re.escape(tool_key)}</td><td>{re.escape(tool_name)}</td>.*?/tools/admin/(\d+)/edit",
            tools_admin_page,
            "tool_id",
        )
        tools_page, _ = admin.text("/tools")
        ok(tool_name in tools_page, "El tool no aparece en Tools Hub")
        tool_detail, _ = admin.text(f"/tools/{tool_id}")
        ok("Mensaje" in tool_detail and "Horas" in tool_detail and "Modo" in tool_detail, "No se renderizo el schema del tool")
        tool_detail, _ = admin.text(
            f"/tools/{tool_id}/execute",
            {"field_mensaje": "hola smoke", "field_horas": "4", "field_modo": "normal"},
        )
        ok("Historial" in tool_detail, "La ejecucion del tool no volvio al detalle")
        ok(
            any(
                fragment in tool_detail
                for fragment in [
                    "success",
                    "error",
                    "pending",
                    "All connection attempts failed",
                    "Connection refused",
                    "Name or service not known",
                ]
            ),
            "La ejecucion del tool no dejo estado visible",
        )
        ctx.summary["doc_id"] = dwg_doc_id
        ctx.summary["tool_id"] = tool_id

    run_step("docs_tools", "flow", "Docs Hub y Tools Hub", docs_and_tools_flow)

def module_maintenance(ctx: SmokeContext) -> None:
    admin = ensure_admin_client(ctx)
    qa = ensure_qa_client(ctx)
    fixture = ensure_role_and_qa_user(ctx)

    def maintenance_flow() -> None:
        suffix = str(ctx.fixtures.setdefault("suffix", uuid.uuid4().hex[:8]))
        qa.expect_status("/maintenance/equipment", 403)

        equipment_name = f"Equipo Smoke {suffix}"
        equipment_page, _ = admin.text(
            "/maintenance/equipment/new",
            {
                "code": f"EQ-{suffix}".upper(),
                "name": equipment_name,
                "category": "Soldadura",
                "location": "Patio QA",
                "brand": "Miller",
                "model": "XMT",
                "serial_no": f"SER-{suffix}",
                "asset_type": "equipment",
                "maintenance_strategy": "date",
                "notes": "equipo smoke",
            },
        )
        ok(equipment_name in equipment_page, "No se creo el equipo de mantenimiento")
        equipment_id = extract(r"/maintenance/equipment/(\d+)", equipment_page, "maintenance_equipment_id")

        infra_name = f"Tejado Smoke {suffix}"
        infra_page, _ = admin.text(
            "/maintenance/equipment/new",
            {
                "code": f"INF-{suffix}".upper(),
                "name": infra_name,
                "category": "Infraestructura",
                "location": "Galpon QA",
                "asset_type": "infrastructure",
                "maintenance_strategy": "date",
                "notes": "infra smoke",
            },
        )
        ok(infra_name in infra_page and "Infraestructura" in infra_page, "No se creo el activo de infraestructura")
        infra_id = extract(r"/maintenance/equipment/(\d+)", infra_page, "maintenance_infra_id")

        hourmeter_name = f"Compresor Smoke {suffix}"
        hourmeter_page, _ = admin.text(
            "/maintenance/equipment/new",
            {
                "code": f"HM-{suffix}".upper(),
                "name": hourmeter_name,
                "category": "Compresion",
                "location": "Patio energia QA",
                "asset_type": "equipment",
                "maintenance_strategy": "hourmeter",
                "uses_hourmeter": "on",
                "notes": "activo con horometro",
            },
        )
        ok(hourmeter_name in hourmeter_page and "Horometro" in hourmeter_page, "No se creo el activo con horometro")
        hourmeter_equipment_id = extract(r"/maintenance/equipment/(\d+)", hourmeter_page, "maintenance_hourmeter_equipment_id")

        updated_name = f"Equipo Smoke Editado {suffix}"
        equipment_page, _ = admin.text(
            f"/maintenance/equipment/{equipment_id}/edit",
            {
                "code": f"EQ-{suffix}".upper(),
                "name": updated_name,
                "category": "Soldadura",
                "location": "Patio QA Editado",
                "brand": "Miller",
                "model": "XMT-350",
                "serial_no": f"SER-{suffix}",
                "asset_type": "equipment",
                "maintenance_strategy": "date",
                "notes": "equipo smoke editado",
            },
        )
        ok(updated_name in equipment_page and "Patio QA Editado" in equipment_page, "No se actualizo el equipo de mantenimiento")

        reading_page, _ = admin.text(
            f"/maintenance/equipment/{hourmeter_equipment_id}/hourmeter",
            {"reading_value": "120.50", "note": "Lectura inicial smoke"},
        )
        ok("120.50 h" in reading_page and "Lectura inicial smoke" in reading_page, "No se registro la lectura valida de horometro")

        lower_reading_page, _ = admin.text(
            f"/maintenance/equipment/{hourmeter_equipment_id}/hourmeter",
            {"reading_value": "118.00", "note": "Lectura invalida smoke"},
        )
        ok("no puede ser menor" in lower_reading_page.lower(), "No se bloqueo la lectura menor al horometro actual")

        date_plan_name = f"Limpieza mensual {suffix}"
        infra_page, _ = admin.text(
            f"/maintenance/equipment/{infra_id}/plans/new",
            {
                "name": date_plan_name,
                "plan_type": "date",
                "interval_days": "30",
                "last_service_date": (date.today() - timedelta(days=10)).isoformat(),
                "notes": "preventivo por fecha smoke",
                "is_active": "on",
            },
        )
        ok(date_plan_name in infra_page, "No se creo el plan preventivo por fecha")

        hour_plan_name = f"Servicio 250h {suffix}"
        hourmeter_page, _ = admin.text(
            f"/maintenance/equipment/{hourmeter_equipment_id}/plans/new",
            {
                "name": hour_plan_name,
                "plan_type": "hourmeter",
                "interval_hours": "250",
                "last_service_hourmeter": "100",
                "notes": "preventivo por horas smoke",
                "is_active": "on",
            },
        )
        ok(hour_plan_name in hourmeter_page and "350.00 h" in hourmeter_page, "No se creo el plan preventivo por horas")

        preventive_page, _ = admin.text("/maintenance/preventive")
        ok(date_plan_name in preventive_page and infra_name in preventive_page, "El listado preventivo no muestra el plan por fecha")
        ok(hour_plan_name in preventive_page and hourmeter_name in preventive_page, "El listado preventivo no muestra el plan por horometro")

        date_plan_id = extract(r"/maintenance/plans/(\d+)/edit", infra_page, "maintenance_date_plan_id")
        infra_page, _ = admin.text(f"/maintenance/plans/{date_plan_id}/execute", {"return_to": f"/maintenance/equipment/{infra_id}"})
        ok(str(date.today()) in infra_page and str(date.today() + timedelta(days=30)) in infra_page, "La ejecucion del plan por fecha no actualizo ultimo servicio o proximo vencimiento")
        ok("Plan preventivo ejecutado" in infra_page, "La ejecucion del plan por fecha no quedo visible en la ficha")

        hour_plan_id = extract(r"/maintenance/plans/(\d+)/edit", hourmeter_page, "maintenance_hour_plan_id")
        hourmeter_page, _ = admin.text(f"/maintenance/plans/{hour_plan_id}/execute", {"return_to": f"/maintenance/equipment/{hourmeter_equipment_id}"})
        ok("120.50 h" in hourmeter_page and "370.50 h" in hourmeter_page, "La ejecucion del plan por horas no actualizo ultimo servicio o proximo vencimiento")
        ok("Plan preventivo ejecutado" in hourmeter_page, "La ejecucion del plan por horas no quedo visible en la ficha")

        preventive_page, _ = admin.text("/maintenance/preventive")
        ok("370.50 h" in preventive_page and str(date.today() + timedelta(days=30)) in preventive_page, "El listado preventivo no refleja los nuevos vencimientos tras ejecutar")

        request_title = f"Falla Smoke {suffix}"
        request_page, request_resp = admin.text(
            "/maintenance/requests/new",
            {
                "equipment_id": equipment_id,
                "title": request_title,
                "problem_description": "No enciende despues de prueba smoke",
                "service_mode": "external",
                "priority": "high",
                "assigned_to_user_id": fixture["qa_user_id"],
                "target_date": date.today().isoformat(),
                "external_vendor_name": "Proveedor Smoke SpA",
            },
        )
        request_id = extract(r"/maintenance/requests/(\d+)", request_resp.geturl(), "maintenance_request_id", flags=0)
        ok(request_title in request_page and "Externa" in request_page, "No se creo la solicitud de mantenimiento")
        ok("Alta" in request_page and fixture["qa_username"] in request_page, "No se reflejo prioridad o asignacion en el detalle")
        ok("Proveedor Smoke SpA" in request_page, "No se reflejo el proveedor externo")

        request_page, _ = admin.text(
            f"/maintenance/requests/{request_id}/edit",
            {
                "equipment_id": equipment_id,
                "title": request_title,
                "problem_description": "No enciende despues de prueba smoke y corte electrico",
                "service_mode": "external",
                "priority": "urgent",
                "assigned_to_user_id": fixture["qa_user_id"],
                "target_date": date.today().isoformat(),
                "external_vendor_name": "Proveedor Smoke SpA",
            },
        )
        ok("Urgente" in request_page and fixture["qa_username"] in request_page, "No se actualizo prioridad o asignado")

        filtered_page, _ = admin.text("/maintenance/requests?status=open&service_mode=external&priority=urgent")
        ok(request_title in filtered_page, "El filtro de solicitudes no encontro la solicitud esperada")
        ok("Proveedor Smoke SpA" in filtered_page, "El listado no muestra proveedor externo")

        request_page, _ = admin.text(f"/maintenance/requests/{request_id}/status", {"status": "in_progress"})
        ok("En curso" in request_page, "La solicitud no paso a en curso")

        in_progress_page, _ = admin.text("/maintenance/requests?status=in_progress&service_mode=external")
        ok(request_title in in_progress_page, "El filtro por estado o modalidad no refleja la solicitud en curso")

        resolution_note = "Se reemplazo fusible y quedo operativa"
        request_page, _ = admin.text(
            f"/maintenance/requests/{request_id}/status",
            {"status": "resolved", "resolution_summary": resolution_note},
        )
        ok("Resuelta" in request_page, "La solicitud no paso a resuelta")
        ok(resolution_note in request_page, "No se guardo el resumen de resolucion")
        ok("Urgente" in request_page and fixture["qa_username"] in request_page, "El detalle perdio contexto operativo tras resolver")

        equipment_detail, _ = admin.text(f"/maintenance/equipment/{equipment_id}")
        ok(updated_name in equipment_detail, "La ficha del activo no refleja el nombre actualizado")
        ok(request_title in equipment_detail, "La ficha del activo no muestra la solicitud reciente")
        ok("Proveedor Smoke SpA" in equipment_detail, "La ficha del activo no muestra la atencion externa")
        ok("Urgente" in equipment_detail, "La ficha del activo no muestra la prioridad actual")

        hourmeter_detail, _ = admin.text(f"/maintenance/equipment/{hourmeter_equipment_id}")
        ok("120.50 h" in hourmeter_detail, "La ficha del activo con horometro no muestra la lectura actual")
        ok(hour_plan_name in hourmeter_detail and "Faltan 250.00 h" in hourmeter_detail, "La ficha del activo no muestra el contexto preventivo por horas")

        infra_detail, _ = admin.text(f"/maintenance/equipment/{infra_id}")
        ok(date_plan_name in infra_detail, "La ficha del activo de infraestructura no muestra el plan por fecha")

        ctx.summary["maintenance_equipment_id"] = equipment_id
        ctx.summary["maintenance_request_id"] = request_id
        ctx.summary["maintenance_infrastructure_id"] = infra_id
        ctx.summary["maintenance_hourmeter_equipment_id"] = hourmeter_equipment_id

    run_step("maintenance", "flow", "Correctivo, infraestructura, horometro y preventivo basico", maintenance_flow)

def module_security(ctx: SmokeContext) -> None:
    admin = ensure_admin_client(ctx)

    def forced_password_flow() -> None:
        suffix = str(ctx.fixtures["suffix"])
        role_id = ensure_role_and_qa_user(ctx)["role_id"]
        force_username = f"force_{suffix}"
        force_email = f"{force_username}@local.test"
        force_initial_password = f"Temp{suffix}!1"
        force_new_password = f"Temp{suffix}!2"
        users_page, _ = admin.text(
            "/admin/users/new",
            {
                "username": force_username,
                "email": force_email,
                "password": force_initial_password,
                "role_id": role_id,
                "is_active": "on",
                "must_change_password": "on",
            },
        )
        ok(force_username in users_page, "No se creo el usuario forzado")
        kiosk_client = HttpClient.build(ctx.base_url)
        blocked_page, _ = kiosk_client.text(
            "/attendance/kiosk/punch",
            {
                "username": force_username,
                "password": force_initial_password,
                "event_type": "IN",
                "device_label": "KIOSK-SMOKE",
                "note": "bloqueo smoke",
            },
        )
        ok("Debe cambiar su clave antes de usar el kiosk." in blocked_page, "El kiosk no bloqueo el usuario forzado")
        forced_user = HttpClient.build(ctx.base_url)
        password_page, password_resp = forced_user.text(
            "/login",
            {"username": force_username, "password": force_initial_password},
        )
        ok(password_resp.geturl().endswith("/profile/password"), "No se forzo el cambio de clave")
        ok("Cambiar contrasena" in password_page, "No se renderizo la pagina de cambio de clave")
        dashboard_after_change, _ = forced_user.text(
            "/profile/password",
            {
                "current_password": force_initial_password,
                "new_password": force_new_password,
                "confirm_password": force_new_password,
            },
        )
        ok("Dashboard" in dashboard_after_change, "No se pudo completar el cambio de clave")
        kiosk_ok_page, _ = kiosk_client.text(
            "/attendance/kiosk/punch",
            {
                "username": force_username,
                "password": force_new_password,
                "event_type": "IN",
                "device_label": "KIOSK-SMOKE",
                "note": "post cambio smoke",
            },
        )
        ok(f"Marcacion IN registrada para {force_username}." in kiosk_ok_page, "El kiosk no permitio el acceso tras cambiar clave")
        attendance_page, _ = admin.text("/attendance")
        void_id = extract(rf"/attendance/(\d+)/void.*?{re.escape(force_username)}", attendance_page, "attendance_event_id")
        admin.text(f"/attendance/{void_id}/void", {"reason": "smoke void"})
        audit_page, _ = admin.text("/admin/audit")
        ok("docs_file" in audit_page or "docs_model" in audit_page, "La auditoria no refleja acciones de docs")
        ok("tool" in audit_page, "La auditoria no refleja acciones de tools")
        ok("smoke void" in audit_page, "La anulacion de asistencia no quedo auditada")

    run_step("security", "forced_password_and_audit", "Cambio forzado de clave, kiosk y auditoria", forced_password_flow)


MODULE_HANDLERS: dict[str, tuple[str, Callable[[SmokeContext], None]]] = {
    "admin_shell": ("Admin y shell", module_admin_shell),
    "budgets": ("Presupuestos", module_budgets),
    "production": ("Produccion", module_production),
    "purchases_finance": ("Compras y finanzas", module_purchases_finance),
    "inventory": ("Inventario", module_inventory),
    "maintenance": ("Mantenimiento", module_maintenance),
    "attendance": ("Asistencia", module_attendance),
    "docs_tools": ("Docs y tools", module_docs_tools),
    "security": ("Seguridad y auditoria", module_security),
}


def main() -> int:
    parser = argparse.ArgumentParser(description="Smoke tests HTTP para CONAVRE DB")
    parser.add_argument("--base-url", default="http://localhost:8000")
    parser.add_argument("--username", default="admin")
    parser.add_argument("--password", default="admin123")
    parser.add_argument("--wait-seconds", type=int, default=60)
    parser.add_argument("--modules", default="")
    parser.add_argument("--report-file", default="")
    args = parser.parse_args()

    selected_modules = parse_modules(args.modules)
    report_path = Path(args.report_file) if args.report_file else None
    ctx = SmokeContext(
        base_url=args.base_url,
        username=args.username,
        password=args.password,
        report_path=report_path,
        selected_modules=selected_modules,
    )
    ctx.write_report("running")

    try:
        wait_for_login(args.base_url, args.wait_seconds)
        for module in selected_modules:
            label, handler = MODULE_HANDLERS[module]
            run_module(ctx, module, label, handler)
    except SmokeFailure as exc:
        ctx.write_report("error", exc)
        print(f"SMOKE_CONTEXT module={exc.module} step={exc.step} category={exc.category}", file=sys.stderr)
        print(f"SMOKE_CONAVRE_FAIL: {exc}", file=sys.stderr)
        return 1
    except Exception as exc:
        failure = SmokeFailure("unexpected", "unhandled", "app", str(exc) or exc.__class__.__name__)
        ctx.write_report("error", failure)
        print(f"SMOKE_CONTEXT module={failure.module} step={failure.step} category={failure.category}", file=sys.stderr)
        print(f"SMOKE_CONAVRE_FAIL: {failure}", file=sys.stderr)
        raise

    ctx.write_report("ok")
    print_section("Resumen")
    print("SMOKE_CONAVRE_OK")
    print(f"selected_modules={','.join(selected_modules)}")
    print(f"completed_modules={','.join(ctx.completed_modules)}")
    for key in sorted(ctx.summary):
        print(f"{key}={ctx.summary[key]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
