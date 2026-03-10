"""CocoaPods registry client — fetches podspec metadata from the CDN."""

from __future__ import annotations

import hashlib
import json
import re
import subprocess
import tempfile
from pathlib import Path

import httpx

from depnav.models import PackageInfo
from depnav.registry import CACHE_DIR, REQUEST_TIMEOUT, _get_cache_path, _rate_limit


def _pod_cdn_prefix(pod_name: str) -> str:
    """Compute the CDN shard prefix for a pod name (first 3 hex chars of MD5)."""
    md5 = hashlib.md5(pod_name.encode()).hexdigest()
    return f"{md5[0]}/{md5[1]}/{md5[2]}"


def fetch_cocoapods_package(name: str) -> PackageInfo:
    """Fetch pod metadata from CocoaPods CDN.

    Tries the CDN podspec.json endpoint, falls back to the CocoaPods API.
    """
    cache_path = _get_cache_path("cocoapods", name)
    if cache_path.exists():
        data = json.loads(cache_path.read_text())
        return _parse_podspec(name, data)

    # First, find available versions via the CDN all_pods_versions file
    # The CDN uses sharded paths based on MD5
    prefix = _pod_cdn_prefix(name)

    # Try fetching the podspec JSON directly via the trunk API
    _rate_limit()
    try:
        url = f"https://trunk.cocoapods.org/api/v1/pods/{name}"
        resp = httpx.get(url, timeout=REQUEST_TIMEOUT, follow_redirects=True)
        resp.raise_for_status()
        api_data = resp.json()

        # Get latest version
        versions = api_data.get("versions", [])
        if versions:
            latest_version = versions[-1].get("name", "")
        else:
            latest_version = ""

        if latest_version:
            # Fetch the actual podspec from CDN
            _rate_limit()
            spec_url = f"https://cdn.cocoapods.org/Specs/{prefix}/{name}/{latest_version}/{name}.podspec.json"
            resp2 = httpx.get(spec_url, timeout=REQUEST_TIMEOUT, follow_redirects=True)
            if resp2.status_code == 200:
                data = resp2.json()
                cache_path.write_text(json.dumps(data))
                return _parse_podspec(name, data)

        # Fallback: use the API data itself
        data = {"name": name, "version": latest_version, "dependencies": {}}
        cache_path.write_text(json.dumps(data))
        return _parse_podspec(name, data)

    except (httpx.HTTPError, json.JSONDecodeError):
        # Return minimal info on failure
        return PackageInfo(name=name, ecosystem="cocoapods")


def _parse_podspec(name: str, data: dict) -> PackageInfo:
    """Parse a podspec JSON into PackageInfo."""
    pod_name = data.get("name", name)

    # Dependencies can be in 'dependencies' field
    raw_deps = data.get("dependencies", {})
    deps = sorted(raw_deps.keys()) if isinstance(raw_deps, dict) else []

    # Source URL — podspecs specify source as git repo or HTTP archive
    source = data.get("source", {})
    source_url = None
    if isinstance(source, dict):
        source_url = source.get("http") or source.get("git")

    return PackageInfo(
        name=pod_name,
        ecosystem="cocoapods",
        dependencies=deps,
        source_url=source_url,
    )


def fetch_top_cocoapods_packages(limit: int = 100) -> list[str]:
    """Return curated list of popular CocoaPods."""
    from depnav.cocoapods_top_packages import TOP_COCOAPODS_PACKAGES
    return TOP_COCOAPODS_PACKAGES[:limit]
