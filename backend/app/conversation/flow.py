"""Decide what to say and do next in the conversation, in English or Spanish."""

import logging
from dataclasses import dataclass

from app.conversation.intent import understand, wants_other_language, wants_repeat
from app.conversation.texts import (HINTS, OTHER, TEXT, VOICE, lang_from, spoken_clock, spoken_date,
                                    spoken_list, spoken_provider, spoken_time)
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
    repeats: int = 0  # times the patient asked to hear it again


MAX_REPEATS = 2  # a third "say that again" goes to a staff member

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
    """One visit: 'Test has an appointment with Dr. Example at Test Facility on Friday, January 1
    at 9:15 AM.' Several on the same day and place: each person and time, then the day and place
    once: 'Test has an appointment with Dr. Example at 9:15 AM, and Child has an appointment with
    Rachel Sample at 10:00 AM, on Friday, January 1 at Test Facility.'
    We say arrival_datetime as the appointment time. For a late or new patient it's earlier
    than the real visit, and we don't say "arrive early" (manager's answer, Q7)."""
    t = TEXT[lang]
    appts = [a for p in call.patients for a in p.appointments]
    same_day_place = len(appts) > 1 and len({(a.arrival_datetime.date(), a.facility) for a in appts}) == 1
    if not same_day_place:
        return " ".join(
            t["has_appointment"].format(name=first_name(patient), provider=spoken_provider(a.provider),
                                        facility=a.facility, when=spoken_time(a.arrival_datetime, lang))
            for patient in call.patients for a in patient.appointments)
    people = []
    for patient in call.patients:
        visits = [t["has_appointment_at"].format(name=first_name(patient), provider=spoken_provider(a.provider),
                                                 time=spoken_clock(a.arrival_datetime, lang))
                  if i == 0 else
                  t["and_with"].format(provider=spoken_provider(a.provider), time=spoken_clock(a.arrival_datetime, lang))
                  for i, a in enumerate(patient.appointments)]
        people.append(" ".join(visits))
    first = appts[0]
    return f"{spoken_list(people, lang)}, " + t["same_day_place"].format(
        date=spoken_date(first.arrival_datetime, lang), facility=first.facility)


def first_name(patient) -> str:
    return patient.patient_name.split()[0]


def appointment_count(call: Call) -> int:
    return sum(len(p.appointments) for p in call.patients)


def first_visit_time(call: Call, lang: str) -> str:
    """The time we told the patient (see appointment_details)."""
    return spoken_time(call.patients[0].appointments[0].arrival_datetime, lang)


def opening(call: Call, lang: str, offer_switch: bool) -> str:
    """Greeting, maybe "Para español, diga español", then the appointment(s) and the question.
    The language offer comes early, so a Spanish speaker doesn't wait through the English details."""
    many = appointment_count(call) > 1
    parts = [TEXT[lang]["greeting_many" if many else "greeting"]]
    if offer_switch:
        parts.append(TEXT[lang]["switch"])
    parts += [appointment_details(call, lang), question(call, lang)]
    return " ".join(parts)


def question(call: Call, lang: str) -> str:
    """'Can you make it?' or, for several visits, 'Can you make these appointments?'"""
    return TEXT[lang]["question_many" if appointment_count(call) > 1 else "question"]


def main_question(call: Call, conv: Conversation) -> str:
    """The question again. The language offer is made only once, in the opening."""
    return question(call, conv.lang)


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

    # Any question: "Can you repeat that?" / "What time?" -> say the same question again,
    # with the appointment details. Hearing it again is always safe, so the word list is
    # checked first (instant); Grok can also answer "repeat" below.
    if wants_repeat(transcript, conv.lang):
        return on_repeat(call, conv)

    # Step 3: we asked "Just to make sure: you want to cancel…? Is that right?"
    if conv.stage == "cancel_confirm":
        answer, who = understand(transcript, "cancel_confirm", conv.lang)
        log.info("attempt=%s final cancel check heard: %s (%s)", call.attempt_id, answer, who)
        if answer == "repeat":
            return on_repeat(call, conv)
        if answer == "yes":
            conv.result = "CANCPHONE"
            log.info("attempt=%s result: CANCPHONE", call.attempt_id)
            return hang_up(call, t["cancelled"].format(when=first_visit_time(call, conv.lang)))
        if answer == "no":
            return transfer(call, "Said no when asked to confirm the cancel")
        return transfer(call, "Wants to cancel, unclear at the final check")

    # Step 2: we asked "Should we cancel it now, or only once you have a new appointment?"
    if conv.stage == "cancel_choice":
        choice, who = understand(transcript, "cancel_choice", conv.lang)
        log.info("attempt=%s cancel choice heard: %s (%s)", call.attempt_id, choice, who)
        if choice == "repeat":
            return on_repeat(call, conv)
        if choice == "cancel_now":
            conv.stage = "cancel_confirm"
            return listen(call, cancel_confirm_question(call, conv.lang), "yes_no")
        if choice == "new_appointment":
            # The visit is NOT changed. Staff find a new time first, then cancel the old one.
            return transfer(call, "Cancel once a new appointment is booked")
        if choice == "keep":
            conv.stage = "question"
            return listen(call, f"{t['kept']} {main_question(call, conv)}")
        return transfer(call, "Wants to cancel, choice unclear")

    # Step 1: we asked "Can you make it?"
    # "Español" (or "English" on a Spanish call): say it all again in the other language. Once only.
    if not conv.switched and wants_other_language(transcript, conv.lang):
        conv.lang, conv.switched = OTHER[conv.lang], True
        log.info("attempt=%s switched language to %s", call.attempt_id, conv.lang)
        return listen(call, opening(call, conv.lang, offer_switch=False))

    intent, who = understand(transcript, "main", conv.lang)
    log.info("attempt=%s main question heard: %s (%s)", call.attempt_id, intent, who)
    if intent == "repeat":
        return on_repeat(call, conv)
    if intent == "confirm":
        conv.result = "CONFPHONE"
        log.info("attempt=%s result: CONFPHONE", call.attempt_id)
        return hang_up(call, t["confirmed_many" if appointment_count(call) > 1 else "confirmed"])
    if intent == "cancel":
        if appointment_count(call) > 1:
            # Several appointments on one call: a person sorts out which ones.
            return transfer(call, "Wants to cancel (several appointments)")
        conv.stage = "cancel_choice"
        return listen(call, cancel_choice_question(call, conv.lang), "cancel")
    if intent == "reschedule":
        return transfer(call, "Wants to reschedule")
    return transfer(call, "Unclear reply")


def on_repeat(call: Call, conv: Conversation) -> CallAnswer:
    conv.repeats += 1
    log.info("attempt=%s asked to repeat (%d)", call.attempt_id, conv.repeats)
    if conv.repeats > MAX_REPEATS:
        return transfer(call, "Asked to repeat several times")
    return repeat_question(call, conv)


def repeat_question(call: Call, conv: Conversation) -> CallAnswer:
    """"Sure." + the question we're on, with the appointment time (no greeting, no language offer)."""
    sure = TEXT[conv.lang]["sure"]
    if conv.stage == "cancel_choice":  # this question already says the date and time
        return listen(call, f"{sure} {cancel_choice_question(call, conv.lang)}", "cancel")
    if conv.stage == "cancel_confirm":
        return listen(call, f"{sure} {cancel_confirm_question(call, conv.lang)}", "yes_no")
    return listen(call, f"{sure} {appointment_details(call, conv.lang)} {main_question(call, conv)}")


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
    return listen(call, f"{sorry} {main_question(call, conv)}")
