"""Runs one call from start to finish, doing exactly what the API says.

The phone itself is a separate object with five methods:
    dial(number)              -> "answered", "voicemail", "no_answer", "busy" or "failed"
    say(text, language)       plays text-to-speech
    listen(language, settings) -> what the patient said ("" = silence); raises PatientHungUp
    hangup()
    transfer(extension, note) -> "answered", "abandoned" or None (unknown)
For now that's a pretend phone in the terminal (fake_phone.py). After IT answers (D0/D1),
an Asterisk version does the same five things on real calls.

Follows the rules in docs/PBX_INTEGRATION_API.md. Works on Python 3.6+.
"""
import logging
from datetime import datetime

from omni_api import ApiError

log = logging.getLogger("pbx_connector")

# Played if the API fails during a live call (the fallback rule, PBX doc section 6).
FALLBACK_SAY = {
    "en": "Please hold while I transfer you to a staff member.",
    "es": "Por favor espere mientras le transfiero a un miembro del personal.",
}


class PatientHungUp(Exception):
    """The phone raises this when the patient hangs up."""


def now():
    return datetime.now().astimezone().isoformat()


class Attempt:
    """Numbers the POSTs of one attempt: dialing is 1, then 2, 3..."""

    def __init__(self, api, attempt_id):
        self.api = api
        self.attempt_id = attempt_id
        self.sequence = 0

    def post(self, event, **fields):
        self.sequence += 1
        body = {"attempt_id": self.attempt_id, "sequence": self.sequence,
                "event": event, "occurred_at": now()}
        body.update(fields)
        answer = self.api.post_event(body)
        # Log IDs and labels only: never the text, phone or names.
        log.info("attempt=%s seq=%d %s -> %s", self.attempt_id, self.sequence, event, answer.get("action"))
        return answer

    def end(self, outcome, **fields):
        """Always the last POST. Returns the outcome."""
        fields = {k: v for k, v in fields.items() if v is not None}
        try:
            self.post("ended", outcome=outcome, **fields)
        except ApiError as error:
            # TBD (D4): keep it and retry after 1, 5 and 30 minutes.
            log.error("attempt=%s: 'ended' not delivered (%s)", self.attempt_id, error)
        return outcome


def lang_key(language):
    return "es" if (language or "").lower().startswith("es") else "en"


def run_call(api, phone, call):
    """One attempt: ask, dial, talk, report. Returns the outcome."""
    attempt = Attempt(api, call["attempt_id"])

    # 1. Ask right before dialing. No clear "dial" -> don't call.
    try:
        answer = attempt.post("dialing")
    except ApiError:
        return attempt.end("not_dialed", detail="check_failed")
    if answer.get("action") != "dial":
        return attempt.end("not_dialed", detail=answer.get("reason"))

    # 2. Dial.
    times = {"dial_started_at": now()}
    result = phone.dial(call["phone"])
    if result not in ("answered", "voicemail"):
        return attempt.end(result, **times)  # no_answer, busy or failed
    times["answered_at"] = now()

    # 3. The live call.
    try:
        outcome, extra = talk(attempt, phone, call, result)
    except PatientHungUp:
        try:
            attempt.post("hangup_by_patient")
        except ApiError:
            pass  # the call is over anyway; "ended" below still reports it
        outcome, extra = "hangup_early", {}
    extra.update(times)
    return attempt.end(outcome, **extra)


def talk(attempt, phone, call, first_event):
    """Send the event, do what the answer says, repeat. Returns (outcome, extra ended fields)."""
    event, fields = first_event, {}
    language = call["language"]
    while True:
        try:
            answer = attempt.post(event, **fields)
        except ApiError:
            return fallback(phone, call, language)

        language = answer.get("language") or language  # the patient may switch language mid-call
        phone.say(answer.get("say", ""), language)
        action = answer.get("action")

        if action == "listen":
            heard = phone.listen(language, answer.get("listen") or {})
            if heard and heard.strip():
                event, fields = "reply", {"transcript": heard}
            else:
                event, fields = "no_input", {}
        elif action == "hangup":
            phone.hangup()
            return ("voicemail" if first_event == "voicemail" else "completed"), {}
        elif action == "transfer":
            extension = answer.get("transfer_to") or call["operator_extension"]
            result = phone.transfer(extension, answer.get("transfer_note"))
            transfer = {"extension": extension}
            if result:
                transfer["result"] = result
            return "transferred", {"transfer": transfer}
        else:
            # An answer we don't expect mid-call: never leave the patient in silence.
            return fallback(phone, call, language)


def fallback(phone, call, language):
    """The API failed or was too slow: apologize and hand the patient to a person."""
    log.warning("attempt=%s: API fallback, transferring", call["attempt_id"])
    phone.say(FALLBACK_SAY[lang_key(language)], language)
    extension = call["operator_extension"]
    result = phone.transfer(extension, None)
    transfer = {"extension": extension}
    if result:
        transfer["result"] = result
    return "transferred", {"transfer": transfer, "detail": "api_fallback"}
