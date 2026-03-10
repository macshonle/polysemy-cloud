"""Unified input resolution: package name, GitHub URL, or local path."""

from __future__ import annotations

import json
import re
import subprocess
import tempfile
from pathlib import Path

from depnav.models import PackageInfo
from depnav.registry import fetch_npm_package, fetch_pypi_package
from depnav.registry_cocoapods import fetch_cocoapods_package
from depnav.registry_maven import fetch_maven_package


def resolve_input(target: str, ecosystem: str | None = None) -> tuple[PackageInfo, Path | None]:
    """Resolve a target (package name, GitHub URL, or local path) to PackageInfo + source path.

    Returns:
        (package_info, source_path) where source_path is None for registry-only resolution.
    """
    if _is_github_url(target):
        return _resolve_github(target, ecosystem)
    elif _is_local_path(target):
        return _resolve_local(Path(target), ecosystem)
    else:
        return _resolve_package_name(target, ecosystem)


def _is_github_url(target: str) -> bool:
    return bool(re.match(r"https?://github\.com/", target))


def _is_local_path(target: str) -> bool:
    p = Path(target)
    return p.exists() and p.is_dir()


def _resolve_package_name(name: str, ecosystem: str | None) -> tuple[PackageInfo, None]:
    if not ecosystem:
        raise ValueError(f"Ecosystem must be specified for package name '{name}' (use --ecosystem pypi|npm|cocoapods|maven)")
    if ecosystem == "pypi":
        return fetch_pypi_package(name), None
    elif ecosystem == "npm":
        return fetch_npm_package(name), None
    elif ecosystem == "cocoapods":
        return fetch_cocoapods_package(name), None
    elif ecosystem == "maven":
        return fetch_maven_package(name), None
    else:
        raise ValueError(f"Unknown ecosystem: {ecosystem}")


def _resolve_github(url: str, ecosystem: str | None) -> tuple[PackageInfo, Path]:
    """Clone a GitHub repo and detect its ecosystem."""
    clone_dir = Path(tempfile.mkdtemp(prefix="depnav_"))
    subprocess.run(
        ["git", "clone", "--depth=1", "--quiet", url, str(clone_dir)],
        check=True,
        capture_output=True,
    )
    return _resolve_local(clone_dir, ecosystem)


def _resolve_local(path: Path, ecosystem: str | None) -> tuple[PackageInfo, Path]:
    """Detect ecosystem and parse dependencies from a local directory."""
    detected = ecosystem or _detect_ecosystem(path)
    if not detected:
        raise ValueError(f"Cannot detect ecosystem for {path}. Use --ecosystem to specify.")

    name = path.name
    if detected == "pypi":
        deps = _parse_python_deps(path)
        return PackageInfo(name=name, ecosystem="pypi", dependencies=deps), path
    elif detected == "npm":
        deps = _parse_node_deps(path)
        return PackageInfo(name=name, ecosystem="npm", dependencies=deps), path
    elif detected == "cocoapods":
        deps = _parse_podfile_deps(path)
        return PackageInfo(name=name, ecosystem="cocoapods", dependencies=deps), path
    elif detected == "maven":
        deps = _parse_gradle_deps(path)
        return PackageInfo(name=name, ecosystem="maven", dependencies=deps), path
    else:
        raise ValueError(f"Unknown ecosystem: {detected}")


def _detect_ecosystem(path: Path) -> str | None:
    """Detect whether a directory is a Python, Node, iOS, or Java/Android project."""
    # Check Python indicators
    py_files = ["pyproject.toml", "setup.py", "setup.cfg", "requirements.txt"]
    for f in py_files:
        if (path / f).exists():
            return "pypi"
    # Check Node indicators
    if (path / "package.json").exists():
        return "npm"
    # Check CocoaPods / iOS indicators
    if (path / "Podfile").exists() or any(path.glob("*.podspec")):
        return "cocoapods"
    # Check Gradle / Maven indicators
    if (path / "build.gradle").exists() or (path / "build.gradle.kts").exists() or (path / "pom.xml").exists():
        return "maven"
    return None


def _parse_python_deps(path: Path) -> list[str]:
    """Extract dependencies from Python project config files."""
    deps: list[str] = []

    # Try pyproject.toml first
    pyproject = path / "pyproject.toml"
    if pyproject.exists():
        deps.extend(_parse_pyproject_toml(pyproject))
        if deps:
            return sorted(set(deps))

    # Try setup.cfg
    setup_cfg = path / "setup.cfg"
    if setup_cfg.exists():
        deps.extend(_parse_setup_cfg(setup_cfg))
        if deps:
            return sorted(set(deps))

    # Try requirements.txt
    req_txt = path / "requirements.txt"
    if req_txt.exists():
        deps.extend(_parse_requirements_txt(req_txt))

    return sorted(set(deps))


def _normalize_dep_name(name: str) -> str:
    """Normalize a Python dependency name."""
    return re.sub(r"[-._]+", "_", name.strip().lower())


def _parse_pyproject_toml(path: Path) -> list[str]:
    """Parse dependencies from pyproject.toml (simple TOML parsing)."""
    text = path.read_text()
    deps = []
    in_deps = False
    for line in text.splitlines():
        stripped = line.strip()
        if stripped == "dependencies = [":
            in_deps = True
            continue
        if in_deps:
            if stripped == "]":
                break
            # Extract quoted string
            match = re.match(r'["\']([^"\']+)["\']', stripped)
            if match:
                dep = match.group(1)
                name_match = re.match(r"^([A-Za-z0-9]([A-Za-z0-9._-]*[A-Za-z0-9])?)", dep)
                if name_match:
                    deps.append(_normalize_dep_name(name_match.group(1)))
    return deps


def _parse_setup_cfg(path: Path) -> list[str]:
    """Parse install_requires from setup.cfg."""
    text = path.read_text()
    deps = []
    in_install_requires = False
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("install_requires"):
            in_install_requires = True
            continue
        if in_install_requires:
            if stripped and not stripped[0].isspace() and not line[0].isspace():
                if "=" in stripped:
                    break
            name_match = re.match(r"^([A-Za-z0-9]([A-Za-z0-9._-]*[A-Za-z0-9])?)", stripped)
            if name_match:
                deps.append(_normalize_dep_name(name_match.group(1)))
    return deps


def _parse_requirements_txt(path: Path) -> list[str]:
    """Parse dependencies from requirements.txt."""
    deps = []
    for line in path.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or line.startswith("-"):
            continue
        name_match = re.match(r"^([A-Za-z0-9]([A-Za-z0-9._-]*[A-Za-z0-9])?)", line)
        if name_match:
            deps.append(_normalize_dep_name(name_match.group(1)))
    return deps


def _parse_node_deps(path: Path) -> list[str]:
    """Extract dependencies from package.json."""
    pkg_json = path / "package.json"
    if not pkg_json.exists():
        return []
    data = json.loads(pkg_json.read_text())
    raw_deps = data.get("dependencies", {})
    return sorted(raw_deps.keys())


def _parse_podfile_deps(path: Path) -> list[str]:
    """Extract pod dependencies from Podfile."""
    podfile = path / "Podfile"
    if not podfile.exists():
        return []
    deps = []
    for line in podfile.read_text().splitlines():
        # Match: pod 'PodName' or pod "PodName"
        match = re.match(r"\s*pod\s+['\"]([^'\"]+)['\"]", line)
        if match:
            deps.append(match.group(1).split("/")[0])  # strip subspecs
    return sorted(set(deps))


def _parse_gradle_deps(path: Path) -> list[str]:
    """Extract dependencies from build.gradle or build.gradle.kts."""
    deps = []
    for gradle_file in ["build.gradle", "build.gradle.kts"]:
        gf = path / gradle_file
        if not gf.exists():
            continue
        text = gf.read_text()
        # Match: implementation 'group:artifact:version' or implementation("group:artifact:version")
        for match in re.finditer(
            r"(?:implementation|api|compile)\s*[\(]?\s*['\"]([^'\"]+)['\"]",
            text,
        ):
            coord = match.group(1)
            parts = coord.split(":")
            if len(parts) >= 2:
                deps.append(f"{parts[0]}:{parts[1]}")
    return sorted(set(deps))
