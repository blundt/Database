param(
    [string]$BaseUrl = "http://localhost:8000",
    [string]$Username = "",
    [string]$Password = "",
    [string]$CredentialPath = "",
    [int]$WaitSeconds = 180,
    [string]$Modules = "",
    [switch]$SkipComposeUp
)
$scriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$repoRoot = Split-Path -Parent $scriptDir
$pythonScript = Join-Path $scriptDir "smoke_tests_conavre.py"
$logDir = Join-Path $repoRoot "storage\logs"
$alertDir = Join-Path $repoRoot "storage\alerts"
$webhookConfigPath = Join-Path $repoRoot "storage\secure\smoke_webhook.json"
New-Item -ItemType Directory -Force -Path $logDir | Out-Null
New-Item -ItemType Directory -Force -Path $alertDir | Out-Null
. (Join-Path $scriptDir "smoke_credential_helpers.ps1")

function Test-ConavreAvailable {
    param([string]$Url)

    try {
        $response = Invoke-WebRequest -UseBasicParsing "$Url/login" -TimeoutSec 5
        return ($response.StatusCode -eq 200)
    } catch {
        return $false
    }
}

function Wait-Conavre {
    param(
        [string]$Url,
        [int]$TimeoutSeconds
    )

    $deadline = (Get-Date).AddSeconds($TimeoutSeconds)
    while ((Get-Date) -lt $deadline) {
        if (Test-ConavreAvailable -Url $Url) {
            return
        }
        Start-Sleep -Seconds 1
    }

    throw "No fue posible alcanzar $Url/login dentro de $TimeoutSeconds segundos."
}

function Get-PreviousSmokeStatus {
    $statusPath = Join-Path $alertDir "last-smoke-status.json"
    if (-not (Test-Path $statusPath)) {
        return $null
    }

    try {
        return Get-Content -Raw $statusPath | ConvertFrom-Json
    } catch {
        return $null
    }
}

function Resolve-WebhookTimeoutSeconds {
    param(
        [object]$Candidate,
        [int]$DefaultValue = 10
    )

    if ($null -eq $Candidate -or [string]::IsNullOrWhiteSpace([string]$Candidate)) {
        return $DefaultValue
    }

    $parsed = 0
    if ([int]::TryParse([string]$Candidate, [ref]$parsed) -and $parsed -gt 0) {
        return $parsed
    }

    return $DefaultValue
}

function Get-SmokeWebhookConfig {
    param([string]$ConfigPath)

    $fileConfig = @{}
    if (Test-Path $ConfigPath) {
        try {
            $parsed = Get-Content -Raw $ConfigPath | ConvertFrom-Json
            if ($parsed) {
                $fileConfig = @{
                    url = $parsed.url
                    token = $parsed.token
                    timeout_seconds = $parsed.timeout_seconds
                    notify_recovery = $parsed.notify_recovery
                }
            }
        } catch {
        }
    }

    $url = if ($env:SMOKE_ALERT_WEBHOOK_URL) { $env:SMOKE_ALERT_WEBHOOK_URL } else { $fileConfig.url }
    $token = if ($env:SMOKE_ALERT_WEBHOOK_TOKEN) { $env:SMOKE_ALERT_WEBHOOK_TOKEN } else { $fileConfig.token }
    $timeoutSeconds = if ($env:SMOKE_ALERT_WEBHOOK_TIMEOUT_SECONDS) { Resolve-WebhookTimeoutSeconds -Candidate $env:SMOKE_ALERT_WEBHOOK_TIMEOUT_SECONDS } elseif ($fileConfig.timeout_seconds) { Resolve-WebhookTimeoutSeconds -Candidate $fileConfig.timeout_seconds } else { 10 }
    $notifyRecovery = if ($env:SMOKE_ALERT_NOTIFY_RECOVERY) {
        @("1", "true", "yes", "on") -contains $env:SMOKE_ALERT_NOTIFY_RECOVERY.ToLowerInvariant()
    } elseif ($null -ne $fileConfig.notify_recovery) {
        [bool]$fileConfig.notify_recovery
    } else {
        $false
    }

    return [pscustomobject]@{
        Enabled = -not [string]::IsNullOrWhiteSpace($url)
        Url = $url
        Token = $token
        TimeoutSeconds = $timeoutSeconds
        NotifyRecovery = $notifyRecovery
        Source = if ($env:SMOKE_ALERT_WEBHOOK_URL) { "environment" } elseif ($fileConfig.url) { "file" } else { "disabled" }
    }
}

function Invoke-SmokeWebhook {
    param(
        [object]$Config,
        [hashtable]$Payload,
        [string]$EventName,
        [string]$LogPath
    )

    if (-not $Config.Enabled) {
        return $false
    }

    $headers = @{
        "Content-Type" = "application/json"
        "X-CONAVRE-SMOKE-EVENT" = $EventName
    }
    if (-not [string]::IsNullOrWhiteSpace($Config.Token)) {
        $headers["X-CONAVRE-SMOKE-TOKEN"] = $Config.Token
    }

    try {
        Invoke-RestMethod -Method Post -Uri $Config.Url -Headers $headers -Body ($Payload | ConvertTo-Json -Depth 6) -TimeoutSec $Config.TimeoutSeconds | Out-Null
        Add-Content -Path $LogPath -Value "`r`n[WEBHOOK] Entregado evento $EventName via $($Config.Source) -> $($Config.Url)" -Encoding UTF8
        return $true
    } catch {
        Add-Content -Path $LogPath -Value "`r`n[WEBHOOK] Fallo al entregar evento $EventName -> $($_.Exception.Message)" -Encoding UTF8
        return $false
    }
}

function Get-SmokeReport {
    param([string]$ReportPath)

    if ([string]::IsNullOrWhiteSpace($ReportPath) -or -not (Test-Path $ReportPath)) {
        return $null
    }

    try {
        return Get-Content -Raw $ReportPath | ConvertFrom-Json
    } catch {
        return $null
    }
}

function Get-FailureCategory {
    param(
        [object]$SmokeReport,
        [string]$Message
    )

    if ($SmokeReport -and $SmokeReport.failure -and $SmokeReport.failure.category) {
        return [string]$SmokeReport.failure.category
    }

    $raw = [string]$Message
    if ($raw -match 'credencial|credenciales|clave|usuario') { return 'credentials' }
    if ($raw -match 'alcanzar|connect|timeout|refused|host') { return 'connectivity' }
    if ($raw -match 'HTTP 5|Traceback|psycopg|SQL') { return 'app' }
    return 'flow'
}

function Get-OperatorHint {
    param([string]$Category)

    switch ($Category) {
        'credentials' { return 'Revisar storage/secure/smoke_task_credential.xml o re-registrar la tarea diaria.' }
        'connectivity' { return 'Revisar /health, docker compose ps y conectividad hacia /login antes de repetir el smoke.' }
        'app' { return 'Revisar el log detallado y luego /ready para confirmar DB y storage antes de intervenir modulos.' }
        default { return 'Revisar el modulo y paso fallado en el reporte JSON antes de reintentar o mergear.' }
    }
}

function Write-StatusJson {
    param(
        [string]$Status,
        [int]$ExitCode,
        [string]$Message,
        [string]$LogPath,
        [string]$AlertPath,
        [string]$ReportPath,
        [string]$UserName,
        [string]$CredentialSource,
        [string]$Url,
        [bool]$WebhookEnabled,
        [bool]$WebhookDelivered,
        [string]$WebhookEvent,
        [string]$Modules,
        [object]$SmokeReport
    )

    $failureCategory = if ($Status -eq 'ok') { '' } else { Get-FailureCategory -SmokeReport $SmokeReport -Message $Message }
    $payload = [ordered]@{
        status = $Status
        checked_at = (Get-Date).ToString('s')
        exit_code = $ExitCode
        message = $Message
        operator_hint = if ($failureCategory) { Get-OperatorHint -Category $failureCategory } else { '' }
        log_path = $LogPath
        log_name = Split-Path -Leaf $LogPath
        alert_path = $AlertPath
        report_path = $ReportPath
        smoke_username = $UserName
        credential_source = $CredentialSource
        base_url = $Url
        selected_modules = @()
        completed_modules = @()
        duration_seconds = $null
        failed_module = $null
        failed_step = $null
        failure_category = $failureCategory
        webhook = [ordered]@{
            enabled = $WebhookEnabled
            delivered = $WebhookDelivered
            event = $WebhookEvent
        }
    }

    if (-not [string]::IsNullOrWhiteSpace($Modules)) {
        $payload.selected_modules = @($Modules -split ',' | Where-Object { -not [string]::IsNullOrWhiteSpace($_) })
    }
    if ($SmokeReport) {
        if ($SmokeReport.selected_modules) { $payload.selected_modules = @($SmokeReport.selected_modules) }
        if ($SmokeReport.completed_modules) { $payload.completed_modules = @($SmokeReport.completed_modules) }
        if ($null -ne $SmokeReport.duration_seconds) { $payload.duration_seconds = $SmokeReport.duration_seconds }
        if ($SmokeReport.failure) {
            $payload.failed_module = $SmokeReport.failure.module
            $payload.failed_step = $SmokeReport.failure.step
            $payload.failure_category = $SmokeReport.failure.category
        }
    }

    $enc = New-Object System.Text.UTF8Encoding($false)
    [System.IO.File]::WriteAllText((Join-Path $alertDir 'last-smoke-status.json'), ($payload | ConvertTo-Json -Depth 6), $enc)
}

function Try-WriteEventLog {
    param(
        [string]$EntryType,
        [int]$EventId,
        [string]$Message
    )

    try {
        & eventcreate /L APPLICATION /T $EntryType /ID $EventId /SO CONAVRE-DB /D $Message *> $null
    } catch {
    }
}

$previousStatus = Get-PreviousSmokeStatus
$webhookConfig = Get-SmokeWebhookConfig -ConfigPath $webhookConfigPath
$timestamp = Get-Date -Format 'yyyyMMdd-HHmmss'
$logPath = Join-Path $logDir "smoke-$timestamp.log"
$reportPath = Join-Path $alertDir "smoke-report-$timestamp.json"
$alertPath = ''
$exitCode = 0
$failureMessage = ''
$webhookDelivered = $false
$webhookEvent = ''
$resolved = $null
$enc = New-Object System.Text.UTF8Encoding($false)

[System.IO.File]::WriteAllText($logPath, '', $enc)
Write-Host "Guardando smoke test en $logPath"
if (-not [string]::IsNullOrWhiteSpace($Modules)) {
    Write-Host "Ejecutando modulos: $Modules"
}
if ($webhookConfig.Enabled) {
    Write-Host "Webhook de alerta habilitado desde $($webhookConfig.Source)"
}

Push-Location $repoRoot
try {
    if ([string]::IsNullOrWhiteSpace($CredentialPath)) {
        $CredentialPath = Get-DefaultSmokeCredentialPath -RepoRoot $repoRoot
    }

    $resolved = Resolve-SmokeCredential -Username $Username -Password $Password -CredentialPath $CredentialPath -FallbackUsername 'admin' -FallbackPassword 'admin123'
    $Username = $resolved.Username
    $Password = $resolved.Password
    Write-Host "Usando credenciales desde $($resolved.Source) para $Username"

    $appAvailable = Test-ConavreAvailable -Url $BaseUrl
    if (-not $appAvailable -and (-not $SkipComposeUp)) {
        Write-Host 'La app no responde; ejecutando docker compose up -d'
        docker compose up -d *>&1 | Tee-Object -FilePath $logPath -Append | Out-Host
        $exitCode = $LASTEXITCODE
        if ($exitCode -ne 0) {
            throw 'docker compose up -d fallo con codigo ' + $exitCode
        }
    }

    Wait-Conavre -Url $BaseUrl -TimeoutSeconds $WaitSeconds

    $smokeArgs = @('--base-url', $BaseUrl, '--username', $Username, '--password', $Password, '--wait-seconds', "$WaitSeconds", '--report-file', $reportPath)
    if (-not [string]::IsNullOrWhiteSpace($Modules)) {
        $smokeArgs += @('--modules', $Modules)
    }

    $python = Get-Command python -ErrorAction SilentlyContinue
    if ($python) {
        & $python.Source $pythonScript @smokeArgs *>&1 | Tee-Object -FilePath $logPath -Append | Out-Host
        $exitCode = $LASTEXITCODE
    } elseif (Get-Command py -ErrorAction SilentlyContinue) {
        $pyLauncher = Get-Command py -ErrorAction SilentlyContinue
        & $pyLauncher.Source -3 $pythonScript @smokeArgs *>&1 | Tee-Object -FilePath $logPath -Append | Out-Host
        $exitCode = $LASTEXITCODE
    } else {
        docker compose exec -T app python /app/scripts/smoke_tests_conavre.py @smokeArgs *>&1 | Tee-Object -FilePath $logPath -Append | Out-Host
        $exitCode = $LASTEXITCODE
    }

    if ($exitCode -ne 0) {
        throw "El smoke suite devolvio codigo $exitCode"
    }
} catch {
    if ($exitCode -eq 0) {
        $exitCode = 1
    }
    $failureMessage = $_.Exception.Message
    $detail = $_ | Out-String
    Add-Content -Path $logPath -Value "`r`n[FAILURE] $failureMessage`r`n$detail" -Encoding UTF8
} finally {
    Pop-Location
}

$smokeReport = Get-SmokeReport -ReportPath $reportPath
if ($exitCode -eq 0) {
    $successMessage = "Smoke diario OK. Usuario=$Username. Log=$logPath"
    if ($smokeReport -and $smokeReport.duration_seconds) {
        $successMessage += ". Duracion=$($smokeReport.duration_seconds)s"
    }
    if ($webhookConfig.Enabled -and $previousStatus -and $previousStatus.status -eq 'error' -and $webhookConfig.NotifyRecovery) {
        $webhookEvent = 'recovery'
        $webhookDelivered = Invoke-SmokeWebhook -Config $webhookConfig -EventName $webhookEvent -LogPath $logPath -Payload @{
            app = 'CONAVRE DB'
            event = $webhookEvent
            status = 'ok'
            checked_at = (Get-Date).ToString('s')
            base_url = $BaseUrl
            log_path = $logPath
            report_path = $reportPath
            smoke_username = $Username
            credential_source = $resolved.Source
            host = $env:COMPUTERNAME
            selected_modules = if ([string]::IsNullOrWhiteSpace($Modules)) { @() } else { @($Modules -split ',') }
            message = $successMessage
        }
    }

    Write-StatusJson -Status 'ok' -ExitCode 0 -Message $successMessage -LogPath $logPath -AlertPath '' -ReportPath $reportPath -UserName $Username -CredentialSource $resolved.Source -Url $BaseUrl -WebhookEnabled $webhookConfig.Enabled -WebhookDelivered $webhookDelivered -WebhookEvent $webhookEvent -Modules $Modules -SmokeReport $smokeReport
    $successPath = Join-Path $alertDir 'last-smoke-success.txt'
    [System.IO.File]::WriteAllText($successPath, $successMessage, $enc)
    $latestFailurePath = Join-Path $alertDir 'last-smoke-failure.txt'
    if (Test-Path $latestFailurePath) {
        Remove-Item $latestFailurePath -Force
    }
} else {
    $failureCategory = Get-FailureCategory -SmokeReport $smokeReport -Message $failureMessage
    $failedModule = if ($smokeReport -and $smokeReport.failure) { [string]$smokeReport.failure.module } else { '' }
    $failedStep = if ($smokeReport -and $smokeReport.failure) { [string]$smokeReport.failure.step } else { '' }
    $alertPath = Join-Path $alertDir "smoke-failure-$timestamp.txt"
    $failureBody = @"
CONAVRE DB smoke diario fallido
Fecha: $(Get-Date -Format "yyyy-MM-dd HH:mm:ss")
Usuario smoke: $Username
Fuente credencial: $($resolved.Source)
Base URL: $BaseUrl
Modulos: $(if ([string]::IsNullOrWhiteSpace($Modules)) { 'full' } else { $Modules })
Exit code: $exitCode
Categoria: $failureCategory
Modulo: $failedModule
Paso: $failedStep
Motivo: $failureMessage
Sugerencia: $(Get-OperatorHint -Category $failureCategory)
Log: $logPath
Reporte: $reportPath
"@
    [System.IO.File]::WriteAllText($alertPath, $failureBody, $enc)
    [System.IO.File]::WriteAllText((Join-Path $alertDir 'last-smoke-failure.txt'), $failureBody, $enc)

    $webhookEvent = 'failure'
    if ($webhookConfig.Enabled) {
        $webhookDelivered = Invoke-SmokeWebhook -Config $webhookConfig -EventName $webhookEvent -LogPath $logPath -Payload @{
            app = 'CONAVRE DB'
            event = $webhookEvent
            status = 'error'
            checked_at = (Get-Date).ToString('s')
            base_url = $BaseUrl
            exit_code = $exitCode
            log_path = $logPath
            alert_path = $alertPath
            report_path = $reportPath
            smoke_username = $Username
            credential_source = if ($resolved) { $resolved.Source } else { 'unresolved' }
            host = $env:COMPUTERNAME
            failed_module = $failedModule
            failed_step = $failedStep
            failure_category = $failureCategory
            message = $failureMessage
        }
    }

    Write-StatusJson -Status 'error' -ExitCode $exitCode -Message $failureMessage -LogPath $logPath -AlertPath $alertPath -ReportPath $reportPath -UserName $Username -CredentialSource $(if ($resolved) { $resolved.Source } else { 'unresolved' }) -Url $BaseUrl -WebhookEnabled $webhookConfig.Enabled -WebhookDelivered $webhookDelivered -WebhookEvent $webhookEvent -Modules $Modules -SmokeReport $smokeReport
    Try-WriteEventLog -EntryType ERROR -EventId 901 -Message "CONAVRE DB smoke diario fallido. ExitCode=$exitCode. Log=$logPath"
}

exit $exitCode



