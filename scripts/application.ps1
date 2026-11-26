param(
    [ValidateSet('start', 'stop', 'status', 'check')]
    [string]$Action = 'start',
    [string]$EnvironmentFile = '',
    [string]$Project = 'xymphony-app'
)

$ErrorActionPreference = 'Stop'
$repository = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
if (-not $EnvironmentFile) {
    $EnvironmentFile = if (Test-Path -LiteralPath (Join-Path $repository '.env.local') -PathType Leaf) {
        '.env.local'
    } else { '.env.production' }
}
$environmentPath = if ([IO.Path]::IsPathRooted($EnvironmentFile)) {
    $EnvironmentFile
} else { Join-Path $repository $EnvironmentFile }
if (-not (Test-Path -LiteralPath $environmentPath -PathType Leaf)) {
    throw 'Create a private environment file from .env.local.example or .env.production.example first. No credentials are generated.'
}
# Compose reads the same private file for interpolation and container settings.
# Never render `compose config` to stdout: it contains resolved secrets.
$previous = $env:XYMPHONY_ENV_FILE
try {
    $env:XYMPHONY_ENV_FILE = $environmentPath
    $compose = @('compose', '--project-name', $Project, '--project-directory', $repository,
        '--env-file', $environmentPath, '-f', (Join-Path $repository 'docker-compose.production.yml'))
    & docker @compose config --quiet
    if ($LASTEXITCODE -ne 0) { throw 'Compose configuration is invalid; no services changed.' }
    # When the local customer-link issuer is enabled, prove the API is reachable
    # from the host only through loopback. Keep resolved config in memory; it
    # contains secrets and must never be written to stdout or logs.
    $resolvedCompose = & docker @compose config --format json | ConvertFrom-Json
    if ($LASTEXITCODE -ne 0 -or $null -eq $resolvedCompose) {
        throw 'Resolved Compose configuration could not be inspected; no services changed.'
    }
    $localIssuanceEnabled = [string]$resolvedCompose.services.api.environment.LOCAL_CUSTOMER_LINK_ISSUANCE_ENABLED
    if ($localIssuanceEnabled -match '^(?i:true)$') {
        $apiPorts = @($resolvedCompose.services.api.ports)
        if ($apiPorts.Count -ne 1 -or $apiPorts[0].host_ip -ne '127.0.0.1') {
            throw 'Local customer-link issuance requires exactly one API port binding on 127.0.0.1; no services changed.'
        }
    }
    Write-Output "Using environment file: $environmentPath"
    if ($Action -eq 'start') {
        & docker @compose build migrate dashboard
        if ($LASTEXITCODE -ne 0) { throw 'Image build failed; no application services started.' }
    }
    if ($Action -in @('check', 'start')) {
        # Validate actual application settings, not just Compose interpolation.
        # No database connection or provider requests; omit all input values.
        $validation = @'
import sys
from pydantic import ValidationError
from xymphony_api.config import Settings
try:
    settings = Settings(_env_file=None)
except ValidationError as error:
    for issue in error.errors(include_input=False, include_context=False, include_url=False):
        print("Configuration invalid: " + ".".join(map(str, issue["loc"])) + ": " + issue["msg"], file=sys.stderr)
    sys.exit(1)
except Exception:
    print("Configuration invalid; check database URL and required settings (values withheld).", file=sys.stderr)
    sys.exit(1)
print("Application configuration valid (" + settings.xymphony_env + "); no database or provider requests made.")
'@
        # Windows PowerShell 5.1 strips embedded quotes from native -c arguments.
        # Keep code out of argv entirely; -T preserves piped stdin without a TTY.
        $validation | & docker @compose run --no-deps --rm --pull never -T --entrypoint python migrate -
        if ($LASTEXITCODE -ne 0) { throw 'Application configuration validation failed; no application services started. For check, build the migrate image first if absent.' }
    }
    switch ($Action) {
        'check' { Write-Output 'Compose and application configuration valid; existing services unchanged.' }
        'start' {
            # Uses only normal application entrypoints, never acceptance fixtures.
            # The one-shot serialized migration must succeed before API startup.
            & docker @compose up --no-build --detach --wait --wait-timeout 600
            if ($LASTEXITCODE -ne 0) { throw 'Startup failed. Existing data is retained; inspect compose service logs.' }
        }
        'stop' {
            & docker @compose stop
            if ($LASTEXITCODE -ne 0) { throw 'One or more services could not stop cleanly.' }
        }
        'status' {
            & docker @compose ps
            if ($LASTEXITCODE -ne 0) { throw 'Service status failed.' }
        }
    }
} finally {
    if ($null -eq $previous) { Remove-Item Env:XYMPHONY_ENV_FILE -ErrorAction SilentlyContinue }
    else { $env:XYMPHONY_ENV_FILE = $previous }
}
