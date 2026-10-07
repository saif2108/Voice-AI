param(
    [Parameter(Mandatory=$true)][string]$BackupPath,
    [string]$Container = 'xymphony-postgres',
    [string]$TargetDatabase = 'xymphony_test_restore',
    [string]$DatabaseUser = 'xymphony'
)
$ErrorActionPreference = 'Stop'
if ($TargetDatabase -notmatch '^xymphony_test_[a-z0-9_]+$') {
    throw 'Restore is restricted to a newly created isolated xymphony_test_* database'
}
$restoreName = 'restore-' + [guid]::NewGuid().ToString('N') + '.dump'
$containerPath = '/tmp/' + $restoreName
# No drop, --clean, or replacement of an existing database is permitted.
docker exec $Container createdb --username=$DatabaseUser $TargetDatabase
if ($LASTEXITCODE -ne 0) { throw 'Target already exists or creation failed; no database was changed' }
docker cp $BackupPath "${Container}:${containerPath}"
if ($LASTEXITCODE -ne 0) { throw 'Copying the dump failed' }
docker exec $Container pg_restore --exit-on-error --no-owner --no-acl --username=$DatabaseUser --dbname=$TargetDatabase $containerPath
if ($LASTEXITCODE -ne 0) { throw 'Restore failed; preserve the isolated database for diagnosis' }
docker exec $Container rm -- $containerPath
docker exec $Container psql --username=$DatabaseUser --dbname=$TargetDatabase --command='SELECT version_num FROM alembic_version; SELECT extname, extversion FROM pg_extension WHERE extname = ''vector'';'
if ($LASTEXITCODE -ne 0) { throw 'Restored database verification failed' }
