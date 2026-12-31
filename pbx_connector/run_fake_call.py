"""Try a whole call in the terminal, through the real API, with you as the patient.

1. Start the API (terminal 1, in the backend folder):   uv run fastapi dev
2. Run this (terminal 2, in the pbx_connector folder):  uv run --project ../backend python run_fake_call.py

Settings: PBX_API_KEY from backend/.env. The API address is http://127.0.0.1:8000
unless OMNI_API_URL is set in backend/.env.
"""
import logging
import os
from pathlib import Path

from call_runner import run_call
from fake_phone import ConsolePhone
from omni_api import ApiError, OmniApi


def read_env(path):
    """KEY=VALUE lines from backend/.env (values are never printed)."""
    values = {}
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            if "=" in line and not line.lstrip().startswith("#"):
                key, value = line.split("=", 1)
                values[key.strip()] = value.strip()
    return values


def main():
    run_one(ConsolePhone())


def run_one(phone):
    """GET one call from the API and run it on this phone (also used by run_computer_call.py)."""
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    env = read_env(Path(__file__).resolve().parent.parent / "backend" / ".env")
    api = OmniApi(os.getenv("OMNI_API_URL") or env.get("OMNI_API_URL", "http://127.0.0.1:8000"),
                  env.get("PBX_API_KEY", ""))
    try:
        calls = api.get_calls(limit=1)
    except ApiError as error:
        print("Can't reach the API (%s). Is it running? Is PBX_API_KEY set in backend/.env?" % error)
        return
    if not calls:
        print("No calls right now (Shabbat, a holiday, or after 12 PM on a Friday or eve).")
        return
    outcome = run_call(api, phone, calls[0])
    print("\nThe call ended. Outcome sent to the API: %s" % outcome)


if __name__ == "__main__":
    main()
