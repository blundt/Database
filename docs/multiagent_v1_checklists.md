# Baseline Multiagente v1 - Checklists de Validacion por Modulo

## Regla comun antes de merge

Cada chat debe cumplir esto antes de pedir merge:
- `python -m compileall app`
- Revisar que no haya tocado archivos fuera de ownership sin aprobacion del integrador
- Confirmar que no movio rutas existentes ni rompio redirects operativos
- Confirmar que las validaciones nuevas usan flash claro + redirect estable
- Confirmar si el cambio requiere smoke modular por area y luego smoke general
- Revisar `/ready` si se tocaron rutas operativas, runners, health checks o storage
- Dejar nota breve de archivos tocados, comando de validacion usado y riesgo residual

## Ruta de validacion por modulo

Modulos disponibles en `scripts/smoke_tests_conavre.py`:
- `admin_shell`
- `budgets`
- `production`
- `purchases_finance`
- `inventory`
- `maintenance`
- `attendance`
- `docs_tools`
- `security`

Regla operativa:
- si el cambio es acotado y vive en un modulo ya extraido, correr primero el smoke modular del area tocada
- si el cambio entra en hotspots como `app/routers/web.py`, `app/crud/__init__.py`, `app/crud/core.py`, `app/assistant_service.py` o `app/routers/web_shared.py`, correr smoke modular relevante y luego `./smoke_tests_conavre.cmd`
- si el cambio toca assistant o n8n, agregar validacion dedicada del assistant ademas del smoke general cuando corresponda

## Cuando usar cada chat

Usar chat Arquitectura / Modularizacion cuando:
- el cambio toca `app/routers/web.py`
- el cambio toca `app/crud/__init__.py`
- el cambio toca `app/crud/core.py`
- hay que extraer o reubicar codigo entre modulos
- hay riesgo de imports circulares o ruptura de fachada `crud`

Usar chat QA / Hardening cuando:
- el cambio toca `scripts/`
- el cambio toca health/readiness
- el cambio toca logs, alertas o documentacion operativa
- hay que mejorar smoke o triage de fallos

Usar chat funcional de dominio cuando:
- el cambio queda contenido en un modulo extraido o en templates del dominio
- no requiere mover codigo transversal
- no toca hotspots compartidos

## Archivos a tocar / evitar por dominio

### Presupuestos / Proyectos

Tocar preferentemente:
- [app/crud/budgets_projects.py](C:/prog/Database/app/crud/budgets_projects.py)
- templates `clients/*`, `projects/*`, `materials/*`, `budgets/*`
- bloque remanente correspondiente en [app/routers/web.py](C:/prog/Database/app/routers/web.py) solo si es necesario

Evitar sin integrador:
- [app/crud/__init__.py](C:/prog/Database/app/crud/__init__.py)
- [app/crud/core.py](C:/prog/Database/app/crud/core.py)
- [app/routers/web_shared.py](C:/prog/Database/app/routers/web_shared.py)

Smoke recomendado:
- `-Modules budgets`

### Produccion

Tocar preferentemente:
- templates `production/*`
- bloque remanente correspondiente en [app/routers/web.py](C:/prog/Database/app/routers/web.py)
- bloque remanente correspondiente en [app/crud/core.py](C:/prog/Database/app/crud/core.py)

Evitar sin integrador:
- [app/crud/__init__.py](C:/prog/Database/app/crud/__init__.py)
- [app/routers/web_shared.py](C:/prog/Database/app/routers/web_shared.py)

Smoke recomendado:
- `-Modules production`

### Compras / Finanzas

Tocar preferentemente:
- [app/crud/finance_purchases.py](C:/prog/Database/app/crud/finance_purchases.py)
- templates `purchases/*`, `finance/*`
- bloque remanente correspondiente en [app/routers/web.py](C:/prog/Database/app/routers/web.py)

Evitar sin integrador:
- [app/crud/__init__.py](C:/prog/Database/app/crud/__init__.py)
- [app/crud/core.py](C:/prog/Database/app/crud/core.py)
- [app/crud/inventory.py](C:/prog/Database/app/crud/inventory.py) salvo cruce explicito

Smoke recomendado:
- `-Modules purchases_finance`
- si el cambio toca recepcion o reorder, sumar `-Modules inventory`

### Inventario

Tocar preferentemente:
- [app/routers/web_domains/inventory.py](C:/prog/Database/app/routers/web_domains/inventory.py)
- [app/crud/inventory.py](C:/prog/Database/app/crud/inventory.py)
- templates `inventory/*`

Evitar sin integrador:
- [app/crud/__init__.py](C:/prog/Database/app/crud/__init__.py)
- [app/crud/core.py](C:/prog/Database/app/crud/core.py)
- [app/crud/finance_purchases.py](C:/prog/Database/app/crud/finance_purchases.py) salvo cruce compra/recepcion

Smoke recomendado:
- `-Modules inventory`
- si se toca reorder o recepcion desde compra, sumar `-Modules purchases_finance`

### Mantenimiento

Tocar preferentemente:
- [app/routers/web_domains/maintenance.py](C:/prog/Database/app/routers/web_domains/maintenance.py)
- [app/crud/maintenance.py](C:/prog/Database/app/crud/maintenance.py)
- templates `maintenance/*`

Evitar sin integrador:
- hotspots compartidos

Smoke recomendado:
- `-Modules maintenance`

### Asistencia

Tocar preferentemente:
- [app/routers/web_domains/attendance.py](C:/prog/Database/app/routers/web_domains/attendance.py)
- [app/crud/attendance.py](C:/prog/Database/app/crud/attendance.py)
- templates `attendance/*`

Smoke recomendado:
- `-Modules attendance`

### Docs / Tools

Tocar preferentemente:
- [app/routers/web_domains/docs.py](C:/prog/Database/app/routers/web_domains/docs.py)
- [app/routers/web_domains/tools.py](C:/prog/Database/app/routers/web_domains/tools.py)
- [app/crud/docs.py](C:/prog/Database/app/crud/docs.py)
- [app/crud/tools.py](C:/prog/Database/app/crud/tools.py)
- templates `docs/*`, `tools/*`

Smoke recomendado:
- `-Modules docs_tools`

### Assistant

Tocar preferentemente:
- [app/assistant_service.py](C:/prog/Database/app/assistant_service.py)
- docs y vistas asociadas al assistant

Regla:
- no considerar el assistant cubierto solo por el smoke HTML diario
- requiere validacion dedicada del assistant si se tocan parsing, permisos, preview o ejecucion

## Checklist funcional por modulo

### Clientes / Proyectos / Materiales / Presupuestos
- Crear o editar proyecto sin perder acceso a su detalle
- Desde proyecto, CTA a presupuesto / tarea / compra / gasto visibles y correctos
- Crear presupuesto, editar estado, abrir detalle y exportar PDF/XLSX
- Crear capitulo, editarlo y eliminarlo con confirmacion
- Verificar que forms mantengan labels claros, orden natural y CTA primario visible
- Si se toco markup sensible, correr `-Modules budgets` antes del smoke general

### Produccion
- Crear tarea desde backlog y desde proyecto con preseleccion coherente
- Editar tarea y verificar responsable, estado y capitulo
- Crear HH, editarla, enviarla, aprobarla y rechazarla con motivo
- Confirmar que task/time entry/planning filtran por proyecto cuando corresponde
- Crear plan diario y semanal con horas positivas
- Crear cierre semanal y registrar desviacion
- Revisar que `time_entries.html` mantenga compatibilidad con smoke si se toca

### Compras + Finanzas
- Crear solicitud, agregar item, enviar, aprobar o rechazar
- Confirmar que CTA visibles dependan del estado real de la solicitud
- Convertir compra aprobada a movimiento financiero
- Crear / editar movimiento financiero y subir adjunto
- Contabilizar y anular con confirmacion
- Exportar XLSX financiero
- Si se toca `purchases/detail.html`, revisar compatibilidad con smoke

### Inventario
- Crear material inventariable y material no inventariable de control
- Registrar entrada, salida y ajuste sin dejar saldo inconsistente
- Validar alerta de stock bajo y punto de pedido
- Recepcionar compra parcial y total desde compras
- Validar bloqueo de sobre-recepcion, item no inventariable e item sin material
- Crear borrador de reposicion desde alerta de reorder
- Si se toca `materials/list.html`, `inventory/detail.html` o recepcion en compras, revisar compatibilidad con smoke

### Mantenimiento
- Alta de equipo, infraestructura y equipo con horometro
- Crear y ejecutar plan preventivo por fecha y por horas
- Confirmar proximo vencimiento y ultimo servicio despues de ejecutar
- Crear, editar y seguir solicitud correctiva
- Revisar listados `preventive`, `backlog` y detalle de equipo si hubo cambios

### Asistencia
- Kiosk registra IN y OUT con mensajes correctos
- Kiosk bloquea doble marcacion consecutiva
- Anular marcacion exige motivo
- Cierre mensual vuelve al periodo correcto
- Exporte mensual usa query string valida
- Si se toca `attendance/index.html`, revisar compatibilidad con smoke

### Docs / Tools
- Docs: upload PDF/DWG, apertura de detalle, preview y download
- Tools: alta, edicion, render del formulario y ejecucion controlada
- Si cambia la serializacion o los links del hub, correr `-Modules docs_tools`

### Admin / Seguridad / Parametros
- Roles, permisos y usuarios siguen accesibles
- Cambio de clave y flujo de password obligatorio intactos
- Dashboard sigue visible con estado de smoke
- Health checks `/health` y `/ready` responden si se tocaron senales operativas
- Si se cambian runners, estado persistido o acceso, correr `-Modules admin_shell,security`

## Si /health queda degradado por smoke stale

1. Revisar [storage/alerts/last-smoke-status.json](C:/prog/Database/storage/alerts/last-smoke-status.json).
2. Confirmar si el problema es solo `checked_at` viejo o si tambien hay `failed_module` / `failure_category`.
3. Si el cambio fue acotado, correr primero el smoke modular del dominio tocado.
4. Si el cambio entro en hotspots o en la fachada compatible, correr luego smoke completo.
5. No cerrar merge dejando `/health` degradado sin explicar causa y evidencia del ultimo run.

## Checklist del integrador antes de merge final

- Releer diffs de [app/routers/web.py](C:/prog/Database/app/routers/web.py), [app/crud/__init__.py](C:/prog/Database/app/crud/__init__.py), [app/crud/core.py](C:/prog/Database/app/crud/core.py) y [app/assistant_service.py](C:/prog/Database/app/assistant_service.py) por seccion, no solo por archivo completo
- Confirmar que el ownership se haya respetado
- Correr `python -m compileall app`
- Correr smoke general `./smoke_tests_conavre.cmd`
- Si hubo cambios acotados por modulo, correr primero el smoke modular correspondiente
- Si hubo cambios del assistant, agregar validacion dedicada del assistant antes del merge
- Revisar `storage/alerts/last-smoke-status.json` y confirmar que no quedaron fallos viejos ocultando el ultimo run
- Si fallo smoke, revisar primero `failure_category`, `failed_module`, `failed_step`, redirects de create/update, textos/HTML usados por el smoke y `/ready`

## Riesgos abiertos que deben escalarse siempre

Escalar al integrador antes de merge si ocurre cualquiera de estos casos:
- Necesidad de tocar `app/models.py`
- Necesidad de crear migracion Alembic
- Necesidad de tocar `app/auth.py`, `app/templates/base.html` o `app/static/style.css`
- Cambio de ruta HTML, redirect principal o semantica de estado
- Refactor que mueve codigo entre `web.py`, `web_domains/`, `crud/__init__.py` o `core.py`
- Cambios en templates con compatibilidad smoke heredada
- Cambios en `app/assistant_service.py` que mezclen parsing, permisos y ejecucion en el mismo sprint sin validacion dedicada
- Falla sistemica de `/ready` o degradacion persistente de `/health` despues de cambios locales

