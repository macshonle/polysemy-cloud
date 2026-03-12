"""Retry and backoff helpers for network operations.

Provides a decorator and a callable wrapper for retrying HTTP requests
with exponential backoff and jitter.
"""

from __future__ import annotations

import random
import time
from typing import Any, Callable, TypeVar

import httpx

from depnav.log import get_logger

log = get_logger(__name__)

T = TypeVar("T")

# Defaults
MAX_RETRIES = 3
BASE_DELAY = 1.0  # seconds
MAX_DELAY = 120.0  # seconds
JITTER = 0.5  # ±50% jitter


def retry_on_http_error(
    fn: Callable[..., T],
    *args: Any,
    max_retries: int = MAX_RETRIES,
    base_delay: float = BASE_DELAY,
    max_delay: float = MAX_DELAY,
    **kwargs: Any,
) -> T:
    """Call *fn* with retries on transient HTTP errors.

    Retries on:
      - httpx.HTTPStatusError with 429, 500, 502, 503, 504
      - httpx.TimeoutException
      - httpx.ConnectError

    Raises the last exception if all retries are exhausted.
    """
    last_exc: Exception | None = None

    for attempt in range(1, max_retries + 1):
        try:
            return fn(*args, **kwargs)
        except httpx.HTTPStatusError as exc:
            status = exc.response.status_code
            if status not in (429, 500, 502, 503, 504):
                raise  # not retryable
            last_exc = exc
            retry_after = exc.response.headers.get("Retry-After")
            if retry_after:
                delay = min(float(retry_after), max_delay)
            else:
                delay = _backoff_delay(attempt, base_delay, max_delay)
            log.warning(
                "HTTP %d on attempt %d/%d — retrying in %.1fs",
                status, attempt, max_retries, delay,
            )
        except (httpx.TimeoutException, httpx.ConnectError) as exc:
            last_exc = exc
            delay = _backoff_delay(attempt, base_delay, max_delay)
            log.warning(
                "%s on attempt %d/%d — retrying in %.1fs",
                type(exc).__name__, attempt, max_retries, delay,
            )

        time.sleep(delay)

    # All retries exhausted
    log.error("All %d retries exhausted", max_retries)
    raise last_exc  # type: ignore[misc]


def _backoff_delay(attempt: int, base: float, cap: float) -> float:
    """Exponential backoff with jitter: base * 2^(attempt-1) ± jitter."""
    delay = base * (2 ** (attempt - 1))
    delay = min(delay, cap)
    jitter = delay * JITTER * (2 * random.random() - 1)  # noqa: S311
    return max(0.1, delay + jitter)
