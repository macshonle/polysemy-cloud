"""Python export extraction using the ast module."""

from __future__ import annotations

import ast
import re
from pathlib import Path

from depnav.models import ExportedName


def extract_python_exports(source_dir: Path, package_name: str) -> list[ExportedName]:
    """Extract exported names from a Python package source directory.

    Looks for the package directory, checks __all__ in __init__.py,
    and falls back to walking all .py files for top-level definitions.
    """
    pkg_dir = _find_package_dir(source_dir, package_name)
    if not pkg_dir:
        # Maybe it's a single-module package (e.g., six.py)
        return _extract_from_single_module(source_dir, package_name)

    # Check for __all__ in __init__.py
    init_file = pkg_dir / "__init__.py"
    if init_file.exists():
        all_names = _extract_dunder_all(init_file)
        if all_names:
            return _resolve_all_names(pkg_dir, package_name, all_names)

    # Walk all .py files and collect top-level definitions
    exports = []
    for py_file in sorted(pkg_dir.rglob("*.py")):
        rel_path = str(py_file.relative_to(source_dir))
        exports.extend(_extract_from_file(py_file, package_name, rel_path))

    return exports


def _find_package_dir(source_dir: Path, package_name: str) -> Path | None:
    """Find the main package directory within an extracted source tree."""
    normalized = package_name.lower().replace("-", "_").replace(".", "_")

    # Direct match
    for child in source_dir.iterdir():
        if child.is_dir() and child.name.lower().replace("-", "_") == normalized:
            if (child / "__init__.py").exists():
                return child

    # Search one level deeper (tarballs often have a top-level dir like package-1.0.0/)
    for top_dir in source_dir.iterdir():
        if not top_dir.is_dir():
            continue
        for child in top_dir.iterdir():
            if child.is_dir() and child.name.lower().replace("-", "_") == normalized:
                if (child / "__init__.py").exists():
                    return child

    # Try src/ layout
    for top_dir in source_dir.iterdir():
        if not top_dir.is_dir():
            continue
        src_dir = top_dir / "src"
        if src_dir.is_dir():
            for child in src_dir.iterdir():
                if child.is_dir() and child.name.lower().replace("-", "_") == normalized:
                    if (child / "__init__.py").exists():
                        return child

    return None


def _extract_from_single_module(source_dir: Path, package_name: str) -> list[ExportedName]:
    """Handle single-file modules like six.py."""
    normalized = package_name.lower().replace("-", "_")
    for py_file in source_dir.rglob(f"{normalized}.py"):
        rel_path = str(py_file.relative_to(source_dir))
        return _extract_from_file(py_file, package_name, rel_path)
    return []


def _extract_dunder_all(init_file: Path) -> list[str] | None:
    """Extract __all__ list from a Python file, if defined."""
    try:
        tree = ast.parse(init_file.read_text(errors="replace"))
    except SyntaxError:
        return None

    for node in ast.walk(tree):
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name) and target.id == "__all__":
                    if isinstance(node.value, (ast.List, ast.Tuple)):
                        names = []
                        for elt in node.value.elts:
                            if isinstance(elt, ast.Constant) and isinstance(elt.value, str):
                                names.append(elt.value)
                        if names:
                            return names
    return None


def _resolve_all_names(
    pkg_dir: Path, package_name: str, all_names: list[str]
) -> list[ExportedName]:
    """Given __all__ names, try to determine their kind by searching the package."""
    # Build a lookup of all definitions in the package
    definitions: dict[str, tuple[str, str]] = {}  # name -> (kind, rel_path)

    source_root = pkg_dir.parent
    for py_file in sorted(pkg_dir.rglob("*.py")):
        rel_path = str(py_file.relative_to(source_root))
        try:
            tree = ast.parse(py_file.read_text(errors="replace"))
        except SyntaxError:
            continue
        for node in ast.iter_child_nodes(tree):
            if isinstance(node, ast.ClassDef):
                definitions[node.name] = ("class", rel_path)
            elif isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
                definitions[node.name] = ("function", rel_path)
            elif isinstance(node, ast.Assign):
                for target in node.targets:
                    if isinstance(target, ast.Name):
                        kind = _classify_assignment(target.id, node)
                        definitions[target.id] = (kind, rel_path)

    exports = []
    init_rel = str(pkg_dir.relative_to(source_root) / "__init__.py")
    for name in all_names:
        if name.startswith("_"):
            continue
        kind, rel_path = definitions.get(name, ("variable", init_rel))
        exports.append(ExportedName(name=name, kind=kind, package=package_name, module_path=rel_path))

    return exports


def _extract_from_file(py_file: Path, package_name: str, rel_path: str) -> list[ExportedName]:
    """Extract top-level class, function, constant, and type definitions from a .py file."""
    try:
        source = py_file.read_text(errors="replace")
        tree = ast.parse(source)
    except SyntaxError:
        return []

    exports = []
    for node in ast.iter_child_nodes(tree):
        if isinstance(node, ast.ClassDef):
            if not node.name.startswith("_"):
                exports.append(
                    ExportedName(name=node.name, kind="class", package=package_name, module_path=rel_path)
                )
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            if not node.name.startswith("_"):
                exports.append(
                    ExportedName(name=node.name, kind="function", package=package_name, module_path=rel_path)
                )
        elif isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name) and not target.id.startswith("_"):
                    kind = _classify_assignment(target.id, node)
                    exports.append(
                        ExportedName(name=target.id, kind=kind, package=package_name, module_path=rel_path)
                    )

    return exports


def _classify_assignment(name: str, node: ast.Assign) -> str:
    """Classify an assignment as constant, type, or variable."""
    # UPPER_CASE = constant
    if re.match(r"^[A-Z][A-Z0-9_]+$", name):
        return "constant"

    # TypeVar / TypeAlias patterns
    if isinstance(node.value, ast.Call):
        if isinstance(node.value.func, ast.Name):
            if node.value.func.id in ("TypeVar", "TypeAlias", "NewType", "ParamSpec", "TypeVarTuple"):
                return "type"
        elif isinstance(node.value.func, ast.Attribute):
            if node.value.func.attr in ("TypeVar", "TypeAlias", "NewType"):
                return "type"

    return "variable"
