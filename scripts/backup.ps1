param(
    [Parameter(Mandatory=$true)][string]$OutputPath,
    [string]$Container = 'xymphony-postgres',
    [string]$Database = 'xymphony',
    [string]$DatabaseUser = 'xymphony'
)
$ErrorActionPreference = 'Stop'
# Write the binary dump inside the container; PowerShell redirection can corrupt it.
$backupName = 'xymphony-' + [guid]::NewGuid().ToString('N') + '.dump'
$containerPath = '/tmp/' + $backupName
docker exec $Container pg_dump --format=custom --no-owner --no-acl --username=$DatabaseUser --dbname=$Database --file=$containerPath
if ($LASTEXITCODE -ne 0) { throw 'pg_dump failed' }
docker cp "${Container}:${containerPath}" $OutputPath
if ($LASTEXITCODE -ne 0) { throw 'Copying the dump failed' }
docker exec $Container rm -- $containerPath
Get-FileHash -Algorithm SHA256 -LiteralPath $OutputPath
