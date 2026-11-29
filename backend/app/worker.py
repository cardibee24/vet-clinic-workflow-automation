"""Reminder worker: queue what is missing, send what is due, repeat.

Run next to the API (docker-compose starts it as the `worker` service):
    python -m app.worker
"""

import logging
import signal
import time

from app.db.session import SessionLocal
from app.logging_config import configure_logging
from app.services.reminders import process_due, sweep_upcoming

logger = logging.getLogger("app.worker")
POLL_SECONDS = 30

_running = True


def _stop(*_: object) -> None:
    global _running
    _running = False


def run_once() -> dict[str, int]:
    with SessionLocal() as db:
        try:
            queued = sweep_upcoming(db)
            counts = process_due(db)
            db.commit()
        except Exception:
            db.rollback()
            raise
    return {"queued": queued, **counts}


def main() -> None:
    configure_logging()
    signal.signal(signal.SIGTERM, _stop)
    signal.signal(signal.SIGINT, _stop)
    logger.info("Reminder worker started (polling every %ds)", POLL_SECONDS)
    while _running:
        try:
            result = run_once()
            if any(result.values()):
                logger.info("Reminder run: %s", result)
        except Exception:
            logger.exception("Reminder run failed; will retry")
        for _ in range(POLL_SECONDS):
            if not _running:
                break
            time.sleep(1)
    logger.info("Reminder worker stopped")


if __name__ == "__main__":
    main()
