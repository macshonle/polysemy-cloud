"""Research synthesis — combines all depnav reports into a unified analysis
document optimized for LLM meta-analysis.

Reads scan-top reports, usage-sample reports, and cross-ecosystem reports,
then produces a single structured document with:
  1. Data overview and methodology comparison
  2. Per-ecosystem collision profiles
  3. Case-insensitive concept merging
  4. Real collision risk scoring (cross-package + co-imported names)
  5. Cross-ecosystem patterns
  6. Concept tagging prompts
"""

from __future__ import annotations

import json
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path


def build_synthesis(report_dir: Path) -> dict:
    """Load all available reports from *report_dir* and build a synthesis.

    Returns a dict with all synthesis data, suitable for serialisation.
    """
    reports = _load_all_reports(report_dir)

    per_eco_usage = {}      # eco -> usage-sample data
    per_eco_scantop = {}    # eco -> scan-top data
    cross_usage = None
    cross_scantop = None

    for path, data in reports:
        name = path.stem
        if name.startswith("usage_sample_"):
            eco = data.get("metadata", {}).get("ecosystem", "unknown")
            per_eco_usage[eco] = data
        elif name.startswith("scan_top_") and name.endswith("_report"):
            eco = data.get("metadata", {}).get("ecosystem", "unknown")
            per_eco_scantop[eco] = data
        elif name == "cross_ecosystem_usage_report":
            cross_usage = data
        elif name == "cross_ecosystem_scantop_report":
            cross_scantop = data

    # Build each section
    overview = _build_overview(per_eco_usage, per_eco_scantop, cross_usage, cross_scantop)
    eco_profiles = _build_ecosystem_profiles(per_eco_usage, per_eco_scantop)
    merged_concepts = _build_case_insensitive_merge(per_eco_usage)
    collision_risk = _build_collision_risk(per_eco_usage)
    cross_patterns = _build_cross_patterns(cross_usage, cross_scantop)
    concept_prompts = _build_concept_prompts(cross_usage, cross_scantop)

    return {
        "generated": datetime.now(timezone.utc).isoformat(),
        "overview": overview,
        "ecosystem_profiles": eco_profiles,
        "case_insensitive_concepts": merged_concepts,
        "collision_risk_ranking": collision_risk,
        "cross_ecosystem_patterns": cross_patterns,
        "concept_tagging": concept_prompts,
    }


def generate_synthesis_document(synthesis: dict, output_path: Path) -> None:
    """Write the synthesis as a structured text document for LLM consumption."""
    lines = _render_text(synthesis)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text("\n".join(lines))


def generate_synthesis_json(synthesis: dict, output_path: Path) -> None:
    """Write the synthesis as a JSON file."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(synthesis, indent=2, default=str))


# ---------------------------------------------------------------------------
# Loading
# ---------------------------------------------------------------------------

def _load_all_reports(report_dir: Path) -> list[tuple[Path, dict]]:
    """Load all .json report files from the directory."""
    results = []
    for p in sorted(report_dir.glob("*.json")):
        try:
            data = json.loads(p.read_text())
            if isinstance(data, dict) and "metadata" in data or "research_data" in data:
                results.append((p, data))
        except (json.JSONDecodeError, OSError):
            continue
    return results


# ---------------------------------------------------------------------------
# Section 1: Overview
# ---------------------------------------------------------------------------

def _build_overview(
    usage: dict[str, dict],
    scantop: dict[str, dict],
    cross_usage: dict | None,
    cross_scantop: dict | None,
) -> dict:
    overview: dict = {
        "ecosystems": sorted(set(list(usage.keys()) + list(scantop.keys()))),
        "data_sources": {},
    }

    for eco in overview["ecosystems"]:
        src: dict = {}
        if eco in usage:
            meta = usage[eco].get("metadata", {})
            src["usage_sample"] = {
                "files_analyzed": meta.get("files_analyzed", 0),
                "unique_repos": meta.get("unique_repos", 0),
                "packages_sampled": meta.get("packages_sampled", 0),
                "shared_names": len(usage[eco].get("shared_names", [])),
            }
        if eco in scantop:
            meta = scantop[eco].get("metadata", {})
            src["scan_top"] = {
                "packages_analyzed": meta.get("packages_analyzed", 0),
                "unique_names": meta.get("total_unique_names", 0),
                "clashing_names": meta.get("total_clashing_names", 0),
            }
        overview["data_sources"][eco] = src

    if cross_usage:
        rd = cross_usage.get("research_data", {})
        overview["cross_ecosystem_usage"] = {
            "names_in_2plus_ecosystems": rd.get("names_in_multiple_ecosystems", 0),
            "clash_rate": rd.get("identifier_clash_rate", 0),
            "concept_clusters": rd.get("concept_cluster_count", 0),
        }
    if cross_scantop:
        rd = cross_scantop.get("research_data", {})
        overview["cross_ecosystem_scantop"] = {
            "names_in_2plus_ecosystems": rd.get("names_in_multiple_ecosystems", 0),
            "clash_rate": rd.get("identifier_clash_rate", 0),
            "concept_clusters": rd.get("concept_cluster_count", 0),
        }

    return overview


# ---------------------------------------------------------------------------
# Section 2: Per-ecosystem profiles
# ---------------------------------------------------------------------------

def _build_ecosystem_profiles(
    usage: dict[str, dict],
    scantop: dict[str, dict],
) -> dict[str, dict]:
    profiles: dict[str, dict] = {}

    for eco in sorted(set(list(usage.keys()) + list(scantop.keys()))):
        profile: dict = {"ecosystem": eco}

        # Usage-sample analysis
        if eco in usage:
            udata = usage[eco]
            shared = udata.get("shared_names", [])
            cooc = udata.get("package_cooccurrence", [])

            # Top shared names
            profile["usage_shared_names_count"] = len(shared)
            profile["usage_top_shared_names"] = [
                {
                    "name": sn["name"],
                    "package_count": sn["package_count"],
                    "packages": sn["packages"][:8],
                }
                for sn in shared[:20]
            ]

            # Top package co-occurrences
            profile["usage_top_cooccurrences"] = [
                {
                    "pair": f"{c['package_a']} + {c['package_b']}",
                    "files": c["files_together"],
                }
                for c in cooc[:15]
            ]

            # Collision characterization: categorize shared names
            profile["collision_character"] = _characterize_collisions(shared, eco)

        # Scan-top analysis
        if eco in scantop:
            sdata = scantop[eco]
            clashes = sdata.get("ecosystem_clashes", [])
            profile["scantop_clashing_names_count"] = len(clashes)
            profile["scantop_top_clashes"] = [
                {
                    "name": c["name"],
                    "kind": c["kind"],
                    "frequency": c["frequency"],
                    "packages": c["packages"][:6],
                }
                for c in clashes[:15]
            ]

        profiles[eco] = profile

    return profiles


def _characterize_collisions(shared_names: list[dict], ecosystem: str) -> dict:
    """Categorize shared names into collision types."""
    categories: dict[str, list[str]] = {
        "generic_nouns": [],       # User, Model, Config, Session, Client
        "design_patterns": [],     # Factory, Builder, Provider, Observer
        "io_networking": [],       # Request, Response, Connection, Client
        "data_types": [],          # Table, Document, Record, Node
        "ui_components": [],       # Button, Image, Text, Form, Modal
        "utilities": [],           # utils, config, logger, parser, version
        "other": [],
    }

    generic_nouns = {"User", "Model", "Config", "Session", "Context", "Message",
                     "Resource", "Application", "Settings", "Task", "Role",
                     "Status", "Query", "Command", "Event", "State", "Service",
                     "Worker", "Manager", "Handler", "Controller"}
    patterns = {"Factory", "Builder", "Provider", "Observer", "Adapter",
                "Decorator", "Proxy", "Singleton", "Strategy", "Visitor",
                "Iterator", "Middleware"}
    io_net = {"Request", "Response", "Connection", "Client", "Server",
              "Socket", "Stream", "Channel", "Transport", "Session",
              "request", "response", "connection", "client", "server"}
    data_types = {"Table", "Document", "Record", "Node", "Tree", "Graph",
                  "Column", "Field", "Schema", "Collection", "Index",
                  "Cursor", "Result", "Row"}
    ui = {"Button", "Image", "Text", "Form", "Modal", "Input", "Select",
          "Link", "Icon", "Table", "View", "Label", "Card", "Menu",
          "Dialog", "Tab", "Badge", "Alert", "Toast"}
    utils = {"utils", "config", "logger", "parser", "version", "app",
             "session", "request", "render", "parse", "connect",
             "colors", "prompt", "store", "base", "core", "helpers"}

    for sn in shared_names:
        name = sn["name"]
        placed = False
        for cat_set, cat_name in [
            (generic_nouns, "generic_nouns"),
            (patterns, "design_patterns"),
            (io_net, "io_networking"),
            (ui, "ui_components"),
            (data_types, "data_types"),
            (utils, "utilities"),
        ]:
            if name in cat_set:
                categories[cat_name].append(name)
                placed = True
                break
        if not placed:
            categories["other"].append(name)

    # Remove empty categories and add counts
    result = {}
    for cat, names in categories.items():
        if names:
            result[cat] = {"count": len(names), "examples": names[:10]}
    return result


# ---------------------------------------------------------------------------
# Section 3: Case-insensitive merge
# ---------------------------------------------------------------------------

def _build_case_insensitive_merge(usage: dict[str, dict]) -> dict:
    """Merge case variants (config/Config/CONFIG) across all ecosystems."""
    # Gather all (name, ecosystem, packages) tuples
    name_eco_pkgs: list[tuple[str, str, list[str]]] = []
    for eco, data in usage.items():
        for sn in data.get("shared_names", []):
            name_eco_pkgs.append((sn["name"], eco, sn["packages"]))

    # Group by lowercase
    groups: dict[str, list[tuple[str, str, list[str]]]] = defaultdict(list)
    for name, eco, pkgs in name_eco_pkgs:
        groups[name.lower()].append((name, eco, pkgs))

    # Find groups with multiple case variants
    merged: list[dict] = []
    for lower, entries in sorted(groups.items(), key=lambda kv: -len(kv[1])):
        variants = sorted(set(e[0] for e in entries))
        if len(variants) <= 1 and len(set(e[1] for e in entries)) <= 1:
            continue  # single variant in single ecosystem, not interesting

        total_pkgs = sum(len(e[2]) for e in entries)
        ecos = sorted(set(e[1] for e in entries))
        per_variant: dict[str, dict] = {}
        for name, eco, pkgs in entries:
            if name not in per_variant:
                per_variant[name] = {"ecosystems": [], "total_packages": 0, "packages": []}
            per_variant[name]["ecosystems"].append(eco)
            per_variant[name]["total_packages"] += len(pkgs)
            per_variant[name]["packages"].extend(pkgs[:5])

        merged.append({
            "concept": lower,
            "variants": variants,
            "variant_count": len(variants),
            "ecosystems": ecos,
            "ecosystem_count": len(ecos),
            "total_packages": total_pkgs,
            "per_variant": per_variant,
        })

    merged.sort(key=lambda x: -x["total_packages"])

    # Summary stats
    multi_variant = [m for m in merged if m["variant_count"] > 1]
    multi_eco = [m for m in merged if m["ecosystem_count"] > 1]

    return {
        "total_concepts": len(merged),
        "concepts_with_case_variants": len(multi_variant),
        "concepts_crossing_ecosystems": len(multi_eco),
        "top_concepts": merged[:40],
        "case_variant_examples": [m for m in multi_variant[:20]],
    }


# ---------------------------------------------------------------------------
# Section 4: Real collision risk scoring
# ---------------------------------------------------------------------------

def _build_collision_risk(usage: dict[str, dict]) -> dict:
    """Score collision risk: names that are both polysemous AND co-imported.

    A name has high collision risk when:
      1. It's imported from multiple packages (polysemous)
      2. Those packages frequently appear together in the same file (co-occurring)

    This means developers actually encounter the ambiguity in real code.
    """
    risk_entries: list[dict] = []

    for eco, data in usage.items():
        # Build a package co-occurrence lookup
        cooc_map: dict[tuple[str, str], int] = {}
        for co in data.get("package_cooccurrence", []):
            a, b = co["package_a"], co["package_b"]
            cooc_map[(a, b)] = co["files_together"]
            cooc_map[(b, a)] = co["files_together"]

        for sn in data.get("shared_names", []):
            name = sn["name"]
            pkgs = sn["packages"]
            if len(pkgs) < 2:
                continue

            # Score: sum of pairwise co-occurrence counts for the packages
            # that provide this name. High score = developers really do
            # import both packages in the same file.
            cooc_score = 0
            cooc_pairs: list[str] = []
            for i in range(len(pkgs)):
                for j in range(i + 1, len(pkgs)):
                    pair_count = cooc_map.get((pkgs[i], pkgs[j]), 0)
                    if pair_count > 0:
                        cooc_score += pair_count
                        cooc_pairs.append(f"{pkgs[i]} + {pkgs[j]} ({pair_count} files)")

            # Compute import weight: total imports across all packages
            import_weight = sum(
                sn.get("per_package", {}).get(pkg, {}).get("import_count", 0)
                for pkg in pkgs
            )

            # Combined risk = polysemy breadth * co-occurrence evidence * import weight
            risk = len(pkgs) * (cooc_score + 1) * (import_weight + 1)

            risk_entries.append({
                "name": name,
                "ecosystem": eco,
                "packages": pkgs,
                "package_count": len(pkgs),
                "cooccurrence_score": cooc_score,
                "cooccurrence_pairs": cooc_pairs[:5],
                "import_weight": import_weight,
                "risk_score": risk,
            })

    risk_entries.sort(key=lambda x: -x["risk_score"])

    return {
        "total_scored": len(risk_entries),
        "high_risk_count": len([r for r in risk_entries if r["cooccurrence_score"] > 0]),
        "top_risks": risk_entries[:50],
    }


# ---------------------------------------------------------------------------
# Section 5: Cross-ecosystem patterns
# ---------------------------------------------------------------------------

def _build_cross_patterns(
    cross_usage: dict | None,
    cross_scantop: dict | None,
) -> dict:
    patterns: dict = {}

    if cross_usage:
        cross_names = cross_usage.get("cross_ecosystem_names", {})

        # Names in 3+ ecosystems (the universal concepts)
        in_3plus = {
            name: info for name, info in cross_names.items()
            if len(info.get("ecosystems", [])) >= 3
        }
        patterns["universal_names_3plus_ecosystems"] = [
            {
                "name": name,
                "ecosystems": info["ecosystems"],
                "total_packages": info["total_packages"],
                "per_ecosystem_packages": {
                    eco: edata.get("packages", [])[:5]
                    for eco, edata in info.get("per_ecosystem", {}).items()
                },
            }
            for name, info in sorted(in_3plus.items(), key=lambda kv: -kv[1]["total_packages"])
        ]

        # Ecosystem pair affinity: which pairs share the most names
        pair_counts: Counter[tuple[str, str]] = Counter()
        for name, info in cross_names.items():
            ecos = sorted(info.get("ecosystems", []))
            for i in range(len(ecos)):
                for j in range(i + 1, len(ecos)):
                    pair_counts[(ecos[i], ecos[j])] += 1

        patterns["ecosystem_pair_affinity"] = [
            {"pair": f"{a} + {b}", "shared_names": count}
            for (a, b), count in pair_counts.most_common()
        ]

        # Naming convention split: lowercase vs TitleCase cross-ecosystem
        lower_cross = [n for n in cross_names if n[0].islower()]
        title_cross = [n for n in cross_names if n[0].isupper()]
        patterns["naming_convention_split"] = {
            "lowercase_cross_ecosystem": len(lower_cross),
            "titlecase_cross_ecosystem": len(title_cross),
            "lowercase_examples": lower_cross[:10],
            "titlecase_examples": title_cross[:10],
        }

    if cross_scantop:
        cross_names_st = cross_scantop.get("cross_ecosystem_names", {})

        # Compare: names that appear in cross-analysis of BOTH sources
        if cross_usage:
            usage_names = set(cross_usage.get("cross_ecosystem_names", {}).keys())
            scantop_names = set(cross_names_st.keys())
            both = usage_names & scantop_names
            usage_only = usage_names - scantop_names
            scantop_only = scantop_names - usage_names

            patterns["source_comparison"] = {
                "in_both_sources": sorted(both),
                "in_both_count": len(both),
                "usage_only": sorted(usage_only)[:20],
                "usage_only_count": len(usage_only),
                "scantop_only": sorted(scantop_only)[:20],
                "scantop_only_count": len(scantop_only),
                "interpretation": (
                    f"{len(both)} names appear as cross-ecosystem in both analyses. "
                    f"{len(usage_only)} appear only in usage data (imported but not necessarily "
                    f"exported as top-level names). {len(scantop_only)} appear only in scan-top "
                    f"data (exported but not frequently imported by name in real code)."
                ),
            }

    return patterns


# ---------------------------------------------------------------------------
# Section 6: Concept tagging prompts
# ---------------------------------------------------------------------------

def _build_concept_prompts(
    cross_usage: dict | None,
    cross_scantop: dict | None,
) -> dict:
    """Build a structured prompt for LLM concept tagging."""
    entries: list[dict] = []

    source = cross_usage or cross_scantop
    if not source:
        return {"entries": []}

    cross_names = source.get("cross_ecosystem_names", {})
    for name, info in sorted(cross_names.items(), key=lambda kv: -kv[1]["total_packages"]):
        ecos = info.get("ecosystems", [])
        per_eco = info.get("per_ecosystem", {})
        clusters = info.get("concept_clusters", [])

        entry = {
            "name": name,
            "ecosystems": ecos,
            "total_packages": info["total_packages"],
            "packages_per_ecosystem": {
                eco: edata.get("packages", [])[:6]
                for eco, edata in per_eco.items()
            },
            "cluster_count": len(clusters),
            "suggested_concepts": [],  # to be filled by LLM
        }

        for i, cluster in enumerate(clusters):
            entry["suggested_concepts"].append({
                "cluster_index": i,
                "packages": cluster.get("packages", [])[:5],
                "colocated_names": cluster.get("colocated_names", [])[:8],
                "concept": "",  # LLM fills this
            })

        entries.append(entry)

    return {
        "total_names_to_tag": len(entries),
        "instructions": (
            "For each name below, examine the colocated names and packages in each "
            "cluster. Assign a short concept tag (e.g., '#http-client', '#database-orm', "
            "'#ui-component', '#logging') to each cluster. If two clusters for the same "
            "name have DIFFERENT concepts, that name is truly polysemous. If they share "
            "the same concept, the name collision is merely a naming convention issue, "
            "not a semantic one."
        ),
        "entries": entries[:60],
    }


# ---------------------------------------------------------------------------
# Text rendering
# ---------------------------------------------------------------------------

def _render_text(synthesis: dict) -> list[str]:
    """Render the synthesis as a structured text document."""
    lines: list[str] = []
    lines.append("=" * 72)
    lines.append("DEPNAV RESEARCH SYNTHESIS")
    lines.append("Polysemy and Name Collisions Across Package Ecosystems")
    lines.append(f"Generated: {synthesis['generated']}")
    lines.append("=" * 72)
    lines.append("")

    # === Section 1: Overview ===
    ov = synthesis.get("overview", {})
    lines.append("1. DATA OVERVIEW")
    lines.append("-" * 40)
    lines.append("")
    lines.append(f"Ecosystems: {', '.join(ov.get('ecosystems', []))}")
    lines.append("")
    lines.append("Per-ecosystem data:")
    for eco, src in ov.get("data_sources", {}).items():
        lines.append(f"  {eco}:")
        if "usage_sample" in src:
            u = src["usage_sample"]
            lines.append(f"    Usage-sample: {u['files_analyzed']} files from {u['unique_repos']} repos, "
                         f"{u['packages_sampled']} packages sampled, {u['shared_names']} shared names")
        if "scan_top" in src:
            s = src["scan_top"]
            lines.append(f"    Scan-top: {s['packages_analyzed']} packages, "
                         f"{s['unique_names']} unique names, {s['clashing_names']} clashing")

    lines.append("")
    if "cross_ecosystem_usage" in ov:
        cu = ov["cross_ecosystem_usage"]
        lines.append(f"Cross-ecosystem (usage): {cu['names_in_2plus_ecosystems']} names in 2+ ecosystems "
                     f"({cu['clash_rate']:.1%} clash rate), {cu['concept_clusters']} concept clusters")
    if "cross_ecosystem_scantop" in ov:
        cs = ov["cross_ecosystem_scantop"]
        lines.append(f"Cross-ecosystem (scan-top): {cs['names_in_2plus_ecosystems']} names in 2+ ecosystems "
                     f"({cs['clash_rate']:.1%} clash rate), {cs['concept_clusters']} concept clusters")
    lines.append("")

    # === Section 2: Ecosystem profiles ===
    lines.append("")
    lines.append("2. ECOSYSTEM COLLISION PROFILES")
    lines.append("-" * 40)

    for eco, profile in synthesis.get("ecosystem_profiles", {}).items():
        lines.append("")
        lines.append(f"  === {eco.upper()} ===")

        if "usage_shared_names_count" in profile:
            lines.append(f"  Shared names (usage): {profile['usage_shared_names_count']}")
            lines.append(f"  Top shared names:")
            for sn in profile.get("usage_top_shared_names", [])[:10]:
                pkgs = ", ".join(sn["packages"][:4])
                more = f"... (+{len(sn['packages'])-4})" if len(sn["packages"]) > 4 else ""
                lines.append(f"    {sn['name']:20s}  {sn['package_count']} pkgs: {pkgs}{more}")

        if "collision_character" in profile:
            lines.append(f"  Collision character:")
            for cat, info in profile["collision_character"].items():
                examples = ", ".join(info["examples"][:5])
                lines.append(f"    {cat}: {info['count']} names (e.g., {examples})")

        if "usage_top_cooccurrences" in profile:
            lines.append(f"  Top package co-occurrences:")
            for co in profile.get("usage_top_cooccurrences", [])[:8]:
                lines.append(f"    {co['pair']:50s} {co['files']} files")

        if "scantop_clashing_names_count" in profile:
            lines.append(f"  Clashing names (scan-top): {profile['scantop_clashing_names_count']}")

    lines.append("")

    # === Section 3: Case-insensitive merge ===
    lines.append("")
    lines.append("3. CASE-INSENSITIVE CONCEPT MERGING")
    lines.append("-" * 40)
    ci = synthesis.get("case_insensitive_concepts", {})
    lines.append(f"Total concepts (case-insensitive): {ci.get('total_concepts', 0)}")
    lines.append(f"Concepts with multiple case variants: {ci.get('concepts_with_case_variants', 0)}")
    lines.append(f"Concepts crossing ecosystems: {ci.get('concepts_crossing_ecosystems', 0)}")
    lines.append("")

    lines.append("Notable case variant groups:")
    for entry in ci.get("case_variant_examples", [])[:15]:
        variants = ", ".join(entry["variants"])
        ecos = ", ".join(entry["ecosystems"])
        lines.append(f"  {entry['concept']:20s}  variants=[{variants}]  ecosystems=[{ecos}]  {entry['total_packages']} pkgs")
    lines.append("")

    lines.append("Top concepts by package count (case-merged):")
    for entry in ci.get("top_concepts", [])[:25]:
        ecos = ", ".join(entry["ecosystems"])
        lines.append(f"  {entry['concept']:20s}  {entry['total_packages']:3d} pkgs across [{ecos}]")
    lines.append("")

    # === Section 4: Collision risk ===
    lines.append("")
    lines.append("4. REAL COLLISION RISK RANKING")
    lines.append("-" * 40)
    lines.append("")
    cr = synthesis.get("collision_risk_ranking", {})
    lines.append(f"Total names scored: {cr.get('total_scored', 0)}")
    lines.append(f"Names with active co-occurrence (developers encounter both packages): "
                 f"{cr.get('high_risk_count', 0)}")
    lines.append("")
    lines.append("Highest-risk collisions (polysemous + frequently co-imported):")
    lines.append("")
    for i, r in enumerate(cr.get("top_risks", [])[:30], 1):
        pkgs = ", ".join(r["packages"][:4])
        more = f"... (+{len(r['packages'])-4})" if len(r["packages"]) > 4 else ""
        lines.append(f"  {i:3d}. {r['name']:20s}  [{r['ecosystem']}] risk={r['risk_score']:6d}  "
                     f"pkgs={r['package_count']}  cooc={r['cooccurrence_score']}  "
                     f"imports={r['import_weight']}")
        if r["cooccurrence_pairs"]:
            for pair in r["cooccurrence_pairs"][:3]:
                lines.append(f"       co-imported: {pair}")
    lines.append("")

    # === Section 5: Cross-ecosystem patterns ===
    lines.append("")
    lines.append("5. CROSS-ECOSYSTEM PATTERNS")
    lines.append("-" * 40)
    cp = synthesis.get("cross_ecosystem_patterns", {})

    universal = cp.get("universal_names_3plus_ecosystems", [])
    if universal:
        lines.append("")
        lines.append(f"Names appearing in 3+ ecosystems ({len(universal)} found):")
        for u in universal:
            ecos = ", ".join(u["ecosystems"])
            lines.append(f"  {u['name']:20s}  [{ecos}]  {u['total_packages']} total pkgs")
            for eco, pkgs in u.get("per_ecosystem_packages", {}).items():
                lines.append(f"    {eco}: {', '.join(pkgs[:4])}")

    affinity = cp.get("ecosystem_pair_affinity", [])
    if affinity:
        lines.append("")
        lines.append("Ecosystem pair affinity (shared name count):")
        for a in affinity:
            lines.append(f"  {a['pair']:25s}  {a['shared_names']} shared names")

    naming = cp.get("naming_convention_split", {})
    if naming:
        lines.append("")
        lines.append(f"Naming convention: {naming.get('lowercase_cross_ecosystem', 0)} lowercase vs "
                     f"{naming.get('titlecase_cross_ecosystem', 0)} TitleCase cross-ecosystem names")
        lines.append(f"  lowercase: {', '.join(naming.get('lowercase_examples', [])[:8])}")
        lines.append(f"  TitleCase: {', '.join(naming.get('titlecase_examples', [])[:8])}")

    comp = cp.get("source_comparison", {})
    if comp:
        lines.append("")
        lines.append("Usage vs Scan-top comparison:")
        lines.append(f"  In both: {comp.get('in_both_count', 0)} names")
        lines.append(f"  Usage-only: {comp.get('usage_only_count', 0)} names")
        lines.append(f"  Scan-top only: {comp.get('scantop_only_count', 0)} names")
        lines.append(f"  {comp.get('interpretation', '')}")

    lines.append("")

    # === Section 6: Concept tagging ===
    lines.append("")
    lines.append("6. CONCEPT TAGGING (for LLM analysis)")
    lines.append("-" * 40)
    ct = synthesis.get("concept_tagging", {})
    lines.append("")
    lines.append(ct.get("instructions", ""))
    lines.append("")
    lines.append(f"Names to tag: {ct.get('total_names_to_tag', 0)}")
    lines.append("")

    for entry in ct.get("entries", [])[:40]:
        ecos = ", ".join(entry["ecosystems"])
        lines.append(f"  {entry['name']}  [{ecos}]  {entry['total_packages']} pkgs, "
                     f"{entry['cluster_count']} clusters")
        for sc in entry.get("suggested_concepts", [])[:4]:
            colocated = ", ".join(sc.get("colocated_names", [])[:6])
            pkg_str = ", ".join(sc.get("packages", [])[:3])
            lines.append(f"    cluster {sc['cluster_index']}: pkgs=[{pkg_str}]  "
                         f"colocated=[{colocated}]")
            lines.append(f"    concept: _______________")
        lines.append("")

    # === Closing ===
    lines.append("")
    lines.append("=" * 72)
    lines.append("END OF SYNTHESIS")
    lines.append("=" * 72)

    return lines
