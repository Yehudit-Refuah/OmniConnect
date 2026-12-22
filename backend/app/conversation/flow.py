"""Decide what to say and do next in the conversation, in English or Spanish."""

import logging
from dataclasses import dataclass

from app.conversation.intent import cancel_choice, understand_reply, wants_other_language, yes_or_no
from app.conversation.texts import HINTS, OTHER, TEXT, VOICE, lang_from, spoken_time
from app.pbx.models import Call, CallAnswer, ListenSettings

log = logging.getLogger(__name__)


@dataclass
class Conversation:
    """Where one call is in the conversation."""
    stage: str = "question"  # "question", "cancel_choice" or "cancel_confirm"
    silences: int = 0
    result: str | None = None  # "CONFPHONE" (confirmed) or "CANCPHONE" (cancelled)
    lang: str = "en"  # "en" or "es": the language we speak on this call
    switched: bool = False  # True once the patient asked for the other language

# One Conversation per attempt_id. In memory for now; moves to the database in B7.
_conversations: dict[str, Conversation] = {}


def get_conversation(attempt_id: str) -> Conversation:
    return _conversations.setdefault(attempt_id, Conversation())


def lang_of(call: Call) -> str:
    """The language we speak on this call right now."""
    conv = _conversations.get(call.attempt_id)  # .get: don't start a conversation here
    return conv.lang if conv else lang_from(call.language)


# ---------- Building sentences ----------

def appointment_details(call: Call, lang: str) -> str:
    sentences = []
    for patient in call.patients:
        first_name = patient.patient_name.split()[0]
        for appt in patient.appointments:
            # We say arrival_datetime as the appointment time. For a late or new patient it's
            # earlier than the real visit, and we don't say "arrive early" (manager's answer, Q7).
            sentences.append(TEXT[lang]["has_appointment"].format(
                name=first_name, provider=appt.provider, facility=appt.facility,
                when=spoken_time(appt.arrival_datetime, lang)))
    return " ".join(sentences)


def appointment_count(call: Call) -> int:
    return sum(len(p.appointments) for p in call.patients)


def first_visit_time(call: Call, lang: str) -> str:
    """The time we told the patient (see appointment_details)."""
    return spoken_time(call.patients[0].appointments[0].arrival_datetime, lang)


def opening(call: Call, lang: str, offer_switch: bool) -> str:
    """Greeting + appointment(s) + the question, and maybe "Para español, diga español"."""
    parts = [TEXT[lang]["greeting"], appointment_details(call, lang), TEXT[lang]["question"]]
    if offer_switch:
        parts.append(TEXT[lang]["switch"])
    return " ".join(parts)


def main_question(conv: Conversation) -> str:
    """The question again. The language offer too, unless the patient already switched."""
    t = TEXT[conv.lang]
    return t["question"] if conv.switched else f"{t['question']} {t['switch']}"


def cancel_choice_question(call: Call, lang: str) -> str:
    """Asked once the patient says they want to cancel (one appointment only)."""
    return TEXT[lang]["cancel_choice"].format(when=first_visit_time(call, lang))


def cancel_confirm_question(call: Call, lang: str) -> str:
    """Asked once more before we really cancel."""
    return TEXT[lang]["cancel_confirm"].format(when=first_visit_time(call, lang))


def operator_note(reason: str, call: Call, lang: str) -> str:
    """Short note for the operator, e.g. 'Wants to cancel: Test Patient, Wed 11/18 9:30 AM, Dr. Example'.
    Always in English (staff read it), with the real visit time from eCW."""
    patient = call.patients[0]
    appt = patient.appointments[0]
    when = f"{appt.visit_datetime:%a %m/%d} {appt.visit_datetime.hour % 12 or 12}:{appt.visit_datetime:%M} {'AM' if appt.visit_datetime.hour < 12 else 'PM'}"
    note = f"{reason}: {patient.patient_name}, {when}, {appt.provider}"
    if lang == "es":
        note = f"[Spanish] {note}"  # so a Spanish-speaking staff member takes it
    return note


# ---------- Building answers ----------

def listen(call: Call, say: str, hints: str = "main") -> CallAnswer:
    lang = lang_of(call)
    return CallAnswer(say=say, language=VOICE[lang], action="listen",
                      listen=ListenSettings(hints=HINTS[lang][hints]))


def hang_up(call: Call, say: str) -> CallAnswer:
    return CallAnswer(say=say, language=VOICE[lang_of(call)], action="hangup")


def transfer(call: Call, reason: str) -> CallAnswer:
    log.info("attempt=%s transfer: %s", call.attempt_id, reason)  # the reason only, not the note
    lang = lang_of(call)
    return CallAnswer(
        say=TEXT[lang]["hold"],
        language=VOICE[lang], action="transfer",
        transfer_to=call.operator_extension,
        transfer_note=operator_note(reason, call, lang),
    )


# ---------- The conversation ----------

def start(call: Call) -> CallAnswer:
    """A person answered: greet, read the appointment, ask the question."""
    conv = get_conversation(call.attempt_id)
    conv.stage = "question"
    conv.lang = lang_from(call.language)  # from eCW: es-US for Spanish patients
    return listen(call, opening(call, conv.lang, offer_switch=True))


def lost_track(call: Call) -> bool:
    """True if this call never had "answered", e.g. the server restarted mid-call.
    Then we don't know which question the patient is answering."""
    return call.attempt_id not in _conversations


def on_reply(call: Call, transcript: str) -> CallAnswer:
    if lost_track(call):
        return transfer(call, "Lost track of the call")
    if not transcript.strip():
        return on_no_input(call)
    conv = get_conversation(call.attempt_id)
    conv.silences = 0
    t = TEXT[conv.lang]

    # Step 3: we asked "Just to make sure: you want to cancel…? Is that right?"
    if conv.stage == "cancel_confirm":
        answer = yes_or_no(transcript, conv.lang)
        log.info("attempt=%s final cancel check heard: %s", call.attempt_id, answer)
        if answer == "yes":
            conv.result = "CANCPHONE"
            log.info("attempt=%s result: CANCPHONE", call.attempt_id)
            return hang_up(call, t["cancelled"].format(when=first_visit_time(call, conv.lang)))
        if answer == "no":
            return transfer(call, "Said no when asked to confirm the cancel")
        return transfer(call, "Wants to cancel, unclear at the final check")

    # Step 2: we asked "Should we cancel it now, or only once you have a new appointment?"
    if conv.stage == "cancel_choice":
        choice = cancel_choice(transcript, conv.lang)
        log.info("attempt=%s cancel choice heard: %s", call.attempt_id, choice)
        if choice == "cancel_now":
            conv.stage = "cancel_confirm"
            return listen(call, cancel_confirm_question(call, conv.lang), "yes_no")
        if choice == "new_appointment":
            # The visit is NOT changed. Staff find a new time first, then cancel the old one.
            return transfer(call, "Cancel once a new appointment is booked")
        if choice == "keep":
            conv.stage = "question"
            return listen(call, f"{t['kept']} {t['question']}")
        return transfer(call, "Wants to cancel, choice unclear")

    # Step 1: we asked "Can you make it?"
    # "Español" (or "English" on a Spanish call): say it all again in the other language. Once only.
    if not conv.switched and wants_other_language(transcript, conv.lang):
        conv.lang, conv.switched = OTHER[conv.lang], True
        log.info("attempt=%s switched language to %s", call.attempt_id, conv.lang)
        return listen(call, opening(call, conv.lang, offer_switch=False))

    intent = understand_reply(transcript, conv.lang)
    log.info("attempt=%s main question heard: %s", call.attempt_id, intent)
    if intent == "confirm":
        conv.result = "CONFPHONE"
        log.info("attempt=%s result: CONFPHONE", call.attempt_id)
        return hang_up(call, t["confirmed"])
    if intent == "cancel":
        if appointment_count(call) > 1:
            # Several appointments on one call: a person sorts out which ones.
            return transfer(call, "Wants to cancel (several appointments)")
        conv.stage = "cancel_choice"
        return listen(call, cancel_choice_question(call, conv.lang), "cancel")
    if intent == "reschedule":
        return transfer(call, "Wants to reschedule")
    return transfer(call, "Unclear reply")


def on_no_input(call: Call) -> CallAnswer:
    if lost_track(call):
        return transfer(call, "Lost track of the call")
    conv = get_conversation(call.attempt_id)
    conv.silences += 1
    if conv.silences >= 2:
        return transfer(call, "No answer")
    sorry = TEXT[conv.lang]["didnt_hear"]
    if conv.stage == "cancel_choice":
        return listen(call, f"{sorry} {cancel_choice_question(call, conv.lang)}", "cancel")
    if conv.stage == "cancel_confirm":
        return listen(call, f"{sorry} {cancel_confirm_question(call, conv.lang)}", "yes_no")
    return listen(call, f"{sorry} {main_question(conv)}")
