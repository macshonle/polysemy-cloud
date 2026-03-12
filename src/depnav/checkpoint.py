"""Checkpoint / resume support for long-running depnav operations.

Checkpoints are small JSON files stored alongside output that record which
packages have been successfully processed.  When a run resumes, already-done
packages are skipped.
"""

from __future__ import annotations

import json
import time
from pathlib import Path

from depnav.log import get_logger

log = get_logger(__name__)


class Checkpoint:
    """Tracks per-package progress for a named operation.

    Parameters
    ----------
    output_dir:
        The directory where checkpoint files are stored.
    operation:
        A short label like ``"scan_top_pypi"`` used for the filename.
    """

    def __init__(self, output_dir: Path, operation: str) -> None:
        self._path = output_dir / f".checkpoint_{operation}.json"
        self._data: dict = self._load()

    # --- public API ---

    @property
    def completed_packages(self) -> set[str]:
        """Return the set of package names already processed."""
        return set(self._data.get("completed", []))

    @property
    def started_at(self) -> str:
        return self._data.get("started_at", "")

    def mark_done(self, package: str) -> None:
        """Record that *package* has been successfully processed."""
        completed = self._data.setdefault("completed", [])
        if package not in completed:
            completed.append(package)
        self._data["updated_at"] = _now()
        self._save()

    def mark_failed(self, package: str, error: str) -> None:
        """Record that *package* failed (for diagnostics)."""
        failures = self._data.setdefault("failures", {})
        failures[package] = {"error": error, "at": _now()}
        self._data["updated_at"] = _now()
        self._save()

    def clear(self) -> None:
        """Remove checkpoint file (fresh start)."""
        if self._path.exists():
            self._path.unlink()
        self._data = self._fresh()
        log.info("Checkpoint cleared: %s", self._path.name)

    def summary(self) -> str:
        """Return a one-line summary of checkpoint status."""
        n_done = len(self._data.get("completed", []))
        n_fail = len(self._data.get("failures", {}))
        if n_done == 0 and n_fail == 0:
            return "no checkpoint (fresh run)"
        return f"checkpoint: {n_done} done, {n_fail} failed"

    # --- internals ---

    def _load(self) -> dict:
        if self._path.exists():
            try:
                data = json.loads(self._path.read_text())
                log.info("Resuming from checkpoint: %s (%d done)",
                         self._path.name, len(data.get("completed", [])))
                return data
            except (json.JSONDecodeError, OSError):
                log.warning("Corrupt checkpoint %s — starting fresh", self._path.name)
        return self._fresh()

    def _fresh(self) -> dict:
        return {"started_at": _now(), "completed": [], "failures": {}}

    def _save(self) -> None:
        self._path.write_text(json.dumps(self._data, indent=2))


def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S%z")
