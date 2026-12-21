"""Safety checks that go through the API, like the PBX would."""
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient

from app.conversation import flow
from app.main import app
from app.pbx import router


@pytest.fixture
def post(monkeypatch):
    """Send one POST /calls as the PBX would. Each test uses its own attempt_id."""
    monkeypatch.setenv("PBX_API_KEY", "test-key")
    monkeypatch.setenv("PBX_ALLOWED_IPS", "testclient")
    monkeypatch.setattr(router, "can_call_now", lambda now, blocked: True)
    client = TestClient(app)

    def send(attempt_id, sequence, event, **extra):
        body = {"attempt_id": attempt_id, "sequence": sequence, "event": event,
                "occurred_at": "2026-11-25T09:00:00-05:00", **extra}
        return client.post("/api/pbx/v1/calls", json=body,
                           headers={"X-API-Key": "test-key"}).json()
    return send


def fake_call(monkeypatch, attempt_id, **changes):
    """A copy of the fake call under its own attempt_id, with some fields changed."""
    call = router.FAKE_CALLS[0].model_copy(update={"attempt_id": attempt_id, **changes})
    monkeypatch.setattr(router, "FAKE_CALLS", [call])
    return call


def test_dialing_after_the_deadline_is_skipped(monkeypatch, post):
    call = fake_call(monkeypatch, "a-test-0002")
    monkeypatch.setattr(router, "FAKE_CALLS", [call.model_copy(
        update={"do_not_call_after": call.do_not_call_after - timedelta(days=2)})])
    answer = post("a-test-0002", 1, "dialing")
    assert answer["action"] == "skip"
    assert answer["reason"] == "outside_calling_hours"


@pytest.mark.parametrize("event, extra", [
    ("reply", {"transcript": "yes"}),
    ("no_input", {}),
])
def test_reply_without_answered_goes_to_an_operator(monkeypatch, post, event, extra):
    """E.g. the server restarted at "Is that right?". A "yes" must NOT become a confirm."""
    attempt_id = f"a-test-0003-{event}"
    fake_call(monkeypatch, attempt_id)
    flow._conversations.pop(attempt_id, None)  # no "answered" for this call
    answer = post(attempt_id, 1, event, **extra)
    assert answer["action"] == "transfer"
    assert "Lost track of the call" in answer["transfer_note"]
