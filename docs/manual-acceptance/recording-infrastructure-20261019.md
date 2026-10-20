# Minimum recording infrastructure — local acceptance

Reviewed again on 2026-10-20: [technical audit](claims-final-audit-20261020.md).
No recording service or shared mount was provisioned during that review. Offline
adapter/persistence tests do not establish real audio or remote deletion acceptance.

This document provisions nothing. No ports, Docker resources, recordings or paid
provider operations are created by the preflight command below.

## What the current adapter actually needs

1. LiveKit server/project and server API credentials.
2. An Egress service for that SAME LiveKit deployment.
3. For self-hosted LiveKit/Egress, the corresponding Redis and network connectivity.
4. One private filesystem directory visible to both Egress and the API/background
   worker. Egress writes audio-only room-composite OGG; API reads private bytes.
5. Explicit recording notice/grant on the particular call attempt, an enabled
   recording gate, and a real connected room. No recording should start on a
   generic form upload or before consent.

Development Compose currently has PostgreSQL only. Production Compose has API,
workers and database but does NOT mount a shared recording directory or provision
LiveKit/SIP/Egress/Redis. Starting either Compose file does not supply recording.
Do not start production Compose just to add recording: it contains a migrate service.

LiveKit Cloud Egress availability is not sufficient for THIS adapter's filesystem
output: a remote worker's local file cannot be read from this Windows computer.
The implemented recording adapter has no S3/cloud-URL retrieval path. Choose a
compatible self-hosted/shared-mount deployment or separately design a private
object-storage adapter; do not silently change storage architecture.

## Read-only preflight

From repository root:

```powershell
uv run --no-sync --env-file .env python -m xymphony_api.claims.recording_check
```

Exit 2 means local storage configuration is incomplete; exit 0 means local path
checks passed, NOT that a real recording works. Output includes booleans only.
`shared_mount_verified` and `private_acl_verified` remain false until independently
tested; configured paths/credentials are never represented as proof.

Current run: LiveKit credentials present; recording disabled; private root absent;
Egress path absent. No ClamAV, Egress or Redis service was added/started.

## Windows host + Linux Egress example (operator provisioning, not executed)

Select an absolute private host directory outside OneDrive, public web roots and
symlink/junction ancestors. A candidate location is a dedicated subdirectory under
the current user's LocalAppData. Review Windows ACLs before storing customer audio.
Do not use a world-readable shared download folder.

If Python services run on Windows and Egress in Docker:

* Provision the selected host directory deliberately.
* Set process `CLAIM_MEDIA_ROOT` to that actual Windows directory.
* Mount that exact host directory into Egress at a private container path such as
  `/private-recordings` and set process `CLAIM_MEDIA_EGRESS_ROOT=/private-recordings`.
* Ensure Egress's runtime UID can write and the API/background user can read/delete.
* If API/background also run in containers, mount the same host directory there
  and set their `CLAIM_MEDIA_ROOT` to their own container-visible path.
* Do not publish the mount with nginx/static routes or a public file server.
* Verify the mount using a harmless manually provisioned sentinel file, matching
  its bytes/hash from each process boundary; then remove only that test sentinel.
* Verify private ACLs separately. Path existence is not a permissions audit.

Only after infrastructure, consent and explicit spending authorization, set
`CLAIM_MEDIA_ENABLED=true` consistently for relevant processes. Configure
`CLAIM_MEDIA_RETENTION_DAYS` and `CLAIM_MEDIA_MAX_BYTES`. The safe acceptance
launcher deliberately overrides the enabled flag false unless the operator uses
its manual `--provider-config` profile. No credentials are placed in this document.

## Actual recording acceptance

Use a dedicated synthetic call. Observe no egress before grant, document grant,
speak distinctive non-sensitive phrases, end naturally, reconcile the egress,
then prove the private artifact contains those phrases. Verify content hash,
attempt association, authorized playback/download and cross-project denial.
Use separate fixtures for consent denial/withdrawal, unavailable mount, ambiguous
egress start, repeated processing and expiry/deletion. Never blindly start another
egress after a lost response. No acoustic/recording claim passes from PCM fixtures.

## Post-call audio transcription

The new optional AssemblyAI batch adapter uses the existing key, but requires BOTH
`CLAIM_AUDIO_STT_ENABLED=true` and `CLAIM_AUDIO_STT_UPLOAD_AUTHORIZED=true`.
It operates only on ended calls with available, retained, granted-consent audio.
This gate is separate from recording consent. Defaults remain disabled.

Optional settings: `CLAIM_AUDIO_STT_MODEL` (default `universal-2`),
`CLAIM_AUDIO_STT_DEADLINE_SECONDS` (45), `CLAIM_AUDIO_STT_POLL_SECONDS` (2).
Current adapter uses the US `api.assemblyai.com` endpoint; regional deployment
selection is not implemented. Account/model/data-residency approval is manual.

Provider upload is private to AssemblyAI, but it is still an external copy. Agree
on the provider's retention/deletion policy before enabling the upload gate.
Local media deletion does not automatically delete provider-side recordings or
transcripts. Provider-side cleanup automation is not included in this scoped
adapter; do not claim complete external deletion acceptance.

Durable checkpoints in existing media-job JSON contain phase, content hash, model
and transcript ID only. Upload URL, key and transcript text are excluded. A lost
upload/submission response fails closed: generic Retry does NOT authorize another
POST. A known ID is polled on retry. If the ID could not be persisted, an operator
must reconcile provider history securely; no automatic reconciliation/redial tool
is supplied. A successful submission does not establish transcript correctness.

References:

* [LiveKit Egress deployment](https://docs.livekit.io/transport/self-hosting/egress/)
* [AssemblyAI upload](https://www.assemblyai.com/docs/pre-recorded-audio/api-reference/files/upload)
* [AssemblyAI transcript submission](https://www.assemblyai.com/docs/pre-recorded-audio/api-reference/transcripts/submit)
