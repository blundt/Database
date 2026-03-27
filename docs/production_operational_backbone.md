# Produccion - backbone operativo actual

Estado operativo consolidado del modulo Produccion despues del hardening de flujo, weekly, planning, kiosk y aprobacion con revision.

## Pantallas principales por subflujo

- `tasks`: backlog principal y hub operativo del modulo
- `task_detail`: control general de una tarea, con base operativa y contexto consolidado
- `weekly_plans`: intervencion semanal sobre carga diaria, persona y HH
- `planning`: foco operativo del dia por `active_date`
- `pending_approvals`: cola real para aprobar o rechazar HH
- `kiosk`: vista personal del trabajador sobre su propio alcance

## Columna vertebral actual

La base real de Produccion hoy es:
- `ProjectTask`: tarea macro de produccion con fechas previstas, encargado principal y crew operativo
- `ProjectSubtask`: subtarea operativa concreta dentro de una tarea macro
- `WorkPlanEntry`: capa diaria real por `tarea + usuario + fecha + HH planificadas`, con subtarea opcional
- `TimeEntry`: HH reales del dia por usuario
- `ProductionOperationalComment`: novedad operativa diaria por `tarea + usuario + fecha`

## Reglas criticas del flujo actual

### Crew vs encargado
- `assigned_to_user_id` se conserva por compatibilidad
- hoy representa al `encargado / supervisor principal`
- no implica automaticamente consumo de HH
- el crew operativo vive aparte y representa personas que si pueden consumir HH en la tarea
- personas asignables en planificacion = `crew operativo + encargado`, sin duplicados

### Planificacion preliminar automatica
- si la tarea tiene `HH planificadas + fecha inicio + fecha termino`, se genera una base preliminar automatica en dias habiles
- esa base usa `WorkPlanEntry` con `user_id = None`
- la nota visible es `Distribucion preliminar automatica`
- si despues existen ajustes manuales, la distribucion automatica ya no debe pisarlos
- si la tarea pierde base suficiente, solo se limpia lo preliminar automatico

### Tarea macro, subtarea y nota del dia
- `ProjectTask` sigue siendo el frente general de trabajo
- `ProjectSubtask` permite separar procesos o etapas concretas dentro de esa tarea macro
- `WorkPlanEntry.notes` se interpreta como `Nota operativa del dia`
- la subtarea no reemplaza la nota operativa del dia
- el comentario operativo real sigue viviendo aparte y no debe mezclarse con la planificacion

### Weekly y planning
- weekly y planning consumen `WorkPlanEntry` como fuente real de carga diaria
- una entrada preliminar sin usuario debe seguir siendo visible sin romper la pantalla
- `Ajustar` vive en weekly como accion principal para intervenir persona, HH y dia
- `task_detail` queda como control general, no como lugar principal de ajuste semanal

### Registro de ejecucion y bloqueo
- desde weekly se puede pasar una carga a HH ejecutada y enviarla a revision
- si una HH del mismo alcance esta `submitted` o `approved`, la asignacion semanal o diaria queda bloqueada para editar o eliminar
- si la HH esta `rejected`, la fila vuelve a ser editable
- el bloqueo debe respetarse en weekly, planning y task detail para evitar bypasses

### Comentario operativo y aprobacion
- el comentario operativo queda ligado a `tarea + usuario + fecha`
- si `requires_review = true`, la HH asociada no puede aprobarse de forma ciega
- la aprobacion requiere confirmacion explicita `review_confirmed = yes`

### Kiosk y ownership
- kiosk consume el modelo actual de Produccion
- no crea un modelo paralelo
- el trabajador solo puede ver y comentar su propio alcance operativo

### Asistencia
- Asistencia actua hoy como `referencia fuerte visible`
- el cruce es por `user_id + date`
- se muestra en planning, pending approvals y kiosk
- no bloquea aprobaciones ni genera HH automaticamente en esta fase

## Navegacion operativa recomendada

1. `tasks` para leer backlog y detectar tarea en foco
2. `task_detail` para revisar contexto general, crew, subtareas operativas, fechas y base diaria
3. `weekly_plans` para ajustar carga semanal y registrar ejecucion
4. `planning` para ver el dia activo y contrastar plan, HH y asistencia
5. `pending_approvals` para decidir HH pendientes
6. `kiosk` para lectura y novedad operativa del trabajador

## Deuda residual explicita

- `ProductionWeekPlan` sigue existiendo como huella legacy del dominio semanal
- weekly visible ya opera sobre `WorkPlanEntry`, pero no toda la huella legacy fue eliminada
- attendance sigue siendo referencia fuerte visible, no bloqueo duro
- kiosk sigue usando el login normal de la app; no existe aun un login standalone de terreno
- la aprobacion con revision ya no es ciega, pero todavia no es un flujo avanzado separado

## Criterio de evolucion

La recomendacion actual es no abrir features grandes nuevas antes de mantener estable esta columna vertebral:
- backlog por tarea
- plan diario y semanal sobre `WorkPlanEntry`
- HH real sobre `TimeEntry`
- novedad operativa diaria
- aprobacion con revision
