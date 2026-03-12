"""Java and Kotlin export extraction using regex patterns on source files."""

from __future__ import annotations

import re
from pathlib import Path

from depnav.models import ExportedName

# Java public API patterns
_JAVA_PATTERNS = {
    "public_class": re.compile(
        r"(?:^|\n)\s*public\s+(?:abstract\s+|final\s+|static\s+)*class\s+(\w+)", re.MULTILINE
    ),
    "public_interface": re.compile(
        r"(?:^|\n)\s*public\s+interface\s+(\w+)", re.MULTILINE
    ),
    "public_enum": re.compile(
        r"(?:^|\n)\s*public\s+enum\s+(\w+)", re.MULTILINE
    ),
    "public_annotation": re.compile(
        r"(?:^|\n)\s*public\s+@interface\s+(\w+)", re.MULTILINE
    ),
    "public_record": re.compile(
        r"(?:^|\n)\s*public\s+record\s+(\w+)", re.MULTILINE
    ),
    # Top-level public static fields (constants)
    "public_constant": re.compile(
        r"(?:^|\n)\s*public\s+static\s+final\s+\w[\w<>\[\],\s]*\s+([A-Z][A-Z0-9_]+)\s*=", re.MULTILINE
    ),
}

_JAVA_KIND_MAP = {
    "public_class": "class",
    "public_interface": "interface",
    "public_enum": "enum",
    "public_annotation": "type",
    "public_record": "class",
    "public_constant": "constant",
}

# Kotlin top-level declaration patterns
# In Kotlin, top-level declarations are public by default unless marked private/internal.
#
# Type declarations (class, object, interface, enum, annotation, typealias)
# are matched at any indentation since nested types are part of the API.
#
# Functions and vals are restricted to top-level (non-indented) to exclude
# member functions and properties inside class bodies.
_KOTLIN_TYPE_PATTERNS = {
    "class": re.compile(
        r"(?:^|\n)(?!.*(?:private|internal|protected)\s)(?:public\s+)?(?:data\s+|sealed\s+|abstract\s+|open\s+|value\s+|inline\s+)*class\s+(\w+)",
        re.MULTILINE,
    ),
    "object": re.compile(
        r"(?:^|\n)(?!.*(?:private|internal)\s)(?:public\s+)?object\s+(\w+)", re.MULTILINE
    ),
    "interface": re.compile(
        r"(?:^|\n)(?!.*(?:private|internal)\s)(?:public\s+)?(?:fun\s+|sealed\s+)?interface\s+(\w+)",
        re.MULTILINE,
    ),
    "typealias": re.compile(
        r"(?:^|\n)(?!.*(?:private|internal)\s)(?:public\s+)?typealias\s+(\w+)", re.MULTILINE
    ),
    "enum_class": re.compile(
        r"(?:^|\n)(?!.*(?:private|internal)\s)(?:public\s+)?enum\s+class\s+(\w+)", re.MULTILINE
    ),
    "annotation": re.compile(
        r"(?:^|\n)(?!.*(?:private|internal)\s)(?:public\s+)?annotation\s+class\s+(\w+)", re.MULTILINE
    ),
}

# Functions and vals: only match top-level (non-indented) declarations.
_KOTLIN_VALUE_PATTERNS = {
    "fun": re.compile(
        r"^(?!.*(?:private|internal)\s)(?:public\s+)?(?:suspend\s+|inline\s+|infix\s+|operator\s+|tailrec\s+)*fun\s+(?:<[^>]+>\s+)?(\w+)",
        re.MULTILINE,
    ),
    "val": re.compile(
        r"^(?!.*(?:private|internal)\s)(?:public\s+)?(?:const\s+)?val\s+(\w+)", re.MULTILINE
    ),
}

_KOTLIN_PATTERNS = {**_KOTLIN_TYPE_PATTERNS, **_KOTLIN_VALUE_PATTERNS}

_KOTLIN_KIND_MAP = {
    "class": "class",
    "object": "class",
    "interface": "interface",
    "fun": "function",
    "val": "variable",
    "typealias": "type",
    "enum_class": "enum",
    "annotation": "type",
}


def extract_java_exports(source_dir: Path, package_name: str) -> list[ExportedName]:
    """Extract exported names from Java and Kotlin source files."""
    exports: list[ExportedName] = []
    seen: set[str] = set()

    # Scan Java files
    for java_file in sorted(source_dir.rglob("*.java")):
        rel = str(java_file.relative_to(source_dir))
        if _should_skip(rel):
            continue

        try:
            content = java_file.read_text(errors="replace")
        except OSError:
            continue

        for pattern_name, regex in _JAVA_PATTERNS.items():
            for match in regex.finditer(content):
                name = match.group(1)
                if name not in seen and _is_valid_java_name(name):
                    seen.add(name)
                    exports.append(ExportedName(
                        name=name,
                        kind=_JAVA_KIND_MAP[pattern_name],
                        package=package_name,
                        module_path=rel,
                    ))

    # Scan Kotlin files
    for kt_file in sorted(source_dir.rglob("*.kt")):
        rel = str(kt_file.relative_to(source_dir))
        if _should_skip(rel):
            continue

        try:
            content = kt_file.read_text(errors="replace")
        except OSError:
            continue

        for pattern_name, regex in _KOTLIN_PATTERNS.items():
            for match in regex.finditer(content):
                name = match.group(1)
                if name not in seen and _is_valid_kotlin_name(name):
                    seen.add(name)
                    exports.append(ExportedName(
                        name=name,
                        kind=_KOTLIN_KIND_MAP[pattern_name],
                        package=package_name,
                        module_path=rel,
                    ))

    return exports


def _should_skip(rel_path: str) -> bool:
    """Skip test, example, and generated files."""
    lower = rel_path.lower()
    return any(skip in lower for skip in (
        "test/", "tests/", "test.", "androidtest",
        "example", "sample", "demo",
        "generated", "build/",
    ))


def _is_valid_java_name(name: str) -> bool:
    if not name or len(name) <= 1:
        return False
    trivial = {"Object", "String", "Exception", "Throwable", "Serializable", "Cloneable"}
    return name not in trivial and not name.startswith("_")


def _is_valid_kotlin_name(name: str) -> bool:
    if not name or len(name) <= 1:
        return False
    trivial = {"Any", "Unit", "Nothing", "Companion", "Default"}
    return name not in trivial and not name.startswith("_")
