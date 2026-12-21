"""Logging for the whole app: to the terminal and to backend/logs/omniconnect.log.

Never log patient data: no names, phones, MRNs, what the patient said, or transfer notes.
Log the attempt_id instead: it's enough to look everything else up.
"""
import logging
import os
from logging.handlers import TimedRotatingFileHandler
from pathlib import Path

LOG_DIR = Path(__file__).resolve().parent.parent / "logs"  # backend/logs
LOG_FORMAT = "%(asctime)s %(levelname)-7s %(name)s: %(message)s"


def setup_logging() -> None:
    """Send every logger named "app..." (app.pbx.router, app.conversation.flow, ...)
    to the terminal and to a file. A new file starts each midnight; 30 days are kept."""
    LOG_DIR.mkdir(exist_ok=True)
    to_file = TimedRotatingFileHandler(
        LOG_DIR / "omniconnect.log", when="midnight", backupCount=30, encoding="utf-8"
    )
    to_terminal = logging.StreamHandler()
    for handler in (to_file, to_terminal):
        handler.setFormatter(logging.Formatter(LOG_FORMAT))

    app_log = logging.getLogger("app")
    app_log.setLevel(os.getenv("LOG_LEVEL", "INFO").upper())
    app_log.handlers[:] = [to_file, to_terminal]  # [:] = replace, so a restart never adds doubles
    app_log.propagate = False  # don't also print through the server's own logger
