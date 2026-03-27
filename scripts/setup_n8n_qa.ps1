param(
    [string]$WorkflowId = "conavre-qa-smoke",
    [string]$WorkflowSeed = "/seed/qa-smoke.workflow.json",
    [int]$WaitSeconds = 90,
    [int]$WebhookWaitSeconds = 30
)

$ErrorActionPreference = "Stop"
$repoRoot = Split-Path -Parent $PSScriptRoot
Set-Location $repoRoot

function Wait-N8nHealth {
    param([int]$TimeoutSeconds = 90)

    $deadline = (Get-Date).AddSeconds($TimeoutSeconds)
    while ((Get-Date) -lt $deadline) {
        try {
            $response = Invoke-WebRequest -UseBasicParsing http://localhost:5678/healthz -TimeoutSec 5
            if ($response.Content -match '"status"\s*:\s*"ok"') {
                return
            }
        } catch {
        }
        Start-Sleep -Seconds 2
    }

    throw "n8n no quedo sano en http://localhost:5678/healthz dentro de $TimeoutSeconds segundos."
}

function Test-QaWebhook {
    $response = Invoke-WebRequest `
        -UseBasicParsing `
        -Uri http://localhost:5678/webhook/qa-smoke `
        -Method Post `
        -ContentType "application/json" `
        -Headers @{
            "X-CONAVRE-AUTOMATION-KEY" = "conavre-dev-key"
            "X-CONAVRE-USER" = "setup_n8n_qa"
        } `
        -Body '{"mensaje":"smoke directo","horas":1,"modo":"normal"}'

    if ($response.StatusCode -ne 200 -or $response.Content -notmatch '"ok"\s*:\s*true') {
        throw "El webhook qa-smoke no devolvio la respuesta esperada."
    }
}

function Wait-QaWebhook {
    param([int]$TimeoutSeconds = 30)

    $deadline = (Get-Date).AddSeconds($TimeoutSeconds)
    while ((Get-Date) -lt $deadline) {
        try {
            Test-QaWebhook
            return
        } catch {
            Start-Sleep -Seconds 2
        }
    }

    Test-QaWebhook
}

Write-Host "[n8n] docker compose up -d"
docker compose up -d | Out-Host

Wait-N8nHealth -TimeoutSeconds $WaitSeconds

Write-Host "[n8n] import workflow seed"
docker compose exec n8n n8n import:workflow --input=$WorkflowSeed | Out-Host

Write-Host "[n8n] publish workflow"
docker compose exec n8n n8n publish:workflow --id=$WorkflowId | Out-Host

Write-Host "[n8n] restart service"
docker compose restart n8n | Out-Host

Wait-N8nHealth -TimeoutSeconds $WaitSeconds

try {
    Wait-QaWebhook -TimeoutSeconds $WebhookWaitSeconds
} catch {
    Write-Host "[n8n] clean publish cycle"
    docker compose exec n8n n8n unpublish:workflow --id=$WorkflowId | Out-Host
    docker compose exec n8n n8n publish:workflow --id=$WorkflowId | Out-Host
    docker compose restart n8n | Out-Host
    Wait-N8nHealth -TimeoutSeconds $WaitSeconds
    Wait-QaWebhook -TimeoutSeconds $WebhookWaitSeconds
}

Write-Host "[n8n] qa-smoke listo"