"""The PBX connector (pbx_connector/) running whole calls against our API, with a scripted phone."""
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "pbx_connector"))

from call_runner import PatientHungUp, run_call  # noqa: E402
from omni_api import ApiError, OmniApi  # noqa: E402

from app.main import app  # noqa: E402
from app.pbx import router  # noqa: E402
from app.rules import eligibility  # noqa: E402


class ScriptedPhone:
    """Plays the patient from a list of replies. None = silence, "HANGUP" = hangs up."""

    def __init__(self, dial_result="answered", replies=()):
        self.dial_result = dial_result
        self.replies = list(replies)
        self.said = []
        self.dialed = False
        self.transferred_to = None

    def dial(self, number):
        self.dialed = True
        return self.dial_result

    def say(self, text, language):
        self.said.append((language, text))

    def listen(self, language, settings):
        reply = self.replies.pop(0)
        if reply == "HANGUP":
            raise PatientHungUp()
        return reply or ""

    def hangup(self):
        pass

    def transfer(self, extension, note):
        self.transferred_to = extension
        return "answered"


@pytest.fixture
def api(monkeypatch):
    """An OmniApi that talks to our app in-process, and remembers every POST body."""
    monkeypatch.setenv("PBX_API_KEY", "test-key")
    monkeypatch.setenv("PBX_ALLOWED_IPS", "testclient")
    monkeypatch.setattr(router, "can_call_now", lambda now, blocked: True)  # any day is fine here
    monkeypatch.setattr(router, "next_block", lambda now, blocked: datetime(9999, 1, 1, tzinfo=timezone.utc))
    client = TestClient(app)
    sent = []

    def send(method, path, body):
        if body is not None:
            sent.append(body)
        response = client.request(method, path, json=body, headers={"X-API-Key": "test-key"})
        if response.status_code != 200:
            raise ApiError(str(response.status_code))
        return response.json()

    omni = OmniApi("http://test", "test-key", transport=send)
    omni.sent = sent
    return omni


def test_confirm_call(api):
    phone = ScriptedPhone(replies=["yes, I'll be there"])
    call = api.get_calls()[0]
    assert run_call(api, phone, call) == "completed"
    assert "confirmed" in phone.said[-1][1]
    assert [b["event"] for b in api.sent] == ["dialing", "answered", "reply", "ended"]
    assert [b["sequence"] for b in api.sent] == [1, 2, 3, 4]


def test_each_get_gives_a_new_attempt_id(api):
    assert api.get_calls()[0]["attempt_id"] != api.get_calls()[0]["attempt_id"]


def test_silence_twice_goes_to_an_operator(api):
    phone = ScriptedPhone(replies=[None, None])
    assert run_call(api, phone, api.get_calls()[0]) == "transferred"
    assert phone.transferred_to == "1100"
    assert api.sent[-1]["transfer"] == {"extension": "1100", "result": "answered"}


def test_cancelled_visit_is_not_dialed(api, monkeypatch):
    monkeypatch.setitem(eligibility.FAKE_STATUS, 1001, "CANC")
    phone = ScriptedPhone()
    assert run_call(api, phone, api.get_calls()[0]) == "not_dialed"
    assert not phone.dialed
    assert api.sent[-1]["detail"] == "visit_not_pending"


def test_no_answer_is_reported(api):
    assert run_call(api, ScriptedPhone(dial_result="no_answer"), api.get_calls()[0]) == "no_answer"
    assert api.sent[-1]["event"] == "ended"


def test_patient_hangs_up(api):
    phone = ScriptedPhone(replies=["HANGUP"])
    assert run_call(api, phone, api.get_calls()[0]) == "hangup_early"
    assert [b["event"] for b in api.sent][-2:] == ["hangup_by_patient", "ended"]


def test_api_down_mid_call_transfers_to_a_person(api):
    """The fallback rule: the patient is never left in silence."""
    call = api.get_calls()[0]
    real_post = api.post_event

    def post_then_fail(body):
        if body["event"] == "reply":
            raise ApiError("timeout")
        return real_post(body)

    api.post_event = post_then_fail
    phone = ScriptedPhone(replies=["yes"])
    assert run_call(api, phone, call) == "transferred"
    assert phone.said[-1][1] == "Please hold while I transfer you to a staff member."
    assert phone.transferred_to == "1100"
    assert api.sent[-1]["detail"] == "api_fallback"


def test_spanish_switch_keeps_the_new_language(api):
    phone = ScriptedPhone(replies=["español", None, None])
    run_call(api, phone, api.get_calls()[0])
    assert phone.said[1][0] == "es-US"  # after "español"
    assert phone.said[-1] == ("es-US", "Por favor espere mientras le transfiero a un miembro del personal.")
