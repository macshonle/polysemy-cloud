"""Tests for name clash detection."""

from depnav.clash import (
    build_name_frequency_map,
    detect_all_clashes,
    detect_project_clashes,
    score_clash_potential,
)
from depnav.models import ClashReport, CooccurrenceEntry, ExportedName


def _make_exports(pkg: str, names: list[tuple[str, str]]) -> list[ExportedName]:
    return [ExportedName(name=n, kind=k, package=pkg, module_path=f"{pkg}/mod.py") for n, k in names]


def test_detect_clashes_basic():
    all_exports = {
        "pkg_a": _make_exports("pkg_a", [("Client", "class"), ("connect", "function")]),
        "pkg_b": _make_exports("pkg_b", [("Client", "class"), ("query", "function")]),
        "pkg_c": _make_exports("pkg_c", [("Server", "class"), ("query", "function")]),
    }
    clashes = detect_all_clashes(all_exports)
    names = {c.name for c in clashes}
    assert "Client" in names
    assert "query" in names
    assert "Server" not in names  # only in one package
    assert "connect" not in names  # only in one package


def test_clash_frequency_ordering():
    all_exports = {
        "a": _make_exports("a", [("Foo", "class")]),
        "b": _make_exports("b", [("Foo", "class"), ("Bar", "class")]),
        "c": _make_exports("c", [("Foo", "class"), ("Bar", "class")]),
        "d": _make_exports("d", [("Foo", "class")]),
    }
    clashes = detect_all_clashes(all_exports)
    assert clashes[0].name == "Foo"
    assert clashes[0].frequency == 4
    assert clashes[1].name == "Bar"
    assert clashes[1].frequency == 2


def test_trivial_names_filtered():
    all_exports = {
        "a": _make_exports("a", [("__version__", "variable"), ("Real", "class")]),
        "b": _make_exports("b", [("__version__", "variable"), ("Real", "class")]),
    }
    clashes = detect_all_clashes(all_exports)
    names = {c.name for c in clashes}
    assert "__version__" not in names
    assert "Real" in names


def test_project_clashes():
    all_exports = {
        "dep1": _make_exports("dep1", [("Client", "class")]),
        "dep2": _make_exports("dep2", [("Client", "class")]),
        "other": _make_exports("other", [("Client", "class")]),
    }
    project_clashes = detect_project_clashes(["dep1", "dep2"], all_exports)
    assert len(project_clashes) == 1
    assert project_clashes[0].name == "Client"
    assert set(project_clashes[0].packages) == {"dep1", "dep2"}


def test_score_clash_potential():
    clashes = [
        ClashReport(name="Client", packages=["a", "b"], kind="class", frequency=2),
    ]
    cooc = [
        CooccurrenceEntry(package_a="a", package_b="b",
                          confidence_a_to_b=0.1, confidence_b_to_a=0.2, support=3),
    ]
    scored = score_clash_potential(clashes, cooc)
    assert scored[0].actual_cooccurrence_rate > 0
    assert scored[0].avoidance_score > 0.5  # low co-occurrence = high avoidance


def test_name_frequency_map():
    all_exports = {
        "a": _make_exports("a", [("Client", "class"), ("unique_a", "function")]),
        "b": _make_exports("b", [("Client", "class"), ("unique_b", "function")]),
    }
    freq = build_name_frequency_map(all_exports)
    assert freq["Client"]["count"] == 2
    assert set(freq["Client"]["packages"]) == {"a", "b"}
    assert freq["unique_a"]["count"] == 1
