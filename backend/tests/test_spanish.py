"""Spanish calls, through the API like the PBX would."""
from datetime import datetime

import pytest
from fastapi.testclient import TestClient

from app.conversation.texts import spoken_time
from app.main import app
from app.pbx import router


@pytest.fixture
def post(monkeypatch):
    """Send one POST /calls as the PBX would. Each test uses its own attempt_id."""
    monkeypatch.setenv("PBX_API_KEY", "test-key")
    monkeypatch.setenv("PBX_ALLOWED_IPS", "testclient")
    client = TestClient(app)

    def send(attempt_id, sequence, event, **extra):
        body = {"attempt_id": attempt_id, "sequence": sequence, "event": event,
                "occurred_at": "2026-11-25T09:00:00-05:00", **extra}
        return client.post("/api/pbx/v1/calls", json=body,
                           headers={"X-API-Key": "test-key"}).json()
    return send


def fake_call(monkeypatch, attempt_id, language):
    """A copy of the fake call under its own attempt_id, in the given language."""
    call = router.FAKE_CALLS[0].model_copy(update={"attempt_id": attempt_id, "language": language})
    monkeypatch.setattr(router, "FAKE_CALLS", [call])


@pytest.mark.parametrize("hour, minute, expected", [
    (9, 30, "miércoles 18 de noviembre a las 9:30 de la mañana"),
    (13, 0, "miércoles 18 de noviembre a la 1:00 de la tarde"),
])
def test_spoken_time_in_spanish(hour, minute, expected):
    assert spoken_time(datetime(2026, 11, 18, hour, minute), "es") == expected


def test_a_spanish_call_is_in_spanish(monkeypatch, post):
    fake_call(monkeypatch, "a-test-0004", "es-US")
    answer = post("a-test-0004", 1, "answered")
    assert answer["language"] == "es-US"
    assert "tiene una cita" in answer["say"]
    assert "For English, say English." in answer["say"]
    answer = post("a-test-0004", 2, "reply", transcript="Sí, ahí estaré")
    assert answer["action"] == "hangup"
    assert "confirmada" in answer["say"]


def test_espanol_switches_an_english_call_to_spanish(monkeypatch, post):
    fake_call(monkeypatch, "a-test-0005", "en-US")
    assert "Para español, diga español." in post("a-test-0005", 1, "answered")["say"]
    answer = post("a-test-0005", 2, "reply", transcript="español")
    assert answer["language"] == "es-US"
    assert "tiene una cita" in answer["say"]
    assert "For English" not in answer["say"]  # switch once only
    assert "cancelamos ahora" in post("a-test-0005", 3, "reply", transcript="quiero cancelar")["say"]
    assert "Es correcto" in post("a-test-0005", 4, "reply", transcript="cancélela ahora")["say"]
    answer = post("a-test-0005", 5, "reply", transcript="sí")
    assert answer["action"] == "hangup"
    assert "cancelada" in answer["say"]


def test_spanish_transfer_tells_the_operator(monkeypatch, post):
    fake_call(monkeypatch, "a-test-0006", "es-US")
    post("a-test-0006", 1, "answered")
    answer = post("a-test-0006", 2, "reply", transcript="tal vez")
    assert answer["action"] == "transfer"
    assert answer["say"].startswith("Por favor espere")
    assert answer["transfer_note"].startswith("[Spanish]")


def test_spanish_voicemail_has_no_patient_details(monkeypatch, post):
    fake_call(monkeypatch, "a-test-0007", "es-US")
    answer = post("a-test-0007", 1, "voicemail")
    assert answer["language"] == "es-US"
    assert "devuélvanos la llamada" in answer["say"]
    assert "Test" not in answer["say"]


def test_language_offer_is_made_once(monkeypatch, post):
    fake_call(monkeypatch, "a-test-0099", "en-US")
    opening = post("a-test-0099", 1, "answered")["say"]
    assert opening.startswith("Hi, this is Refuah Health calling to confirm an appointment. Para español, diga español. Test has")
    assert opening.endswith("Can you make it? Please say confirm, cancel, or reschedule.")
    again = post("a-test-0099", 2, "no_input")["say"]  # "Sorry, I didn't hear you." + the question
    assert "Can you make it?" in again
    assert "español" not in again
    # The switch still works after the retry.
    assert post("a-test-0099", 3, "reply", transcript="español")["language"] == "es-US"
