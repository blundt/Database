param(
    [string]$RunAt = "03:30",
    [string]$TaskName = "Conavre-SmokeTests-Daily",
    [string]$BaseUrl = "http://localhost:8000",
    [string]$SmokeUsername = "smoke_bot",
    [string]$SmokeEmail = "smoke.bot@conavre.local",
    [string]$CredentialPath = "",
    [int]$WaitSeconds = 180,
    [switch]$RotatePassword
)

if ($RunAt -notmatch '^([01]\d|2[0-3]):([0-5]\d)$') {
    throw "La hora debe venir en formato HH:mm, por ejemplo 03:30"
}

$scriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$repoRoot = Split-Path -Parent $scriptDir
$runnerCmd = Join-Path $repoRoot "run_smoke_with_log.cmd"
$ensureSmokeUserScript = Join-Path $scriptDir "ensure_smoke_user.py"
. (Join-Path $scriptDir "smoke_credential_helpers.ps1")

if (-not (Test-Path $runnerCmd)) {
    throw "No se encontro $runnerCmd"
}
if (-not (Test-Path $ensureSmokeUserScript)) {
    throw "No se encontro $ensureSmokeUserScript"
}
if ([string]::IsNullOrWhiteSpace($CredentialPath)) {
    $CredentialPath = Get-DefaultSmokeCredentialPath -RepoRoot $repoRoot
}

$existingCredential = $null
if ((Test-Path $CredentialPath) -and (-not $RotatePassword)) {
    try {
        $existingCredential = Resolve-SmokeCredential -Username "" -Password "" -CredentialPath $CredentialPath
    } catch {
        $existingCredential = $null
    }
}

if ($existingCredential -and $existingCredential.Username -eq $SmokeUsername) {
    $smokePassword = $existingCredential.Password
    $passwordSource = "credential_file"
} else {
    $smokePassword = New-SmokePassword
    $passwordSource = "generated"
}

Write-Host "Preparando usuario tecnico $SmokeUsername ($passwordSource)"
Push-Location $repoRoot
try {
    docker compose up -d | Out-Host
    if ($LASTEXITCODE -ne 0) {
        exit $LASTEXITCODE
    }

    docker compose exec -T app python /app/scripts/ensure_smoke_user.py --username $SmokeUsername --email $SmokeEmail --password $smokePassword | Out-Host
    if ($LASTEXITCODE -ne 0) {
        exit $LASTEXITCODE
    }
} finally {
    Pop-Location
}

Save-SmokeCredential -CredentialPath $CredentialPath -Username $SmokeUsername -Password $smokePassword
Write-Host "Credenciales cifradas guardadas en $CredentialPath"

$taskCommand = 'cmd /c ""{0}" -BaseUrl "{1}" -CredentialPath "{2}" -WaitSeconds {3}"' -f $runnerCmd, $BaseUrl, $CredentialPath, $WaitSeconds

Write-Host "Registrando tarea $TaskName para las $RunAt"
Write-Host "Comando: $taskCommand"

schtasks /Create /TN $TaskName /SC DAILY /ST $RunAt /TR $taskCommand /F | Out-Host
if ($LASTEXITCODE -ne 0) {
    exit $LASTEXITCODE
}

schtasks /Query /TN $TaskName /V /FO LIST | Out-Host
exit $LASTEXITCODE