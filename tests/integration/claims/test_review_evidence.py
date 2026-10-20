"""Real HTTP/PostgreSQL/blob/PDF lifecycle; only malware scanner result is fake."""

import io
from concurrent.futures import ThreadPoolExecutor
from uuid import UUID, uuid4

import pytest
from PIL import Image
from pypdf import PdfReader
from sqlalchemy import func, select, text
from tests.integration.claims.test_customer_delivery import delivery, login  # noqa: F401

from xymphony_api.claims.contracts import FieldMutation, FieldUpdate
from xymphony_api.claims.customer_access import CustomerClaimService
from xymphony_api.claims.evidence_files import EvidenceSettings, scan, sha, validate_file
from xymphony_api.claims.review import ConfirmReview, ReviewService
from xymphony_api.claims.review_jobs import execute_pdf, execute_scan
from xymphony_api.claims.review_models import EvidenceRow, ExportRow, FinalSnapshotRow
from xymphony_api.claims.service import ClaimService
from xymphony_api.errors import AppError
from xymphony_api.jobs import JobLedger


def image():
    data = io.BytesIO()
    Image.new("RGB", (4, 4), "blue").save(data, format="PNG")
    return data.getvalue()


def staff_base(d):
    return f"/v1/projects/{d['project']}/claims/{d['claim']}"


def head(d, key=None):
    headers = login(d)
    headers["Idempotency-Key"] = key or uuid4().hex
    return headers


def make_fields_ready(d):
    values = dict(
        policyNumber="TEST-000",
        incidentDate="2026-01-01",
        incidentType="Vehicle collision",
        incidentDescription="Fictional collision and long café information. Καλημέρα.",
        incidentLocation="Test street",
        estimatedDamageAmount="125.00",
        hasOtherParty=False,
    )
    with d["factory"].begin() as sql:
        claims = ClaimService(sql, d["project"], d["actor"])
        claim = claims.repo.claim(d["claim"], lock=True)
        claim.status = "in_progress"
        claim.revision += 1
        for field, value in values.items():
            form = claims.get(d["claim"]).form
            claims.mutate_field(
                d["claim"],
                field,
                FieldUpdate(
                    expected_form_revision=form.form_revision,
                    expected_field_revision=form.fields[field].revision,
                    action="proposed",
                    value=value,
                ),
                uuid4().hex,
                "proposed",
            )
        for field in claims.get(d["claim"]).form.fields:
            form = claims.get(d["claim"]).form
            if field == "otherPartyDetails":
                action = "marked_not_applicable"
            elif field == "hasOtherParty":
                continue
            else:
                action = "confirmed"
            claims.mutate_field(
                d["claim"],
                field,
                FieldMutation(
                    expected_form_revision=form.form_revision,
                    expected_field_revision=form.fields[field].revision,
                ),
                uuid4().hex,
                action,
            )


def upload(d, headers, key=None, replaces=None):
    review = d["client"].get("/v1/customer/claim/final-review").json()
    params = dict(
        requirement_id="photos",
        expected_claim_revision=review["snapshot"]["claim_revision"],
        filename="damage.png",
    )
    if replaces:
        params["replaces_id"] = replaces
    h = {**headers, "Content-Type": "image/png", "Idempotency-Key": key or uuid4().hex}
    response = d["client"].post(
        "/v1/customer/claim/evidence", params=params, content=image(), headers=h
    )
    assert response.status_code == 200, response.text
    return response.json(), params, h


def run_scan(d, result="clean"):
    ledger = JobLedger(d["factory"])
    job = ledger.claim(uuid4(), kinds=("claim_evidence_scan",), project_id=d["project"])
    assert job
    execute_scan(d["factory"], job, lambda data: result)
    ledger.finish(job)


def accept(d, identifier):
    review = d["client"].get(staff_base(d) + "/final-review").json()
    row = next(r for r in review["evidence"] if r["id"] == identifier)
    response = d["client"].post(
        staff_base(d) + f"/evidence/{identifier}/review",
        json=dict(
            expected_claim_revision=review["snapshot"]["claim_revision"],
            expected_evidence_revision=row["revision"],
            decision="accepted",
        ),
        headers={"Idempotency-Key": uuid4().hex},
    )
    assert response.status_code == 200, response.text


def ready(d, headers=None):
    make_fields_ready(d)
    headers = headers or head(d)
    row, _, _ = upload(d, headers)
    run_scan(d)
    accept(d, row["id"])
    review = d["client"].get("/v1/customer/claim/final-review").json()
    assert review["ready"], review
    body = dict(
        expected_claim_revision=review["snapshot"]["claim_revision"],
        expected_form_revision=review["snapshot"]["form_revision"],
        snapshot_digest=review["snapshot_digest"],
        text_version="final-intake-accuracy-v1",
    )
    return headers, row, body


def test_complete_customer_confirmation_pdf_and_historical_export(delivery):  # noqa: F811
    d = delivery
    headers, row, body = ready(d)
    http = d["client"]
    confirmed = http.post("/v1/customer/claim/confirm", json=body, headers=headers)
    assert confirmed.status_code == 200, confirmed.text
    assert (
        http.post("/v1/customer/claim/confirm", json=body, headers=headers).json()
        == confirmed.json()
    )
    expected = {k: v for k, v in body.items() if k.startswith("expected_")}
    export_headers = {**headers, "Idempotency-Key": uuid4().hex}
    response = http.post("/v1/customer/claim/exports", json=expected, headers=export_headers)
    assert response.status_code == 200, response.text
    export = response.json()
    assert export["status"] == "queued"
    assert (
        http.post("/v1/customer/claim/exports", json=expected, headers=export_headers).json()
        == export
    )
    ledger = JobLedger(d["factory"])
    job = ledger.claim(uuid4(), kinds=("claim_pdf",), project_id=d["project"])
    execute_pdf(d["factory"], job)
    ledger.finish(job)
    response = http.get(f"/v1/customer/claim/exports/{export['id']}/download")
    assert response.status_code == 200, response.text
    assert response.headers["cache-control"] == "no-store"
    assert "attachment" in response.headers["content-disposition"]
    pdf = PdfReader(io.BytesIO(response.content))
    rendered = "\n".join(page.extract_text() for page in pdf.pages)
    assert "TEST-000" not in rendered  # operator-only field remains private
    assert "Fictional collision" in rendered and "café" in rendered
    assert "not insurer submission" in rendered
    status = http.get(f"/v1/customer/claim/exports/{export['id']}").json()
    assert status["content_hash"] == sha(response.content)
    old_bytes = response.content
    upload(d, headers, replaces=row["id"])
    review = http.get("/v1/customer/claim/final-review").json()
    assert not review["ready"] and not review["confirmation"]["current"]
    assert http.get(f"/v1/customer/claim/exports/{export['id']}").json()["current"] is False
    assert http.get(f"/v1/customer/claim/exports/{export['id']}/download").content == old_bytes
    assert (
        http.post(
            "/v1/customer/claim/confirm",
            json=body,
            headers={**headers, "Idempotency-Key": uuid4().hex},
        ).status_code
        == 409
    )
    # Lost-response receipt remains the original result even after replacement.
    assert (
        http.post("/v1/customer/claim/confirm", json=body, headers=headers).json()
        == confirmed.json()
    )
    with d["factory"]() as sql:
        assert (
            sql.scalar(
                select(func.count())
                .select_from(FinalSnapshotRow)
                .where(FinalSnapshotRow.claim_id == d["claim"])
            )
            == 1
        )
        assert (
            sql.scalar(
                select(func.count()).select_from(ExportRow).where(ExportRow.claim_id == d["claim"])
            )
            == 1
        )


@pytest.mark.parametrize("result", ["unavailable", "infected", "clean"])
def test_scanning_and_review_are_separate_and_block_readiness(delivery, result):  # noqa: F811
    d = delivery
    make_fields_ready(d)
    headers = head(d)
    row, params, original = upload(d, headers)
    assert (
        d["client"]
        .post("/v1/customer/claim/evidence", params=params, content=image(), headers=original)
        .json()
        == row
    )
    assert d["client"].get(f"/v1/customer/claim/evidence/{row['id']}/download").status_code == 409
    run_scan(d, result)
    review = d["client"].get("/v1/customer/claim/final-review").json()
    assert not review["ready"]
    assert review["evidence"][0]["scan_status"] == result
    if result == "clean":
        accept(d, row["id"])
        assert d["client"].get("/v1/customer/claim/final-review").json()["ready"]
    else:
        response = d["client"].post(
            staff_base(d) + f"/evidence/{row['id']}/review",
            headers={"Idempotency-Key": uuid4().hex},
            json=dict(
                expected_claim_revision=review["snapshot"]["claim_revision"],
                expected_evidence_revision=review["evidence"][0]["revision"],
                decision="accepted",
            ),
        )
        assert response.status_code == 409


def test_unauthorized_cross_claim_review_and_revoked_download(delivery):  # noqa: F811
    d = delivery
    headers, row, body = ready(d)
    http = d["client"]
    assert (
        http.post(
            "/v1/customer/claim/confirm", json={**body, "ready": True}, headers=headers
        ).status_code
        == 422
    )
    assert http.get(f"/v1/customer/claim/evidence/{uuid4()}/download").status_code == 404
    assert (
        http.post(
            f"/v1/customer/claim/evidence/{row['id']}/review", json={}, headers=headers
        ).status_code
        == 404
    )
    assert http.get(f"/v1/projects/{uuid4()}/claims/{d['claim']}/final-review").status_code == 404
    assert (
        http.get(
            staff_base(d).replace(str(d["claim"]), str(uuid4())) + f"/evidence/{row['id']}/download"
        ).status_code
        == 404
    )
    with d["factory"].begin() as sql:
        from xymphony_api.claims.access_models import AccessGrantRow
        from xymphony_api.claims.contracts import utcnow

        sql.get(AccessGrantRow, d["grant"]).revoked_at = utcnow()
    assert http.get(f"/v1/customer/claim/evidence/{row['id']}/download").status_code == 401


def test_atomic_upload_events_and_rollback(delivery):  # noqa: F811
    d = delivery
    headers = head(d)
    from xymphony_api.claims.access_models import ClaimEventRow

    with d["factory"]() as sql:
        count = sql.scalar(
            select(func.count())
            .select_from(ClaimEventRow)
            .where(ClaimEventRow.claim_id == d["claim"])
        )
    row, _, _ = upload(d, headers)
    with d["factory"]() as sql:
        events = sql.scalars(
            select(ClaimEventRow)
            .where(ClaimEventRow.claim_id == d["claim"])
            .order_by(ClaimEventRow.sequence)
        ).all()
        assert len(events) == count + 1
        assert events[-1].payload["changes"] == ["evidence_uploaded"]
        assert row["filename"] not in str(events[-1].payload)
        assert "content_hash" not in str(events[-1].payload)


def test_pdf_failure_and_retry_from_same_snapshot(delivery):  # noqa: F811
    d = delivery
    headers, _, body = ready(d)
    http = d["client"]
    assert http.post("/v1/customer/claim/confirm", json=body, headers=headers).status_code == 200
    payload = {k: v for k, v in body.items() if k.startswith("expected_")}
    response = http.post(
        "/v1/customer/claim/exports",
        json=payload,
        headers={**headers, "Idempotency-Key": uuid4().hex},
    )
    ledger = JobLedger(d["factory"])
    job = ledger.claim(uuid4(), kinds=("claim_pdf",), project_id=d["project"])

    def broken(snapshot):
        raise ValueError("synthetic renderer failure")

    with pytest.raises(ValueError):
        execute_pdf(d["factory"], job, broken)
    ledger.fail(job, category="pdf_generation_failed", retryable=False)
    assert (
        http.get(f"/v1/customer/claim/exports/{response.json()['id']}").json()["status"] == "failed"
    )
    retry = http.post(
        "/v1/customer/claim/exports",
        json=payload,
        headers={**headers, "Idempotency-Key": uuid4().hex},
    )
    assert retry.json()["id"] == response.json()["id"]
    job = ledger.claim(uuid4(), kinds=("claim_pdf",), project_id=d["project"])
    execute_pdf(d["factory"], job)
    ledger.finish(job)
    assert (
        http.get(f"/v1/customer/claim/exports/{response.json()['id']}").json()["status"] == "ready"
    )


@pytest.mark.parametrize(
    "filename,media,data",
    [
        ("../x.png", "image/png", image()),
        ("x.exe.png", "image/png", image()),
        ("x.png", "image/jpeg", image()),
        ("x.pdf", "application/pdf", image()),
        ("x.png", "image/png", b""),
        ("x.png", "image/png", b"\x89PNGfake"),
        ("x.txt", "text/plain", b"text"),
        ("x.png", "image/png", b"x" * (5 * 1024 * 1024 + 1)),
    ],
    ids=[
        "traversal",
        "double-extension",
        "mime",
        "signature",
        "empty",
        "malformed",
        "unsupported",
        "oversize",
    ],
)
def test_invalid_files_are_rejected(filename, media, data):
    with pytest.raises(AppError):
        validate_file(filename, media, data)


def test_scanner_missing_or_connection_failure_is_never_clean():
    assert scan(image(), EvidenceSettings(scanner_host=None)) == "unavailable"
    assert (
        scan(
            image(),
            EvidenceSettings(scanner_host="127.0.0.1", scanner_port=1, scanner_timeout_seconds=1),
        )
        == "unavailable"
    )


def test_parallel_confirmations_produce_one_snapshot(delivery):  # noqa: F811
    d = delivery
    headers, _, body = ready(d)
    # Use the actual UI-issued opaque session; no new identity authority.
    secret = d["client"].cookies.get("xymphony_claim_session")

    def confirm(_):
        with d["factory"].begin() as sql:
            return ReviewService(CustomerClaimService(sql, secret)).confirm(
                d["claim"], ConfirmReview(**body), uuid4().hex
            )

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(confirm, range(2)))
    assert results[0]["confirmation_id"] == results[1]["confirmation_id"]


@pytest.mark.parametrize("kind", ["claim_pdf", "claim_evidence_scan"])
def test_job_terminal_failure_clears_pending_state(delivery, kind):  # noqa: F811
    d = delivery
    if kind == "claim_pdf":
        headers, _, body = ready(d)
        d["client"].post("/v1/customer/claim/confirm", json=body, headers=headers)
        response = d["client"].post(
            "/v1/customer/claim/exports",
            json={k: v for k, v in body.items() if k.startswith("expected_")},
            headers={**headers, "Idempotency-Key": uuid4().hex},
        )
        identifier = response.json()["id"]
    else:
        headers = head(d)
        row, _, _ = upload(d, headers)
        identifier = row["id"]
    ledger = JobLedger(d["factory"])
    job = ledger.claim(uuid4(), kinds=(kind,), project_id=d["project"])
    ledger.fail(job, category="synthetic_failure", retryable=False)
    with d["factory"]() as sql:
        if kind == "claim_pdf":
            assert sql.get(ExportRow, UUID(identifier)).status == "failed"
        else:
            assert sql.get(EvidenceRow, UUID(identifier)).scan_status == "unavailable"


def test_pdf_uses_original_snapshot_when_claim_changes_during_render(delivery):  # noqa: F811
    d = delivery
    headers, _, body = ready(d)
    http = d["client"]
    http.post("/v1/customer/claim/confirm", json=body, headers=headers)
    response = http.post(
        "/v1/customer/claim/exports",
        json={k: v for k, v in body.items() if k.startswith("expected_")},
        headers={**headers, "Idempotency-Key": uuid4().hex},
    )
    ledger = JobLedger(d["factory"])
    job = ledger.claim(uuid4(), kinds=("claim_pdf",), project_id=d["project"])
    from xymphony_api.claims.summary_pdf import render_pdf

    def edit_while_rendering(snapshot):
        # This acquires all real write locks in a second transaction. It would
        # block if the PDF job held its prepare transaction across rendering.
        with d["factory"].begin() as sql:
            sql.execute(text("SET LOCAL lock_timeout='1000ms'"))
            claims = ClaimService(sql, d["project"], d["actor"])
            form = claims.get(d["claim"]).form
            claims.mutate_field(
                d["claim"],
                "incidentDescription",
                FieldUpdate(
                    expected_form_revision=form.form_revision,
                    expected_field_revision=form.fields["incidentDescription"].revision,
                    action="corrected",
                    value="NEW MUTABLE CLAIM DESCRIPTION",
                ),
                uuid4().hex,
                "corrected",
            )
        return render_pdf(snapshot)

    execute_pdf(d["factory"], job, edit_while_rendering)
    ledger.finish(job)
    response = http.get(f"/v1/customer/claim/exports/{response.json()['id']}/download")
    text_content = "\n".join(
        page.extract_text() for page in PdfReader(io.BytesIO(response.content)).pages
    )
    assert "Fictional collision" in text_content
    assert "NEW MUTABLE CLAIM DESCRIPTION" not in text_content
    assert not http.get("/v1/customer/claim/final-review").json()["confirmation"]["current"]


def test_pending_old_scan_cannot_publish_after_evidence_replacement(delivery):  # noqa: F811
    d = delivery
    headers = head(d)
    first, _, _ = upload(d, headers)
    ledger = JobLedger(d["factory"])
    job = ledger.claim(uuid4(), kinds=("claim_evidence_scan",), project_id=d["project"])

    def replace_during_scan(data):
        upload(d, headers, replaces=first["id"])
        return "clean"

    execute_scan(d["factory"], job, replace_during_scan)
    ledger.finish(job)
    with d["factory"]() as sql:
        old = sql.get(EvidenceRow, UUID(first["id"]))
        assert old.review_status == "superseded" and old.scan_status != "clean"


def test_rescan_rejection_audit_and_stale_review(delivery):  # noqa: F811
    d = delivery
    make_fields_ready(d)
    headers = head(d)
    row, _, _ = upload(d, headers)
    run_scan(d, "unavailable")
    http = d["client"]
    review = http.get(staff_base(d) + "/final-review").json()
    payload = dict(expected_claim_revision=review["snapshot"]["claim_revision"])
    rescan = staff_base(d) + f"/evidence/{row['id']}/rescan"
    h = {"Idempotency-Key": uuid4().hex}
    assert http.post(rescan, json=payload, headers=h).status_code == 200
    assert http.post(rescan, json=payload, headers=h).status_code == 200
    run_scan(d)
    review = http.get(staff_base(d) + "/final-review").json()
    active = review["evidence"][0]
    payload = dict(
        expected_claim_revision=review["snapshot"]["claim_revision"],
        expected_evidence_revision=active["revision"],
        decision="rejected",
        rejection_code="unreadable",
    )
    path = staff_base(d) + f"/evidence/{row['id']}/review"
    response = http.post(path, json=payload, headers={"Idempotency-Key": uuid4().hex})
    assert response.status_code == 200 and response.json()["rejection_code"] == "unreadable"
    assert not http.get("/v1/customer/claim/final-review").json()["ready"]
    assert (
        http.post(path, json=payload, headers={"Idempotency-Key": uuid4().hex}).status_code == 409
    )
    from xymphony_api.claims.review_models import ReviewOperationRow

    with d["factory"]() as sql:
        record = sql.get(EvidenceRow, UUID(row["id"]))
        assert record.reviewed_by == "staff:" + str(d["actor"]) and record.reviewed_at
        assert (
            sql.scalar(
                select(func.count())
                .select_from(ReviewOperationRow)
                .where(ReviewOperationRow.claim_id == d["claim"])
            )
            == 3
        )


@pytest.mark.parametrize("role", ["developer", "viewer"])
def test_nonreviewer_cannot_accept_evidence(delivery, role):  # noqa: F811
    d = delivery
    headers = head(d)
    row, _, _ = upload(d, headers)
    run_scan(d)
    from xymphony_api.models import MembershipRow

    with d["factory"].begin() as sql:
        membership = sql.scalar(select(MembershipRow).where(MembershipRow.user_id == d["actor"]))
        membership.role = role
    review = d["client"].get(staff_base(d) + "/final-review").json()
    assert review["permissions"]["can_upload"] == (role != "viewer")
    assert review["permissions"]["can_export"] == (role != "viewer")
    response = d["client"].post(
        staff_base(d) + f"/evidence/{row['id']}/review",
        json=dict(
            expected_claim_revision=review["snapshot"]["claim_revision"],
            expected_evidence_revision=review["evidence"][0]["revision"],
            decision="accepted",
        ),
        headers={"Idempotency-Key": uuid4().hex},
    )
    assert response.status_code == 403


def test_storage_rollback_integrity_and_quota(delivery, monkeypatch):  # noqa: F811
    d = delivery
    headers = head(d)
    row, _, _ = upload(d, headers)
    run_scan(d)
    with d["factory"].begin() as sql:
        sql.get(EvidenceRow, UUID(row["id"])).content = b"corrupt test object"
    assert d["client"].get(f"/v1/customer/claim/evidence/{row['id']}/download").status_code == 409
    monkeypatch.setattr("xymphony_api.claims.review.MAX_COUNT", 1)
    review = d["client"].get("/v1/customer/claim/final-review").json()
    response = d["client"].post(
        "/v1/customer/claim/evidence",
        params=dict(
            requirement_id="photos",
            replaces_id=row["id"],
            expected_claim_revision=review["snapshot"]["claim_revision"],
            filename="damage.png",
        ),
        content=image(),
        headers={**headers, "Content-Type": "image/png", "Idempotency-Key": uuid4().hex},
    )
    assert response.status_code == 409 and response.json()["code"] == "evidence_quota_exceeded"
    with d["factory"]() as sql:
        assert sql.get(EvidenceRow, UUID(row["id"])).review_status != "superseded"


@pytest.mark.parametrize("change", ["claim_revision", "form_revision", "digest"])
def test_stale_review_cannot_be_confirmed(delivery, change):  # noqa: F811
    d = delivery
    headers, _, body = ready(d)
    if change == "digest":
        body["snapshot_digest"] = "0" * 64
    else:
        body["expected_" + change] -= 1
    response = d["client"].post("/v1/customer/claim/confirm", json=body, headers=headers)
    assert response.status_code == 409


def test_queued_evidence_rejected_inapplicable_and_incomplete_confirmation(delivery):  # noqa: F811
    d = delivery
    headers = head(d)
    review = d["client"].get("/v1/customer/claim/final-review").json()
    snapshot = review["snapshot"]
    response = d["client"].post(
        "/v1/customer/claim/evidence",
        params=dict(
            requirement_id="police_report",
            expected_claim_revision=snapshot["claim_revision"],
            filename="damage.png",
        ),
        content=image(),
        headers={**headers, "Content-Type": "image/png"},
    )
    assert response.status_code == 409
    response = d["client"].post(
        "/v1/customer/claim/confirm",
        json=dict(
            expected_claim_revision=snapshot["claim_revision"],
            expected_form_revision=snapshot["form_revision"],
            snapshot_digest=review["snapshot_digest"],
            text_version="final-intake-accuracy-v1",
        ),
        headers={**headers, "Idempotency-Key": uuid4().hex},
    )
    assert response.status_code == 409 and response.json()["code"] == "claim_not_ready"


def test_queue_failure_rolls_back_new_blob_and_replacement(delivery, monkeypatch):  # noqa: F811
    d = delivery
    headers, row, _ = ready(d)
    from xymphony_api.config import get_settings

    monkeypatch.setattr(get_settings(), "project_job_limit", 1)
    review = d["client"].get("/v1/customer/claim/final-review").json()
    response = d["client"].post(
        "/v1/customer/claim/evidence",
        params=dict(
            requirement_id="photos",
            replaces_id=row["id"],
            filename="damage.png",
            expected_claim_revision=review["snapshot"]["claim_revision"],
        ),
        content=image(),
        headers={**headers, "Content-Type": "image/png", "Idempotency-Key": uuid4().hex},
    )
    assert response.status_code == 429
    with d["factory"]() as sql:
        assert (
            sql.scalar(
                select(func.count())
                .select_from(EvidenceRow)
                .where(EvidenceRow.claim_id == d["claim"])
            )
            == 1
        )
        assert sql.get(EvidenceRow, UUID(row["id"])).review_status == "accepted"
    after = d["client"].get("/v1/customer/claim/final-review").json()
    assert after["snapshot_digest"] == review["snapshot_digest"]


def test_schema_explicit_automatic_review_policy_still_requires_clean_scan(delivery, monkeypatch):  # noqa: F811
    d = delivery
    from xymphony_api.claims.fixtures import motor_schema

    schema = motor_schema()
    schema = schema.model_copy(
        update={
            "version": 2,
            "requirements": tuple(
                r.model_copy(update={"document_review_required": False}) if r.id == "photos" else r
                for r in schema.requirements
            ),
        }
    )
    monkeypatch.setattr("xymphony_api.claims.service.motor_schema", lambda: schema)
    response = d["client"].post(
        f"/v1/projects/{d['project']}/claims",
        json=dict(
            requester_name="Synthetic automatic evidence",
            contact_phone="+14155550123",
            assistance_mode="immediate",
        ),
        headers={"Idempotency-Key": uuid4().hex},
    )
    assert response.status_code == 201
    claim_id = response.json()["snapshot"]["claim"]["claim_id"]
    response = d["client"].post(
        f"/v1/projects/{d['project']}/claims/{claim_id}/evidence",
        params=dict(requirement_id="photos", expected_claim_revision=1, filename="damage.png"),
        content=image(),
        headers={"Content-Type": "image/png", "Idempotency-Key": uuid4().hex},
    )
    assert response.status_code == 200
    identifier = response.json()["id"]
    assert response.json()["review_status"] == "pending"
    run_scan(d)
    with d["factory"]() as sql:
        row = sql.get(EvidenceRow, UUID(identifier))
        assert row.scan_status == "clean" and row.review_status == "accepted"
        assert row.reviewed_by == "system:clean-scan-policy"


def test_customer_projection_omits_private_review_provenance(delivery):  # noqa: F811
    d = delivery
    ready(d)
    customer_review = d["client"].get("/v1/customer/claim/final-review").json()
    staff_review = d["client"].get(staff_base(d) + "/final-review").json()
    assert "decision_history" not in customer_review
    assert "staff:" not in str(customer_review)
    assert staff_review["decision_history"][0]["actor"] == "staff:" + str(d["actor"])
