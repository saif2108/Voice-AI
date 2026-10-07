# Backup and restore

## Service targets and responsibility

Suggested initial targets: **RPO 24 hours, RTO 2 hours** for a single-host deployment.
These are operator targets, not measured production guarantees. Schedule daily custom
format pg_dump plus encrypted, access-controlled off-host copies and retention.
A 24-hour dump schedule cannot meet a smaller RPO; use managed PostgreSQL continuous
backup/PITR or validated WAL archiving for that requirement. Backups contain private
conversations/documents; never commit them or print their contents/secrets.

The scripts create binary dumps inside the PostgreSQL container and use docker cp.
PowerShell text redirection can corrupt binary pg_dump output. Supply the correct
container/database/user and prepare an output directory outside Git/OneDrive:

```powershell
./scripts/backup.ps1 -OutputPath 'C:/private-backups/xymphony.dump'
./scripts/restore-test.ps1 -BackupPath 'C:/private-backups/xymphony.dump' -TargetDatabase xymphony_test_restore_20261007
```

Backup prints a SHA-256 checksum. Off-host transfer, encryption, scheduler and cloud
credentials are deployment responsibilities; they are not silently provisioned.
Restore refuses an existing target and is restricted to fresh `xymphony_test_*` names.
It uses pg_restore --exit-on-error, then checks revision/vector. It never drops or
recreates the development database. Preserve a failed isolated restore for diagnosis.

## Rehearsal

The integration recovery harness backs up a seeded isolated `xymphony_test` journey
and restores to a new disposable database. It verifies agents, published versions,
deployments, sessions/conversations, KBs/documents/chunks/embeddings, workflow state and
evaluation results, then performs real pgvector retrieval from the restored corpus.
It cleans up only its newly created database. A dump/revision check alone does not
prove the product can recover.

```powershell
$env:POSTGRES_PORT='5433'
uv run --no-sync pytest tests/integration/test_backup_restore.py -q
```

Record restore duration and backup age at every rehearsal; rehearse before upgrades
and at least monthly. A local rehearsal is not proof that off-host production backups
exist. After a real restore check memberships/RBAC, generation pins, embeddings,
worker epochs, unresolved receipts and job retries; restart consumers with fresh
process identities and explicitly reconcile uncertain external side effects.

If a model revision changes, reindex into a new generation and verify retrieval
before publishing a new version. Preserve the previous generation until references
are no longer needed. Do not delete old knowledge as a restore shortcut.
