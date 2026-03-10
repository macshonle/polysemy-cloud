"""Tests for Node.js export extraction."""

import json
import tempfile
from pathlib import Path

from depnav.analyzer_node import extract_node_exports


def _make_node_package(tmp: Path, files: dict[str, str], pkg_json: dict | None = None) -> Path:
    """Create a fake Node package in a temp directory."""
    if pkg_json is None:
        pkg_json = {"name": "test-pkg", "main": "index.js"}
    files["package.json"] = json.dumps(pkg_json)
    for filename, content in files.items():
        filepath = tmp / filename
        filepath.parent.mkdir(parents=True, exist_ok=True)
        filepath.write_text(content)
    return tmp


def test_commonjs_named_exports():
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        source = _make_node_package(tmp, {
            "index.js": """
exports.Router = require('./router');
exports.createServer = function() {};
exports.utils = {};
""",
        })
        exports = extract_node_exports(source, "test-pkg")
        names = {e.name for e in exports}
        assert "Router" in names
        assert "createServer" in names
        assert "utils" in names


def test_commonjs_object_exports():
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        source = _make_node_package(tmp, {
            "index.js": """
module.exports = {
    Client,
    Connection,
    Pool,
};
""",
        })
        exports = extract_node_exports(source, "test-pkg")
        names = {e.name for e in exports}
        assert "Client" in names
        assert "Connection" in names
        assert "Pool" in names


def test_esm_exports():
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        source = _make_node_package(tmp, {
            "index.mjs": """
export function createApp() {}
export class Router {}
export const VERSION = '1.0.0';
export type Config = {};
export interface Handler {}
""",
        }, pkg_json={"name": "test-pkg", "main": "index.mjs"})
        exports = extract_node_exports(source, "test-pkg")
        names = {e.name for e in exports}
        kinds = {e.name: e.kind for e in exports}

        assert "createApp" in names
        assert kinds["createApp"] == "function"
        assert "Router" in names
        assert kinds["Router"] == "class"
        assert "VERSION" in names
        assert "Config" in names
        assert "Handler" in names


def test_esm_export_list():
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        source = _make_node_package(tmp, {
            "index.js": """
const foo = 1;
const bar = 2;
export { foo, bar as baz };
""",
        })
        exports = extract_node_exports(source, "test-pkg")
        names = {e.name for e in exports}
        assert "foo" in names
        assert "baz" in names  # renamed export


def test_esm_default_export():
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        source = _make_node_package(tmp, {
            "index.js": """
export default class Application {}
""",
        })
        exports = extract_node_exports(source, "test-pkg")
        names = {e.name for e in exports}
        assert "Application" in names


def test_empty_package():
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        source = _make_node_package(tmp, {
            "index.js": "// empty module\n",
        })
        exports = extract_node_exports(source, "test-pkg")
        assert exports == []
