"""Try a whole call out loud: the API's text through your speakers, your answers by microphone.

1. Start the API (terminal 1, in the backend folder):   uv run fastapi dev
2. Run this (terminal 2, in the pbx_connector folder):
       uv run --project ../backend --group voice python run_computer_call.py
   The first time, it installs the voice packages and downloads Whisper (a few minutes).

Fake data only: the API's fake call. Nothing you say leaves this computer.
"""
from computer_phone import ComputerPhone
from run_fake_call import run_one

if __name__ == "__main__":
    run_one(ComputerPhone())
