"""Structured logging for depnav.

Provides a pre-configured logger that writes to both stderr (concise) and
an optional log file (verbose).  Other modules import ``get_logger`` and
call it once at module level::

    from depnav.log import get_logger
    log = get_logger(__name__)
"""

from __future__ import annotations

import logging
import sys
from pathlib import Path

_LOG_FORMAT_CONSOLE = "%(levelname).1s %(message)s"
_LOG_FORMAT_FILE = "%(asctime)s %(levelname)-8s [%(name)s] %(message)s"

_configured = False


def setup_logging(
    *,
    level: str = "INFO",
    log_file: str | Path | None = None,
) -> None:
    """Configure the root ``depnav`` logger.

    Should be called once, early in CLI startup.  Subsequent calls are
    harmless but have no further effect.

    Parameters
    ----------
    level:
        One of DEBUG, INFO, WARNING, ERROR.
    log_file:
        If given, verbose logs are also written to this path.
    """
    global _configured
    if _configured:
        return
    _configured = True

    root = logging.getLogger("depnav")
    root.setLevel(getattr(logging, level.upper(), logging.INFO))

    # Console handler — concise
    console = logging.StreamHandler(sys.stderr)
    console.setLevel(logging.DEBUG)
    console.setFormatter(logging.Formatter(_LOG_FORMAT_CONSOLE))
    root.addHandler(console)

    # File handler — verbose with timestamps
    if log_file:
        fh = logging.FileHandler(log_file, mode="a", encoding="utf-8")
        fh.setLevel(logging.DEBUG)
        fh.setFormatter(logging.Formatter(_LOG_FORMAT_FILE))
        root.addHandler(fh)


def get_logger(name: str) -> logging.Logger:
    """Return a child logger under the ``depnav`` namespace."""
    return logging.getLogger(name)
