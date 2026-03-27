param(
    [string]$BaseUrl = "http://localhost:8000",
    [string]$Username = "",
    [string]$Password = "",
    [string]$CredentialPath = "",
    [int]$WaitSeconds = 60,
    [string]$Modules = "",
    [string]$ReportFile = ""
)

$scriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$repoRoot = Split-Path -Parent $scriptDir
$pythonScript = Join-Path $scriptDir "smoke_tests_conavre.py"
. (Join-Path $scriptDir "smoke_credential_helpers.ps1")

if ([string]::IsNullOrWhiteSpace($CredentialPath)) {
    $CredentialPath = Get-DefaultSmokeCredentialPath -RepoRoot $repoRoot
}

$resolved = Resolve-SmokeCredential -Username $Username -Password $Password -CredentialPath $CredentialPath -FallbackUsername "admin" -FallbackPassword "admin123"
$Username = $resolved.Username
$Password = $resolved.Password

function Wait-Conavre {
    param(
        [string]$Url,
        [int]$TimeoutSeconds
    )

    $deadline = (Get-Date).AddSeconds($TimeoutSeconds)
    while ((Get-Date) -lt $deadline) {
        try {
            $response = Invoke-WebRequest -UseBasicParsing "$Url/login" -TimeoutSec 5
            if ($response.StatusCode -eq 200) {
                return
            }
        } catch {
        }
        Start-Sleep -Seconds 1
    }

    throw "No fue posible alcanzar $Url/login dentro de $TimeoutSeconds segundos."
}

function Invoke-SmokePython {
    param(
        [string]$Executable,
        [string[]]$Arguments
    )

    & $Executable @Arguments
    return $LASTEXITCODE
}

$smokeArgs = @(
    "--base-url", $BaseUrl,
    "--username", $Username,
    "--password", $Password,
    "--wait-seconds", "$WaitSeconds"
)
if (-not [string]::IsNullOrWhiteSpace($Modules)) {
    $smokeArgs += @("--modules", $Modules)
}
if (-not [string]::IsNullOrWhiteSpace($ReportFile)) {
    $smokeArgs += @("--report-file", $ReportFile)
}

Wait-Conavre -Url $BaseUrl -TimeoutSeconds $WaitSeconds

$python = Get-Command python -ErrorAction SilentlyContinue
if ($python) {
    $exitCode = Invoke-SmokePython -Executable $python.Source -Arguments @($pythonScript) + $smokeArgs
    exit $exitCode
}

$pyLauncher = Get-Command py -ErrorAction SilentlyContinue
if ($pyLauncher) {
    $exitCode = Invoke-SmokePython -Executable $pyLauncher.Source -Arguments @("-3", $pythonScript) + $smokeArgs
    exit $exitCode
}

Push-Location $repoRoot
try {
    docker compose exec -T app python /app/scripts/smoke_tests_conavre.py @smokeArgs
    exit $LASTEXITCODE
} finally {
    Pop-Location
}
