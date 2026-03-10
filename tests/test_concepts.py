"""Tests for cross-ecosystem concept analysis."""

import json
from pathlib import Path

from depnav.concepts import build_cross_ecosystem_analysis, generate_concept_report


def _make_report(ecosystem: str, packages: list[dict]) -> dict:
    """Build a minimal scan-top report dict for testing."""
    return {
        "metadata": {
            "ecosystem": ecosystem,
            "packages_analyzed": len(packages),
            "total_unique_names": sum(len(p.get("exported_names", [])) for p in packages),
            "total_clashing_names": 0,
        },
        "packages": packages,
    }


def _make_pkg(name: str, exports: list[tuple[str, str]]) -> dict:
    return {
        "name": name,
        "dependencies": [],
        "exported_names": [
            {"name": n, "kind": k, "module": f"{name}/mod"} for n, k in exports
        ],
    }


# --- Tests ---


def test_finds_cross_ecosystem_names():
    pypi_report = _make_report("pypi", [
        _make_pkg("requests", [("Client", "class"), ("get", "function")]),
        _make_pkg("httpx", [("Client", "class"), ("Response", "class")]),
    ])
    npm_report = _make_report("npm", [
        _make_pkg("axios", [("Client", "class"), ("request", "function")]),
        _make_pkg("node-fetch", [("Response", "class"), ("fetch", "function")]),
    ])

    analysis = build_cross_ecosystem_analysis([pypi_report, npm_report])
    cross_names = analysis["cross_ecosystem_names"]

    assert "Client" in cross_names
    assert "Response" in cross_names
    # "get" only in pypi, "fetch" only in npm
    assert "get" not in cross_names
    assert "fetch" not in cross_names


def test_cross_ecosystem_per_ecosystem_breakdown():
    pypi_report = _make_report("pypi", [
        _make_pkg("pkg_a", [("Vector", "class")]),
    ])
    npm_report = _make_report("npm", [
        _make_pkg("pkg_b", [("Vector", "class")]),
    ])

    analysis = build_cross_ecosystem_analysis([pypi_report, npm_report])
    vec = analysis["cross_ecosystem_names"]["Vector"]

    assert sorted(vec["ecosystems"]) == ["npm", "pypi"]
    assert vec["total_packages"] == 2
    assert "pypi" in vec["per_ecosystem"]
    assert "npm" in vec["per_ecosystem"]
    assert "pkg_a" in vec["per_ecosystem"]["pypi"]["packages"]
    assert "pkg_b" in vec["per_ecosystem"]["npm"]["packages"]


def test_concept_clusters_built():
    # Two packages export "Client" with overlapping colocated names
    pypi_report = _make_report("pypi", [
        _make_pkg("http_lib", [("Client", "class"), ("Request", "class"), ("Response", "class"), ("Timeout", "class")]),
    ])
    npm_report = _make_report("npm", [
        _make_pkg("http_client", [("Client", "class"), ("Request", "class"), ("Response", "class"), ("Headers", "class")]),
    ])

    analysis = build_cross_ecosystem_analysis([pypi_report, npm_report])
    client_info = analysis["cross_ecosystem_names"]["Client"]

    assert len(client_info["concept_clusters"]) >= 1
    cluster = client_info["concept_clusters"][0]
    assert cluster["anchor_name"] == "Client"
    assert cluster["suggested_concept"] == ""  # left for LLM
    # Should have colocated names like Request, Response
    assert len(cluster["colocated_names"]) > 0


def test_ambiguity_score_increases_with_distinct_clusters():
    # Two very different contexts for "Model"
    pypi_report = _make_report("pypi", [
        _make_pkg("ml_lib", [("Model", "class"), ("Tensor", "class"), ("Loss", "class"), ("Optimizer", "class")]),
    ])
    npm_report = _make_report("npm", [
        _make_pkg("orm_lib", [("Model", "class"), ("Schema", "class"), ("Migration", "class"), ("Query", "class")]),
    ])

    analysis = build_cross_ecosystem_analysis([pypi_report, npm_report])
    model = analysis["cross_ecosystem_names"]["Model"]

    # With distinct colocated sets, should form separate clusters
    assert model["concept_ambiguity_score"] > 0


def test_research_data_fields():
    pypi_report = _make_report("pypi", [
        _make_pkg("a", [("Client", "class"), ("unique_py", "function")]),
    ])
    npm_report = _make_report("npm", [
        _make_pkg("b", [("Client", "class"), ("unique_js", "function")]),
    ])

    analysis = build_cross_ecosystem_analysis([pypi_report, npm_report])
    rd = analysis["research_data"]

    assert rd["names_in_multiple_ecosystems"] == 1  # only "Client"
    assert rd["concept_cluster_count"] >= 0
    assert "identifier_clash_rate" in rd
    assert "avg_concept_ambiguity" in rd
    assert "concept_clash_comparison" in rd
    assert isinstance(rd["concept_clash_comparison"], str)
    assert len(rd["concept_clash_comparison"]) > 0


def test_generate_concept_report_writes_files(tmp_path):
    pypi_report = _make_report("pypi", [
        _make_pkg("a", [("Client", "class"), ("Request", "class")]),
    ])
    npm_report = _make_report("npm", [
        _make_pkg("b", [("Client", "class"), ("fetch", "function")]),
    ])

    analysis = build_cross_ecosystem_analysis([pypi_report, npm_report])

    report_path = tmp_path / "report.json"
    summary_path = tmp_path / "summary.txt"

    generate_concept_report(analysis, report_path, summary_path)

    assert report_path.exists()
    assert summary_path.exists()

    # Verify JSON is valid
    data = json.loads(report_path.read_text())
    assert "research_data" in data
    assert "cross_ecosystem_names" in data

    # Verify summary has expected sections
    summary = summary_path.read_text()
    assert "Cross-Ecosystem Concept Analysis Report" in summary
    assert "suggested_concept" in summary


def test_three_ecosystem_analysis():
    reports = [
        _make_report("pypi", [_make_pkg("py_http", [("Client", "class"), ("Session", "class")])]),
        _make_report("npm", [_make_pkg("js_http", [("Client", "class"), ("fetch", "function")])]),
        _make_report("maven", [_make_pkg("java_http", [("Client", "class"), ("Builder", "class")])]),
    ]

    analysis = build_cross_ecosystem_analysis(reports)
    client = analysis["cross_ecosystem_names"]["Client"]

    assert len(client["ecosystems"]) == 3
    assert client["total_packages"] == 3
    assert "pypi" in client["per_ecosystem"]
    assert "npm" in client["per_ecosystem"]
    assert "maven" in client["per_ecosystem"]


def test_no_cross_names_when_disjoint():
    pypi_report = _make_report("pypi", [
        _make_pkg("a", [("PythonOnly", "class")]),
    ])
    npm_report = _make_report("npm", [
        _make_pkg("b", [("JavaScriptOnly", "class")]),
    ])

    analysis = build_cross_ecosystem_analysis([pypi_report, npm_report])
    assert len(analysis["cross_ecosystem_names"]) == 0
    assert analysis["research_data"]["names_in_multiple_ecosystems"] == 0
