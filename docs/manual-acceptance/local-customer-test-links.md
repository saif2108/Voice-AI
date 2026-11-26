# Local customer test links

The local customer-link issuer creates a normal claim access grant and returns
its token once to an authenticated project owner or admin. It does not queue
notification work. The feature is disabled by default and is not a replacement
for the SMS or WhatsApp workflow.

## Enable only for a local test

The API setting defaults to `false`. For the repository's Compose launcher,
set `LOCAL_CUSTOMER_LINK_ISSUANCE_ENABLED=true` in the selected local
environment file or the PowerShell process that invokes the launcher, then
restart the API service. The setting defaults to `false` and is passed to the
API. Do not use the flag in a production environment. Production settings
reject it, and the route also rejects production at request time. Leave the
setting absent or `false` when local issuance is not being tested.

The customer site origin must already be configured as the exact local origin
`http://localhost:3000` with the existing development cookie policy. The API
must be published on host loopback only. `scripts/application.ps1 check` and
`start` inspect the resolved Compose port binding (without printing the
resolved configuration) and reject local issuance unless the API has exactly
one binding on `127.0.0.1`.

On Docker Desktop, a request sent by the host to that loopback-published API
can arrive inside the API container with the Docker bridge gateway as its peer
address. If live inspection confirms that topology for the local project, set
`LOCAL_CUSTOMER_LINK_ISSUANCE_TRUSTED_HOST_PEER` in the private local
environment file to that exact private IPv4 peer. The API accepts that peer
only while local issuance is enabled in a non-production environment; unset
or `false` issuance continues to reject it. Do not trust a gateway based only
on its being a Docker address, and re-verify the peer after network/Compose
changes. The API does not use `Forwarded`, `X-Forwarded-For`, or other
client-supplied forwarding headers to establish this trust. Exact Origin and
Host checks remain mandatory. Production rejects both local issuance and the
trusted-peer setting.

## Issue and use a link

1. Sign in to the local dashboard as a project owner or admin.
2. Open the intended claim and its customer-link management section.
3. Select **Create local customer test link** under the clearly marked
   **LOCAL TEST LINK** panel. No SMS or WhatsApp channel is selected or called.
4. Copy the one-time link and paste it into a separate private browser window.
   The dashboard keeps it only in component memory and clears it after copying
   or when the component is left. The local operator necessarily sees the
   URL while copying it.
5. Use the normal **Open my claim** action. The existing customer exchange,
   one-time grant consumption, customer session, CSRF and claim-scope checks
   are unchanged.

An unexpired grant, including an exchanged grant with a customer session,
blocks another local issuance. Revoke it through the existing staff grant
revocation control first. If the request result is uncertain, refresh grant
history and revoke any resulting grant before requesting another link. A
replayed idempotency key never returns the token again.

The route uses no notification request, notification command, delivery
attempt, job, or provider operation. It does create a standard access grant and
a token-free local issuance receipt. Do not enable this feature for production
customer delivery or use it to distribute links outside the local test.
