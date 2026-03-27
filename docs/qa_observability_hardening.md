# QA, Observabilidad y Hardening Operativo

## Auditoria breve del estado base

Fortalezas detectadas en la baseline antes de endurecer:

- Ya existia un smoke funcional de punta a punta.
- Ya habia runners operativos y tarea programada diaria.
- Ya existian logs, alertas y estado persistido para dashboard.
- Ya habia documentacion de ownership y checklist multiagente.

Brechas operativas detectadas:

- La validacion estaba muy concentrada en un unico script sin cortes claros por area.
- Cuando algo fallaba, faltaba separar modulo, paso y tipo de falla.
- El estado persistido no siempre alcanzaba para distinguir conectividad, credenciales, app o flujo.
- No habia una señal HTTP minima de `health` / `ready` para chequeo rapido.
- Parte del smoke dependia de HTML exacto y filas muy especificas.
- Faltaba una guia unica para staging, backup/restore, recovery y merge multiagente.

## Comandos recomendados

Smoke general:

```powershell
.\smoke_tests_conavre.cmd
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\run_smoke_with_log.ps1
```

Smoke modular:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\smoke_tests_conavre.ps1 -Modules budgets
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\run_smoke_with_log.ps1 -Modules production,purchases_finance
```

Health checks:

```powershell
Invoke-WebRequest -UseBasicParsing http://localhost:8000/health
Invoke-WebRequest -UseBasicParsing http://localhost:8000/ready
```

Validacion minima previa a merge:

```powershell
python -m compileall app
.\smoke_tests_conavre.cmd
```

## Como interpretar un fallo de smoke

Orden recomendado:

1. Abrir `storage/alerts/last-smoke-status.json`.
2. Revisar `failure_category`, `failed_module`, `failed_step` y `operator_hint`.
3. Abrir el `report_path` si existe para ver modulos completados y duracion.
4. Abrir el `log_path` para el detalle completo del run.
5. Confirmar si `/health` esta `degraded` o si `/ready` devolvio `503`.

Lectura por categoria:

- `connectivity`: revisar `docker compose ps`, arranque de la app, reachability de `/login`, puertos y host.
- `credentials`: revisar `storage/secure/smoke_task_credential.xml` y re-registrar la tarea si hace falta.
- `flow`: revisar el modulo y el paso fallado antes de asumir un problema global.
- `app`: revisar log, traceback, DB connectivity y storage critico.

## Estado persistido esperado

`storage/alerts/last-smoke-status.json` debe responder estas preguntas rapido:

- cual fue el ultimo resultado
- cuando corrio
- que modulos se pidieron
- cuales terminaron bien
- que modulo y paso fallaron
- donde esta el log
- donde esta el reporte JSON
- que accion operativa conviene intentar primero

## Convencion de artefactos

- `storage/logs/smoke-YYYYMMDD-HHMMSS.log`: transcript completo.
- `storage/alerts/smoke-report-YYYYMMDD-HHMMSS.json`: reporte estructurado del run.
- `storage/alerts/smoke-failure-YYYYMMDD-HHMMSS.txt`: resumen para operador.
- `storage/alerts/last-smoke-success.txt`: ultimo OK.
- `storage/alerts/last-smoke-failure.txt`: ultimo error.
- `storage/alerts/last-smoke-status.json`: ultimo estado consolidado.

## Staging y validacion previa a produccion

Staging minimo recomendado para esta baseline:

- misma imagen/app que produccion
- PostgreSQL aislado de produccion
- variables criticas equivalentes
- storage montado separado
- smoke general completo despues de deploy
- smoke modular si el cambio fue acotado a un area

Secuencia recomendada:

1. `python -m compileall app`
2. levantar staging
3. `GET /ready`
4. smoke modular del area tocada
5. smoke general completo
6. recien despues habilitar merge o deploy

## Backup y restore basicos

Backup minimo recomendado antes de cambios de riesgo operativo:

- dump de PostgreSQL
- copia de `storage/docs`
- copia de `storage/finance`
- copia de `storage/secure` si se requiere preservar runners/credenciales locales
- snapshot de `storage/alerts/last-smoke-status.json` y ultimo log si se esta investigando una incidencia

Guia minima con Docker:

```powershell
docker compose exec -T db pg_dump -U conavre -d conavre > backup_conavre.sql
```

Restore minimo:

```powershell
Get-Content -Raw .\backup_conavre.sql | docker compose exec -T db psql -U conavre -d conavre
```

Despues de restore:

1. `GET /ready`
2. smoke modular de admin_shell y budgets si hubo recuperacion amplia
3. smoke general completo

## Recovery operativo rapido

Si el smoke diario falla:

1. confirmar si la falla fue de conectividad o de app
2. validar `/health` y `/ready`
3. revisar `last-smoke-status.json`
4. abrir el log exacto indicado
5. si fue credencial, re-registrar la tarea o rotar password tecnico
6. si fue un modulo concreto, correr smoke modular de ese modulo
7. ejecutar smoke general antes de cerrar la incidencia

## Seguridad de merge multiagente

Reglas operativas recomendadas:

- si el cambio toca un solo modulo, correr su smoke modular y luego el general
- si toca `scripts/`, `README.md`, `docs/` o health checks, correr `admin_shell` y el general
- si toca templates sensibles al smoke, revisar primero si hay dependencia de texto exacto
- no mergear si `/ready` falla aunque el smoke parcial pase
- dejar siempre nota de modulo validado, comando usado y riesgo residual

## Fragilidades residuales del smoke

Mejoras aplicadas:

- se redujo dependencia en algunas expresiones HTML demasiado exactas
- ahora el smoke ubica mejor el modulo y paso donde fallo
- el reporte JSON deja trazabilidad de modulos completados

Fragilidades que siguen abiertas y deben manejarse con cuidado:

- varias extracciones siguen leyendo HTML server-rendered con regex
- cambios de markup o etiquetas en templates sensibles pueden requerir ajuste de smoke
- las areas mas sensibles siguen siendo `production/time_entries`, `purchases/detail`, `attendance/index` y vistas que cambien links usados por el smoke

Si un cambio funcional requiere tocar markup sensible, el procedimiento correcto es:

1. ajustar el smoke en la misma rama
2. correr smoke modular del area
3. correr smoke general
4. documentar la razon del cambio en el merge
