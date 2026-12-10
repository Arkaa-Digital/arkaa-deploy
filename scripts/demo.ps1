# Local demo on Windows with only Docker Desktop and Git (DEP-015). Same steps as scripts/demo.sh.
#   .\scripts\demo.ps1 up       build and start the demo, wait until every service is healthy
#   .\scripts\demo.ps1 down     stop the demo, keep its data
#   .\scripts\demo.ps1 reset    stop the demo and delete its data (next "up" starts fresh)
#   .\scripts\demo.ps1 status   one PASS/FAIL line per container and per check (sign-in, APIs)
param([Parameter(Position = 0)][ValidateSet('up', 'down', 'reset', 'status')][string]$Command)

$ErrorActionPreference = 'Stop'
Set-Location (Split-Path -Parent $PSScriptRoot)
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
$compose = @('compose', '--env-file', '.env', '-f', 'compose/dev.yml')
$services = @('postgres', 'keycloak', 'minio', 'valkey', 'mailpit', 'compact', 'compact-issuer', 'web')

function Invoke-Compose([string[]]$Arguments) {
    & docker @compose @Arguments | Out-Host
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

switch ($Command) {
    'up' {
        $code = Invoke-Compose @('--profile', 'demo', 'up', '-d', '--build', '--wait', '--wait-timeout', '600')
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
