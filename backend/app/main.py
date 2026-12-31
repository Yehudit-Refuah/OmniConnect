from dotenv import load_dotenv

load_dotenv()  # read backend/.env before anything else

from app.logging_setup import setup_logging  # noqa: E402

setup_logging()  # before the other imports, so their log lines are kept too

import logging  # noqa: E402
import time  # noqa: E402

from fastapi import FastAPI, Request  # noqa: E402

from app.pbx.router import router as pbx_router  # noqa: E402

from contextlib import asynccontextmanager  # noqa: E402
from threading import Thread  # noqa: E402

from app.conversation.intent import warm_up_grok  # noqa: E402

log = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Get Grok ready in the background, so the first patient's answer isn't slow.
    Thread(target=warm_up_grok, daemon=True).start()
    yield


app = FastAPI(title="OmniConnect API", lifespan=lifespan)
app.include_router(pbx_router)

SLOW_MS = 2000  # the PBX waits about 4 seconds for an answer during a call


@app.middleware("http")
async def log_errors_and_slow_requests(request: Request, call_next):
    """Runs around every request: logs crashes and answers that took too long."""
    start = time.perf_counter()
    try:
        response = await call_next(request)
    except Exception:
        log.exception("Crash on %s %s", request.method, request.url.path)
        raise
    ms = (time.perf_counter() - start) * 1000
    if ms > SLOW_MS:
        log.warning("Slow answer: %s %s took %.0f ms", request.method, request.url.path, ms)
    return response


@app.get("/api/health")
def health():
    """Simple check that the API is running."""
    return {"status": "ok"}
