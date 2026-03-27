# Modularizacion interna actual

Estado breve del frente de consolidacion interna de CONAVRE DB despues de modularizar `web.py` y migrar `app/crud.py` a paquete.

## Estructura actual de routers web

`app/routers/web.py` sigue siendo la fachada publica y exporta `router`.

Dominios ya extraidos a `app/routers/web_domains/`:
- `docs.py`
- `tools.py`
- `inventory.py`
- `maintenance.py`
- `attendance.py`

Soporte compartido minimo:
- `app/routers/web_shared.py`

Sigue inline en `app/routers/web.py`:
- auth / dashboard
- admin
- clients / projects / materials
- budgets
- production
- purchases / finance
- assistant
- cualquier helper transversal todavia no aislado

## Estructura actual de CRUD

`from app import crud` sigue resolviendo a `app/crud/__init__.py`, que actua como fachada compatible.

Modulos de dominio ya extraidos en `app/crud/`:
- `inventory.py`
- `maintenance.py`
- `docs.py`
- `tools.py`
- `attendance.py`
- `finance_purchases.py`
- `budgets_projects.py`

Soporte compartido minimo:
- `shared.py`

Nucleo transicional actual:
- `core.py`

Permanece en `core.py`:
- `admin/security`
- `production`
- constantes compartidas
- lookups transversales (`get_client`, `get_project`, `get_chapter`, etc.)
- helpers compartidos usados por mas de un dominio
- `store_upload`
- remanente de dashboard/shell y otras piezas no extraidas

## Reglas para futuras extracciones

- No romper `from app import crud` ni `from app.routers.web import router`.
- Extraer por dominio cohesionado, no por ?limpieza teorica?.
- Mantener firmas, nombres publicos y comportamiento externo.
- Dejar en `core.py` o `web.py` cualquier pieza demasiado transversal o mezclada.
- Preferir modulos combinados cuando separar demasiado pronto aumente circulares.
- Mantener `shared.py` y `web_shared.py` austeros.
- Validar siempre con compile/import checks y smoke relevante del dominio.
- Si una pieza genera dudas de frontera, dejarla temporalmente en el remanente y documentarlo.

## Criterio para reabrir este frente

Reabrir la modularizacion solo si:
- el smoke sigue verde,
- la fachada publica sigue clara,
- hay tiempo para un corte exclusivo y acotado,
- y el siguiente hotspot puede aislarse sin mezclar cambios funcionales.
