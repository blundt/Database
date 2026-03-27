function Get-DefaultSmokeCredentialPath {
    param([string]$RepoRoot)
    return (Join-Path $RepoRoot "storage\secure\smoke_task_credential.xml")
}

function Get-SmokeCredentialEntropy {
    return [System.Text.Encoding]::UTF8.GetBytes('CONAVRE-DB-SMOKE-CREDENTIAL-V1')
}

function Ensure-SmokeCryptoSupport {
    try {
        [void][System.Security.Cryptography.ProtectedData]
    } catch {
        Add-Type -AssemblyName System.Security -ErrorAction Stop
    }
}

function ConvertTo-PlainText {
    param([Security.SecureString]$SecureString)

    if ($null -eq $SecureString) {
        return ""
    }

    $bstr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($SecureString)
    try {
        return [Runtime.InteropServices.Marshal]::PtrToStringBSTR($bstr)
    } finally {
        [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($bstr)
    }
}

function Protect-SmokePassword {
    param([string]$Password)

    Ensure-SmokeCryptoSupport
    $bytes = [System.Text.Encoding]::UTF8.GetBytes($Password)
    $protectedBytes = [System.Security.Cryptography.ProtectedData]::Protect(
        $bytes,
        (Get-SmokeCredentialEntropy),
        [System.Security.Cryptography.DataProtectionScope]::LocalMachine
    )
    return [Convert]::ToBase64String($protectedBytes)
}

function Unprotect-SmokePassword {
    param([string]$ProtectedPassword)

    Ensure-SmokeCryptoSupport
    $protectedBytes = [Convert]::FromBase64String($ProtectedPassword)
    $plainBytes = [System.Security.Cryptography.ProtectedData]::Unprotect(
        $protectedBytes,
        (Get-SmokeCredentialEntropy),
        [System.Security.Cryptography.DataProtectionScope]::LocalMachine
    )
    return [System.Text.Encoding]::UTF8.GetString($plainBytes)
}

function Save-SmokeCredential {
    param(
        [string]$CredentialPath,
        [string]$Username,
        [string]$Password
    )

    $secureDir = Split-Path -Parent $CredentialPath
    New-Item -ItemType Directory -Force -Path $secureDir | Out-Null
    $payload = [ordered]@{
        format = 'dpapi_local_machine_v1'
        username = $Username
        protected_password = Protect-SmokePassword -Password $Password
    } | ConvertTo-Json -Depth 4
    $utf8NoBom = New-Object System.Text.UTF8Encoding($false)
    [System.IO.File]::WriteAllText($CredentialPath, $payload, $utf8NoBom)
}

function Get-SmokePowerShellExecutable {
    $candidates = @()
    try {
        $currentProcessPath = (Get-Process -Id $PID -ErrorAction Stop).Path
        if (-not [string]::IsNullOrWhiteSpace($currentProcessPath)) {
            $candidates += $currentProcessPath
        }
    } catch {
    }

    if (-not [string]::IsNullOrWhiteSpace($PSHOME)) {
        $candidates += (Join-Path $PSHOME 'powershell.exe')
        $candidates += (Join-Path $PSHOME 'pwsh.exe')
    }

    $command = Get-Command powershell -ErrorAction SilentlyContinue
    if ($command -and -not [string]::IsNullOrWhiteSpace($command.Source)) {
        $candidates += $command.Source
    }

    foreach ($candidate in ($candidates | Where-Object { $_ } | Select-Object -Unique)) {
        if (Test-Path $candidate) {
            return $candidate
        }
    }

    throw 'No fue posible ubicar powershell.exe para resolver la credencial tecnica.'
}

function Import-SmokeCredentialProtectedFile {
    param([string]$CredentialPath)

    $raw = Get-Content -Raw -LiteralPath $CredentialPath -ErrorAction Stop
    $payload = $raw | ConvertFrom-Json -ErrorAction Stop
    if ($payload.format -ne 'dpapi_local_machine_v1') {
        throw 'El archivo no corresponde al formato protegido actual.'
    }

    $plainPassword = Unprotect-SmokePassword -ProtectedPassword ([string]$payload.protected_password)
    if ([string]::IsNullOrWhiteSpace([string]$payload.username) -or [string]::IsNullOrWhiteSpace($plainPassword)) {
        throw 'La credencial tecnica protegida no contiene usuario o clave validos.'
    }

    return [pscustomobject]@{
        Username = [string]$payload.username
        Password = $plainPassword
        Source = 'credential_file'
    }
}

function Import-SmokeCredentialLegacyNative {
    param([string]$CredentialPath)

    $credential = Import-Clixml -LiteralPath $CredentialPath -ErrorAction Stop
    if ($credential -isnot [System.Management.Automation.PSCredential]) {
        throw 'El archivo de credenciales legado no contiene un PSCredential valido.'
    }

    $plainPassword = ConvertTo-PlainText $credential.Password
    if ([string]::IsNullOrWhiteSpace($credential.UserName) -or [string]::IsNullOrWhiteSpace($plainPassword)) {
        throw 'La credencial tecnica legada no contiene usuario o clave validos.'
    }

    return [pscustomobject]@{
        Username = $credential.UserName
        Password = $plainPassword
        Source = 'credential_file'
    }
}

function Import-SmokeCredentialLegacyInCleanProcess {
    param([string]$CredentialPath)

    $powerShellExe = Get-SmokePowerShellExecutable
    $escapedPath = $CredentialPath.Replace("'", "''")
    $script = @"
`$credential = Import-Clixml -LiteralPath '$escapedPath' -ErrorAction Stop
if (`$credential -isnot [System.Management.Automation.PSCredential]) {
    throw 'El archivo de credenciales legado no contiene un PSCredential valido.'
}
`$bstr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR(`$credential.Password)
try {
    `$payload = [ordered]@{
        Username = `$credential.UserName
        Password = [Runtime.InteropServices.Marshal]::PtrToStringBSTR(`$bstr)
    } | ConvertTo-Json -Compress
    Write-Output `$payload
} finally {
    [Runtime.InteropServices.Marshal]::ZeroFreeBSTR(`$bstr)
}
"@
    $encoded = [Convert]::ToBase64String([System.Text.Encoding]::Unicode.GetBytes($script))
    $result = & $powerShellExe -NoProfile -ExecutionPolicy Bypass -EncodedCommand $encoded 2>$null
    if ($LASTEXITCODE -ne 0 -or [string]::IsNullOrWhiteSpace(($result | Out-String))) {
        throw 'No fue posible abrir la credencial tecnica legada en un proceso limpio de PowerShell.'
    }

    $payload = ($result | Out-String).Trim() | ConvertFrom-Json -ErrorAction Stop
    if ([string]::IsNullOrWhiteSpace($payload.Username) -or [string]::IsNullOrWhiteSpace($payload.Password)) {
        throw 'La credencial tecnica legada obtenida en proceso limpio vino incompleta.'
    }

    return [pscustomobject]@{
        Username = [string]$payload.Username
        Password = [string]$payload.Password
        Source = 'credential_file'
    }
}

function Resolve-SmokeCredential {
    param(
        [string]$Username,
        [string]$Password,
        [string]$CredentialPath,
        [string]$FallbackUsername = "",
        [string]$FallbackPassword = ""
    )

    if (-not [string]::IsNullOrWhiteSpace($Username) -and -not [string]::IsNullOrWhiteSpace($Password)) {
        return [pscustomobject]@{
            Username = $Username
            Password = $Password
            Source = 'arguments'
        }
    }

    $credentialFileExists = -not [string]::IsNullOrWhiteSpace($CredentialPath) -and (Test-Path $CredentialPath)
    if ($credentialFileExists) {
        $errors = New-Object System.Collections.Generic.List[string]

        foreach ($resolver in @(
            'Import-SmokeCredentialProtectedFile',
            'Import-SmokeCredentialLegacyNative',
            'Import-SmokeCredentialLegacyInCleanProcess'
        )) {
            try {
                return & $resolver -CredentialPath $CredentialPath
            } catch {
                $errors.Add($_.Exception.Message)
            }
        }

        throw ('No fue posible leer la credencial tecnica en {0}. Detalle: {1}' -f $CredentialPath, ($errors -join ' | '))
    }

    if (-not [string]::IsNullOrWhiteSpace($FallbackUsername) -and -not [string]::IsNullOrWhiteSpace($FallbackPassword)) {
        return [pscustomobject]@{
            Username = $FallbackUsername
            Password = $FallbackPassword
            Source = 'fallback'
        }
    }

    throw 'No se encontraron credenciales para el smoke test.'
}

function New-SmokePassword {
    param([int]$Length = 28)

    $alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz23456789!@#$%^&*-_"
    $chars = $alphabet.ToCharArray()
    $bytes = New-Object byte[] ($Length * 2)
    [System.Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($bytes)
    $builder = New-Object System.Text.StringBuilder
    foreach ($byte in $bytes) {
        if ($builder.Length -ge $Length) {
            break
        }
        [void]$builder.Append($chars[$byte % $chars.Length])
    }
    return $builder.ToString()
}