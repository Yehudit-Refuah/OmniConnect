"""Grok labels the answers (with a pretend Grok: tests never reach the real one)."""
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app.conversation import intent
from app.main import app
from app.pbx import router


class PretendGrok:
    """Answers like Grok would, and remembers what it was sent."""

    def __init__(self, label):
        self.label = label
        self.sent = []
        self.chat = SimpleNamespace(completions=SimpleNamespace(parse=self.parse))

    def parse(self, model, messages, response_format):
        self.sent.append(messages)
        answer = response_format(intent=self.label)
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(parsed=answer))])


def use_grok(monkeypatch, label, mode="first"):
    grok = PretendGrok(label)
    monkeypatch.setenv("INTENT_AI_PROVIDER", "grok")
    monkeypatch.setenv("INTENT_AI_MODE", mode)
    monkeypatch.setattr(intent, "grok_client", lambda: grok)
    return grok


# ---------- intent.understand ----------

def test_ai_off_means_grok_is_not_asked(monkeypatch):
    def must_not_be_called(*args):
        raise AssertionError("Grok must not be asked when the AI is off")

    monkeypatch.setattr(intent, "ask_grok", must_not_be_called)
    assert intent.understand("um, I think so", "main") == ("unclear", "words")


def test_grok_decides_every_answer(monkeypatch):
    grok = use_grok(monkeypatch, "confirm")
    assert intent.understand("um, I think so", "main") == ("confirm", "grok")
    assert len(grok.sent) == 1


def test_grok_error_falls_back_to_the_word_lists(monkeypatch):
    def broken_client():
        raise RuntimeError("no network")

    monkeypatch.setenv("INTENT_AI_PROVIDER", "grok")
    monkeypatch.setattr(intent, "grok_client", broken_client)
    assert intent.ask_grok("yes", "main") is None
    assert intent.understand("yes", "main") == ("confirm", "words")
    assert intent.understand("um, I think so", "main") == ("unclear", "words")


def test_backup_mode_asks_grok_only_when_the_words_are_unsure(monkeypatch):
    grok = use_grok(monkeypatch, "confirm", mode="backup")
    assert intent.understand("yes", "main") == ("confirm", "words")
    assert grok.sent == []
    assert intent.understand("um, I think so", "main") == ("confirm", "grok")


@pytest.mark.parametrize("question,label", [
    ("cancel_choice", "new_appointment"),
    ("cancel_confirm", "yes"),
    ("main", "repeat"),
])
def test_each_question_has_its_own_labels(monkeypatch, question, label):
    use_grok(monkeypatch, label)
    assert intent.understand("whatever they said", question) == (label, "grok")


def test_only_the_reply_is_sent(monkeypatch):
    grok = use_grok(monkeypatch, "confirm")
    intent.understand("yes I'll be there", "main")
    sent = " ".join(m["content"] for m in grok.sent[0])
    assert "<reply>yes I'll be there</reply>" in sent
    assert "Test" not in sent and "TEST000001" not in sent and "555" not in sent


# ---------- in a call (IDs a-test-03xx) ----------

@pytest.fixture
def post(monkeypatch):
    monkeypatch.setenv("PBX_API_KEY", "test-key")
    monkeypatch.setenv("PBX_ALLOWED_IPS", "testclient")
    client = TestClient(app)

    def send(attempt_id, sequence, event, **extra):
        body = {"attempt_id": attempt_id, "sequence": sequence, "event": event,
                "occurred_at": "2026-11-25T09:00:00-05:00", **extra}
        return client.post("/api/pbx/v1/calls", json=body, headers={"X-API-Key": "test-key"}).json()
    return send


def fake_call(monkeypatch, attempt_id):
    call = router.FAKE_CALLS[0].model_copy(update={"attempt_id": attempt_id, "language": "en-US"})
    monkeypatch.setattr(router, "FAKE_CALLS", [call])


def test_grok_understands_an_answer_the_word_lists_dont(monkeypatch, post):
    fake_call(monkeypatch, "a-test-0301")
    post("a-test-0301", 1, "answered")
    use_grok(monkeypatch, "confirm")
    answer = post("a-test-0301", 2, "reply", transcript="I think so")
    assert answer["action"] == "hangup" and "confirmed" in answer["say"]


def test_grok_repeat_at_the_cancel_question(monkeypatch, post):
    fake_call(monkeypatch, "a-test-0302")
    post("a-test-0302", 1, "answered")
    post("a-test-0302", 2, "reply", transcript="I want to cancel")  # word lists (Grok off)
    use_grok(monkeypatch, "repeat")
    answer = post("a-test-0302", 3, "reply", transcript="hmm, sorry, which one was that")
    assert answer["action"] == "listen" and answer["say"].startswith("Sure. You'd like to cancel")


def test_cancelling_still_needs_the_final_yes(monkeypatch, post):
    fake_call(monkeypatch, "a-test-0303")
    post("a-test-0303", 1, "answered")
    use_grok(monkeypatch, "cancel")
    post("a-test-0303", 2, "reply", transcript="I can't come")
    use_grok(monkeypatch, "cancel_now")
    answer = post("a-test-0303", 3, "reply", transcript="go ahead now")
    assert answer["action"] == "listen" and "Is that right?" in answer["say"]
    use_grok(monkeypatch, "unclear")
    answer = post("a-test-0303", 4, "reply", transcript="mm")
    assert answer["action"] == "transfer"  # not cancelled without a clear yes


def test_a_clear_word_beats_grok_unsure(monkeypatch):
    use_grok(monkeypatch, "unclear")
    assert intent.understand("cancel", "cancel_choice") == ("cancel_now", "words")
    assert intent.understand("um, maybe", "cancel_choice") == ("unclear", "grok")


def test_warm_up_sends_only_yes(monkeypatch):
    grok = use_grok(monkeypatch, "confirm")
    intent.warm_up_grok()
    assert grok.sent[0][-1]["content"] == "<reply>yes</reply>"


def test_warm_up_does_nothing_when_grok_is_off(monkeypatch):
    def must_not_be_called(*args):
        raise AssertionError("Grok must not be asked when the AI is off")

    monkeypatch.setattr(intent, "ask_grok", must_not_be_called)
    intent.warm_up_grok()
