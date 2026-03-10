"""Tests for co-occurrence analysis."""

from depnav.cooccurrence import build_cooccurrence_matrix, find_import_implications


def test_basic_cooccurrence():
    projects = [
        {"a", "b", "c"},
        {"a", "b"},
        {"a", "c"},
        {"d", "e"},
    ]
    entries = build_cooccurrence_matrix(projects, min_support=2, min_confidence=0.1)

    # a and b appear together in 2 projects
    ab = [e for e in entries if {e.package_a, e.package_b} == {"a", "b"}]
    assert len(ab) == 1
    assert ab[0].support == 2

    # a and c appear together in 2 projects
    ac = [e for e in entries if {e.package_a, e.package_b} == {"a", "c"}]
    assert len(ac) == 1
    assert ac[0].support == 2


def test_confidence_calculation():
    projects = [
        {"a", "b"},
        {"a", "b"},
        {"a", "c"},
        {"b", "d"},
    ]
    entries = build_cooccurrence_matrix(projects, min_support=1, min_confidence=0.1)
    ab = [e for e in entries if {e.package_a, e.package_b} == {"a", "b"}]
    assert len(ab) == 1
    # a appears in 3 projects, a+b in 2 → P(b|a) = 2/3
    assert abs(ab[0].confidence_a_to_b - 2 / 3) < 0.01


def test_min_support_filter():
    projects = [
        {"a", "b"},
        {"c", "d"},
    ]
    entries = build_cooccurrence_matrix(projects, min_support=2)
    assert len(entries) == 0  # no pair appears in 2+ projects


def test_import_implications():
    projects = [
        {"react", "react-dom", "webpack"},
        {"react", "react-dom", "vite"},
        {"react", "react-dom"},
        {"vue", "vuex"},
    ]
    implications = find_import_implications(projects, min_confidence=0.5, min_support=2)

    # react-dom always comes with react (confidence = 1.0)
    react_impl = [i for i in implications if i["if_present"] == "react-dom" and i["then_likely"] == "react"]
    assert len(react_impl) == 1
    assert react_impl[0]["confidence"] == 1.0
