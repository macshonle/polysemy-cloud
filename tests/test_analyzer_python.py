"""Tests for Python AST export extraction."""

import tempfile
from pathlib import Path

from depnav.analyzer_python import extract_python_exports


def _make_package(tmp: Path, name: str, files: dict[str, str]) -> Path:
    """Create a fake Python package in a temp directory."""
    pkg_dir = tmp / name
    pkg_dir.mkdir(parents=True)
    for filename, content in files.items():
        filepath = pkg_dir / filename
        filepath.parent.mkdir(parents=True, exist_ok=True)
        filepath.write_text(content)
    return tmp


def test_extract_classes_and_functions():
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        source = _make_package(tmp, "mypkg", {
            "__init__.py": "",
            "core.py": """
class MyClass:
    pass

class _PrivateClass:
    pass

def my_function():
    pass

def _private_func():
    pass

async def async_handler():
    pass
""",
        })
        exports = extract_python_exports(source, "mypkg")
        names = {e.name for e in exports}
        assert "MyClass" in names
        assert "my_function" in names
        assert "async_handler" in names
        assert "_PrivateClass" not in names
        assert "_private_func" not in names


def test_extract_constants_and_types():
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        source = _make_package(tmp, "mypkg", {
            "__init__.py": "",
            "constants.py": """
MAX_RETRIES = 3
DEFAULT_TIMEOUT = 30
_INTERNAL = "hidden"

from typing import TypeVar
T = TypeVar("T")
""",
        })
        exports = extract_python_exports(source, "mypkg")
        names = {e.name for e in exports}
        kinds = {e.name: e.kind for e in exports}

        assert "MAX_RETRIES" in names
        assert kinds["MAX_RETRIES"] == "constant"
        assert "DEFAULT_TIMEOUT" in names
        assert "_INTERNAL" not in names
        assert "T" in names
        assert kinds["T"] == "type"


def test_dunder_all():
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        source = _make_package(tmp, "mypkg", {
            "__init__.py": """
__all__ = ["PublicClass", "public_func"]
""",
            "impl.py": """
class PublicClass:
    pass

class HiddenClass:
    pass

def public_func():
    pass

def hidden_func():
    pass
""",
        })
        exports = extract_python_exports(source, "mypkg")
        names = {e.name for e in exports}
        assert "PublicClass" in names
        assert "public_func" in names
        assert "HiddenClass" not in names
        assert "hidden_func" not in names


def test_empty_package():
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        source = _make_package(tmp, "mypkg", {
            "__init__.py": "",
        })
        exports = extract_python_exports(source, "mypkg")
        assert exports == []


def test_syntax_error_resilience():
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        source = _make_package(tmp, "mypkg", {
            "__init__.py": "",
            "bad.py": "def this is not valid python {{{{",
            "good.py": "class GoodClass: pass",
        })
        exports = extract_python_exports(source, "mypkg")
        names = {e.name for e in exports}
        assert "GoodClass" in names
