"""Download and extract source tarballs from PyPI and NPM."""

from __future__ import annotations

import tarfile
import tempfile
import time
from pathlib import Path

import httpx

from depnav.models import PackageInfo

CACHE_DIR = Path(".depnav_cache")
REQUEST_TIMEOUT = 60.0


def fetch_and_extract(pkg: PackageInfo, cache_dir: Path | None = None) -> Path | None:
    """Download and extract a package's source tarball.

    Returns path to extracted source directory, or None if no source URL available.
    """
    if not pkg.source_url:
        return None

    cache = cache_dir or CACHE_DIR
    tarball_dir = cache / "tarballs" / pkg.ecosystem
    tarball_dir.mkdir(parents=True, exist_ok=True)

    # Determine tarball filename
    url = pkg.source_url
    filename = url.rsplit("/", 1)[-1]
    tarball_path = tarball_dir / filename

    # Download if not cached
    if not tarball_path.exists():
        _download_tarball(url, tarball_path)

    # Extract
    extract_dir = Path(tempfile.mkdtemp(prefix=f"depnav_{pkg.name}_"))
    _extract_tarball(tarball_path, extract_dir, pkg.ecosystem)

    return extract_dir


def _download_tarball(url: str, dest: Path) -> None:
    """Download a tarball from URL to local path."""
    with httpx.stream("GET", url, timeout=REQUEST_TIMEOUT, follow_redirects=True) as resp:
        resp.raise_for_status()
        with open(dest, "wb") as f:
            for chunk in resp.iter_bytes(chunk_size=8192):
                f.write(chunk)


def _extract_tarball(tarball_path: Path, extract_dir: Path, ecosystem: str) -> None:
    """Extract a tarball to the given directory."""
    mode = "r:gz"
    if tarball_path.suffix == ".tgz" or str(tarball_path).endswith(".tar.gz"):
        mode = "r:gz"
    elif tarball_path.suffix == ".bz2":
        mode = "r:bz2"

    with tarfile.open(tarball_path, mode) as tf:
        # Security: filter out absolute paths and path traversal
        members = []
        for member in tf.getmembers():
            if member.name.startswith("/") or ".." in member.name:
                continue
            members.append(member)
        tf.extractall(extract_dir, members=members)
