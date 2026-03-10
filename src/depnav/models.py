"""Shared data structures for depnav."""

from __future__ import annotations

from dataclasses import dataclass, field

# All supported ecosystems
ECOSYSTEMS = ("pypi", "npm", "cocoapods", "maven")


@dataclass
class PackageInfo:
    """Metadata about a package and its direct dependencies."""

    name: str
    ecosystem: str  # "pypi", "npm", "cocoapods", "maven"
    dependencies: list[str] = field(default_factory=list)
    source_url: str | None = None


@dataclass
class ExportedName:
    """A single exported identifier from a package."""

    name: str
    kind: str  # "class", "function", "constant", "type", "variable", "protocol", "interface", "enum", "struct"
    package: str
    module_path: str  # relative file path where defined
    ecosystem: str = ""  # filled during cross-ecosystem analysis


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


@dataclass
class ConceptCluster:
    """A set of names that co-occur within the same packages, forming a semantic group."""

    anchor_name: str  # the cross-ecosystem name this cluster explains
    colocated_names: list[str]  # names found alongside anchor in the same packages
    packages: list[str]  # packages containing this cluster
    ecosystems: list[str]  # which ecosystems these packages come from
    suggested_concept: str = ""  # left empty for LLM to fill


@dataclass
class CrossEcosystemName:
    """A name found in multiple ecosystems — candidate for concept analysis."""

    name: str
    ecosystems: list[str]
    total_packages: int
    per_ecosystem: dict = field(default_factory=dict)
    # per_ecosystem: {ecosystem: {"packages": [...], "kinds": [...]}}
    context_clusters: list[ConceptCluster] = field(default_factory=list)
    concept_ambiguity_score: float = 0.0  # higher = more distinct usages
