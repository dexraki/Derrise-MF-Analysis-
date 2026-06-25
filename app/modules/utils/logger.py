"""
Central logging setup for Plan With Robin.

Usage:
    from app.modules.utils.logger import get_logger, timed
    log = get_logger(__name__)

    log.info("Starting enrichment of %d funds", len(funds))

    with timed(log, "Gemini extraction"):
        result = call_gemini(...)
    # prints: ▶ Gemini extraction
    #         ✓ Gemini extraction — 7.23s
"""

import logging
import time
from contextlib import contextmanager


# Configure once at import time. If already configured by Flask, this is a no-op.
_LOG_FORMAT = "%(asctime)s  %(levelname)-7s  %(name)-28s  %(message)s"
_DATE_FORMAT = "%H:%M:%S"

logging.basicConfig(
    level=logging.INFO,
    format=_LOG_FORMAT,
    datefmt=_DATE_FORMAT,
)

# Quieten noisy third-party loggers
logging.getLogger("urllib3").setLevel(logging.WARNING)
logging.getLogger("requests").setLevel(logging.WARNING)
logging.getLogger("werkzeug").setLevel(logging.WARNING)


def get_logger(name: str) -> logging.Logger:
    """Return a named logger. Pass __name__ from the calling module."""
    # Strip the 'app.modules.' prefix so names are short in the terminal
    short = name.replace("app.modules.", "").replace("app.routes.", "routes.")
    return logging.getLogger(short)


@contextmanager
def timed(logger: logging.Logger, label: str):
    """
    Context manager that logs start and finish with elapsed time.

        with timed(log, "Fetching metrics"):
            ...
    Prints:
        ▶ Fetching metrics
        ✓ Fetching metrics — 2.41s
    """
    logger.info("▶  %s", label)
    t0 = time.perf_counter()
    try:
        yield
    finally:
        elapsed = time.perf_counter() - t0
        logger.info("✓  %s — %.2fs", label, elapsed)
