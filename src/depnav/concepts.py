"""Cross-ecosystem concept analysis — identifies shared names across ecosystems
and builds concept clusters from colocated names for LLM analysis.

Supports two report formats:
  - **scan-top** reports (``packages[].exported_names[]``): names a package *exports*.
  - **usage-sample** reports (``shared_names[]``): names *imported from* multiple
    packages in real-world GitHub files, with co-import context.
"""

from __future__ import annotations

import json
from collections import defaultdict
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path

from depnav.models import ConceptCluster, CrossEcosystemName


# ---------------------------------------------------------------------------
# Report type detection and normalisation
# ---------------------------------------------------------------------------

def _detect_report_type(report: dict) -> str:
    """Return ``"scan-top"`` or ``"usage-sample"`` based on report structure."""
    if "shared_names" in report:
        return "usage-sample"
    if "packages" in report:
        return "scan-top"
    # Fallback: look at metadata hints
    meta = report.get("metadata", {})
    if "files_analyzed" in meta or "packages_sampled" in meta:
        return "usage-sample"
    return "scan-top"


def _extract_scan_top(
    report: dict,
) -> tuple[str, dict[str, dict], dict[str, set[str]]]:
    """Extract ecosystem name-map and package-context from a scan-top report.

    Returns:
        (ecosystem, name_map, package_exports)
        name_map:  {name: {"packages": [...], "kinds": [...]}}
        package_exports:  {eco:pkg -> set of co-exported names}
    """
    eco = report.get("metadata", {}).get("ecosystem", "unknown")
    name_map: dict[str, dict] = defaultdict(lambda: {"packages": [], "kinds": set()})
    package_exports: dict[str, set[str]] = {}

    for pkg_data in report.get("packages", []):
        pkg_name = pkg_data.get("name", "")
        pkg_key = f"{eco}:{pkg_name}"
        pkg_export_names: set[str] = set()

        for exp in pkg_data.get("exported_names", []):
            ename = exp.get("name", "")
            ekind = exp.get("kind", "")
            if ename:
                name_map[ename]["packages"].append(pkg_name)
                name_map[ename]["kinds"].add(ekind)
                pkg_export_names.add(ename)

        if pkg_export_names:
            package_exports[pkg_key] = pkg_export_names

    # Deduplicate package lists and convert kind sets
    for info in name_map.values():
        info["packages"] = sorted(set(info["packages"]))
        info["kinds"] = sorted(info["kinds"])

    return eco, dict(name_map), package_exports


def _extract_usage_sample(
    report: dict,
) -> tuple[str, dict[str, dict], dict[str, set[str]]]:
    """Extract ecosystem name-map and package-context from a usage-sample report.

    In usage-sample reports the "names" are imported identifiers and the
    "packages" are the libraries they were imported from.  The co-location
    context comes from ``per_package[pkg].common_co_imports`` — names that
    appear in the same files.

    Returns:
        (ecosystem, name_map, package_context)
        name_map:  {name: {"packages": [...], "kinds": ["import"]}}
        package_context:  {eco:pkg -> set of co-imported names}
    """
    eco = report.get("metadata", {}).get("ecosystem", "unknown")
    name_map: dict[str, dict] = defaultdict(lambda: {"packages": [], "kinds": set()})
    package_context: dict[str, set[str]] = defaultdict(set)

    for shared in report.get("shared_names", []):
        sname = shared.get("name", "")
        if not sname:
            continue
        pkgs = shared.get("packages", [])
        name_map[sname]["packages"].extend(pkgs)
        name_map[sname]["kinds"].add("import")

        # Build co-location context: for each package that provides this name,
        # gather the names that commonly co-occur with it in real files.
        for pkg, pkg_info in shared.get("per_package", {}).items():
            pkg_key = f"{eco}:{pkg}"
            package_context[pkg_key].add(sname)
            for co_name, _count in pkg_info.get("common_co_imports", []):
                # co_name is "SomeName (from some_pkg)" — extract just the name
                bare = co_name.split(" (from ")[0].strip()
                if bare:
                    package_context[pkg_key].add(bare)

    # Also incorporate package_cooccurrence to enrich context
    for co in report.get("package_cooccurrence", []):
        pkg_a = co.get("package_a", "")
        pkg_b = co.get("package_b", "")
        if pkg_a and pkg_b:
            package_context[f"{eco}:{pkg_a}"].add(pkg_b)
            package_context[f"{eco}:{pkg_b}"].add(pkg_a)

    # Deduplicate
    for info in name_map.values():
        info["packages"] = sorted(set(info["packages"]))
        info["kinds"] = sorted(info["kinds"])

    return eco, dict(name_map), dict(package_context)


def build_cross_ecosystem_analysis(reports: list[dict]) -> dict:
    """Analyze name overlaps across multiple ecosystem reports.

    Accepts both scan-top and usage-sample report formats (or a mix).

    Returns:
        Analysis dict with research_data, cross_ecosystem_names, concept_clusters.
    """
    # Step 1: Build per-ecosystem mappings: name -> {packages, kinds}
    # and per-package export/context sets (for co-location analysis)
    ecosystem_names: dict[str, dict[str, dict]] = {}  # {eco: {name: {packages, kinds}}}
    package_exports: dict[str, set[str]] = {}  # {eco:pkg -> set of names}
    total_unique_per_eco: dict[str, int] = {}
    report_types: dict[str, str] = {}

    for report in reports:
        rtype = _detect_report_type(report)
        if rtype == "usage-sample":
            eco, name_map, pkg_ctx = _extract_usage_sample(report)
        else:
            eco, name_map, pkg_ctx = _extract_scan_top(report)

        ecosystem_names[eco] = name_map
        package_exports.update(pkg_ctx)
        total_unique_per_eco[eco] = len(name_map)
        report_types[eco] = rtype

    # Step 2: Find names appearing in 2+ ecosystems
    all_ecosystems = list(ecosystem_names.keys())
    name_to_ecosystems: dict[str, list[str]] = defaultdict(list)

    for eco, names in ecosystem_names.items():
        for name in names:
            name_to_ecosystems[name].append(eco)

    cross_names: dict[str, CrossEcosystemName] = {}
    for name, ecos in name_to_ecosystems.items():
        if len(ecos) >= 2:
            per_eco = {}
            total_pkgs = 0
            for eco in ecos:
                eco_info = ecosystem_names[eco][name]
                per_eco[eco] = {
                    "packages": eco_info["packages"],
                    "kinds": eco_info["kinds"],
                }
                total_pkgs += len(eco_info["packages"])

            cross_names[name] = CrossEcosystemName(
                name=name,
                ecosystems=sorted(ecos),
                total_packages=total_pkgs,
                per_ecosystem=per_eco,
            )

    # Step 3: Build concept clusters for each cross-ecosystem name
    all_clusters: list[ConceptCluster] = []

    for name, xname in cross_names.items():
        clusters = _build_clusters_for_name(name, xname, ecosystem_names, package_exports)
        xname.context_clusters = clusters
        all_clusters.extend(clusters)

        # Concept ambiguity = number of distinct clusters (normalized)
        if clusters:
            xname.concept_ambiguity_score = min(len(clusters) / 3.0, 1.0)
        else:
            xname.concept_ambiguity_score = 0.0

    # Step 4: Compute research data
    total_names_all_eco = len(set().union(*[set(nm.keys()) for nm in ecosystem_names.values()]))
    names_multi_eco = len(cross_names)
    identifier_clash_rate = names_multi_eco / max(total_names_all_eco, 1)

    avg_ambiguity = 0.0
    if cross_names:
        avg_ambiguity = sum(x.concept_ambiguity_score for x in cross_names.values()) / len(cross_names)

    research_data = {
        "names_in_multiple_ecosystems": names_multi_eco,
        "concept_cluster_count": len(all_clusters),
        "total_unique_names_across_ecosystems": total_names_all_eco,
        "unique_names_per_ecosystem": total_unique_per_eco,
        "ecosystems_analyzed": all_ecosystems,
        "report_types": report_types,
        "identifier_clash_rate": round(identifier_clash_rate, 4),
        "avg_concept_ambiguity": round(avg_ambiguity, 4),
        "concept_clash_comparison": (
            f"Of {total_names_all_eco} unique identifiers across "
            f"{len(all_ecosystems)} ecosystems, {names_multi_eco} "
            f"({identifier_clash_rate:.1%}) appear in 2+ ecosystems. "
            f"These cross-ecosystem names have an average concept ambiguity "
            f"score of {avg_ambiguity:.2f} (0=single use, 1=highly ambiguous). "
            f"{len(all_clusters)} concept clusters were identified — "
            f"fill in the 'suggested_concept' fields to compare concept-level "
            f"vs identifier-level clash rates."
        ),
    }

    # Step 5: Serialize
    cross_names_dict = {}
    for name, xname in sorted(cross_names.items(), key=lambda kv: -kv[1].total_packages):
        cross_names_dict[name] = {
            "ecosystems": xname.ecosystems,
            "total_packages": xname.total_packages,
            "per_ecosystem": xname.per_ecosystem,
            "concept_clusters": [asdict(c) for c in xname.context_clusters],
            "concept_ambiguity_score": round(xname.concept_ambiguity_score, 4),
        }

    return {
        "research_data": research_data,
        "cross_ecosystem_names": cross_names_dict,
        "concept_clusters": [asdict(c) for c in all_clusters],
    }


def _build_clusters_for_name(
    name: str,
    xname: CrossEcosystemName,
    ecosystem_names: dict[str, dict[str, dict]],
    package_exports: dict[str, set[str]],
) -> list[ConceptCluster]:
    """Build concept clusters for a cross-ecosystem name.

    For each package exporting the name, collect all co-exported names.
    Then group packages by similarity of their co-exported name sets
    to form distinct concept clusters.
    """
    # Collect per-package context (colocated names) across all ecosystems
    pkg_contexts: list[tuple[str, str, set[str]]] = []  # (eco, pkg, colocated_names)

    for eco, eco_info in xname.per_ecosystem.items():
        for pkg in eco_info["packages"]:
            pkg_key = f"{eco}:{pkg}"
            exports = package_exports.get(pkg_key, set())
            colocated = exports - {name}
            if colocated:
                pkg_contexts.append((eco, pkg, colocated))

    if not pkg_contexts:
        return []

    # Greedy clustering: group packages whose colocated sets overlap significantly
    clusters: list[ConceptCluster] = []
    used = [False] * len(pkg_contexts)

    for i, (eco_i, pkg_i, ctx_i) in enumerate(pkg_contexts):
        if used[i]:
            continue
        used[i] = True

        cluster_pkgs = [pkg_i]
        cluster_ecos = {eco_i}
        cluster_names = set(ctx_i)
        shared_names = set(ctx_i)

        for j in range(i + 1, len(pkg_contexts)):
            if used[j]:
                continue
            eco_j, pkg_j, ctx_j = pkg_contexts[j]
            overlap = shared_names & ctx_j
            # Require at least 2 shared colocated names or 20% overlap
            min_size = min(len(shared_names), len(ctx_j))
            if len(overlap) >= 2 or (min_size > 0 and len(overlap) / min_size >= 0.2):
                used[j] = True
                cluster_pkgs.append(pkg_j)
                cluster_ecos.add(eco_j)
                cluster_names |= ctx_j
                shared_names = shared_names & ctx_j if shared_names & ctx_j else overlap

        # Keep only the most representative colocated names (top 15 by frequency)
        colocated_sorted = _rank_colocated(
            cluster_names, cluster_pkgs, xname.per_ecosystem, package_exports
        )

        clusters.append(ConceptCluster(
            anchor_name=name,
            colocated_names=colocated_sorted[:15],
            packages=cluster_pkgs,
            ecosystems=sorted(cluster_ecos),
            suggested_concept="",
        ))

    return clusters


def _rank_colocated(
    names: set[str],
    cluster_pkgs: list[str],
    per_ecosystem: dict,
    package_exports: dict[str, set[str]],
) -> list[str]:
    """Rank colocated names by how often they appear alongside the cluster packages."""
    name_freq: dict[str, int] = defaultdict(int)

    for eco, eco_info in per_ecosystem.items():
        for pkg in eco_info["packages"]:
            if pkg in cluster_pkgs:
                pkg_key = f"{eco}:{pkg}"
                pkg_exports = package_exports.get(pkg_key, set())
                for n in names:
                    if n in pkg_exports:
                        name_freq[n] += 1

    return sorted(names, key=lambda n: -name_freq.get(n, 0))


def generate_concept_report(
    analysis: dict, report_path: Path, summary_path: Path
) -> None:
    """Write cross-ecosystem analysis as JSON report and text summary.

    Args:
        analysis: Dict returned by build_cross_ecosystem_analysis
        report_path: Path for the JSON report
        summary_path: Path for the human-readable text summary
    """
    # Write JSON report
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(json.dumps(analysis, indent=2))

    # Write text summary
    lines = _build_text_summary(analysis)
    summary_path.parent.mkdir(parents=True, exist_ok=True)
    summary_path.write_text("\n".join(lines))


def _build_text_summary(analysis: dict) -> list[str]:
    """Build a human-readable text summary for LLM consumption."""
    rd = analysis.get("research_data", {})
    cross_names = analysis.get("cross_ecosystem_names", {})
    clusters = analysis.get("concept_clusters", [])

    lines = []
    lines.append("# Cross-Ecosystem Concept Analysis Report")
    lines.append(f"Generated: {datetime.now(timezone.utc).isoformat()}")
    lines.append("")

    # Overview
    lines.append("## Overview")
    lines.append("")
    ecosystems = rd.get("ecosystems_analyzed", [])
    lines.append(f"Ecosystems analyzed: {', '.join(ecosystems)}")
    per_eco = rd.get("unique_names_per_ecosystem", {})
    rtypes = rd.get("report_types", {})
    for eco, count in per_eco.items():
        rtype = rtypes.get(eco, "scan-top")
        label = "unique imported names" if rtype == "usage-sample" else "unique exported names"
        lines.append(f"  - {eco}: {count} {label} (from {rtype} report)")
    lines.append(f"Total unique names across all ecosystems: {rd.get('total_unique_names_across_ecosystems', 0)}")
    lines.append(f"Names appearing in 2+ ecosystems: {rd.get('names_in_multiple_ecosystems', 0)}")
    lines.append(f"Identifier cross-ecosystem clash rate: {rd.get('identifier_clash_rate', 0):.1%}")
    lines.append(f"Average concept ambiguity score: {rd.get('avg_concept_ambiguity', 0):.2f}")
    lines.append(f"Concept clusters identified: {rd.get('concept_cluster_count', 0)}")
    lines.append("")

    # Research question
    lines.append("## Research Question")
    lines.append("")
    lines.append(rd.get("concept_clash_comparison", ""))
    lines.append("")
    lines.append("INSTRUCTIONS FOR LLM: Review the concept clusters below. For each cluster,")
    lines.append("fill in the 'suggested_concept' field with a short concept tag (e.g.,")
    lines.append("'#mathematics', '#networking', '#ui-layout'). Then analyze whether names")
    lines.append("that share the SAME concept have fewer clashes than names that span")
    lines.append("DIFFERENT concepts.")
    lines.append("")

    # Top cross-ecosystem names by ambiguity
    lines.append("## Top Cross-Ecosystem Names (by ambiguity score)")
    lines.append("")
    sorted_names = sorted(cross_names.items(), key=lambda kv: -kv[1].get("concept_ambiguity_score", 0))
    for i, (name, info) in enumerate(sorted_names[:50], 1):
        ecos = ", ".join(info.get("ecosystems", []))
        score = info.get("concept_ambiguity_score", 0)
        total = info.get("total_packages", 0)
        lines.append(f"{i:3d}. {name}")
        lines.append(f"     Ecosystems: {ecos}")
        lines.append(f"     Total packages: {total}, Ambiguity score: {score:.2f}")
        per_eco_info = info.get("per_ecosystem", {})
        for eco, eco_data in per_eco_info.items():
            pkgs = eco_data.get("packages", [])
            kinds = eco_data.get("kinds", [])
            lines.append(f"     {eco}: {', '.join(pkgs[:5])}{'...' if len(pkgs) > 5 else ''} ({', '.join(kinds)})")
        lines.append("")

    # Concept clusters
    lines.append("## Concept Clusters")
    lines.append("")
    lines.append("Each cluster groups packages that export the same anchor name AND share")
    lines.append("colocated names — suggesting they use the anchor name in a similar context.")
    lines.append("")

    for i, cluster in enumerate(clusters, 1):
        anchor = cluster.get("anchor_name", "?")
        colocated = cluster.get("colocated_names", [])
        pkgs = cluster.get("packages", [])
        ecos = cluster.get("ecosystems", [])
        concept = cluster.get("suggested_concept", "")

        lines.append(f"### Cluster {i}: '{anchor}' in [{', '.join(ecos)}]")
        lines.append(f"   Packages: {', '.join(pkgs)}")
        lines.append(f"   Colocated names: {', '.join(colocated[:10])}")
        if len(colocated) > 10:
            lines.append(f"   ... and {len(colocated) - 10} more")
        lines.append(f"   suggested_concept: \"{concept}\"")
        lines.append("")

    return lines
