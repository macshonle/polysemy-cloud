"""CLI interface for depnav — Library Dependency Navigator."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import click

from depnav.analyzer_java import extract_java_exports
from depnav.analyzer_node import extract_node_exports
from depnav.analyzer_python import extract_python_exports
from depnav.analyzer_swift import extract_swift_exports
from depnav.clash import (
    build_name_frequency_map,
    detect_all_clashes,
    detect_project_clashes,
    score_clash_potential,
)
from depnav.cooccurrence import build_cooccurrence_matrix, find_import_implications
from depnav.fetcher import fetch_and_extract
from depnav.models import ECOSYSTEMS, ClashReport, CooccurrenceEntry, ExportedName, PackageInfo
from depnav.registry import (
    fetch_npm_package,
    fetch_pypi_package,
    fetch_top_npm_packages,
    fetch_top_pypi_packages,
)
from depnav.registry_cocoapods import fetch_cocoapods_package, fetch_top_cocoapods_packages
from depnav.registry_maven import fetch_maven_package, fetch_top_maven_packages
from depnav.report import generate_json_report, generate_text_summary
from depnav.resolver import resolve_input
from depnav.visualize import (
    generate_clash_heatmap,
    generate_cooccurrence_graph,
    generate_word_cloud,
)

ALL_ECOSYSTEMS = list(ECOSYSTEMS)


@click.group()
def cli():
    """depnav — Library Dependency Navigator.

    Analyze name collisions across Python, Node.js, CocoaPods, and Maven ecosystems.
    """
    pass


@cli.command()
@click.argument("target")
@click.option("--ecosystem", "-e", type=click.Choice(ALL_ECOSYSTEMS), default=None,
              help="Ecosystem (auto-detected for URLs/paths)")
@click.option("--output-dir", "-o", type=click.Path(), default="output",
              help="Output directory")
def analyze(target: str, ecosystem: str | None, output_dir: str):
    """Analyze a package, GitHub URL, or local path.

    TARGET can be a package name (e.g., 'requests'), a GitHub URL, or a local path.
    """
    out = Path(output_dir)
    out.mkdir(parents=True, exist_ok=True)

    click.echo(f"Resolving: {target}")
    pkg_info, source_path = resolve_input(target, ecosystem)
    eco = pkg_info.ecosystem

    click.echo(f"Package: {pkg_info.name} ({eco})")
    click.echo(f"Dependencies: {', '.join(pkg_info.dependencies) or '(none)'}")

    all_exports: dict[str, list[ExportedName]] = {}

    for i, dep_name in enumerate(pkg_info.dependencies):
        click.echo(f"  [{i+1}/{len(pkg_info.dependencies)}] Analyzing {dep_name}...")
        try:
            dep_pkg = _fetch_package(dep_name, eco)
            source = fetch_and_extract(dep_pkg)
            if source:
                exports = _extract_exports(source, dep_name, eco)
                all_exports[dep_name] = exports
                click.echo(f"    → {len(exports)} exported names")
            else:
                click.echo(f"    → no source available")
        except Exception as e:
            click.echo(f"    → error: {e}", err=True)

    clashes = detect_project_clashes(pkg_info.dependencies, all_exports)
    name_freq = build_name_frequency_map(all_exports)

    click.echo(f"\nFound {len(clashes)} name clashes among dependencies")

    safe_name = pkg_info.name.replace("/", "_").replace("@", "").replace(":", "_")
    report_path = out / f"{safe_name}_report.json"
    summary_path = out / f"{safe_name}_summary.txt"

    generate_json_report(
        packages=[pkg_info], all_exports=all_exports, clashes=clashes,
        name_frequency_map=name_freq, cooccurrence=[], ecosystem=eco,
        output_path=report_path,
    )
    generate_text_summary(
        clashes=clashes, name_frequency_map=name_freq, cooccurrence=[],
        import_implications=[], ecosystem=eco, output_path=summary_path,
    )

    click.echo(f"\nReport: {report_path}")
    click.echo(f"Summary: {summary_path}")


@cli.command("scan-top")
@click.option("--ecosystem", "-e", type=click.Choice(ALL_ECOSYSTEMS), required=True)
@click.option("--limit", "-l", type=int, default=100, help="Number of top packages to analyze")
@click.option("--output-dir", "-o", type=click.Path(), default="output")
def scan_top(ecosystem: str, limit: int, output_dir: str):
    """Analyze top packages from an ecosystem for ecosystem-wide name pressure."""
    out = Path(output_dir)
    out.mkdir(parents=True, exist_ok=True)

    click.echo(f"Fetching top {limit} {ecosystem} packages...")
    top_packages = _get_top_packages(ecosystem, limit)

    click.echo(f"Got {len(top_packages)} packages. Analyzing exports...")

    all_exports: dict[str, list[ExportedName]] = {}
    all_pkg_infos: list[PackageInfo] = []
    dep_sets: list[set[str]] = []

    for i, pkg_name in enumerate(top_packages):
        click.echo(f"  [{i+1}/{len(top_packages)}] {pkg_name}...", nl=False)
        try:
            pkg_info = _fetch_package(pkg_name, ecosystem)
            all_pkg_infos.append(pkg_info)
            dep_sets.append(set(pkg_info.dependencies))

            source = fetch_and_extract(pkg_info)
            if source:
                exports = _extract_exports(source, pkg_name, ecosystem)
                all_exports[pkg_name] = exports
                click.echo(f" {len(exports)} names, {len(pkg_info.dependencies)} deps")
            else:
                click.echo(" (no source)")
        except Exception as e:
            click.echo(f" error: {e}", err=True)

    click.echo(f"\nAnalyzing {len(all_exports)} packages...")

    clashes = detect_all_clashes(all_exports)
    name_freq = build_name_frequency_map(all_exports)
    cooc = build_cooccurrence_matrix(dep_sets)
    implications = find_import_implications(dep_sets)
    clashes = score_clash_potential(clashes, cooc)

    click.echo(f"Found {len(clashes)} clashing names across ecosystem")
    click.echo(f"Found {len(cooc)} co-occurrence pairs")
    click.echo(f"Found {len(implications)} import implications")

    report_path = out / f"scan_top_{ecosystem}_report.json"
    summary_path = out / f"scan_top_{ecosystem}_summary.txt"

    generate_json_report(
        packages=all_pkg_infos, all_exports=all_exports, clashes=clashes,
        name_frequency_map=name_freq, cooccurrence=cooc, ecosystem=ecosystem,
        output_path=report_path,
    )
    generate_text_summary(
        clashes=clashes, name_frequency_map=name_freq, cooccurrence=cooc,
        import_implications=implications, ecosystem=ecosystem, output_path=summary_path,
    )

    click.echo(f"\nReport: {report_path}")
    click.echo(f"Summary: {summary_path}")
    _generate_visualizations(clashes, cooc, ecosystem, out)


@cli.command()
@click.option("--ecosystem", "-e", type=click.Choice(ALL_ECOSYSTEMS), required=True)
@click.option("--limit", "-l", type=int, default=100)
@click.option("--output-dir", "-o", type=click.Path(), default="output")
def cooccurrence(ecosystem: str, limit: int, output_dir: str):
    """Build co-occurrence matrix from top packages' dependency lists."""
    out = Path(output_dir)
    out.mkdir(parents=True, exist_ok=True)

    click.echo(f"Fetching top {limit} {ecosystem} packages...")
    top_packages = _get_top_packages(ecosystem, limit)

    dep_sets: list[set[str]] = []
    for i, pkg_name in enumerate(top_packages):
        click.echo(f"  [{i+1}/{len(top_packages)}] {pkg_name}...", nl=False)
        try:
            pkg_info = _fetch_package(pkg_name, ecosystem)
            dep_sets.append(set(pkg_info.dependencies))
            click.echo(f" {len(pkg_info.dependencies)} deps")
        except Exception as e:
            click.echo(f" error: {e}", err=True)

    cooc = build_cooccurrence_matrix(dep_sets)
    implications = find_import_implications(dep_sets)

    click.echo(f"\nFound {len(cooc)} co-occurrence pairs")
    click.echo(f"Found {len(implications)} import implications")

    result = {
        "ecosystem": ecosystem,
        "packages_analyzed": len(dep_sets),
        "cooccurrence": [
            {"package_a": e.package_a, "package_b": e.package_b,
             "confidence_a_to_b": e.confidence_a_to_b, "confidence_b_to_a": e.confidence_b_to_a,
             "support": e.support}
            for e in cooc
        ],
        "import_implications": implications[:100],
    }

    report_path = out / f"cooccurrence_{ecosystem}.json"
    report_path.write_text(json.dumps(result, indent=2))
    click.echo(f"\nReport: {report_path}")


@cli.command("cross-analyze")
@click.argument("report_files", nargs=-1, type=click.Path(exists=True))
@click.option("--output-dir", "-o", type=click.Path(), default="output")
def cross_analyze(report_files: tuple[str, ...], output_dir: str):
    """Cross-ecosystem concept analysis from multiple scan-top reports.

    Provide 2+ report JSON files from different ecosystems to analyze
    cross-ecosystem name overlaps, concept clusters, and polysemy patterns.

    Example: depnav cross-analyze output/scan_top_pypi_report.json output/scan_top_npm_report.json
    """
    from depnav.concepts import build_cross_ecosystem_analysis, generate_concept_report

    out = Path(output_dir)
    out.mkdir(parents=True, exist_ok=True)

    if len(report_files) < 2:
        click.echo("Error: provide at least 2 report files from different ecosystems", err=True)
        return

    # Load all reports
    reports = []
    for rf in report_files:
        data = json.loads(Path(rf).read_text())
        reports.append(data)
        eco = data.get("metadata", {}).get("ecosystem", "unknown")
        n_pkg = data.get("metadata", {}).get("packages_analyzed", 0)
        click.echo(f"Loaded {eco}: {n_pkg} packages")

    # Run cross-ecosystem analysis
    click.echo("\nRunning cross-ecosystem concept analysis...")
    analysis = build_cross_ecosystem_analysis(reports)

    # Generate report
    report_path = out / "cross_ecosystem_report.json"
    summary_path = out / "cross_ecosystem_summary.txt"
    generate_concept_report(analysis, report_path, summary_path)

    click.echo(f"\nCross-ecosystem names found: {analysis['research_data']['names_in_multiple_ecosystems']}")
    click.echo(f"Concept clusters identified: {analysis['research_data']['concept_cluster_count']}")
    click.echo(f"\nReport: {report_path}")
    click.echo(f"Summary: {summary_path}")

    # Generate cross-ecosystem visualization
    _generate_cross_visualization(analysis, out)


@cli.command()
@click.argument("report_file", type=click.Path(exists=True))
@click.option("--output-dir", "-o", type=click.Path(), default="output")
def visualize(report_file: str, output_dir: str):
    """Generate visualizations from a JSON report file."""
    out = Path(output_dir)
    out.mkdir(parents=True, exist_ok=True)

    data = json.loads(Path(report_file).read_text())
    ecosystem = data.get("metadata", {}).get("ecosystem", "unknown")

    clashes = [_dict_to_clash(c) for c in data.get("ecosystem_clashes", [])]
    cooc = [
        CooccurrenceEntry(
            package_a=e["package_a"], package_b=e["package_b"],
            confidence_a_to_b=e["confidence_a_to_b"], confidence_b_to_a=e["confidence_b_to_a"],
            support=e["support"],
        )
        for e in data.get("cooccurrence", [])
    ]

    _generate_visualizations(clashes, cooc, ecosystem, out)


@cli.command()
@click.argument("report_file", type=click.Path(exists=True))
@click.option("--format", "fmt", type=click.Choice(["json", "text"]), default="text")
def report(report_file: str, fmt: str):
    """Display or convert a report file."""
    data = json.loads(Path(report_file).read_text())

    if fmt == "json":
        click.echo(json.dumps(data, indent=2))
    else:
        meta = data.get("metadata", {})
        click.echo(f"Ecosystem: {meta.get('ecosystem', 'unknown')}")
        click.echo(f"Packages analyzed: {meta.get('packages_analyzed', 0)}")
        click.echo(f"Unique names: {meta.get('total_unique_names', 0)}")
        click.echo(f"Clashing names: {meta.get('total_clashing_names', 0)}")
        click.echo()

        clashes = data.get("ecosystem_clashes", [])
        if clashes:
            click.echo("Top name clashes:")
            for c in clashes[:30]:
                click.echo(f"  {c['name']} ({c['kind']}) — {c['frequency']} packages: {', '.join(c['packages'][:5])}")


# --- Helpers ---


def _fetch_package(name: str, ecosystem: str) -> PackageInfo:
    if ecosystem == "pypi":
        return fetch_pypi_package(name)
    elif ecosystem == "npm":
        return fetch_npm_package(name)
    elif ecosystem == "cocoapods":
        return fetch_cocoapods_package(name)
    elif ecosystem == "maven":
        return fetch_maven_package(name)
    else:
        raise ValueError(f"Unknown ecosystem: {ecosystem}")


def _extract_exports(source: Path, name: str, ecosystem: str) -> list[ExportedName]:
    if ecosystem == "pypi":
        return extract_python_exports(source, name)
    elif ecosystem == "npm":
        return extract_node_exports(source, name)
    elif ecosystem == "cocoapods":
        return extract_swift_exports(source, name)
    elif ecosystem == "maven":
        return extract_java_exports(source, name)
    else:
        raise ValueError(f"Unknown ecosystem: {ecosystem}")


def _get_top_packages(ecosystem: str, limit: int) -> list[str]:
    if ecosystem == "pypi":
        return fetch_top_pypi_packages(limit)
    elif ecosystem == "npm":
        return fetch_top_npm_packages(limit)
    elif ecosystem == "cocoapods":
        return fetch_top_cocoapods_packages(limit)
    elif ecosystem == "maven":
        return fetch_top_maven_packages(limit)
    else:
        raise ValueError(f"Unknown ecosystem: {ecosystem}")


def _dict_to_clash(d: dict) -> ClashReport:
    return ClashReport(
        name=d["name"], packages=d["packages"], kind=d["kind"],
        frequency=d["frequency"],
        actual_cooccurrence_rate=d.get("actual_cooccurrence_rate", 0),
        avoidance_score=d.get("avoidance_score", 0),
    )


def _generate_visualizations(clashes, cooc, ecosystem, out):
    click.echo("Generating visualizations...")

    if clashes:
        wc_path = out / f"wordcloud_{ecosystem}.png"
        generate_word_cloud(clashes, wc_path, title=f"{ecosystem.upper()} — Name Frequency Word Cloud")
        click.echo(f"  Word cloud: {wc_path}")

        hm_path = out / f"heatmap_{ecosystem}.png"
        generate_clash_heatmap(clashes, hm_path, title=f"{ecosystem.upper()} — Name Clash Heatmap")
        click.echo(f"  Heatmap: {hm_path}")

    if cooc:
        graph_path = out / f"cooccurrence_{ecosystem}.png"
        generate_cooccurrence_graph(cooc, graph_path, title=f"{ecosystem.upper()} — Package Co-occurrence")
        click.echo(f"  Co-occurrence graph: {graph_path}")


def _generate_cross_visualization(analysis: dict, out: Path):
    """Generate cross-ecosystem word cloud visualization."""
    cross_names = analysis.get("cross_ecosystem_names", {})
    if not cross_names:
        return

    # Build clash reports from cross-ecosystem data for the word cloud
    clashes = []
    for name, info in cross_names.items():
        all_pkgs = []
        for eco_data in info.get("per_ecosystem", {}).values():
            all_pkgs.extend(eco_data.get("packages", []))
        clashes.append(ClashReport(
            name=name, packages=all_pkgs, kind="cross-ecosystem",
            frequency=info.get("total_packages", 0),
            avoidance_score=info.get("concept_ambiguity_score", 0),
        ))

    clashes.sort(key=lambda c: -c.frequency)

    if clashes:
        wc_path = out / "wordcloud_cross_ecosystem.png"
        generate_word_cloud(clashes, wc_path, title="Cross-Ecosystem Name Overlap", max_words=150)
        click.echo(f"  Cross-ecosystem word cloud: {wc_path}")
