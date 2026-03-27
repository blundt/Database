# Integracion real CONAVRE DB <-> n8n

## Causa raiz original

La app ejecutaba tools hacia `N8N_BASE_URL=http://n8n:5678`, pero la stack no tenia servicio `n8n` disponible. El resultado real era un error de resolucion DNS desde el contenedor `app` (`No address associated with hostname`).

Al incorporar n8n real aparecio un segundo detalle del lado n8n: la workflow `qa-smoke` quedaba activa pero el webhook no registraba `/webhook/qa-smoke` hasta re-publicarla limpiamente. El seed necesita `webhookId="qa-smoke"` en el nodo `Webhook`, y el flujo mas estable fue `import -> publish -> restart`, con fallback `unpublish -> publish -> restart` si n8n sigue devolviendo `404 The requested webhook "POST qa-smoke" is not registered`.

## Configuracion necesaria

- `N8N_BASE_URL=http://n8n:5678`
- `N8N_AUTOMATION_KEY=conavre-dev-key`
- servicio `n8n` levantado con `docker compose up -d`
- workflow seed: [scripts/n8n/qa-smoke.workflow.json](/C:/prog/Database/scripts/n8n/qa-smoke.workflow.json)
- tool de app recomendada para la prueba: `qa-smoke-live` con path `/webhook/qa-smoke`

## Repro corta

1. Preparar n8n real:
   `powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\setup_n8n_qa.ps1`
2. Validar el flujo completo desde la app y el asistente:
   `powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\validate_n8n_assistant_e2e.ps1`
3. Revisar URLs devueltas por el script:
   - `/assistant?conversation_id=...`
   - `/tools/{tool_id}`
   - `/admin/audit`

## Salida exitosa esperada

- `scripts\setup_n8n_qa.ps1` termina con `qa-smoke listo`
- `scripts\validate_n8n_assistant_e2e.ps1` termina con `VALIDATION_OK`
- en `/assistant` aparece:
  - `Tool ejecutada: QA Smoke Live (qa-smoke-live)`
  - `Estado: success`
  - detalle tecnico con `workflow: CONAVRE QA Smoke`
- en `/tools/{id}` el historial muestra `success` con el payload eco devuelto por n8n
- en `/admin/audit` quedan trazas de `execute` sobre `assistant_conversation` y `tool`

## Errores tipicos

- `No pude resolver el host de n8n...`: `N8N_BASE_URL` apunta a un host no disponible en la red del contenedor.
- `n8n no acepto la conexion...`: el servicio existe pero no esta escuchando o no termino de arrancar.
- `HTTP 404 ... webhook no existe...`: la workflow no quedo publicada o el path no coincide.
- `HTTP 401/403 ... automation key...`: el webhook real exige auth distinta o la key enviada no coincide.
- `Timeout llamando a n8n...`: n8n procesa pero no responde dentro del timeout de la app.