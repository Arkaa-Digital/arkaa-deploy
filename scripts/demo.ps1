# Local demo on Windows with only Docker Desktop and Git (DEP-015). Same steps as scripts/demo.sh.
#   .\scripts\demo.ps1 up       check Docker and the ports, build (up to 3 tries) and start the demo, wait until healthy
#   .\scripts\demo.ps1 down     stop the demo, keep its data
#   .\scripts\demo.ps1 reset    stop the demo and delete its data (next "up" starts fresh)
#   .\scripts\demo.ps1 status   one PASS/FAIL line per container and per check (sign-in, APIs)
param([Parameter(Position = 0)][ValidateSet('up', 'down', 'reset', 'status')][string]$Command)

$ErrorActionPreference = 'Stop'
Set-Location (Split-Path -Parent $PSScriptRoot)
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
# Each stack gets its own random service secret when .env leaves it empty or holds the old published
# sample (CORE-045), as scripts/env-secrets.sh does.
foreach ($name in @('ARKAA_PATIENT_SERVICE_SECRET', 'ARKAA_ORGANISATION_SERVICE_SECRET', 'ARKAA_AUTH_SERVICE_SECRET')) {
    $envText = Get-Content .env -Raw
    if ($envText -match "(?m)^$name=[^\s#]" -and $envText -notmatch "(?m)^$name=arkaa-dev-patient-service-secret\s*$") { continue }
    $bytes = New-Object byte[] 32
    [System.Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($bytes)
    $value = -join ($bytes | ForEach-Object { $_.ToString('x2') })
    if ($envText -match "(?m)^$name=") {
        $envText = $envText -replace "(?m)^$name=[^\r\n]*", "$name=$value"
    } else {
        $envText = $envText.TrimEnd() + "`n$name=$value`n"
    }
    Set-Content -Path .env -Value $envText -NoNewline -Encoding ascii
}
$compose = @('compose', '--env-file', '.env', '-f', 'compose/dev.yml')
$services = @('postgres', 'keycloak', 'minio', 'valkey', 'mailpit', 'compact', 'compact-issuer', 'web')

# Docker writes progress and errors to stderr. Under 'Stop', Windows PowerShell 5.1 can turn a stderr
# line into a terminating error, which would skip the exit-code check and the build retry. Stderr is
# therefore shown as plain text and only the exit code decides success.
function Invoke-Compose([string[]]$Arguments) {
    $ErrorActionPreference = 'Continue'
    & docker @compose @Arguments 2>&1 | ForEach-Object { "$_" } | Out-Host
    return $LASTEXITCODE
}

# Prints one line per container and returns only whether all are healthy.
function Test-Containers {
    # Windows PowerShell 5.1 turns native stderr into an error under 'Stop'; compose warnings must not end status.
    $ErrorActionPreference = 'Continue'
    $failed = $false
    foreach ($service in $services) {
        $line = (& docker @compose --profile demo ps --all --format '{{.State}} {{.Health}}' $service 2>$null | Select-Object -First 1)
        $parts = "$line".Trim() -split ' ', 2
        $state = $parts[0]
        $health = if ($parts.Count -gt 1) { $parts[1] } else { '' }
        if ($state -eq 'running' -and ($health -eq '' -or $health -eq 'healthy')) {
            Write-Host "PASS container ${service}: $(if ($health) { $health } else { 'running' })"
        } else {
            Write-Host "FAIL container ${service}: $(if ($state) { $state } else { 'missing' }) $health"
            $failed = $true
        }
    }
    return -not $failed
}

# The .env setting behind each published port ("service target" -> variable).
$portSettings = @{
    'postgres 5432' = 'POSTGRES_PORT'; 'keycloak 8080' = 'KEYCLOAK_PORT'; 'minio 9000' = 'MINIO_API_PORT'
    'minio 9001' = 'MINIO_CONSOLE_PORT'; 'valkey 6379' = 'VALKEY_PORT'; 'mailpit 1025' = 'SMTP_PORT'
    'mailpit 8025' = 'MAILPIT_PORT'; 'compact 8081' = 'COMPACT_PORT'; 'web 8080' = 'WEB_PORT'
}

function Test-PortInUse([int]$Port) {
    $client = New-Object System.Net.Sockets.TcpClient
    try { return $client.ConnectAsync('127.0.0.1', $Port).Wait(1000) } catch { return $false } finally { $client.Dispose() }
}

# Stops "up" early with a clear message instead of a failure deep inside the image build.
function Test-Preflight {
    $ErrorActionPreference = 'Continue'
    $dockerOk = $false
    try { & docker info *> $null; $dockerOk = ($LASTEXITCODE -eq 0) } catch { $dockerOk = $false }
    if (-not $dockerOk) {
        [Console]::Error.WriteLine('Docker is not running. Start Docker Desktop, wait until it shows it is running, then run this again.')
        return $false
    }
    # A second "up" on a running demo finds its own ports in use; that is fine.
    $running = (& docker @compose --profile demo ps -q 2>$null | Out-String).Trim()
    if ($running) { return $true }
    # Ports resolved by compose exactly as "up" does (shell, then .env with its quoting and comments, then the default).
    $json = (& docker @compose --profile demo config --format json | Out-String)
    if ($LASTEXITCODE -ne 0) { return $false }
    $config = $json | ConvertFrom-Json
    $failed = $false
    foreach ($service in $config.services.PSObject.Properties) {
        foreach ($mapping in @($service.Value.ports)) {
            if (-not $mapping -or -not $mapping.published) { continue }
            $port = [int]"$($mapping.published)"
            if (Test-PortInUse $port) {
                $setting = $portSettings["$($service.Name) $($mapping.target)"]
                if (-not $setting) { $setting = "the port of $($service.Name)" }
                [Console]::Error.WriteLine("Port $port ($($service.Name)) is already in use by another program. Stop that program, or set a free port in .env ($setting=<port>), then run this again.")
                $failed = $true
            }
        }
    }
    return -not $failed
}

# Builds the demo images. Download sites (Maven Central, npm) sometimes refuse a burst of requests
# with "429 Too Many Requests", so the build is tried up to three times before "up" gives up.
# Docker keeps the finished build steps, so a second attempt continues where the first stopped.
function Invoke-Build {
    $attempts = if ($env:DEMO_BUILD_ATTEMPTS) { [int]$env:DEMO_BUILD_ATTEMPTS } else { 3 }
    $delay = if ($env:DEMO_BUILD_RETRY_DELAY) { [int]$env:DEMO_BUILD_RETRY_DELAY } else { 60 }
    for ($attempt = 1; ; $attempt++) {
        if ((Invoke-Compose @('--profile', 'demo', 'build')) -eq 0) { return $true }
        if ($attempt -ge $attempts) {
            [Console]::Error.WriteLine("The demo images did not build after $attempts attempts. Check the internet connection, wait a few minutes, then run this again.")
            return $false
        }
        [Console]::Error.WriteLine("The image build failed (attempt $attempt of $attempts). A download site may be limiting requests; trying again in $delay seconds.")
        Start-Sleep -Seconds $delay
    }
}

switch ($Command) {
    'up' {
        if (-not (Test-Preflight)) { exit 1 }
        if (-not (Invoke-Build)) { exit 1 }
        $code = Invoke-Compose @('--profile', 'demo', 'up', '-d', '--wait', '--wait-timeout', '600')
        if ($code -ne 0) { exit $code }
        $code = Invoke-Compose @('--profile', 'seed', 'run', '--rm', '--no-deps', 'demo-seed')
        if ($code -ne 0) { exit $code }
        $port = if ($env:WEB_PORT) { $env:WEB_PORT } else { '4200' }
        $fromEnvFile = Select-String -Path .env -Pattern '^WEB_PORT=(\d+)' | Select-Object -First 1
        if (-not $env:WEB_PORT -and $fromEnvFile) { $port = $fromEnvFile.Matches[0].Groups[1].Value }
        Write-Output "Arkaa demo: http://localhost:$port  (user tenant-admin, password dev-only-password; synthetic data)"
    }
    'down' { exit (Invoke-Compose @('--profile', 'demo', '--profile', 'distributed', 'down', '--remove-orphans')) }
    'reset' { exit (Invoke-Compose @('--profile', 'demo', '--profile', 'distributed', 'down', '--remove-orphans', '--volumes')) }
    'status' {
        $ok = Test-Containers
        $code = Invoke-Compose @('--profile', 'demo', '--profile', 'check', 'run', '--rm', '--no-deps', 'demo-check')
        if (-not $ok -or $code -ne 0) { exit 1 }
    }
    default {
        Write-Error 'usage: .\scripts\demo.ps1 up|down|reset|status'
        exit 2
    }
}
