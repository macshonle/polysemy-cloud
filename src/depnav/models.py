"""Shared data structures for depnav."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class PackageInfo:
    """Metadata about a package and its direct dependencies."""

    name: str
    ecosystem: str  # "pypi" or "npm"
    dependencies: list[str] = field(default_factory=list)
    source_url: str | None = None


@dataclass
class ExportedName:
    """A single exported identifier from a package."""

    name: str
    kind: str  # "class", "function", "constant", "type", "variable", "default_export"
    package: str
    module_path: str  # relative file path where defined


@dataclass
class ClashReport:
    """A name exported by multiple packages."""

    name: str
    packages: list[str]
    kind: str
    frequency: int
    actual_cooccurrence_rate: float = 0.0
    avoidance_score: float = 0.0


@dataclass
class CooccurrenceEntry:
    """A pair of packages that tend to appear together in dependency lists."""

    package_a: str
    package_b: str
    confidence_a_to_b: float  # P(B | A)
    confidence_b_to_a: float  # P(A | B)
    support: int  # number of projects containing both
