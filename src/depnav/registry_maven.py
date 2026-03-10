"""Maven Central registry client — fetches POM metadata and source JARs."""

from __future__ import annotations

import json
import re
import xml.etree.ElementTree as ET
from pathlib import Path

import httpx

from depnav.models import PackageInfo
from depnav.registry import CACHE_DIR, REQUEST_TIMEOUT, _get_cache_path, _rate_limit

MAVEN_REPO_BASE = "https://repo1.maven.org/maven2"
MAVEN_SEARCH_API = "https://search.maven.org/solrsearch/select"


def _groupid_to_path(group_id: str) -> str:
    """Convert groupId like 'com.google.code.gson' to path 'com/google/code/gson'."""
    return group_id.replace(".", "/")


def fetch_maven_package(coordinate: str) -> PackageInfo:
    """Fetch Maven artifact metadata.

    coordinate format: 'groupId:artifactId' (e.g., 'com.google.code.gson:gson')
    """
    cache_path = _get_cache_path("maven", coordinate.replace(":", "__"))
    if cache_path.exists():
        data = json.loads(cache_path.read_text())
        return PackageInfo(**data)

    parts = coordinate.split(":")
    if len(parts) != 2:
        raise ValueError(f"Maven coordinate must be 'groupId:artifactId', got: {coordinate}")
    group_id, artifact_id = parts

    # Find latest version via search API
    _rate_limit()
    search_url = f"{MAVEN_SEARCH_API}?q=g:{group_id}+AND+a:{artifact_id}&rows=1&wt=json"
    try:
        resp = httpx.get(search_url, timeout=REQUEST_TIMEOUT, follow_redirects=True)
        resp.raise_for_status()
        search_data = resp.json()
        docs = search_data.get("response", {}).get("docs", [])
        if not docs:
            return PackageInfo(name=coordinate, ecosystem="maven")
        latest_version = docs[0].get("latestVersion", docs[0].get("v", ""))
    except (httpx.HTTPError, json.JSONDecodeError):
        return PackageInfo(name=coordinate, ecosystem="maven")

    # Fetch POM to get dependencies
    group_path = _groupid_to_path(group_id)
    pom_url = f"{MAVEN_REPO_BASE}/{group_path}/{artifact_id}/{latest_version}/{artifact_id}-{latest_version}.pom"

    _rate_limit()
    deps = []
    try:
        resp = httpx.get(pom_url, timeout=REQUEST_TIMEOUT, follow_redirects=True)
        resp.raise_for_status()
        deps = _parse_pom_dependencies(resp.text)
    except httpx.HTTPError:
        pass

    # Source JAR URL
    source_url = f"{MAVEN_REPO_BASE}/{group_path}/{artifact_id}/{latest_version}/{artifact_id}-{latest_version}-sources.jar"

    pkg = PackageInfo(
        name=coordinate,
        ecosystem="maven",
        dependencies=deps,
        source_url=source_url,
    )

    # Cache as JSON
    cache_path.write_text(json.dumps({
        "name": pkg.name,
        "ecosystem": pkg.ecosystem,
        "dependencies": pkg.dependencies,
        "source_url": pkg.source_url,
    }))

    return pkg


def _parse_pom_dependencies(pom_xml: str) -> list[str]:
    """Extract dependency coordinates from a POM XML string."""
    deps = []
    try:
        # Remove XML namespace for easier parsing
        pom_xml = re.sub(r'\sxmlns="[^"]+"', '', pom_xml, count=1)
        root = ET.fromstring(pom_xml)

        for dep in root.findall(".//dependencies/dependency"):
            group = dep.findtext("groupId", "")
            artifact = dep.findtext("artifactId", "")
            scope = dep.findtext("scope", "compile")

            # Only include compile and runtime dependencies
            if scope in ("compile", "runtime", "") and group and artifact:
                # Skip test dependencies
                if scope == "test":
                    continue
                deps.append(f"{group}:{artifact}")
    except ET.ParseError:
        pass

    return sorted(set(deps))


def fetch_top_maven_packages(limit: int = 100) -> list[str]:
    """Return curated list of popular Maven artifacts."""
    from depnav.maven_top_packages import TOP_MAVEN_PACKAGES
    return TOP_MAVEN_PACKAGES[:limit]
