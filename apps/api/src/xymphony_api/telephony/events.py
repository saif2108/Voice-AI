"""Authenticated provider events are hints; terminal outcomes require reconciliation."""

from datetime import UTC, datetime

from livekit import api
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from xymphony_api.telephony.contracts import TERMINAL
from xymphony_api.telephony.models import CallAttemptRow, CallEventRow, CallRequestRow
from xymphony_api.telephony.repository import required
from xymphony_api.telephony.service import enqueue
from xymphony_realtime.livekit_sip import observe_participant
from xymphony_realtime.telephony import DialTarget


def accept_event(sql: Session, event: api.WebhookEvent) -> bool:
    if not event.id or len(event.id) > 128 or not event.event or not event.created_at:
        raise ValueError("Invalid webhook envelope")
    attempt = sql.scalar(select(CallAttemptRow).where(CallAttemptRow.room == event.room.name))
    if attempt is None:
        return False
    from xymphony_api.telephony.repository import lock_scope

    lock_scope(sql, attempt.project_id)
    request = required(sql.get(CallRequestRow, attempt.request_id, with_for_update=True))
    from xymphony_api.telephony.handoff import (
        TERMINAL as HANDOFF_TERMINAL,
    )
    from xymphony_api.telephony.handoff import (
        enqueue as enqueue_handoff,
    )
    from xymphony_api.telephony.handoff_models import HandoffRow

    handoff = sql.scalar(select(HandoffRow).where(HandoffRow.attempt_id == attempt.id))
    if (
        handoff
        and handoff.state not in HANDOFF_TERMINAL
        and event.event in {"participant_joined", "participant_left"}
        and event.participant.identity == handoff.operator_identity
        and event.participant.kind == api.ParticipantInfo.SIP
        and event.participant.attributes.get("xymphony.handoff") == str(handoff.id)
        and event.participant.attributes.get("sip.callID")
        and (
            not handoff.provider_id
            or event.participant.attributes["sip.callID"] == handoff.provider_id
        )
    ):
        inserted = sql.scalar(
            insert(CallEventRow)
            .values(id=event.id, attempt_id=attempt.id, kind=event.event)
            .on_conflict_do_nothing()
            .returning(CallEventRow.id)
        )
        if inserted:
            enqueue_handoff(sql, handoff)
        return bool(inserted)
    if event.event == "room_finished":
        pass  # Cannot infer SIP completion from an uncorrelated browser message.
    elif event.event in {"participant_joined", "participant_left"}:
        observation = observe_participant(
            event.participant,
            DialTarget(
                str(attempt.id),
                attempt.room,
                attempt.participant,
                request.destination,
            ),
        )
        if observation.state == "invalid":
            return False
        if attempt.provider_call_id and observation.call_id != attempt.provider_call_id:
            return False
    else:
        return False
    inserted = sql.scalar(
        insert(CallEventRow)
        .values(
            id=event.id,
            attempt_id=attempt.id,
            kind=event.event,
        )
        .on_conflict_do_nothing()
        .returning(CallEventRow.id)
    )
    if not inserted:
        return False
    # Old, duplicate and terminal events never resurrect a call or newer attempt.
    if request.state not in TERMINAL and attempt.state not in TERMINAL:
        enqueue(sql, request, datetime.now(UTC))
    return True
