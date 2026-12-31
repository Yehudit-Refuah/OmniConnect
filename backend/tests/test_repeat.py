"""'Can you repeat that?' / 'What time?': the patient hears the appointment again."""
import pytest
from fastapi.testclient import TestClient

from app.conversation.intent import wants_repeat
from app.main import app
from app.pbx import router


@pytest.fixture
def post(monkeypatch):
    """Send one POST /calls as the PBX would. Each test uses its own attempt_id (a-test-02xx)."""
    monkeypatch.setenv("PBX_API_KEY", "test-key")
    monkeypatch.setenv("PBX_ALLOWED_IPS", "testclient")
    client = TestClient(app)

    def send(attempt_id, sequence, event, **extra):
        body = {"attempt_id": attempt_id, "sequence": sequence, "event": event,
                "occurred_at": "2026-11-25T09:00:00-05:00", **extra}
        return client.post("/api/pbx/v1/calls", json=body,
                           headers={"X-API-Key": "test-key"}).json()
    return send


def fake_call(monkeypatch, attempt_id, language="en-US"):
    call = router.FAKE_CALLS[0].model_copy(update={"attempt_id": attempt_id, "language": language})
    monkeypatch.setattr(router, "FAKE_CALLS", [call])


@pytest.mark.parametrize("said", [
    "Can you repeat that?", "Sorry, what?", "What time is it?", "What day was that?",
    "When is the visit?", "Which doctor is it with?", "Where is it?",
    "When is it?", "Can you remind me when?", "I didn't hear you", "Say that again please",
    "what", "Huh?", "Pardon?", "one more time",
])
def test_repeat_requests_in_english(said):
    assert wants_repeat(said, "en")


@pytest.mark.parametrize("said", [
    "¿Puede repetir?", "¿A qué hora?", "¿Qué día es?", "¿Cuándo es?", "No le escuché",
    "Otra vez, por favor", "¿Qué?", "¿Cómo?", "Perdón",
])
def test_repeat_requests_in_spanish(said):
    assert wants_repeat(said, "es")


@pytest.mark.parametrize("said, lang", [
    ("Yes, I'll be there", "en"), ("I want to cancel", "en"), ("Can I come another time?", "en"),
    ("What days do you have open?", "en"),  # "what days" is about rescheduling, not "what day"
    ("Sorry, I can't make it", "en"),       # "sorry" counts only as the whole answer
    ("Sí, ahí estaré", "es"), ("Quiero cancelar", "es"),
])
def test_normal_answers_are_not_repeat_requests(said, lang):
    assert not wants_repeat(said, lang)


def test_repeat_says_the_appointment_and_question_again(monkeypatch, post):
    fake_call(monkeypatch, "a-test-0201")
    opening = post("a-test-0201", 1, "answered")["say"]
    again = post("a-test-0201", 2, "reply", transcript="Sorry, what time is it?")
    assert again["action"] == "listen"
    assert again["say"].startswith("Sure. Test has an appointment with Dr. Example")
    assert again["say"].endswith("Can you make it? Please say confirm, cancel, or reschedule.")
    assert "Hello" not in again["say"] and "español" not in again["say"]  # no greeting, no offer
    assert "9:15" in opening and "9:15" in again["say"]  # the same time as the first time
    # Then the patient answers normally.
    assert post("a-test-0201", 3, "reply", transcript="yes")["action"] == "hangup"


def test_repeat_during_the_cancel_questions(monkeypatch, post):
    fake_call(monkeypatch, "a-test-0202")
    post("a-test-0202", 1, "answered")
    post("a-test-0202", 2, "reply", transcript="I want to cancel")
    again = post("a-test-0202", 3, "reply", transcript="what day was that?")
    assert again["say"].startswith("Sure. You'd like to cancel your appointment on")
    post("a-test-0202", 4, "reply", transcript="cancel it now")
    again = post("a-test-0202", 5, "reply", transcript="can you repeat that")
    assert again["say"].startswith("Sure. Just to make sure")
    assert "cancelled" in post("a-test-0202", 6, "reply", transcript="yes")["say"]


def test_third_repeat_goes_to_a_staff_member(monkeypatch, post):
    fake_call(monkeypatch, "a-test-0203")
    post("a-test-0203", 1, "answered")
    assert post("a-test-0203", 2, "reply", transcript="what?")["action"] == "listen"
    assert post("a-test-0203", 3, "reply", transcript="what?")["action"] == "listen"
    answer = post("a-test-0203", 4, "reply", transcript="what?")
    assert answer["action"] == "transfer"
    assert answer["transfer_note"].startswith("Asked to repeat several times")


def test_repeat_in_spanish(monkeypatch, post):
    fake_call(monkeypatch, "a-test-0204", "es-US")
    post("a-test-0204", 1, "answered")
    again = post("a-test-0204", 2, "reply", transcript="¿A qué hora?")
    assert again["language"] == "es-US"
    assert again["say"].startswith("Claro. Test tiene una cita")
    assert again["say"].endswith("¿Puede venir? Por favor diga confirmar, cancelar o cambiar.")
