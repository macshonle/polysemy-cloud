"""Swift and Objective-C export extraction using regex patterns."""

from __future__ import annotations

import re
from pathlib import Path

from depnav.models import ExportedName

# Swift public API patterns
#
# Type declarations (class, struct, enum, protocol, actor, typealias) are
# matched at any indentation since nested public types are still part of
# the public API surface.
#
# Funcs and vars are restricted to top-level (non-indented) declarations
# to exclude instance methods and stored properties inside type bodies.
# In Swift source files, top-level declarations start at column 0.
_SWIFT_TYPE_PATTERNS = {
    "public_class": re.compile(
        r"(?:^|\n)\s*(?:public|open)\s+(?:final\s+)?class\s+(\w+)", re.MULTILINE
    ),
    "public_struct": re.compile(
        r"(?:^|\n)\s*public\s+struct\s+(\w+)", re.MULTILINE
    ),
    "public_enum": re.compile(
        r"(?:^|\n)\s*public\s+enum\s+(\w+)", re.MULTILINE
    ),
    "public_protocol": re.compile(
        r"(?:^|\n)\s*public\s+protocol\s+(\w+)", re.MULTILINE
    ),
    "public_typealias": re.compile(
        r"(?:^|\n)\s*public\s+typealias\s+(\w+)", re.MULTILINE
    ),
    "public_actor": re.compile(
        r"(?:^|\n)\s*public\s+actor\s+(\w+)", re.MULTILINE
    ),
}

# Funcs and vars: only match top-level (non-indented) declarations to
# exclude instance methods and properties inside type bodies.
_SWIFT_VALUE_PATTERNS = {
    "public_func": re.compile(
        r"^(?:public|open)\s+(?:static\s+|class\s+)?func\s+(\w+)", re.MULTILINE
    ),
    "public_var": re.compile(
        r"^public\s+(?:static\s+)?(?:var|let)\s+(\w+)", re.MULTILINE
    ),
}

_SWIFT_PATTERNS = {**_SWIFT_TYPE_PATTERNS, **_SWIFT_VALUE_PATTERNS}

_SWIFT_KIND_MAP = {
    "public_class": "class",
    "public_struct": "struct",
    "public_enum": "enum",
    "public_protocol": "protocol",
    "public_func": "function",
    "public_typealias": "type",
    "public_var": "variable",
    "public_actor": "class",
}

# Objective-C patterns (from .h header files)
_OBJC_PATTERNS = {
    "interface": re.compile(
        r"@interface\s+(\w+)", re.MULTILINE
    ),
    "protocol": re.compile(
        r"@protocol\s+(\w+)", re.MULTILINE
    ),
    "typedef_enum": re.compile(
        r"typedef\s+(?:NS_ENUM|NS_OPTIONS)\s*\([^,]+,\s*(\w+)\)", re.MULTILINE
    ),
    "typedef_block": re.compile(
        r"typedef\s+\w+\s*\(\^(\w+)\)", re.MULTILINE
    ),
    "extern_func": re.compile(
        r"(?:FOUNDATION_EXPORT|extern|CF_EXPORT)\s+\w[\w\s\*]*?\b(\w+)\s*\(", re.MULTILINE
    ),
    "extern_const": re.compile(
        r"(?:FOUNDATION_EXPORT|extern)\s+(?:NSString\s*\*\s*const|const\s+\w+)\s+(\w+)", re.MULTILINE
    ),
}


def extract_swift_exports(source_dir: Path, package_name: str) -> list[ExportedName]:
    """Extract exported names from Swift/Objective-C source files."""
    exports: list[ExportedName] = []
    seen: set[str] = set()

    # Find source files
    for pattern in ("**/*.swift", "**/*.h"):
        for src_file in sorted(source_dir.rglob(pattern[3:])) if "**" in pattern else []:
            pass

    # Scan Swift files
    for swift_file in sorted(source_dir.rglob("*.swift")):
        # Skip test files and example files
        rel = str(swift_file.relative_to(source_dir))
        if any(skip in rel.lower() for skip in ("test", "example", "sample", "demo", "spec")):
            continue

        try:
            content = swift_file.read_text(errors="replace")
        except OSError:
            continue

        for pattern_name, regex in _SWIFT_PATTERNS.items():
            for match in regex.finditer(content):
                name = match.group(1)
                if name not in seen and _is_valid_swift_name(name):
                    seen.add(name)
                    exports.append(ExportedName(
                        name=name,
                        kind=_SWIFT_KIND_MAP[pattern_name],
                        package=package_name,
                        module_path=rel,
                    ))

    # Scan Objective-C headers
    for h_file in sorted(source_dir.rglob("*.h")):
        rel = str(h_file.relative_to(source_dir))
        if any(skip in rel.lower() for skip in ("test", "example", "private", "internal")):
            continue

        try:
            content = h_file.read_text(errors="replace")
        except OSError:
            continue

        for pattern_name, regex in _OBJC_PATTERNS.items():
            kind = _objc_kind(pattern_name)
            for match in regex.finditer(content):
                name = match.group(1)
                if name not in seen and _is_valid_objc_name(name):
                    seen.add(name)
                    exports.append(ExportedName(
                        name=name,
                        kind=kind,
                        package=package_name,
                        module_path=rel,
                    ))

    return exports


def _objc_kind(pattern_name: str) -> str:
    return {
        "interface": "class",
        "protocol": "protocol",
        "typedef_enum": "enum",
        "typedef_block": "type",
        "extern_func": "function",
        "extern_const": "constant",
    }.get(pattern_name, "variable")


def _is_valid_swift_name(name: str) -> bool:
    if not name or len(name) <= 1:
        return False
    # Filter Swift noise
    trivial = {"self", "Self", "Type", "Protocol", "super", "init", "deinit"}
    return name not in trivial and not name.startswith("_")


def _is_valid_objc_name(name: str) -> bool:
    if not name or len(name) <= 1:
        return False
    # Filter Obj-C noise
    trivial = {"NSObject", "NSCopying", "NSCoding", "NSSecureCoding"}
    return name not in trivial and not name.startswith("_")
