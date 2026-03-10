"""Tests for registry dependency parsing (unit tests with known data)."""

from depnav.registry import _strip_version_spec


def test_strip_simple_dep():
    assert _strip_version_spec("requests>=2.0") == "requests"
    assert _strip_version_spec("urllib3<3,>=1.21.1") == "urllib3"
    assert _strip_version_spec("certifi>=2017.4.17") == "certifi"


def test_strip_hyphenated_dep():
    assert _strip_version_spec("charset-normalizer<4,>=2") == "charset_normalizer"
    assert _strip_version_spec("python-dateutil>=2.1") == "python_dateutil"


def test_strip_extras_filtered():
    assert _strip_version_spec('PySocks!=1.5.7,>=1.5.6; extra == "socks"') is None
    assert _strip_version_spec('chardet<6; extra == "use-chardet-on-py3"') is None


def test_strip_bare_name():
    assert _strip_version_spec("click") == "click"
    assert _strip_version_spec("flask") == "flask"


def test_strip_empty():
    assert _strip_version_spec("") is None
    assert _strip_version_spec("  ") is None
