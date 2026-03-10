"""JSON and text report generation for LLM consumption."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

from depnav.models import ClashReport, CooccurrenceEntry, ExportedName, PackageInfo


def generate_json_report(
    packages: list[PackageInfo],
    all_exports: dict[str, list[ExportedName]],
    clashes: list[ClashReport],
    name_frequency_map: dict[str, dict],
    cooccurrence: list[CooccurrenceEntry],
    ecosystem: str,
    output_path: Path,
) -> None:
    """Generate a comprehensive JSON report."""
    # Count unique names
    all_names: set[str] = set()
    for exports in all_exports.values():
        for exp in exports:
            all_names.add(exp.name)

    report = {
        "metadata": {
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "ecosystem": ecosystem,
            "packages_analyzed": len(packages),
            "total_unique_names": len(all_names),
            "total_clashing_names": len(clashes),
        },
        "packages": [
            {
                "name": pkg.name,
                "dependencies": pkg.dependencies,
                "exported_names": [
                    {"name": exp.name, "kind": exp.kind, "module": exp.module_path}
                    for exp in all_exports.get(pkg.name, [])
                ],
            }
            for pkg in packages
        ],
        "ecosystem_clashes": [
            {
                "name": c.name,
                "packages": c.packages,
                "kind": c.kind,
                "frequency": c.frequency,
                "actual_cooccurrence_rate": round(c.actual_cooccurrence_rate, 4),
                "avoidance_score": round(c.avoidance_score, 4),
            }
            for c in clashes[:500]  # Top 500 clashes
        ],
        "name_frequency_map": {
            name: info
            for name, info in list(name_frequency_map.items())[:1000]
        },
        "cooccurrence": [
            {
                "package_a": e.package_a,
                "package_b": e.package_b,
                "confidence_a_to_b": e.confidence_a_to_b,
                "confidence_b_to_a": e.confidence_b_to_a,
                "support": e.support,
            }
            for e in cooccurrence[:500]
        ],
    }

    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(report, indent=2))


def generate_text_summary(
    clashes: list[ClashReport],
    name_frequency_map: dict[str, dict],
    cooccurrence: list[CooccurrenceEntry],
    import_implications: list[dict],
    ecosystem: str,
    output_path: Path,
) -> None:
    """Generate a human-readable text summary suitable for LLM consumption."""
    lines = []
    lines.append(f"# Ecosystem Name Collision Report — {ecosystem.upper()}")
    lines.append(f"Generated: {datetime.now(timezone.utc).isoformat()}")
    lines.append("")

    # Top overloaded names
    lines.append("## Top 50 Most Overloaded Names")
    lines.append("")
    for i, clash in enumerate(clashes[:50], 1):
        avoidance = f"avoidance={clash.avoidance_score:.0%}" if clash.avoidance_score > 0 else ""
        lines.append(f"{i:3d}. {clash.name} ({clash.kind}) — {clash.frequency} packages")
        lines.append(f"     Packages: {', '.join(clash.packages[:10])}")
        if avoidance:
            lines.append(f"     {avoidance} — packages rarely co-occur (latent polysemy)")
        lines.append("")

    # Name frequency highlights
    lines.append("## Name Frequency Highlights")
    lines.append("")
    single_use = sum(1 for info in name_frequency_map.values() if info["count"] == 1)
    multi_use = sum(1 for info in name_frequency_map.values() if info["count"] >= 2)
    high_use = sum(1 for info in name_frequency_map.values() if info["count"] >= 5)
    lines.append(f"- Unique names (single package): {single_use}")
    lines.append(f"- Shared names (2+ packages): {multi_use}")
    lines.append(f"- Highly overloaded (5+ packages): {high_use}")
    lines.append("")

    # Import implications
    if import_implications:
        lines.append("## Import Implications (if you use A, you likely also use B)")
        lines.append("")
        for imp in import_implications[:30]:
            lines.append(
                f"  {imp['if_present']:30s} → {imp['then_likely']:30s} "
                f"(confidence={imp['confidence']:.0%}, support={imp['support']})"
            )
        lines.append("")

    # Co-occurrence summary
    if cooccurrence:
        lines.append("## Top Package Co-occurrences")
        lines.append("")
        for entry in cooccurrence[:20]:
            avg = (entry.confidence_a_to_b + entry.confidence_b_to_a) / 2
            lines.append(
                f"  {entry.package_a:25s} ↔ {entry.package_b:25s} "
                f"(avg confidence={avg:.0%}, support={entry.support})"
            )
        lines.append("")

    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text("\n".join(lines))
