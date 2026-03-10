"""Download and extract source archives from PyPI, NPM, CocoaPods, and Maven."""

from __future__ import annotations

import subprocess
import tarfile
import tempfile
import zipfile
from pathlib import Path

import httpx

from depnav.models import PackageInfo

CACHE_DIR = Path(".depnav_cache")
REQUEST_TIMEOUT = 60.0


def fetch_and_extract(pkg: PackageInfo, cache_dir: Path | None = None) -> Path | None:
    """Download and extract a package's source archive.

    Returns path to extracted source directory, or None if no source URL available.
    """
    if not pkg.source_url:
        return None

    cache = cache_dir or CACHE_DIR
    archive_dir = cache / "tarballs" / pkg.ecosystem
    archive_dir.mkdir(parents=True, exist_ok=True)

    url = pkg.source_url

    # Git repositories (CocoaPods often points to git)
    if url.endswith(".git") or ("github.com" in url and not _is_archive_url(url)):
        return _clone_git_repo(url, pkg.name, cache)

    # Determine filename
    filename = url.rsplit("/", 1)[-1].split("?")[0]
    if not filename or len(filename) > 200:
        filename = f"{pkg.name}.archive"
    archive_path = archive_dir / filename

    # Download if not cached
    if not archive_path.exists():
        _download_file(url, archive_path)

    # Extract based on file type
    extract_dir = Path(tempfile.mkdtemp(prefix=f"depnav_{pkg.name}_"))

    if archive_path.suffix == ".jar" or archive_path.suffix == ".zip":
        _extract_zip(archive_path, extract_dir)
    else:
        _extract_tarball(archive_path, extract_dir)

    return extract_dir


def _is_archive_url(url: str) -> bool:
    """Check if a URL points to a downloadable archive."""
    return any(url.endswith(ext) for ext in (".tar.gz", ".tgz", ".zip", ".jar", ".tar.bz2"))


def _download_file(url: str, dest: Path) -> None:
    """Download a file from URL to local path."""
    try:
        with httpx.stream("GET", url, timeout=REQUEST_TIMEOUT, follow_redirects=True) as resp:
            resp.raise_for_status()
            with open(dest, "wb") as f:
                for chunk in resp.iter_bytes(chunk_size=8192):
                    f.write(chunk)
    except httpx.HTTPError:
        # Clean up partial downloads
        if dest.exists():
            dest.unlink()
        raise


def _clone_git_repo(url: str, name: str, cache: Path) -> Path | None:
    """Shallow-clone a git repository."""
    clone_cache = cache / "git_clones" / name
    if clone_cache.exists():
        return clone_cache

    clone_cache.parent.mkdir(parents=True, exist_ok=True)
    try:
        subprocess.run(
            ["git", "clone", "--depth=1", "--quiet", url, str(clone_cache)],
            check=True,
            capture_output=True,
            timeout=60,
        )
        return clone_cache
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired):
        return None


def _extract_tarball(archive_path: Path, extract_dir: Path) -> None:
    """Extract a tarball to the given directory."""
    mode = "r:gz"
    name = str(archive_path)
    if name.endswith(".tar.gz") or name.endswith(".tgz"):
        mode = "r:gz"
    elif name.endswith(".tar.bz2"):
        mode = "r:bz2"
    elif name.endswith(".tar"):
        mode = "r:"

    with tarfile.open(archive_path, mode) as tf:
        members = []
        for member in tf.getmembers():
            if member.name.startswith("/") or ".." in member.name:
                continue
            members.append(member)
        tf.extractall(extract_dir, members=members)


def _extract_zip(archive_path: Path, extract_dir: Path) -> None:
    """Extract a ZIP or JAR file to the given directory."""
    with zipfile.ZipFile(archive_path, "r") as zf:
        for info in zf.infolist():
            if info.filename.startswith("/") or ".." in info.filename:
                continue
            zf.extract(info, extract_dir)
