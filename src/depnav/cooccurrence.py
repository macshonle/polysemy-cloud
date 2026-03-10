"""Import co-occurrence analysis — which packages tend to appear together."""

from __future__ import annotations

from collections import Counter, defaultdict
from itertools import combinations

from depnav.models import CooccurrenceEntry


def build_cooccurrence_matrix(
    projects: list[set[str]],
    min_support: int = 2,
    min_confidence: float = 0.1,
) -> list[CooccurrenceEntry]:
    """Compute pairwise co-occurrence statistics across many projects.

    Args:
        projects: list of dependency sets (each set = one project's deps)
        min_support: minimum number of projects containing both packages
        min_confidence: minimum conditional probability threshold

    Returns:
        List of CooccurrenceEntry for significant pairs.
    """
    # Count individual package frequencies
    pkg_count: Counter[str] = Counter()
    for deps in projects:
        for pkg in deps:
            pkg_count[pkg] += 1

    # Count pairwise co-occurrences
    pair_count: Counter[tuple[str, str]] = Counter()
    for deps in projects:
        dep_list = sorted(deps)
        for a, b in combinations(dep_list, 2):
            pair_count[(a, b)] += 1

    # Build entries
    entries = []
    total_projects = len(projects)
    for (a, b), support in pair_count.items():
        if support < min_support:
            continue

        count_a = pkg_count[a]
        count_b = pkg_count[b]

        if count_a == 0 or count_b == 0:
            continue

        conf_a_to_b = support / count_a  # P(B | A)
        conf_b_to_a = support / count_b  # P(A | B)

        if conf_a_to_b < min_confidence and conf_b_to_a < min_confidence:
            continue

        entries.append(CooccurrenceEntry(
            package_a=a,
            package_b=b,
            confidence_a_to_b=round(conf_a_to_b, 4),
            confidence_b_to_a=round(conf_b_to_a, 4),
            support=support,
        ))

    entries.sort(key=lambda e: -e.support)
    return entries


def find_import_implications(
    projects: list[set[str]],
    min_confidence: float = 0.5,
    min_support: int = 3,
) -> list[dict]:
    """Find directional import implications: if you use A, you likely also use B.

    Higher confidence threshold than general co-occurrence. Returns only
    strong implications where P(B|A) > threshold.
    """
    pkg_count: Counter[str] = Counter()
    pair_count: Counter[tuple[str, str]] = Counter()

    for deps in projects:
        for pkg in deps:
            pkg_count[pkg] += 1
        dep_list = sorted(deps)
        for a, b in combinations(dep_list, 2):
            pair_count[(a, b)] += 1

    implications = []
    for (a, b), support in pair_count.items():
        if support < min_support:
            continue

        # A implies B
        conf_a_to_b = support / pkg_count[a]
        if conf_a_to_b >= min_confidence:
            implications.append({
                "if_present": a,
                "then_likely": b,
                "confidence": round(conf_a_to_b, 4),
                "support": support,
            })

        # B implies A
        conf_b_to_a = support / pkg_count[b]
        if conf_b_to_a >= min_confidence:
            implications.append({
                "if_present": b,
                "then_likely": a,
                "confidence": round(conf_b_to_a, 4),
                "support": support,
            })

    implications.sort(key=lambda x: (-x["confidence"], -x["support"]))
    return implications
