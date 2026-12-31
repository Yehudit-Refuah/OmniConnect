import pytest


@pytest.fixture(autouse=True)
def no_real_grok(monkeypatch):
    """Tests never call the real Grok, even when backend/.env turns it on.
    A test that wants Grok sets INTENT_AI_PROVIDER itself and uses a pretend client."""
    monkeypatch.setenv("INTENT_AI_PROVIDER", "off")
