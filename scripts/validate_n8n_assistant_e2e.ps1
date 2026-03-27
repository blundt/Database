param(
    [string]$BaseUrl = "http://localhost:8000",
    [string]$Username = "admin",
    [string]$Password = "admin123",
    [string]$ToolKey = "qa-smoke-live",
    [string]$ToolName = "QA Smoke Live"
)

$ErrorActionPreference = "Stop"

function New-Session {
    $session = New-Object Microsoft.PowerShell.Commands.WebRequestSession
    Invoke-WebRequest -UseBasicParsing -Uri "$BaseUrl/login" -WebSession $session | Out-Null
    Invoke-WebRequest -UseBasicParsing -Method Post -Uri "$BaseUrl/login" -WebSession $session -Body @{ username = $Username; password = $Password } | Out-Null
    return $session
}

function Ensure-Tool {
    param([Microsoft.PowerShell.Commands.WebRequestSession]$Session)

    $adminPage = (Invoke-WebRequest -UseBasicParsing -Uri "$BaseUrl/tools/admin" -WebSession $Session).Content
    $match = [regex]::Match($adminPage, '<tr><td>' + [regex]::Escape($ToolKey) + '</td><td>' + [regex]::Escape($ToolName) + '</td>.*?/tools/admin/(\d+)/edit')
    if ($match.Success) {
        return [int]$match.Groups[1].Value
    }

    $schema = '[{"name":"mensaje","label":"Mensaje","type":"text"},{"name":"horas","label":"Horas","type":"number"},{"name":"modo","label":"Modo","type":"select","options":["normal","rapido"]}]'
    Invoke-WebRequest -UseBasicParsing -Method Post -Uri "$BaseUrl/tools/admin/new" -WebSession $Session -Body @{
        key = $ToolKey
        name = $ToolName
        description = 'Webhook real n8n para validacion end-to-end'
        category = 'QA'
        is_enabled = 'on'
        required_permission_key = ''
        n8n_webhook_path = '/webhook/qa-smoke'
        input_schema_json = $schema
        output_render_mode = 'json'
    } | Out-Null

    $adminPage = (Invoke-WebRequest -UseBasicParsing -Uri "$BaseUrl/tools/admin" -WebSession $Session).Content
    $match = [regex]::Match($adminPage, '<tr><td>' + [regex]::Escape($ToolKey) + '</td><td>' + [regex]::Escape($ToolName) + '</td>.*?/tools/admin/(\d+)/edit')
    if (-not $match.Success) {
        throw "No pude resolver el tool id para $ToolKey"
    }

    return [int]$match.Groups[1].Value
}

$session = New-Session
$toolId = Ensure-Tool -Session $session

$conversationRedirect = Invoke-WebRequest -UseBasicParsing -Method Post -Uri "$BaseUrl/assistant/conversations/new" -WebSession $session -MaximumRedirection 0 -ErrorAction SilentlyContinue
$conversationId = ([regex]::Match($conversationRedirect.Headers.Location, 'conversation_id=(\d+)')).Groups[1].Value
if (-not $conversationId) {
    throw 'No pude crear la conversacion del asistente.'
}

$prompt = "/tool $ToolKey mensaje=hola asistente real | horas=4 | modo=normal"
Invoke-WebRequest -UseBasicParsing -Method Post -Uri "$BaseUrl/assistant/message" -WebSession $session -Body @{ conversation_id = $conversationId; prompt = $prompt } | Out-Null

$assistantPage = (Invoke-WebRequest -UseBasicParsing -Uri "$BaseUrl/assistant?conversation_id=$conversationId" -WebSession $session).Content
$assistantFragments = @(
    "Tool ejecutada: $ToolName",
    '- Estado: success',
    'CONAVRE QA Smoke',
    'hola asistente real',
    'automation_key_present'
)
foreach ($fragment in $assistantFragments) {
    if ($assistantPage -notmatch [regex]::Escape($fragment)) {
        throw "Falta el fragmento esperado en /assistant: $fragment"
    }
}

$toolPage = (Invoke-WebRequest -UseBasicParsing -Uri "$BaseUrl/tools/$toolId" -WebSession $session).Content
foreach ($fragment in @('success', 'CONAVRE QA Smoke', 'hola asistente real')) {
    if ($toolPage -notmatch [regex]::Escape($fragment)) {
        throw "Falta el fragmento esperado en /tools/${toolId}: $fragment"
    }
}

$auditPage = (Invoke-WebRequest -UseBasicParsing -Uri "$BaseUrl/admin/audit" -WebSession $session).Content
foreach ($fragment in @('Ejecucion de tool via asistente', 'Execution ')) {
    if ($auditPage -notmatch [regex]::Escape($fragment)) {
        throw "Falta el fragmento esperado en /admin/audit: $fragment"
    }
}

Write-Host "assistant_conversation_id=$conversationId"
Write-Host "tool_id=$toolId"
Write-Host "assistant_url=$BaseUrl/assistant?conversation_id=$conversationId"
Write-Host "tool_url=$BaseUrl/tools/$toolId"
Write-Host 'VALIDATION_OK'