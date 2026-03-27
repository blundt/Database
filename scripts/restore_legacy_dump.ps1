param(
    [Parameter(Mandatory = $true)]
    [string]$DumpPath,
    [string]$LegacyDbName = "conavre_legacy",
    [string]$DbService = "db",
    [string]$DbUser = "conavre",
    [string]$AdminDb = "postgres",
    [switch]$Recreate
)

$ErrorActionPreference = "Stop"

if (-not (Test-Path -LiteralPath $DumpPath)) {
    throw "No existe el dump en la ruta indicada: $DumpPath"
}

if ($LegacyDbName -eq "conavre") {
    throw "LegacyDbName no puede ser 'conavre'. Este script solo restaura a una base temporal."
}

$containerId = docker compose ps -q $DbService
if (-not $containerId) {
    throw "No se encontro el contenedor del servicio '$DbService'. Levanta docker compose primero."
}

$tmpDumpPath = "/tmp/" + [System.IO.Path]::GetFileName($DumpPath)

docker cp $DumpPath "${containerId}:$tmpDumpPath" | Out-Null

if ($Recreate) {
    docker compose exec $DbService psql -U $DbUser -d $AdminDb -c "SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname = '$LegacyDbName' AND pid <> pg_backend_pid();" | Out-Null
    docker compose exec $DbService psql -U $DbUser -d $AdminDb -c "DROP DATABASE IF EXISTS $LegacyDbName;" | Out-Null
}

$exists = docker compose exec $DbService psql -U $DbUser -d $AdminDb -tAc "SELECT 1 FROM pg_database WHERE datname = '$LegacyDbName';"
if (-not ($exists | Out-String).Contains("1")) {
    docker compose exec $DbService psql -U $DbUser -d $AdminDb -c "CREATE DATABASE $LegacyDbName;" | Out-Null
}

docker compose exec $DbService pg_restore --no-owner --no-privileges --clean --if-exists -U $DbUser -d $LegacyDbName $tmpDumpPath

Write-Host "Restore completado en base temporal '$LegacyDbName'."
Write-Host "Siguiente paso sugerido:"
Write-Host "  `$env:CONAVRE_LEGACY_DATABASE_URL='postgresql+psycopg2://conavre:conavre@localhost:5432/$LegacyDbName'"
Write-Host "  python scripts/migration_cli.py inventory"
