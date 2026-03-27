# Asistente interno IA / n8n v1

## Que cambia

Se agrega un panel interno en `/assistant` con trazabilidad propia para conversaciones, mensajes y acciones seguras.
La v1 se apoya en el Tools Hub existente y en permisos por modulo ya consolidados.

Arquitectura visible:
- Leer: consultas operativas, resumenes y analisis acotados.
- Proponer: genera previews persistidos para acciones seguras.
- Ejecutar: solo ocurre por confirmacion explicita y con auditoria.

## Permisos

Nuevos permisos:
- `assistant.use`: abrir el panel y conversar con el asistente.
- `assistant.execute`: preparar y ejecutar acciones controladas.

Ademas, cada consulta o accion exige el permiso del modulo afectado:
- `dashboard.view`
- `clients.manage`
- `projects.manage`
- `budgets.manage`
- `purchases.manage`
- `finance.manage`
- `attendance.manage`
- `tools.use` y, si corresponde, `required_permission_key` de cada tool

## Trazabilidad

Persistencia nueva:
- `assistant_conversations`
- `assistant_messages`
- `assistant_action_runs`

Cada interaccion deja:
- prompt del usuario
- interpretacion del asistente
- tipo de mensaje (`query`, `proposal`, `execution`, `warning`, `error`)
- preview o resultado tecnico cuando aplica
- auditoria global resumida en `audit_logs`

## Lo que si soporta esta v1

Consultas operativas:
- resumen dashboard
- proyecto `{id}`
- presupuesto `{id}` o presupuestos abiertos
- compras pendientes
- finanzas impagas
- asistencia del periodo actual
- catalogo de tools

Tools n8n:
- ejecucion explicita con `/tool clave campo=valor`
- o `/tool clave {json}`
- registro de input, output, error y duracion

Acciones seguras con preview + confirmacion:
- crear cliente
- crear proyecto
- crear presupuesto borrador
- agregar capitulo a presupuesto
- crear solicitud de compra borrador

## Lo que no soporta todavia

- escritura libre en cualquier tabla
- ejecucion automatica sin confirmacion
- importacion masiva directa desde Excel
- agente generalista sin limites ni permisos por modulo
- decisiones opacas basadas en prompts ambiguos

## Base preparada para Excel

La v1 deja explicitado el flujo futuro:
1. subir archivo
2. parsear a staging
3. mapear columnas
4. mostrar preview
5. confirmar
6. ejecutar altas reales
7. guardar snapshot y auditoria

Se deja intencionalmente fuera la carga masiva real para no abrir una superficie riesgosa antes de tener staging, mapping y confirmacion robustos.
