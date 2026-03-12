"""PyPI and NPM registry API clients."""

from __future__ import annotations

import json
import re
import time
from pathlib import Path

import httpx

from depnav.models import PackageInfo

CACHE_DIR = Path(".depnav_cache")
RATE_LIMIT_DELAY = 0.5  # seconds between API calls
REQUEST_TIMEOUT = 30.0

_last_request_time = 0.0


def _rate_limit() -> None:
    global _last_request_time
    elapsed = time.monotonic() - _last_request_time
    if elapsed < RATE_LIMIT_DELAY:
        time.sleep(RATE_LIMIT_DELAY - elapsed)
    _last_request_time = time.monotonic()


def _get_cache_path(ecosystem: str, name: str) -> Path:
    cache = CACHE_DIR / "registry" / ecosystem
    cache.mkdir(parents=True, exist_ok=True)
    safe_name = name.replace("/", "__")
    return cache / f"{safe_name}.json"


def _cached_get(url: str, ecosystem: str, name: str, headers: dict | None = None) -> dict:
    """Fetch URL with file-based caching, rate limiting, and retries."""
    from depnav.retry import retry_on_http_error

    cache_path = _get_cache_path(ecosystem, name)
    if cache_path.exists():
        return json.loads(cache_path.read_text())

    _rate_limit()

    def _do_fetch() -> dict:
        resp = httpx.get(url, timeout=REQUEST_TIMEOUT, headers=headers or {}, follow_redirects=True)
        resp.raise_for_status()
        return resp.json()

    data = retry_on_http_error(_do_fetch)
    cache_path.write_text(json.dumps(data))
    return data


def _strip_version_spec(dep: str) -> str | None:
    """Extract package name from a PEP 508 dependency string, discarding version/extras."""
    dep = dep.strip()
    if not dep:
        return None
    # Skip extras-only deps like 'PySocks ; extra == "socks"'
    if "extra ==" in dep or "extra==" in dep:
        return None
    # Package name is everything before the first version specifier or semicolon
    match = re.match(r"^([A-Za-z0-9]([A-Za-z0-9._-]*[A-Za-z0-9])?)", dep)
    if match:
        return match.group(1).lower().replace("-", "_").replace(".", "_")
    return None


# --- PyPI ---


def fetch_pypi_package(name: str) -> PackageInfo:
    """Fetch package metadata from PyPI JSON API."""
    url = f"https://pypi.org/pypi/{name}/json"
    data = _cached_get(url, "pypi", name)

    info = data.get("info", {})
    pkg_name = info.get("name", name)

    # Parse dependencies from requires_dist
    requires_dist = info.get("requires_dist") or []
    deps = []
    for dep_str in requires_dist:
        dep_name = _strip_version_spec(dep_str)
        if dep_name:
            deps.append(dep_name)

    # Find sdist URL
    source_url = None
    urls = data.get("urls", [])
    for u in urls:
        if u.get("packagetype") == "sdist":
            source_url = u.get("url")
            break

    return PackageInfo(
        name=pkg_name,
        ecosystem="pypi",
        dependencies=sorted(set(deps)),
        source_url=source_url,
    )


def fetch_top_pypi_packages(limit: int = 100) -> list[str]:
    """Fetch top PyPI packages by download count."""
    url = "https://hugovk.github.io/top-pypi-packages/top-pypi-packages.min.json"
    _rate_limit()
    resp = httpx.get(url, timeout=REQUEST_TIMEOUT, follow_redirects=True)
    resp.raise_for_status()
    data = resp.json()
    rows = data.get("rows", [])
    return [row["project"] for row in rows[:limit]]


# --- NPM ---


def fetch_npm_package(name: str) -> PackageInfo:
    """Fetch package metadata from NPM registry."""
    # Use abbreviated metadata for smaller response
    url = f"https://registry.npmjs.org/{name}"
    headers = {"Accept": "application/vnd.npm.install-v1+json"}
    data = _cached_get(url, "npm", name, headers=headers)

    pkg_name = data.get("name", name)

    # Find latest version
    dist_tags = data.get("dist-tags", {})
    latest = dist_tags.get("latest", "")

    versions = data.get("versions", {})
    version_data = versions.get(latest, {})

    # Parse dependencies (not devDependencies)
    raw_deps = version_data.get("dependencies", {})
    deps = sorted(raw_deps.keys())

    # Get tarball URL
    dist = version_data.get("dist", {})
    source_url = dist.get("tarball")

    return PackageInfo(
        name=pkg_name,
        ecosystem="npm",
        dependencies=deps,
        source_url=source_url,
    )


def fetch_top_npm_packages(limit: int = 100) -> list[str]:
    """Return curated list of well-known npm packages."""
    from depnav.npm_top_packages import TOP_NPM_PACKAGES

    return TOP_NPM_PACKAGES[:limit]
