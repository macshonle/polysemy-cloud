"""CLI interface for depnav — Library Dependency Navigator."""

from __future__ import annotations

import json
import sys
import time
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
from depnav.fetcher import cleanup_temp_dirs, fetch_and_extract
from depnav.log import get_logger, setup_logging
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

log = get_logger(__name__)

ALL_ECOSYSTEMS = list(ECOSYSTEMS)
ALL_ECOSYSTEMS_WITH_ALL = ALL_ECOSYSTEMS + ["all"]


@click.group()
@click.option("--log-level", type=click.Choice(["DEBUG", "INFO", "WARNING", "ERROR"]),
              default="WARNING", help="Logging verbosity")
@click.option("--log-file", type=click.Path(), default=None,
              help="Write verbose logs to this file")
def cli(log_level: str, log_file: str | None):
    """depnav — Library Dependency Navigator.

    Analyze name collisions across Python, Node.js, CocoaPods, and Maven ecosystems.
    """
    setup_logging(level=log_level, log_file=log_file)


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
        click.echo(f"  [{i+1}/{len(pkg_info.dependencies)}] {dep_name}...", nl=False)
        try:
            dep_pkg = _fetch_package(dep_name, eco)
            source = fetch_and_extract(dep_pkg)
            if source:
                exports = _extract_exports(source, dep_name, eco)
                all_exports[dep_name] = exports
                click.echo(f" {len(exports)} names")
            else:
                click.echo(" (no source)")
        except Exception as e:
            click.echo(f" error: {e}", err=True)
            log.exception("Failed to analyze %s", dep_name)

    cleanup_temp_dirs()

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


@cli.command("list-packages")
@click.option("--ecosystem", "-e", type=click.Choice(ALL_ECOSYSTEMS_WITH_ALL), required=True)
@click.option("--limit", "-l", type=int, default=100, help="Number of top packages to list")
def list_packages(ecosystem: str, limit: int):
    """List the top packages that would be analyzed for an ecosystem.

    Shows the package names without downloading or analyzing anything.
    For PyPI, this fetches the top-packages index (no source downloads).
    For npm, CocoaPods, and Maven, the lists are curated and built-in.
    Use --ecosystem all to list packages from every ecosystem.
    """
    ecosystems = ALL_ECOSYSTEMS if ecosystem == "all" else [ecosystem]
    grand_total = 0
    for eco in ecosystems:
        click.echo(f"Top {limit} {eco} packages:\n")
        top_packages = _get_top_packages(eco, limit)
        for i, name in enumerate(top_packages, 1):
            click.echo(f"  {i:>4}. {name}")
        click.echo(f"\n  Subtotal: {len(top_packages)} packages\n")
        grand_total += len(top_packages)
    if len(ecosystems) > 1:
        click.echo(f"Grand total: {grand_total} packages across {len(ecosystems)} ecosystems")


@cli.command("scan-top")
@click.option("--ecosystem", "-e", type=click.Choice(ALL_ECOSYSTEMS_WITH_ALL), required=True)
@click.option("--limit", "-l", type=int, default=100, help="Number of top packages to analyze")
@click.option("--output-dir", "-o", type=click.Path(), default="output")
@click.option("--dry-run", is_flag=True, default=False,
              help="Show what would be analyzed without downloading or processing anything")
@click.option("--fresh", is_flag=True, default=False,
              help="Ignore checkpoint and start fresh")
def scan_top(ecosystem: str, limit: int, output_dir: str, dry_run: bool, fresh: bool):
    """Analyze top packages from an ecosystem for ecosystem-wide name pressure.

    Use --ecosystem all to run across every ecosystem sequentially.
    Supports automatic resume: if interrupted, re-run the same command and
    already-processed packages will be skipped.
    """
    ecosystems = ALL_ECOSYSTEMS if ecosystem == "all" else [ecosystem]
    failed: list[str] = []
    for eco in ecosystems:
        try:
            _scan_top_single(eco, limit, output_dir, dry_run, fresh)
        except Exception as e:
            click.echo(f"\n  ERROR: {eco} scan-top failed: {e}", err=True)
            log.exception("scan-top failed for %s", eco)
            failed.append(eco)
    if failed:
        click.echo(f"\nFailed ecosystems: {', '.join(failed)}", err=True)
    elif len(ecosystems) > 1:
        click.echo(f"\nAll {len(ecosystems)} ecosystems completed successfully.")


def _scan_top_single(ecosystem: str, limit: int, output_dir: str, dry_run: bool, fresh: bool):
    """Run scan-top for a single ecosystem."""
    from depnav.checkpoint import Checkpoint

    out = Path(output_dir)

    click.echo(f"Fetching top {limit} {ecosystem} packages...")
    top_packages = _get_top_packages(ecosystem, limit)

    if dry_run:
        click.echo(f"\n[dry-run] Would analyze {len(top_packages)} {ecosystem} packages:\n")
        for i, name in enumerate(top_packages, 1):
            click.echo(f"  {i:>4}. {name}")
        click.echo(f"\nOutput directory: {output_dir}")
        click.echo("Re-run without --dry-run to perform the full analysis.\n")
        return

    out.mkdir(parents=True, exist_ok=True)
    ckpt = Checkpoint(out, f"scan_top_{ecosystem}")
    if fresh:
        ckpt.clear()
    done = ckpt.completed_packages

    if done:
        click.echo(f"Resuming: {len(done)} packages already done, {len(top_packages) - len(done)} remaining")

    click.echo(f"Got {len(top_packages)} packages. Analyzing exports...")

    all_exports: dict[str, list[ExportedName]] = {}
    all_pkg_infos: list[PackageInfo] = []
    dep_sets: list[set[str]] = []

    t0 = time.monotonic()
    for i, pkg_name in enumerate(top_packages):
        if pkg_name in done:
            click.echo(f"  [{i+1}/{len(top_packages)}] {pkg_name}... (cached)")
            continue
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
            ckpt.mark_done(pkg_name)
        except Exception as e:
            click.echo(f" error: {e}", err=True)
            ckpt.mark_failed(pkg_name, str(e))
            log.exception("scan-top failed for package %s", pkg_name)

        # Progress reporting every 10 packages
        if (i + 1) % 10 == 0:
            elapsed = time.monotonic() - t0
            rate = (i + 1 - len(done)) / elapsed if elapsed > 0 else 0
            remaining = len(top_packages) - (i + 1)
            eta = remaining / rate if rate > 0 else 0
            click.echo(f"  --- Progress: {i+1}/{len(top_packages)} | "
                       f"ETA: {_format_duration(eta)} ---")

    cleanup_temp_dirs()

    # If no new packages were processed, preserve existing report
    if not all_exports and not all_pkg_infos:
        report_path = out / f"scan_top_{ecosystem}_report.json"
        if report_path.exists():
            click.echo("\nAll packages already processed — existing report preserved.")
            click.echo(f"Report: {report_path}")
        else:
            click.echo("\nNo packages processed and no existing report found.")
        return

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
@click.option("--ecosystem", "-e", type=click.Choice(ALL_ECOSYSTEMS_WITH_ALL), required=True)
@click.option("--limit", "-l", type=int, default=100)
@click.option("--output-dir", "-o", type=click.Path(), default="output")
@click.option("--dry-run", is_flag=True, default=False,
              help="Show what would be analyzed without downloading or processing anything")
def cooccurrence(ecosystem: str, limit: int, output_dir: str, dry_run: bool):
    """Build co-occurrence matrix from top packages' dependency lists.

    Use --ecosystem all to run across every ecosystem sequentially.
    """
    ecosystems = ALL_ECOSYSTEMS if ecosystem == "all" else [ecosystem]
    failed: list[str] = []
    for eco in ecosystems:
        try:
            _cooccurrence_single(eco, limit, output_dir, dry_run)
        except Exception as e:
            click.echo(f"\n  ERROR: {eco} cooccurrence failed: {e}", err=True)
            log.exception("cooccurrence failed for %s", eco)
            failed.append(eco)
    if failed:
        click.echo(f"\nFailed ecosystems: {', '.join(failed)}", err=True)


def _cooccurrence_single(ecosystem: str, limit: int, output_dir: str, dry_run: bool):
    """Run cooccurrence for a single ecosystem."""
    out = Path(output_dir)

    click.echo(f"Fetching top {limit} {ecosystem} packages...")
    top_packages = _get_top_packages(ecosystem, limit)

    if dry_run:
        click.echo(f"\n[dry-run] Would build co-occurrence matrix from {len(top_packages)} {ecosystem} packages:\n")
        for i, name in enumerate(top_packages, 1):
            click.echo(f"  {i:>4}. {name}")
        click.echo(f"\nOutput directory: {output_dir}")
        click.echo("Re-run without --dry-run to perform the full analysis.\n")
        return

    out.mkdir(parents=True, exist_ok=True)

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
    click.echo(f"\nReport: {report_path}\n")


@cli.command("cross-analyze")
@click.argument("report_files", nargs=-1, type=click.Path(exists=True))
@click.option("--output-dir", "-o", type=click.Path(), default="output")
def cross_analyze(report_files: tuple[str, ...], output_dir: str):
    """Cross-ecosystem concept analysis from multiple report files.

    Accepts both scan-top and usage-sample JSON reports (or a mix).
    Provide 2+ report files from different ecosystems to analyze
    cross-ecosystem name overlaps, concept clusters, and polysemy patterns.

    \b
    Examples:
      depnav cross-analyze output/scan_top_pypi_report.json output/scan_top_npm_report.json
      depnav cross-analyze output/usage_sample_pypi.json output/usage_sample_npm.json
    """
    from depnav.concepts import (
        _detect_report_type,
        build_cross_ecosystem_analysis,
        generate_concept_report,
    )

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
        rtype = _detect_report_type(data)
        n_pkg = data.get("metadata", {}).get("packages_analyzed", 0) or data.get("metadata", {}).get("packages_sampled", 0)
        click.echo(f"Loaded {eco} ({rtype}): {n_pkg} packages")

    # Run cross-ecosystem analysis
    click.echo("\nRunning cross-ecosystem concept analysis...")
    analysis = build_cross_ecosystem_analysis(reports)

    # Choose output filenames based on report types — avoid overwriting
    # when running scan-top and usage-sample cross-analyses separately.
    rtypes = set(analysis["research_data"].get("report_types", {}).values())
    if rtypes == {"usage-sample"}:
        suffix = "_usage"
    elif rtypes == {"scan-top"}:
        suffix = "_scantop"
    else:
        suffix = "_mixed"

    # Generate report
    report_path = out / f"cross_ecosystem{suffix}_report.json"
    summary_path = out / f"cross_ecosystem{suffix}_summary.txt"
    generate_concept_report(analysis, report_path, summary_path)

    click.echo(f"\nCross-ecosystem names found: {analysis['research_data']['names_in_multiple_ecosystems']}")
    click.echo(f"Concept clusters identified: {analysis['research_data']['concept_cluster_count']}")
    click.echo(f"\nReport: {report_path}")
    click.echo(f"Summary: {summary_path}")

    # Generate cross-ecosystem visualization
    _generate_cross_visualization(analysis, out, suffix)


@cli.command()
@click.option("--report-dir", "-r", type=click.Path(exists=True), default="output",
              help="Directory containing depnav report files")
@click.option("--output-dir", "-o", type=click.Path(), default="output")
def synthesize(report_dir: str, output_dir: str):
    """Build a unified research synthesis from all available reports.

    Reads scan-top, usage-sample, and cross-ecosystem reports from the
    report directory and produces a single structured document combining:
    data overview, per-ecosystem collision profiles, case-insensitive
    concept merging, real collision risk scoring, cross-ecosystem patterns,
    and concept tagging prompts for LLM analysis.

    \b
    Example:
      depnav synthesize
      depnav synthesize -r output -o output
    """
    from depnav.synthesize import (
        build_synthesis,
        generate_synthesis_document,
        generate_synthesis_json,
    )

    rdir = Path(report_dir)
    out = Path(output_dir)
    out.mkdir(parents=True, exist_ok=True)

    click.echo(f"Reading reports from: {rdir}")
    synthesis = build_synthesis(rdir)

    # Count what we loaded
    ov = synthesis.get("overview", {})
    ecosystems = ov.get("ecosystems", [])
    sources = ov.get("data_sources", {})
    n_usage = sum(1 for s in sources.values() if "usage_sample" in s)
    n_scantop = sum(1 for s in sources.values() if "scan_top" in s)
    has_cross_u = "cross_ecosystem_usage" in ov
    has_cross_s = "cross_ecosystem_scantop" in ov

    click.echo(f"Ecosystems: {', '.join(ecosystems)}")
    click.echo(f"Reports: {n_usage} usage-sample, {n_scantop} scan-top, "
               f"{'yes' if has_cross_u else 'no'} cross-usage, "
               f"{'yes' if has_cross_s else 'no'} cross-scantop")

    # Write outputs
    doc_path = out / "research_synthesis.txt"
    json_path = out / "research_synthesis.json"

    generate_synthesis_document(synthesis, doc_path)
    generate_synthesis_json(synthesis, json_path)

    # Print key findings
    ci = synthesis.get("case_insensitive_concepts", {})
    cr = synthesis.get("collision_risk_ranking", {})
    cp = synthesis.get("cross_ecosystem_patterns", {})
    universal = cp.get("universal_names_3plus_ecosystems", [])

    click.echo(f"\nKey findings:")
    click.echo(f"  Case-insensitive concepts crossing ecosystems: {ci.get('concepts_crossing_ecosystems', 0)}")
    click.echo(f"  Concepts with case variants: {ci.get('concepts_with_case_variants', 0)}")
    click.echo(f"  High-risk collisions (polysemous + co-imported): {cr.get('high_risk_count', 0)}")
    click.echo(f"  Names in 3+ ecosystems: {len(universal)}")

    click.echo(f"\nSynthesis document: {doc_path}")
    click.echo(f"Synthesis data: {json_path}")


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


@cli.command("sample-usage")
@click.option("--ecosystem", "-e", type=click.Choice(ALL_ECOSYSTEMS_WITH_ALL), required=True)
@click.option("--limit", "-l", type=int, default=20,
              help="Number of top packages to sample usage for")
@click.option("--files-per-package", "-f", type=int, default=30,
              help="Max GitHub files to sample per package")
@click.option("--output-dir", "-o", type=click.Path(), default="output")
@click.option("--delay", "-d", type=float, default=None,
              help="Seconds between search API calls (default: 6.5). Increase for large runs to avoid rate limits.")
@click.option("--dry-run", is_flag=True, default=False,
              help="Show what would be sampled without making API calls")
@click.option("--fresh", is_flag=True, default=False,
              help="Ignore checkpoint and start fresh")
def sample_usage(ecosystem: str, limit: int, files_per_package: int, output_dir: str,
                 delay: float | None, dry_run: bool, fresh: bool):
    """Sample real-world import co-occurrences from GitHub.

    For each top package, searches GitHub for files that import it, then
    extracts ALL imports from each file. This builds name-level co-occurrence
    data showing which names are actually used together in real projects.

    Authentication is resolved automatically: the gh CLI is used when
    available, otherwise GITHUB_TOKEN is read from the environment.

    Use --ecosystem all to run across every ecosystem sequentially.
    Supports automatic resume via checkpoints.
    """
    ecosystems = ALL_ECOSYSTEMS if ecosystem == "all" else [ecosystem]
    failed: list[str] = []
    for eco in ecosystems:
        try:
            _sample_usage_single(eco, limit, files_per_package, output_dir, delay, dry_run, fresh)
        except Exception as e:
            click.echo(f"\n  ERROR: {eco} sample-usage failed: {e}", err=True)
            log.exception("sample-usage failed for %s", eco)
            failed.append(eco)
    if failed:
        click.echo(f"\nFailed ecosystems: {', '.join(failed)}", err=True)
    elif len(ecosystems) > 1:
        click.echo(f"\nAll {len(ecosystems)} ecosystems completed successfully.")


def _sample_usage_single(
    ecosystem: str, limit: int, files_per_package: int, output_dir: str,
    delay: float | None, dry_run: bool, fresh: bool,
):
    """Run sample-usage for a single ecosystem."""
    from collections import Counter, defaultdict

    import depnav.github_sampler as _sampler
    from depnav.checkpoint import Checkpoint
    from depnav.github_sampler import (
        FileImports,
        _get_auth_description,
        _should_use_gh,
        is_stdlib_package,
        is_stop_name,
        sample_package_usage,
    )

    # Apply custom delay if provided
    if delay is not None:
        _sampler.SEARCH_RATE_LIMIT_DELAY = delay

    out = Path(output_dir)

    top_packages = _get_top_packages(ecosystem, limit)

    search_delay = _sampler.SEARCH_RATE_LIMIT_DELAY

    if dry_run:
        click.echo(f"\n[dry-run] Would sample GitHub for {len(top_packages)} {ecosystem} packages")
        click.echo(f"  Files per package: {files_per_package}")
        click.echo(f"  Estimated API calls: ~{len(top_packages) * (1 + files_per_package)}")
        click.echo(f"  Search delay: {search_delay}s between calls")
        click.echo(f"  Auth: {_get_auth_description()}")
        click.echo(f"\n  Packages:")
        for i, name in enumerate(top_packages, 1):
            click.echo(f"    {i:>4}. {name}")
        click.echo(f"\nOutput directory: {output_dir}")
        click.echo("Re-run without --dry-run to perform the sampling.")
        return

    auth = _get_auth_description()
    click.echo(f"GitHub auth: {auth}")
    click.echo(f"Search delay: {search_delay}s between API calls")
    if auth == "unauthenticated":
        click.echo("Warning: No GitHub auth found. API rate limits will be very restrictive.", err=True)
        click.echo("  Option 1: Install and authenticate the gh CLI (https://cli.github.com)", err=True)
        click.echo("  Option 2: export GITHUB_TOKEN=ghp_...\n", err=True)

    out.mkdir(parents=True, exist_ok=True)

    ckpt = Checkpoint(out, f"sample_usage_{ecosystem}")
    if fresh:
        ckpt.clear()
    done = ckpt.completed_packages

    if done:
        click.echo(f"Resuming: {len(done)} packages already done, {len(top_packages) - len(done)} remaining")

    # Collect file imports — process in batches to control memory
    # We accumulate FileImports but flush intermediate data periodically
    all_file_imports: list[FileImports] = []
    name_pair_counts: Counter[tuple[str, str]] = Counter()  # (name, package) frequency
    name_cooccurrence: Counter[tuple[tuple[str, str], tuple[str, str]]] = Counter()
    pkg_cooccurrence: Counter[tuple[str, str]] = Counter()

    t0 = time.monotonic()
    packages_processed = 0

    for i, pkg_name in enumerate(top_packages):
        if pkg_name in done:
            click.echo(f"  [{i+1}/{len(top_packages)}] {pkg_name}... (cached)")
            continue

        click.echo(f"  [{i+1}/{len(top_packages)}] Sampling {pkg_name}...", nl=False)
        try:
            file_imports = sample_package_usage(pkg_name, ecosystem, max_files=files_per_package)
            click.echo(f" {len(file_imports)} files")

            # Process this batch immediately instead of just accumulating
            _process_file_imports_batch(
                file_imports, ecosystem,
                name_pair_counts, name_cooccurrence, pkg_cooccurrence,
            )
            all_file_imports.extend(file_imports)
            ckpt.mark_done(pkg_name)
            packages_processed += 1
        except Exception as e:
            click.echo(f" error: {e}", err=True)
            ckpt.mark_failed(pkg_name, str(e))
            log.exception("sample-usage failed for package %s", pkg_name)

        # Progress reporting every 5 packages
        if packages_processed > 0 and packages_processed % 5 == 0:
            elapsed = time.monotonic() - t0
            rate = packages_processed / elapsed if elapsed > 0 else 0
            remaining_pkgs = len(top_packages) - (i + 1)
            eta = remaining_pkgs / rate if rate > 0 else 0
            click.echo(f"  --- Progress: {i+1}/{len(top_packages)} | "
                       f"{len(all_file_imports)} files | "
                       f"ETA: {_format_duration(eta)} ---")

    click.echo(f"\nCollected {len(all_file_imports)} files total from "
               f"{packages_processed} packages.")

    # If no new packages were processed, don't overwrite existing report
    if packages_processed == 0:
        report_path = out / f"usage_sample_{ecosystem}.json"
        if report_path.exists():
            click.echo("All packages already processed — existing report preserved.")
            click.echo(f"\nReport: {report_path}")
        else:
            click.echo("No packages processed and no existing report found.")
        return

    # Build shared names analysis from the already-accumulated counters
    names_by_package: defaultdict[str, set[str]] = defaultdict(set)
    for (name, pkg), count in name_pair_counts.items():
        names_by_package[name].add(pkg)

    shared_names = {
        name: pkgs for name, pkgs in names_by_package.items()
        if len(pkgs) > 1
    }

    # For shared names, find their co-occurrence context
    name_contexts: dict[str, dict] = {}
    for name, pkgs in sorted(shared_names.items(), key=lambda x: -len(x[1])):
        context: dict = {
            "name": name,
            "packages": sorted(pkgs),
            "package_count": len(pkgs),
            "per_package": {},
        }
        for pkg in pkgs:
            count = name_pair_counts[(name, pkg)]
            # Find what other names co-occur with this (name, pkg) pair
            cooccurring: Counter[str] = Counter()
            for (pair_a, pair_b), co_count in name_cooccurrence.items():
                if pair_a == (name, pkg):
                    cooccurring[f"{pair_b[0]} (from {pair_b[1]})"] += co_count
                elif pair_b == (name, pkg):
                    cooccurring[f"{pair_a[0]} (from {pair_a[1]})"] += co_count
            context["per_package"][pkg] = {
                "import_count": count,
                "common_co_imports": cooccurring.most_common(10),
            }
        name_contexts[name] = context

    # Write results
    result = {
        "metadata": {
            "ecosystem": ecosystem,
            "packages_sampled": len(top_packages),
            "files_analyzed": len(all_file_imports),
            "unique_repos": len({fi.repo for fi in all_file_imports}),
            "filters": "stdlib packages and stop-word names excluded",
        },
        "shared_names": [
            name_contexts[name]
            for name in sorted(name_contexts, key=lambda n: -name_contexts[n]["package_count"])
        ],
        "package_cooccurrence": [
            {"package_a": a, "package_b": b, "files_together": count}
            for (a, b), count in pkg_cooccurrence.most_common(100)
        ],
    }

    report_path = out / f"usage_sample_{ecosystem}.json"
    report_path.write_text(json.dumps(result, indent=2))

    # Write human-readable summary
    summary_path = out / f"usage_sample_{ecosystem}_summary.txt"
    lines = [
        f"# Real-World Import Co-occurrence — {ecosystem.upper()}",
        f"Files analyzed: {len(all_file_imports)}",
        f"Unique repos: {len({fi.repo for fi in all_file_imports})}",
        f"Packages sampled: {len(top_packages)}",
        f"",
        f"## Names Imported from Multiple Packages ({len(shared_names)} found)",
        f"",
    ]
    for name, ctx in sorted(name_contexts.items(), key=lambda x: -x[1]["package_count"])[:50]:
        pkgs = ctx["packages"]
        lines.append(f"  {name} — imported from {len(pkgs)} packages: {', '.join(pkgs)}")
        for pkg in pkgs:
            pkg_ctx = ctx["per_package"][pkg]
            lines.append(f"    via {pkg} ({pkg_ctx['import_count']}x)")
            if pkg_ctx["common_co_imports"]:
                top_co = pkg_ctx["common_co_imports"][:5]
                co_strs = [f"{n} ({c}x)" for n, c in top_co]
                lines.append(f"      commonly with: {', '.join(co_strs)}")
        lines.append("")

    lines.append(f"## Top Package Co-occurrences (in same file)")
    lines.append("")
    for entry in result["package_cooccurrence"][:30]:
        lines.append(f"  {entry['package_a']} + {entry['package_b']} — {entry['files_together']} files")

    summary_path.write_text("\n".join(lines))

    click.echo(f"\nShared names (cross-package): {len(shared_names)}")
    click.echo(f"Package co-occurrence pairs: {len(result['package_cooccurrence'])}")
    click.echo(f"\nReport: {report_path}")
    click.echo(f"Summary: {summary_path}")


def _process_file_imports_batch(
    file_imports: list,
    ecosystem: str,
    name_pair_counts,
    name_cooccurrence,
    pkg_cooccurrence,
) -> None:
    """Process a batch of FileImports, updating the shared counters.

    This is extracted from the old monolithic loop to enable incremental
    processing (Fix 6: streaming).
    """
    from depnav.github_sampler import is_stdlib_package, is_stop_name

    for fi in file_imports:
        filtered_imports = [
            imp for imp in fi.imports
            if imp.package
            and not is_stop_name(imp.name)
            and not is_stdlib_package(imp.package, ecosystem)
        ]

        pairs = [(imp.name, imp.package) for imp in filtered_imports]
        for pair in pairs:
            name_pair_counts[pair] += 1

        # Name-level co-occurrence (cross-package pairs in the same file)
        sorted_pairs = sorted(set(pairs))
        for idx_a in range(len(sorted_pairs)):
            for idx_b in range(idx_a + 1, len(sorted_pairs)):
                a, b = sorted_pairs[idx_a], sorted_pairs[idx_b]
                if a[1] != b[1]:
                    name_cooccurrence[(a, b)] += 1

        # Package-level co-occurrence
        third_party_pkgs = sorted(
            pkg for pkg in fi.packages_imported
            if not is_stdlib_package(pkg, ecosystem)
        )
        for idx_a in range(len(third_party_pkgs)):
            for idx_b in range(idx_a + 1, len(third_party_pkgs)):
                pkg_cooccurrence[(third_party_pkgs[idx_a], third_party_pkgs[idx_b])] += 1


# --- Helpers ---


def _format_duration(seconds: float) -> str:
    """Format seconds as human-readable duration."""
    if seconds < 60:
        return f"{seconds:.0f}s"
    minutes = seconds / 60
    if minutes < 60:
        return f"{minutes:.0f}m"
    hours = minutes / 60
    return f"{hours:.1f}h"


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


def _generate_cross_visualization(analysis: dict, out: Path, suffix: str = ""):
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
        wc_path = out / f"wordcloud_cross_ecosystem{suffix}.png"
        generate_word_cloud(clashes, wc_path, title="Cross-Ecosystem Name Overlap", max_words=150)
        click.echo(f"  Cross-ecosystem word cloud: {wc_path}")
