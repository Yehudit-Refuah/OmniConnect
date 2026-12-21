"""A whole call through the API: every step is logged, and no patient data is."""
import logging

from fastapi.testclient import TestClient

from app.main import app
from app.pbx import router

PATIENT_DATA = ["Test Patient", "TEST000001", "+18455550100", "Dr. Example",
                "I can't make it", "cancel it now"]


def test_a_call_is_logged_without_patient_data(monkeypatch, caplog):
    monkeypatch.setenv("PBX_API_KEY", "test-key")
    monkeypatch.setenv("PBX_ALLOWED_IPS", "testclient")  # TestClient's address
    monkeypatch.setattr(router, "can_call_now", lambda now, blocked: True)  # any day is fine here
    monkeypatch.setattr(logging.getLogger("app"), "propagate", True)  # let pytest see the lines
    client = TestClient(app)

    def post(sequence, event, **extra):
        body = {"attempt_id": "a-test-0001", "sequence": sequence, "event": event,
                "occurred_at": "2026-11-25T09:00:00-05:00", **extra}
        return client.post("/api/pbx/v1/calls", json=body, headers={"X-API-Key": "test-key"})

    with caplog.at_level(logging.INFO, logger="app"):
        assert post(101, "dialing").json()["action"] == "dial"
        assert post(102, "answered").json()["action"] == "listen"
        assert post(103, "reply", transcript="I can't make it").json()["action"] == "listen"
        assert post(104, "reply", transcript="cancel it now").json()["action"] == "listen"
        assert post(105, "reply", transcript="yes").json()["action"] == "hangup"

    assert "attempt=a-test-0001 seq=101 dialing -> dial" in caplog.text
    assert "result: CANCPHONE" in caplog.text
    for data in PATIENT_DATA:
        assert data not in caplog.text, f"patient data in the log: {data}"
