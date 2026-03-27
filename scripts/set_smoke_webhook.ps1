param(
    [string]$Url = "",
    [string]$Token = "",
    [int]$TimeoutSeconds = 10,
    [switch]$NotifyRecovery,
    [switch]$Clear
)

$scriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$repoRoot = Split-Path -Parent $scriptDir
$configPath = Join-Path $repoRoot "storage\secure\smoke_webhook.json"
$enc = New-Object System.Text.UTF8Encoding($false)

if ($Clear) {
    if (Test-Path $configPath) {
        Remove-Item $configPath -Force
        Write-Host "Webhook de smoke eliminado desde $configPath"
    } else {
        Write-Host "No existia configuracion de webhook en $configPath"
    }
    exit 0
}

if ([string]::IsNullOrWhiteSpace($Url)) {
    throw "Debes indicar -Url para guardar el webhook o usar -Clear para eliminarlo."
}

$configDir = Split-Path -Parent $configPath
New-Item -ItemType Directory -Force -Path $configDir | Out-Null
$payload = [ordered]@{
    url = $Url
    token = $Token
    timeout_seconds = $TimeoutSeconds
    notify_recovery = [bool]$NotifyRecovery
} | ConvertTo-Json -Depth 4
[System.IO.File]::WriteAllText($configPath, $payload, $enc)
Write-Host "Webhook de smoke guardado en $configPath"