"""Visualization: word clouds, heatmaps, and co-occurrence graphs."""

from __future__ import annotations

from pathlib import Path

import matplotlib
matplotlib.use("Agg")  # Non-interactive backend
import matplotlib.pyplot as plt
import matplotlib.colors as mcolors
import networkx as nx
import numpy as np
from wordcloud import WordCloud

from depnav.models import ClashReport, CooccurrenceEntry


def generate_word_cloud(
    clashes: list[ClashReport],
    output_path: Path,
    title: str = "Ecosystem Name Frequency",
    max_words: int = 200,
) -> None:
    """Generate a word cloud where word size = number of packages exporting that name."""
    if not clashes:
        return

    frequencies = {c.name: c.frequency for c in clashes}

    def color_func(word, font_size, position, orientation, random_state=None, **kwargs):
        freq = frequencies.get(word, 1)
        max_freq = max(frequencies.values())
        ratio = freq / max_freq
        # Red for high clash count, blue for low
        r = int(200 * ratio + 55)
        g = int(50 * (1 - ratio))
        b = int(200 * (1 - ratio) + 55)
        return f"rgb({r},{g},{b})"

    wc = WordCloud(
        width=1600,
        height=900,
        background_color="white",
        max_words=max_words,
        color_func=color_func,
        relative_scaling=0.5,
    )
    wc.generate_from_frequencies(frequencies)

    fig, ax = plt.subplots(figsize=(16, 9))
    ax.imshow(wc, interpolation="bilinear")
    ax.set_title(title, fontsize=20, fontweight="bold")
    ax.axis("off")

    output_path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(output_path, dpi=150, bbox_inches="tight")
    plt.close(fig)


def generate_clash_heatmap(
    clashes: list[ClashReport],
    output_path: Path,
    max_names: int = 40,
    max_packages: int = 30,
    title: str = "Name Clash Heatmap",
) -> None:
    """Generate a heatmap: packages (Y) vs clashing names (X), colored if package exports that name."""
    if not clashes:
        return

    # Select top clashes
    top_clashes = clashes[:max_names]

    # Collect all packages involved
    all_packages: set[str] = set()
    for c in top_clashes:
        all_packages.update(c.packages)
    packages = sorted(all_packages)[:max_packages]
    names = [c.name for c in top_clashes]

    # Build matrix
    matrix = np.zeros((len(packages), len(names)))
    pkg_idx = {p: i for i, p in enumerate(packages)}
    for j, clash in enumerate(top_clashes):
        for pkg in clash.packages:
            if pkg in pkg_idx:
                matrix[pkg_idx[pkg], j] = 1

    fig, ax = plt.subplots(figsize=(max(12, len(names) * 0.5), max(8, len(packages) * 0.4)))
    cmap = mcolors.ListedColormap(["#f0f0f0", "#d62728"])
    ax.imshow(matrix, cmap=cmap, aspect="auto", interpolation="nearest")

    ax.set_xticks(range(len(names)))
    ax.set_xticklabels(names, rotation=90, ha="center", fontsize=8)
    ax.set_yticks(range(len(packages)))
    ax.set_yticklabels(packages, fontsize=8)
    ax.set_title(title, fontsize=16, fontweight="bold")
    ax.set_xlabel("Exported Name")
    ax.set_ylabel("Package")

    output_path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(output_path, dpi=150, bbox_inches="tight")
    plt.close(fig)


def generate_cooccurrence_graph(
    entries: list[CooccurrenceEntry],
    output_path: Path,
    max_edges: int = 100,
    title: str = "Package Co-occurrence Graph",
) -> None:
    """Generate a graph visualization of package co-occurrence."""
    if not entries:
        return

    G = nx.Graph()
    top_entries = entries[:max_edges]

    for entry in top_entries:
        avg_conf = (entry.confidence_a_to_b + entry.confidence_b_to_a) / 2
        G.add_edge(
            entry.package_a,
            entry.package_b,
            weight=avg_conf,
            support=entry.support,
        )

    if G.number_of_nodes() == 0:
        return

    fig, ax = plt.subplots(figsize=(16, 12))

    pos = nx.spring_layout(G, k=2, iterations=50, seed=42)

    # Draw edges with width proportional to confidence
    edges = G.edges(data=True)
    weights = [d["weight"] * 3 for _, _, d in edges]
    nx.draw_networkx_edges(G, pos, alpha=0.3, width=weights, edge_color="#999999", ax=ax)

    # Draw nodes with size proportional to degree
    degrees = dict(G.degree())
    node_sizes = [300 + degrees[n] * 100 for n in G.nodes()]
    nx.draw_networkx_nodes(G, pos, node_size=node_sizes, node_color="#1f77b4", alpha=0.7, ax=ax)

    # Labels
    nx.draw_networkx_labels(G, pos, font_size=7, font_weight="bold", ax=ax)

    ax.set_title(title, fontsize=16, fontweight="bold")
    ax.axis("off")

    output_path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(output_path, dpi=150, bbox_inches="tight")
    plt.close(fig)
