"""Name clash detection — ecosystem-wide and per-project."""

from __future__ import annotations

from collections import defaultdict

from depnav.models import ClashReport, CooccurrenceEntry, ExportedName

# Names that are so generic they're expected to clash (noise reduction)
TRIVIAL_NAMES = {
    # Python special names
    "__version__", "__all__", "__author__", "__doc__", "__name__",
    "__file__", "__path__", "__package__", "__loader__", "__spec__",
    "VERSION", "version",
    # Extremely generic
    "main", "run", "start", "stop", "init", "setup", "config",
    "test", "tests", "utils", "helpers", "exceptions",
}


def detect_all_clashes(
    all_exports: dict[str, list[ExportedName]],
    min_frequency: int = 2,
) -> list[ClashReport]:
    """Detect all name clashes across the entire ecosystem.

    Args:
        all_exports: map of package_name -> list of its ExportedName objects
        min_frequency: minimum number of packages exporting the same name to count as a clash

    Returns:
        List of ClashReport sorted by frequency (most-overloaded first)
    """
    # Group by (name, kind) across all packages
    name_to_packages: dict[str, dict[str, set[str]]] = defaultdict(lambda: defaultdict(set))

    for pkg_name, exports in all_exports.items():
        for exp in exports:
            name_to_packages[exp.name][exp.kind].add(pkg_name)

    clashes = []
    for name, kind_map in name_to_packages.items():
        if name in TRIVIAL_NAMES:
            continue

        # Collect all packages that export this name (any kind)
        all_pkgs: set[str] = set()
        for pkgs in kind_map.values():
            all_pkgs.update(pkgs)

        if len(all_pkgs) < min_frequency:
            continue

        # Use the most common kind
        primary_kind = max(kind_map.items(), key=lambda kv: len(kv[1]))[0]

        clashes.append(ClashReport(
            name=name,
            packages=sorted(all_pkgs),
            kind=primary_kind,
            frequency=len(all_pkgs),
        ))

    clashes.sort(key=lambda c: (-c.frequency, c.name))
    return clashes


def detect_project_clashes(
    project_deps: list[str],
    all_exports: dict[str, list[ExportedName]],
) -> list[ClashReport]:
    """Detect name clashes relevant to a specific project's dependency set.

    Only considers clashes among the project's own dependencies.
    """
    subset = {dep: all_exports[dep] for dep in project_deps if dep in all_exports}
    return detect_all_clashes(subset)


def score_clash_potential(
    clashes: list[ClashReport],
    cooccurrence: list[CooccurrenceEntry],
) -> list[ClashReport]:
    """Annotate clashes with co-occurrence data to identify latent polysemy.

    For each clash, computes:
    - actual_cooccurrence_rate: how often the clashing packages appear together
    - avoidance_score: 1 - cooccurrence_rate (high = clash exists but packages rarely co-occur)
    """
    # Build co-occurrence lookup
    cooc_map: dict[tuple[str, str], float] = {}
    for entry in cooccurrence:
        key = tuple(sorted([entry.package_a, entry.package_b]))
        avg_confidence = (entry.confidence_a_to_b + entry.confidence_b_to_a) / 2
        cooc_map[key] = avg_confidence

    for clash in clashes:
        if len(clash.packages) < 2:
            continue

        # Average co-occurrence across all pairs of clashing packages
        total_cooc = 0.0
        n_pairs = 0
        for i, pkg_a in enumerate(clash.packages):
            for pkg_b in clash.packages[i + 1:]:
                key = tuple(sorted([pkg_a, pkg_b]))
                total_cooc += cooc_map.get(key, 0.0)
                n_pairs += 1

        if n_pairs > 0:
            clash.actual_cooccurrence_rate = total_cooc / n_pairs
            clash.avoidance_score = 1.0 - clash.actual_cooccurrence_rate

    return clashes


def build_name_frequency_map(
    all_exports: dict[str, list[ExportedName]],
) -> dict[str, dict]:
    """Build a frequency map of all exported names across the ecosystem.

    Returns dict of name -> {"count": int, "packages": list[str], "kinds": list[str]}
    """
    name_info: dict[str, dict[str, set]] = defaultdict(lambda: {"packages": set(), "kinds": set()})

    for pkg_name, exports in all_exports.items():
        for exp in exports:
            if exp.name in TRIVIAL_NAMES:
                continue
            name_info[exp.name]["packages"].add(pkg_name)
            name_info[exp.name]["kinds"].add(exp.kind)

    result = {}
    for name, info in sorted(name_info.items(), key=lambda kv: -len(kv[1]["packages"])):
        pkgs = sorted(info["packages"])
        if len(pkgs) >= 1:
            result[name] = {
                "count": len(pkgs),
                "packages": pkgs,
                "kinds": sorted(info["kinds"]),
            }

    return result
