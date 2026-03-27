# Baseline Multiagente v1 - Mapa Operativo

## Objetivo

Este documento congela las reglas de trabajo paralelo sobre la version declarada como `Baseline Multiagente v1`.

Su foco no es describir features, sino evitar colisiones entre chats Codex al editar routers, CRUD, shell compartido, assistant, templates y validaciones globales.

## Snapshot real de arquitectura

### Routers

Estructura actual de `app/routers/`:
- [web.py](C:/prog/Database/app/routers/web.py): ensamblador principal + dominios aun no extraidos
- [web_shared.py](C:/prog/Database/app/routers/web_shared.py): helpers comunes de formularios, redirects y parseo HTTP
- [web_domains/attendance.py](C:/prog/Database/app/routers/web_domains/attendance.py)
- [web_domains/docs.py](C:/prog/Database/app/routers/web_domains/docs.py)
- [web_domains/inventory.py](C:/prog/Database/app/routers/web_domains/inventory.py)
- [web_domains/maintenance.py](C:/prog/Database/app/routers/web_domains/maintenance.py)
- [web_domains/tools.py](C:/prog/Database/app/routers/web_domains/tools.py)

Dominios ya extraidos de `web.py` a subrouters:
- `attendance`
- `docs`
- `inventory`
- `maintenance`
- `tools`

Que sigue viviendo en [web.py](C:/prog/Database/app/routers/web.py):
- shell y auth flow web
- admin / seguridad / parametros
- clientes / proyectos / materiales
- presupuestos
- produccion
- compras / finanzas
- assistant y glue transversal
- algunos exports/helpers compartidos

### CRUD

Estructura actual de `app/crud/`:
- [__init__.py](C:/prog/Database/app/crud/__init__.py): fachada compatible
- [core.py](C:/prog/Database/app/crud/core.py): remanente transicional
- [shared.py](C:/prog/Database/app/crud/shared.py): helpers comunes
- [attendance.py](C:/prog/Database/app/crud/attendance.py)
- [budgets_projects.py](C:/prog/Database/app/crud/budgets_projects.py)
- [docs.py](C:/prog/Database/app/crud/docs.py)
- [finance_purchases.py](C:/prog/Database/app/crud/finance_purchases.py)
- [inventory.py](C:/prog/Database/app/crud/inventory.py)
- [maintenance.py](C:/prog/Database/app/crud/maintenance.py)
- [tools.py](C:/prog/Database/app/crud/tools.py)

Dominios ya extraidos de `core.py`:
- `attendance`
- `budgets_projects`
- `docs`
- `finance_purchases`
- `inventory`
- `maintenance`
- `tools`

Que sigue viviendo en [core.py](C:/prog/Database/app/crud/core.py):
- admin / security
- shell / dashboard
- clients / projects / materials
- production setup
- production
- constantes compartidas
- lookups compartidos
- helpers transicionales como `store_upload` y `_status_breakdown`

## Chats Codex y ownership recomendado

### Chat Integrador

Ownership:
- merge final
- decisiones de estructura transversal
- hotspots compartidos
- validacion final de smoke completo

Archivos tipicos:
- [app/routers/web.py](C:/prog/Database/app/routers/web.py)
- [app/crud/__init__.py](C:/prog/Database/app/crud/__init__.py)
- [app/crud/core.py](C:/prog/Database/app/crud/core.py)
- [app/auth.py](C:/prog/Database/app/auth.py)
- [app/templates/base.html](C:/prog/Database/app/templates/base.html)
- [app/static/style.css](C:/prog/Database/app/static/style.css)

### Chat Arquitectura / Modularizacion

Ownership:
- extracciones internas de `web.py` y `core.py`
- cableado de fachada compatible
- reduccion de hotspots
- preservacion de imports y rollback claro

Archivos tipicos:
- [app/routers/web.py](C:/prog/Database/app/routers/web.py)
- [app/routers/web_domains/](C:/prog/Database/app/routers/web_domains)
- [app/crud/__init__.py](C:/prog/Database/app/crud/__init__.py)
- [app/crud/core.py](C:/prog/Database/app/crud/core.py)
- [app/crud/shared.py](C:/prog/Database/app/crud/shared.py)
- modulos nuevos dentro de [app/crud/](C:/prog/Database/app/crud)

### Chat Presupuestos / Proyectos

Ownership:
- clientes, proyectos, materiales si el cambio es funcional del flujo comercial
- presupuestos y sus contextos

Archivos tipicos:
- templates de `clients/`, `projects/`, `materials/`, `budgets/`
- [app/crud/budgets_projects.py](C:/prog/Database/app/crud/budgets_projects.py)
- bloque remanente correspondiente en [app/routers/web.py](C:/prog/Database/app/routers/web.py)

### Chat Produccion

Ownership:
- backlog, tareas, HH, planning, cierres y desviaciones

Archivos tipicos:
- templates `production/*`
- bloque remanente correspondiente en [app/routers/web.py](C:/prog/Database/app/routers/web.py)
- bloque remanente correspondiente en [app/crud/core.py](C:/prog/Database/app/crud/core.py)

### Chat Compras / Finanzas

Ownership:
- compras y finanzas como frente combinado
- cruces con inventario solo si el integrador lo habilita

Archivos tipicos:
- templates `purchases/*`, `finance/*`
- bloque remanente correspondiente en [app/routers/web.py](C:/prog/Database/app/routers/web.py)
- [app/crud/finance_purchases.py](C:/prog/Database/app/crud/finance_purchases.py)

### Chat Inventory

Ownership:
- inventario, movimientos, reorder y recepcion solo del lado inventario

Archivos tipicos:
- [app/routers/web_domains/inventory.py](C:/prog/Database/app/routers/web_domains/inventory.py)
- [app/crud/inventory.py](C:/prog/Database/app/crud/inventory.py)
- templates `inventory/*`

### Chat Maintenance

Ownership:
- equipos, planes preventivos, correctivos y backlog de mantenimiento

Archivos tipicos:
- [app/routers/web_domains/maintenance.py](C:/prog/Database/app/routers/web_domains/maintenance.py)
- [app/crud/maintenance.py](C:/prog/Database/app/crud/maintenance.py)
- templates `maintenance/*`

### Chat Attendance

Ownership:
- kiosk, eventos, anulaciones, cierres y reportes de asistencia

Archivos tipicos:
- [app/routers/web_domains/attendance.py](C:/prog/Database/app/routers/web_domains/attendance.py)
- [app/crud/attendance.py](C:/prog/Database/app/crud/attendance.py)
- templates `attendance/*`

### Chat Docs / Tools

Ownership:
- hub documental y tools integrados a n8n

Archivos tipicos:
- [app/routers/web_domains/docs.py](C:/prog/Database/app/routers/web_domains/docs.py)
- [app/routers/web_domains/tools.py](C:/prog/Database/app/routers/web_domains/tools.py)
- [app/crud/docs.py](C:/prog/Database/app/crud/docs.py)
- [app/crud/tools.py](C:/prog/Database/app/crud/tools.py)
- templates `docs/*`, `tools/*`

### Chat Assistant

Ownership:
- assistant interno, parsing, permisos, previews, ejecucion y trazabilidad

Archivos tipicos:
- [app/assistant_service.py](C:/prog/Database/app/assistant_service.py)
- vistas y docs asociadas al assistant

### Chat QA / Hardening / Observabilidad

Ownership:
- smoke
- runners
- health/readiness
- docs operativas
- logging y alertas

Archivos tipicos:
- `scripts/*`
- `README.md`
- `docs/*`
- [app/main.py](C:/prog/Database/app/main.py) solo para health/readiness minimamente trazable

## Shared files y ownership recomendado

| Archivo o zona | Rol | Riesgo de colision | Ownership recomendado | Regla base |
| --- | --- | --- | --- | --- |
| [app/routers/web.py](C:/prog/Database/app/routers/web.py) | Ensamblador principal + remanente funcional | Alto | Integrador + chat del dominio solo dentro de su bloque | No reordenar imports globales ni romper `include_router(...)` |
| [app/routers/web_shared.py](C:/prog/Database/app/routers/web_shared.py) | Helpers HTTP/Jinja compartidos | Alto | Integrador o chat Arquitectura | Cambios pequenos y con smoke transversal |
| [app/crud/__init__.py](C:/prog/Database/app/crud/__init__.py) | Fachada compatible | Alto | Integrador o chat Arquitectura | No romper nombres publicos de `crud` |
| [app/crud/core.py](C:/prog/Database/app/crud/core.py) | Remanente transicional compartido | Alto | Integrador o chat Arquitectura | No mover helpers compartidos sin revisar impactos |
| [app/assistant_service.py](C:/prog/Database/app/assistant_service.py) | Orquestacion del assistant | Alto | Integrador + chat Assistant | No mezclar cambios funcionales no relacionados |
| [app/auth.py](C:/prog/Database/app/auth.py) | Shell nav, contexto y permisos globales | Alto | Integrador | Solo cambios transversales controlados |
| [app/templates/base.html](C:/prog/Database/app/templates/base.html) | Shell global | Alto | Integrador | No tocar desde chats funcionales |
| [app/static/style.css](C:/prog/Database/app/static/style.css) | Sistema visual base | Alto | Integrador | No meter overrides globales por modulo |
| [app/models.py](C:/prog/Database/app/models.py) | Esquema SQLAlchemy | Muy alto | Integrador | Congelado salvo cambio de schema aprobado |
| [alembic/](C:/prog/Database/alembic) | Migraciones | Muy alto | Integrador | Solo con autorizacion explicita |
| `scripts/` | Smoke y operacion diaria | Medio-alto | QA / Hardening | No romper compatibilidad del smoke general |
| `README.md` / `docs/` | Mapa operativo y reglas de trabajo | Medio | Integrador o QA / Hardening | Deben quedar alineados con la estructura real |

## Reglas de edicion segura por dominio

1. Si el cambio entra en [app/crud/__init__.py](C:/prog/Database/app/crud/__init__.py), [app/crud/core.py](C:/prog/Database/app/crud/core.py), [app/routers/web.py](C:/prog/Database/app/routers/web.py) o [app/assistant_service.py](C:/prog/Database/app/assistant_service.py), conviene usar el chat de Arquitectura o Integrador, no un chat funcional aislado.
2. Si el cambio entra en `scripts/`, health checks, logs o docs operativas, conviene usar QA / Hardening.
3. Si el cambio es solo de dominio ya extraido, tocar primero su modulo propio en `web_domains/` y/o `crud/` antes de tocar hotspots remanentes.
4. Ningun chat funcional toca `app/models.py`, `alembic/`, `app/templates/base.html`, `app/static/style.css` o `app/auth.py` sin aprobacion del integrador.
5. No cambiar nombres publicos de `crud` sin pasar por el chat de Arquitectura.
6. No mover rutas existentes ni reordenar el ensamblado de routers sin smoke posterior.
7. Si un template es usado por smoke, revisar compatibilidad antes de merge.
8. Todo cambio en dominios extraidos debe dejar claro si tambien afecta una zona remanente en `web.py` o `core.py`.

## Zonas sensibles y por que requieren cuidado

### [app/crud/__init__.py](C:/prog/Database/app/crud/__init__.py)

- expone la API publica del paquete `crud`
- un import roto rompe toda la app
- es la primera linea a revisar si aparece error al hacer `from app import crud`

### [app/crud/core.py](C:/prog/Database/app/crud/core.py)

- todavia concentra remanentes de varios dominios
- conserva helpers transicionales usados por modulos extraidos
- mover algo desde aqui puede generar imports circulares o quiebres sutiles

### [app/routers/web.py](C:/prog/Database/app/routers/web.py)

- sigue ensamblando subrouters y ademas contiene logica remanente
- un cambio en imports, helpers o dependencias puede romper multiples modulos a la vez

### [app/assistant_service.py](C:/prog/Database/app/assistant_service.py)

- combina parsing, permisos, preview, ejecucion y trazabilidad
- tiene alto riesgo de mezclar concerns si no se trabaja con ownership claro

### Helpers transicionales

Ejemplos actuales:
- `store_upload` en [app/crud/core.py](C:/prog/Database/app/crud/core.py)
- `_status_breakdown` en [app/crud/core.py](C:/prog/Database/app/crud/core.py)
- parse/redirect helpers en [app/routers/web_shared.py](C:/prog/Database/app/routers/web_shared.py)

Regla:
- no moverlos solo por limpieza cosmetica
- moverlos solo cuando exista una extraccion clara que justifique el cambio

## Hotspots activos bajo supervision del integrador

- [app/routers/web.py](C:/prog/Database/app/routers/web.py)
- [app/crud/__init__.py](C:/prog/Database/app/crud/__init__.py)
- [app/crud/core.py](C:/prog/Database/app/crud/core.py)
- [app/assistant_service.py](C:/prog/Database/app/assistant_service.py)
- [app/routers/web_shared.py](C:/prog/Database/app/routers/web_shared.py)

## Riesgos abiertos

- `web.py` sigue siendo un hotspot aunque ya ensambla varios subrouters.
- `core.py` sigue siendo remanente transicional y no debe tratarse como archivo de dominio estable.
- la fachada `crud.__init__.py` requiere disciplina para no romper compatibilidad externa.
- el assistant sigue siendo un hotspot separado del resto del monolito.
- parte del smoke aun depende de texto/HTML server-rendered en templates operativos.
- los health checks ayudan al triage, pero no reemplazan smoke funcional.

