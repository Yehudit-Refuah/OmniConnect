import logging
import os
import uuid

from datetime import datetime, time, timedelta

from fastapi import APIRouter, Depends, HTTPException

from app.security import require_pbx

from app.conversation import flow
from app.conversation.texts import TEXT, VOICE, lang_from

from app.rules.no_contact import CLINIC_TZ, can_call_now, current_blocked_days, next_block

from app.rules.eligibility import check_call, current_visits

from app.pbx.models import (Appointment, Call, CallAnswer, CallBatch,
                            CallEvent, ListenSettings, Patient)

log = logging.getLogger(__name__)
router = APIRouter(prefix="/api/pbx/v1", dependencies=[Depends(require_pbx)])

# The fake visit is always tomorrow at 9:30 AM, so you can test on any day.
# (It's worked out when the server starts: restart it if it runs overnight.)
FAKE_VISIT = datetime.combine(datetime.now(CLINIC_TZ).date() + timedelta(days=1), time(9, 30), CLINIC_TZ)

FAKE_CALLS = [
    Call(
        attempt_id="a-test-0001",
        call_id=5001,
        attempt_number=1,
        call_type="day_prior_confirmation",
        phone=os.getenv("TEST_PHONE", "+18455550100"),  # your own test phone, from .env only
        language="en-US",
        operator_extension="1100",
        do_not_call_after=FAKE_VISIT - timedelta(hours=1),
        patients=[
            Patient(
                patient_name="Test Patient",
                mrn="TEST000001",
                appointments=[
                    Appointment(
                        appointment_id=1001,
                        visit_datetime=FAKE_VISIT,
                        arrival_datetime=FAKE_VISIT - timedelta(minutes=15),
                        facility="Test Facility",
                        facility_address="1 Test St, Spring Valley, NY 10977",
                        provider="Dr. Example",
                    )
                ],
            )
        ],
    )
]


@router.get("/calls", response_model=CallBatch)
def get_calls(limit: int = 50):
    """Return the calls the PBX should place now."""
    now = datetime.now().astimezone()
    blocked = current_blocked_days()
    if not can_call_now(now, blocked):
        calls = []  # Shabbat, a holiday, or after 12:00 PM on a Friday or holiday eve
        log.info("GET /calls: no-contact time, no calls handed out")
    else:
        # Tell the PBX to stop by the next blocked time, if that comes first.
        stop = next_block(now, blocked)
        calls = [
            c.model_copy(update={
                # A new attempt_id each time, like the real list will have (B7), so you can
                # run one test call after another without restarting the server.
                "attempt_id": f"a-test-{uuid.uuid4().hex[:8]}",
                "do_not_call_after": min(c.do_not_call_after, stop),
            })
            for c in FAKE_CALLS[:limit]
            if c.do_not_call_after > now  # past its deadline: don't hand it out
        ]
        for c in calls:
            _handed_out[c.attempt_id] = c
        log.info("GET /calls: %d call(s) handed out", len(calls))
    return CallBatch(batch_id="test-batch", generated_at=now, calls=calls)

# Answers we already gave, so a repeated POST gets the same answer.
# Kept in memory for now; moves to the database in B7.
_answers: dict[tuple[str, int], CallAnswer] = {}


# The call as checked at "dialing": only the visits still due. Moves to the database in B7.
_checked_calls: dict[str, Call] = {}

# Calls handed out by GET, by attempt_id. Moves to the database in B7.
_handed_out: dict[str, Call] = {}


def find_call(attempt_id: str) -> Call | None:
    if attempt_id in _checked_calls:
        return _checked_calls[attempt_id]
    if attempt_id in _handed_out:
        return _handed_out[attempt_id]
    return next((c for c in FAKE_CALLS if c.attempt_id == attempt_id), None)


@router.post("/calls", response_model=CallAnswer)
def post_call_event(event: CallEvent):
    """The PBX reports what happened; we answer what to say and do next."""
    key = (event.attempt_id, event.sequence)
    if key in _answers:
        log.info("attempt=%s seq=%d %s: sent again, same answer", event.attempt_id, event.sequence, event.event)
        return _answers[key]

    call = find_call(event.attempt_id)
    if call is None:
        log.warning("attempt=%s seq=%d %s: unknown attempt_id", event.attempt_id, event.sequence, event.event)
        raise HTTPException(status_code=404, detail="Unknown attempt_id")

    answer = answer_event(event, call)
    _answers[key] = answer
    # One line per event. Only IDs and labels: never the transcript or the transfer note.
    log.info("attempt=%s seq=%d %s -> %s %s", event.attempt_id, event.sequence,
             event.event, answer.action, answer.reason or event.outcome or "")
    return answer


def answer_event(event: CallEvent, call: Call) -> CallAnswer:
    """Fixed answers for now. B5 replaces the conversation parts."""
    if event.event == "dialing":
        # Last checks right before the phone rings: things may have changed since GET.
        now = datetime.now().astimezone()
        if not can_call_now(now, current_blocked_days()):
            return CallAnswer(action="skip", reason="no_contact_day")
        if now >= call.do_not_call_after:
            return CallAnswer(action="skip", reason="outside_calling_hours")  # the PBX is late
        # Is the visit still pending, and still ahead? It may have been cancelled, confirmed or moved.
        try:
            checked = check_call(call, current_visits(call), now)
        except Exception:
            log.exception("Visit status check failed for %s", call.attempt_id)
            return CallAnswer(action="skip", reason="status_check_failed")  # not sure -> don't call
        if checked is None:
            return CallAnswer(action="skip", reason="visit_not_pending")
        _checked_calls[call.attempt_id] = checked  # the conversation reads only these visits
        return CallAnswer(action="dial")
    if event.event == "answered":
           return flow.start(call)
    if event.event == "voicemail":
        # No names or visit details on voicemail: someone else may hear it.
        lang = lang_from(call.language)
        return CallAnswer(say=TEXT[lang]["voicemail"], language=VOICE[lang], action="hangup")
    if event.event == "reply":
           return flow.on_reply(call, event.transcript or "")
    if event.event == "no_input":
           return flow.on_no_input(call)
    return CallAnswer(action="none")  # hangup_by_patient, ended

