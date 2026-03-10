"""CLI interface for depnav — Library Dependency Navigator."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import click

from depnav.analyzer_node import extract_node_exports
from depnav.analyzer_python import extract_python_exports
from depnav.clash import (
    build_name_frequency_map,
    detect_all_clashes,
    detect_project_clashes,
    score_clash_potential,
)
from depnav.cooccurrence import build_cooccurrence_matrix, find_import_implications
from depnav.fetcher import fetch_and_extract
from depnav.models import ClashReport, CooccurrenceEntry, ExportedName, PackageInfo
from depnav.registry import (
    fetch_npm_package,
    fetch_pypi_package,
    fetch_top_npm_packages,
    fetch_top_pypi_packages,
)
from depnav.report import generate_json_report, generate_text_summary
from depnav.resolver import resolve_input
from depnav.visualize import (
    generate_clash_heatmap,
    generate_cooccurrence_graph,
    generate_word_cloud,
)


@click.group()
def cli():
    """depnav — Library Dependency Navigator.

    Analyze name collisions across Python and Node.js package ecosystems.
    """
    pass


@cli.command()
@click.argument("target")
@click.option("--ecosystem", "-e", type=click.Choice(["pypi", "npm"]), default=None,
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

    # Fetch and analyze each dependency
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

    # Detect clashes
    clashes = detect_project_clashes(pkg_info.dependencies, all_exports)
    name_freq = build_name_frequency_map(all_exports)

    click.echo(f"\nFound {len(clashes)} name clashes among dependencies")

    # Generate report
    safe_name = pkg_info.name.replace("/", "_").replace("@", "")
    report_path = out / f"{safe_name}_report.json"
    summary_path = out / f"{safe_name}_summary.txt"

    generate_json_report(
        packages=[pkg_info],
        all_exports=all_exports,
        clashes=clashes,
        name_frequency_map=name_freq,
        cooccurrence=[],
        ecosystem=eco,
        output_path=report_path,
    )
    generate_text_summary(
        clashes=clashes,
        name_frequency_map=name_freq,
        cooccurrence=[],
        import_implications=[],
        ecosystem=eco,
        output_path=summary_path,
    )

    click.echo(f"\nReport: {report_path}")
    click.echo(f"Summary: {summary_path}")


@cli.command("scan-top")
@click.option("--ecosystem", "-e", type=click.Choice(["pypi", "npm"]), required=True)
@click.option("--limit", "-l", type=int, default=50, help="Number of top packages to analyze")
@click.option("--output-dir", "-o", type=click.Path(), default="output")
def scan_top(ecosystem: str, limit: int, output_dir: str):
    """Analyze top packages from an ecosystem for ecosystem-wide name pressure."""
    out = Path(output_dir)
    out.mkdir(parents=True, exist_ok=True)

    click.echo(f"Fetching top {limit} {ecosystem} packages...")
    if ecosystem == "pypi":
        top_packages = fetch_top_pypi_packages(limit)
    else:
        top_packages = fetch_top_npm_packages(limit)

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

    # Ecosystem-wide analysis
    click.echo(f"\nAnalyzing {len(all_exports)} packages...")

    clashes = detect_all_clashes(all_exports)
    name_freq = build_name_frequency_map(all_exports)

    # Co-occurrence
    cooc = build_cooccurrence_matrix(dep_sets)
    implications = find_import_implications(dep_sets)

    # Score clashes with co-occurrence data
    clashes = score_clash_potential(clashes, cooc)

    click.echo(f"Found {len(clashes)} clashing names across ecosystem")
    click.echo(f"Found {len(cooc)} co-occurrence pairs")
    click.echo(f"Found {len(implications)} import implications")

    # Generate reports
    report_path = out / f"scan_top_{ecosystem}_report.json"
    summary_path = out / f"scan_top_{ecosystem}_summary.txt"

    generate_json_report(
        packages=all_pkg_infos,
        all_exports=all_exports,
        clashes=clashes,
        name_frequency_map=name_freq,
        cooccurrence=cooc,
        ecosystem=ecosystem,
        output_path=report_path,
    )
    generate_text_summary(
        clashes=clashes,
        name_frequency_map=name_freq,
        cooccurrence=cooc,
        import_implications=implications,
        ecosystem=ecosystem,
        output_path=summary_path,
    )

    click.echo(f"\nReport: {report_path}")
    click.echo(f"Summary: {summary_path}")

    # Generate visualizations
    _generate_visualizations(clashes, cooc, ecosystem, out)


@cli.command()
@click.option("--ecosystem", "-e", type=click.Choice(["pypi", "npm"]), required=True)
@click.option("--limit", "-l", type=int, default=100)
@click.option("--output-dir", "-o", type=click.Path(), default="output")
def cooccurrence(ecosystem: str, limit: int, output_dir: str):
    """Build co-occurrence matrix from top packages' dependency lists."""
    out = Path(output_dir)
    out.mkdir(parents=True, exist_ok=True)

    click.echo(f"Fetching top {limit} {ecosystem} packages...")
    if ecosystem == "pypi":
        top_packages = fetch_top_pypi_packages(limit)
    else:
        top_packages = fetch_top_npm_packages(limit)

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

    # Save results
    result = {
        "ecosystem": ecosystem,
        "packages_analyzed": len(dep_sets),
        "cooccurrence": [
            {
                "package_a": e.package_a,
                "package_b": e.package_b,
                "confidence_a_to_b": e.confidence_a_to_b,
                "confidence_b_to_a": e.confidence_b_to_a,
                "support": e.support,
            }
            for e in cooc
        ],
        "import_implications": implications[:100],
    }

    report_path = out / f"cooccurrence_{ecosystem}.json"
    report_path.write_text(json.dumps(result, indent=2))
    click.echo(f"\nReport: {report_path}")


@cli.command()
@click.argument("report_file", type=click.Path(exists=True))
@click.option("--output-dir", "-o", type=click.Path(), default="output")
def visualize(report_file: str, output_dir: str):
    """Generate visualizations from a JSON report file."""
    out = Path(output_dir)
    out.mkdir(parents=True, exist_ok=True)

    data = json.loads(Path(report_file).read_text())
    ecosystem = data.get("metadata", {}).get("ecosystem", "unknown")

    # Reconstruct ClashReport objects
    clashes = [
        _dict_to_clash(c)
        for c in data.get("ecosystem_clashes", [])
    ]

    # Reconstruct CooccurrenceEntry objects
    cooc = [
        CooccurrenceEntry(
            package_a=e["package_a"],
            package_b=e["package_b"],
            confidence_a_to_b=e["confidence_a_to_b"],
            confidence_b_to_a=e["confidence_b_to_a"],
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
    else:
        return fetch_npm_package(name)


def _extract_exports(source: Path, name: str, ecosystem: str) -> list[ExportedName]:
    if ecosystem == "pypi":
        return extract_python_exports(source, name)
    else:
        return extract_node_exports(source, name)


def _dict_to_clash(d: dict) -> ClashReport:
    return ClashReport(
        name=d["name"],
        packages=d["packages"],
        kind=d["kind"],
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
