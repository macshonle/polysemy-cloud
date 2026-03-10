"""Node.js/TypeScript export extraction using regex patterns."""

from __future__ import annotations

import json
import re
from pathlib import Path

from depnav.models import ExportedName

# Regex patterns for export detection
_PATTERNS = {
    # CommonJS: exports.name = ...
    "cjs_named": re.compile(r"(?:^|\n)\s*exports\.(\w+)\s*=", re.MULTILINE),
    # CommonJS: module.exports = { name1, name2, ... }
    "cjs_object": re.compile(r"module\.exports\s*=\s*\{([^}]+)\}", re.MULTILINE),
    # CommonJS: module.exports = class/function Name
    "cjs_default": re.compile(
        r"module\.exports\s*=\s*(?:class|function)\s+(\w+)", re.MULTILINE
    ),
    # CommonJS: module.exports = Name (reference to defined identifier)
    "cjs_ref": re.compile(r"module\.exports\s*=\s*(\w+)\s*;?\s*$", re.MULTILINE),
    # ES module: export function/class/const/let/var/type/interface/enum Name
    "esm_named": re.compile(
        r"(?:^|\n)\s*export\s+(?:async\s+)?(?:function\*?\s+|class\s+|const\s+|let\s+|var\s+|type\s+|interface\s+|enum\s+)(\w+)",
        re.MULTILINE,
    ),
    # ES module: export default class/function Name
    "esm_default": re.compile(
        r"(?:^|\n)\s*export\s+default\s+(?:async\s+)?(?:class|function\*?)\s+(\w+)",
        re.MULTILINE,
    ),
    # ES module: export { name1, name2, ... }
    "esm_list": re.compile(r"export\s*\{([^}]+)\}", re.MULTILINE),
}

# Map keywords to kinds
_KEYWORD_KIND = {
    "function": "function",
    "class": "class",
    "const": "constant",
    "let": "variable",
    "var": "variable",
    "type": "type",
    "interface": "type",
    "enum": "type",
}


def extract_node_exports(source_dir: Path, package_name: str) -> list[ExportedName]:
    """Extract exported names from a Node.js package source directory."""
    pkg_json = _find_package_json(source_dir)
    if not pkg_json:
        return []

    pkg_dir = pkg_json.parent

    # Determine entry points
    entry_points = _get_entry_points(pkg_json)

    # Also scan common export patterns in lib/ and src/ directories
    scan_dirs = [pkg_dir]
    for subdir in ["lib", "src", "dist"]:
        d = pkg_dir / subdir
        if d.is_dir():
            scan_dirs.append(d)

    exports: list[ExportedName] = []
    seen_names: set[str] = set()

    # First, analyze entry points (these are the primary exports)
    for entry in entry_points:
        entry_path = pkg_dir / entry
        if entry_path.exists() and entry_path.is_file():
            rel_path = str(entry_path.relative_to(source_dir))
            for exp in _extract_from_file(entry_path, package_name, rel_path):
                if exp.name not in seen_names:
                    seen_names.add(exp.name)
                    exports.append(exp)

    # Then scan directories for additional exports
    for scan_dir in scan_dirs:
        for ext in ("*.js", "*.mjs", "*.cjs", "*.ts", "*.mts", "*.cts"):
            for js_file in sorted(scan_dir.glob(ext)):
                rel_path = str(js_file.relative_to(source_dir))
                for exp in _extract_from_file(js_file, package_name, rel_path):
                    if exp.name not in seen_names:
                        seen_names.add(exp.name)
                        exports.append(exp)

    return exports


def _find_package_json(source_dir: Path) -> Path | None:
    """Find package.json in an extracted source tree."""
    direct = source_dir / "package.json"
    if direct.exists():
        return direct

    # npm tarballs extract to a package/ subdirectory
    pkg_dir = source_dir / "package" / "package.json"
    if pkg_dir.exists():
        return pkg_dir

    # Search one level deep
    for child in source_dir.iterdir():
        if child.is_dir():
            candidate = child / "package.json"
            if candidate.exists():
                return candidate

    return None


def _get_entry_points(pkg_json: Path) -> list[str]:
    """Determine entry point files from package.json."""
    try:
        data = json.loads(pkg_json.read_text())
    except (json.JSONDecodeError, OSError):
        return ["index.js"]

    entry_points = []

    # Check 'exports' field (modern Node)
    exports = data.get("exports")
    if isinstance(exports, str):
        entry_points.append(exports.lstrip("./"))
    elif isinstance(exports, dict):
        for key, value in exports.items():
            if isinstance(value, str):
                entry_points.append(value.lstrip("./"))
            elif isinstance(value, dict):
                for v in value.values():
                    if isinstance(v, str):
                        entry_points.append(v.lstrip("./"))
                        break

    # Check 'main' field
    main = data.get("main")
    if main:
        entry_points.append(main)

    # Check 'module' field (ESM entry)
    module = data.get("module")
    if module:
        entry_points.append(module)

    # Check 'types' / 'typings' for TypeScript declarations
    for key in ("types", "typings"):
        types = data.get(key)
        if types:
            entry_points.append(types)

    if not entry_points:
        entry_points = ["index.js"]

    return entry_points


def _extract_from_file(
    js_file: Path, package_name: str, rel_path: str
) -> list[ExportedName]:
    """Extract exported names from a single JS/TS file."""
    try:
        content = js_file.read_text(errors="replace")
    except OSError:
        return []

    exports: list[ExportedName] = []

    # CommonJS named exports: exports.X = ...
    for match in _PATTERNS["cjs_named"].finditer(content):
        name = match.group(1)
        if _is_valid_name(name):
            exports.append(ExportedName(name=name, kind="variable", package=package_name, module_path=rel_path))

    # CommonJS object exports: module.exports = { X, Y, Z }
    for match in _PATTERNS["cjs_object"].finditer(content):
        body = match.group(1)
        for item in body.split(","):
            item = item.strip()
            # Handle "name: value" and plain "name"
            name = item.split(":")[0].strip().split("(")[0].strip()
            if _is_valid_name(name):
                exports.append(ExportedName(name=name, kind="variable", package=package_name, module_path=rel_path))

    # CommonJS default: module.exports = class/function Name
    for match in _PATTERNS["cjs_default"].finditer(content):
        name = match.group(1)
        if _is_valid_name(name):
            kind = "class" if "class" in match.group(0) else "function"
            exports.append(ExportedName(name=name, kind=kind, package=package_name, module_path=rel_path))

    # ES module named exports
    for match in _PATTERNS["esm_named"].finditer(content):
        name = match.group(1)
        if _is_valid_name(name):
            # Determine kind from keyword
            text = match.group(0).strip()
            kind = "variable"
            for kw, k in _KEYWORD_KIND.items():
                if kw in text:
                    kind = k
                    break
            exports.append(ExportedName(name=name, kind=kind, package=package_name, module_path=rel_path))

    # ES module default exports
    for match in _PATTERNS["esm_default"].finditer(content):
        name = match.group(1)
        if _is_valid_name(name):
            kind = "class" if "class" in match.group(0) else "function"
            exports.append(ExportedName(name=name, kind=kind, package=package_name, module_path=rel_path))

    # ES module export lists: export { X, Y, Z }
    for match in _PATTERNS["esm_list"].finditer(content):
        body = match.group(1)
        for item in body.split(","):
            item = item.strip()
            # Handle "name as alias" — use the alias
            parts = re.split(r"\s+as\s+", item)
            name = parts[-1].strip()
            if _is_valid_name(name):
                exports.append(ExportedName(name=name, kind="variable", package=package_name, module_path=rel_path))

    # Also check .d.ts patterns for TypeScript declarations
    if js_file.suffix in (".ts", ".mts", ".cts") or js_file.name.endswith(".d.ts"):
        exports.extend(_extract_ts_declarations(content, package_name, rel_path))

    return exports


def _extract_ts_declarations(
    content: str, package_name: str, rel_path: str
) -> list[ExportedName]:
    """Extract additional TypeScript-specific declarations."""
    exports = []
    # declare export patterns
    for match in re.finditer(
        r"(?:export\s+)?declare\s+(?:function|class|const|type|interface|enum|namespace)\s+(\w+)",
        content,
    ):
        name = match.group(1)
        if _is_valid_name(name):
            text = match.group(0)
            kind = "variable"
            for kw, k in _KEYWORD_KIND.items():
                if kw in text:
                    kind = k
                    break
            exports.append(ExportedName(name=name, kind=kind, package=package_name, module_path=rel_path))
    return exports


def _is_valid_name(name: str) -> bool:
    """Check if a name is a valid, non-trivial export name."""
    if not name or not name[0].isalpha():
        return False
    # Filter out common noise
    trivial = {"default", "exports", "module", "require", "__esModule", "undefined", "null", "true", "false"}
    return name not in trivial and len(name) > 1
