# CONAVRE DB

Sistema interno monolitico para operaciones de Astillero CONAVRE.

## Stack

- Python 3.12
- FastAPI
- PostgreSQL
- SQLAlchemy 2.x
- Alembic
- Jinja2
- SessionMiddleware
- Docker / docker compose
- httpx
- openpyxl
- reportlab

## Modulos incluidos

- Admin, roles, permisos y auditoria
- Clientes, proyectos, materiales y presupuestos
- Produccion, tareas, HH y planificacion
- Compras y finanzas
- Inventario y recepcion desde compras
- Mantenimiento preventivo y correctivo
- Asistencia / kiosk
- Docs Hub
- Tools Hub via n8n
- Assistant interno con acciones seguras y trazabilidad

## Estructura actual del sistema

La app sigue siendo un monolito, pero ya no vive en dos archivos gigantes unicos. La estructura actual importa para cualquier chat Codex que vaya a tocar codigo.

### Routers

Estado actual de `app/routers/`:

- [web.py](C:/prog/Database/app/routers/web.py): router ensamblador y bloque remanente compartido. Sigue conteniendo shell, admin, clientes/proyectos/materiales, presupuestos, produccion, compras/finanzas, assistant y algunos helpers/exportes.
- [web_shared.py](C:/prog/Database/app/routers/web_shared.py): helpers HTTP/Jinja compartidos.
- [web_domains/attendance.py](C:/prog/Database/app/routers/web_domains/attendance.py)
- [web_domains/docs.py](C:/prog/Database/app/routers/web_domains/docs.py)
- [web_domains/inventory.py](C:/prog/Database/app/routers/web_domains/inventory.py)
- [web_domains/maintenance.py](C:/prog/Database/app/routers/web_domains/maintenance.py)
- [web_domains/tools.py](C:/prog/Database/app/routers/web_domains/tools.py)

Dominios ya extraidos a `web_domains/`:
- `attendance`
- `docs`
- `inventory`
- `maintenance`
- `tools`

### CRUD

Estado actual de `app/crud/`:

- [__init__.py](C:/prog/Database/app/crud/__init__.py): fachada compatible. Punto sensible.
- [core.py](C:/prog/Database/app/crud/core.py): remanente transicional. Punto sensible.
- [shared.py](C:/prog/Database/app/crud/shared.py): helpers numericos/transversales.
- [attendance.py](C:/prog/Database/app/crud/attendance.py)
- [budgets_projects.py](C:/prog/Database/app/crud/budgets_projects.py)
- [docs.py](C:/prog/Database/app/crud/docs.py)
- [finance_purchases.py](C:/prog/Database/app/crud/finance_purchases.py)
- [inventory.py](C:/prog/Database/app/crud/inventory.py)
- [maintenance.py](C:/prog/Database/app/crud/maintenance.py)
- [tools.py](C:/prog/Database/app/crud/tools.py)

Dominios ya extraidos de `core.py` a modulos propios:
- `attendance`
- `budgets_projects`
- `docs`
- `finance_purchases`
- `inventory`
- `maintenance`
- `tools`

Que sigue vivo en `core.py`:
- admin / security
- shell / dashboard
- clients / projects / materials
- production setup y production
- constantes transversales
- lookups compartidos
- helpers transicionales como `store_upload` y `_status_breakdown`

### Zonas sensibles activas

Estas rutas siguen requiriendo mas cuidado que el resto:

- [app/routers/web.py](C:/prog/Database/app/routers/web.py)
- [app/crud/__init__.py](C:/prog/Database/app/crud/__init__.py)
- [app/crud/core.py](C:/prog/Database/app/crud/core.py)
- [app/assistant_service.py](C:/prog/Database/app/assistant_service.py)
- [app/routers/web_shared.py](C:/prog/Database/app/routers/web_shared.py)

Motivo:
- concentran compatibilidad hacia atras
- ensamblan dominios multiples
- un cambio pequeno puede romper imports o flujo transversal

## Arranque rapido

```bash
docker compose up --build
```

Abrir [http://localhost:8000](http://localhost:8000)

Credenciales bootstrap:

- usuario: `admin`
- clave: `admin123`

## Health checks operativos

La app expone dos senales minimas de estado:

- `GET /health`: responde si la app esta viva y resume storage + ultimo smoke. Si el ultimo smoke fallo o esta viejo, devuelve `degraded`.
- `GET /ready`: valida readiness real de operacion. Revisa DB y storage critico. Devuelve `503` si la app no deberia considerarse lista.

Ejemplos:

```powershell
Invoke-WebRequest -UseBasicParsing http://localhost:8000/health
Invoke-WebRequest -UseBasicParsing http://localhost:8000/ready
```

Si `/health` queda degradado por smoke stale:
- revisar [last-smoke-status.json](C:/prog/Database/storage/alerts/last-smoke-status.json)
- correr smoke modular del dominio tocado si el cambio fue acotado
- correr smoke completo si hubo cambios en hotspots, runners o fachada compartida
- no asumir fallo funcional hasta revisar `checked_at`, `failed_module` y `failure_category`

## Smoke tests operativos

Con la app ya levantada, se puede validar el flujo principal completo con:

Si existe `storage/secure/smoke_task_credential.xml`, el runner usa ese secreto cifrado. Si no existe, cae en las credenciales bootstrap `admin / admin123`.

```powershell
.\smoke_tests_conavre.cmd
```

Opciones equivalentes:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\smoke_tests_conavre.ps1
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\run_smoke_with_log.ps1
```

Parametros operativos:

- `-BaseUrl http://localhost:8000`
- `-Username admin`
- `-Password admin123`
- `-WaitSeconds 60`
- `-Modules admin_shell,budgets,production,purchases_finance,inventory,maintenance,attendance,docs_tools,security`

### Modulos smoke disponibles

- `admin_shell`
- `budgets`
- `production`
- `purchases_finance`
- `inventory`
- `maintenance`
- `attendance`
- `docs_tools`
- `security`

### Ruta corta de validacion por modulo

- cambios en `attendance`: `-Modules attendance`
- cambios en `docs` o `tools`: `-Modules docs_tools`
- cambios en `inventory` o recepcion de compras: `-Modules inventory`
- cambios en `maintenance`: `-Modules maintenance`
- cambios en compras/finanzas: `-Modules purchases_finance`
- cambios en shell/admin/permisos/runners: `-Modules admin_shell,security`
- cambios en hotspots como `web.py`, `crud/__init__.py`, `crud/core.py` o `web_shared.py`: smoke modular relevante y luego smoke completo

Ejemplos de ejecucion parcial:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\smoke_tests_conavre.ps1 -Modules budgets
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\run_smoke_with_log.ps1 -Modules inventory,docs_tools
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\run_smoke_with_log.ps1 -Modules maintenance,security
```

El smoke general sigue cubriendo:

- login admin, shell de administracion y usuario QA con validacion `403`
- cliente -> proyecto -> presupuesto -> capitulo -> costos -> export PDF/XLSX -> duplicado
- produccion -> tarea -> HH -> submit -> approve -> plan diario/semanal -> cierre -> desviacion
- compra -> aprobacion -> conversion a finanzas -> adjunto -> export XLSX
- inventario -> material stock -> movimientos -> recepcion parcial/total desde compras -> reposicion
- mantenimiento -> alta de equipos -> planes preventivos -> ejecucion -> solicitudes correctivas
- asistencia kiosk -> cierre mensual -> export XLSX
- docs -> upload/download PDF y DWG -> preview -> trash/restore segun modulo
- tools -> alta -> render dinamico -> ejecucion con resultado o error controlado si n8n no esta disponible
- cambio forzado de clave, bloqueo del kiosk hasta actualizarla y revision basica de auditoria

### Validacion del assistant

El assistant interno no se considera parte del smoke HTML diario principal. Se valida con una rutina separada porque depende de permisos, n8n y contratos de acciones seguras.

Criterio operativo recomendado:
- smoke diario general para la app monolitica
- validacion del assistant despues de cambios en [app/assistant_service.py](C:/prog/Database/app/assistant_service.py), flujos n8n o tools conectados
- validacion del assistant antes de merge si el sprint toca assistant, tools o permisos asociados

## Logs, alertas y estado persistido

El runner con log deja artefactos en:

- `storage/logs/smoke-YYYYMMDD-HHMMSS.log`: salida completa del run
- `storage/alerts/smoke-report-YYYYMMDD-HHMMSS.json`: reporte estructurado con modulos, paso fallido y categoria
- `storage/alerts/last-smoke-status.json`: ultimo estado consolidado para dashboard/operacion
- `storage/alerts/last-smoke-success.txt`
- `storage/alerts/last-smoke-failure.txt`
- `storage/alerts/smoke-failure-YYYYMMDD-HHMMSS.txt`

Campos clave en `last-smoke-status.json`:

- `status`
- `checked_at`
- `selected_modules`
- `completed_modules`
- `failed_module`
- `failed_step`
- `failure_category`
- `operator_hint`
- `log_path`
- `report_path`

Categorias de falla esperadas:

- `connectivity`: la app no responde o no es alcanzable
- `credentials`: usuario/clave/credencial tecnica no validan
- `flow`: el flujo funcional no cumple una expectativa del smoke
- `app`: error interno, DB o comportamiento no esperado de la app

## Tarea programada diaria

Para registrar o actualizar la tarea diaria de smoke tests en Windows Task Scheduler:

```powershell
.\register_smoke_task.cmd
```

Por defecto queda programada a las `03:30` hora local. Para cambiar la hora:

```powershell
.\register_smoke_task.cmd 04:15
```

Para forzar rotacion de la clave del usuario tecnico `smoke_bot` durante el registro:

```powershell
.\register_smoke_task.cmd rotate
.\register_smoke_task.cmd 04:15 rotate
```

La tarea creada se llama `Conavre-SmokeTests-Daily` y ejecuta [run_smoke_with_log.cmd](C:/prog/Database/run_smoke_with_log.cmd). Durante el registro se crea o actualiza el usuario tecnico `smoke_bot`, se guarda su clave protegida en `storage/secure/smoke_task_credential.xml` y la tarea queda sin password visible en la linea de comando.

## Variables relevantes

- `DATABASE_URL`
- `SECRET_KEY`
- `BOOTSTRAP_ADMIN_USERNAME`
- `BOOTSTRAP_ADMIN_PASSWORD`
- `BOOTSTRAP_ADMIN_EMAIL`
- `DEFAULT_CURRENCY`
- `FINANCE_UPLOAD_DIR`
- `DOCS_UPLOAD_DIR`
- `N8N_BASE_URL`
- `N8N_AUTOMATION_KEY`
- `SMOKE_ALERT_WEBHOOK_URL`
- `SMOKE_ALERT_WEBHOOK_TOKEN`
- `SMOKE_ALERT_WEBHOOK_TIMEOUT_SECONDS`
- `SMOKE_ALERT_NOTIFY_RECOVERY`

## Flujo de esquema

El esquema real se gestiona solo con Alembic.

- `start.sh` ejecuta `alembic upgrade head`
- `app.main` vuelve a asegurar `alembic upgrade head` en startup
- no se usa `Base.metadata.create_all()`

## Desarrollo local sin Docker

Instalar dependencias y exportar una `DATABASE_URL` de PostgreSQL valida.

```bash
pip install -r requirements.txt
alembic upgrade head
uvicorn app.main:app --reload
```

## Operacion y guias de trabajo

- [Mapa operativo multiagente](C:/prog/Database/docs/multiagent_v1_map.md)
- [Checklists de validacion por modulo](C:/prog/Database/docs/multiagent_v1_checklists.md)
- [QA, observabilidad y hardening operativo](C:/prog/Database/docs/qa_observability_hardening.md)
- [Assistant IA + n8n](C:/prog/Database/docs/assistant_ia_n8n_v1.md)

