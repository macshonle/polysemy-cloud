"""GitHub code search sampler — find real-world import co-occurrences.

Uses the GitHub REST API code search endpoint to find files that import
specific packages, then extracts all imports from those files to build
name-level co-occurrence data.

Authentication is resolved automatically in this order:
  1. ``gh`` CLI (if installed and authenticated — no setup needed)
  2. ``GITHUB_TOKEN`` environment variable
  3. Unauthenticated (heavily rate-limited — not recommended)
"""

from __future__ import annotations

import json as _json
import os
import re
import shutil
import subprocess
import time
from dataclasses import dataclass, field
from pathlib import Path

import httpx

from depnav.log import get_logger

log = get_logger(__name__)

GITHUB_API = "https://api.github.com"
# GitHub code search: 10 requests/minute for authenticated users
SEARCH_RATE_LIMIT_DELAY = 6.5  # seconds between search API calls
CONTENT_RATE_LIMIT_DELAY = 0.5  # seconds between content fetches
REQUEST_TIMEOUT = 30.0
# Retry settings for httpx fallback path
MAX_SEARCH_RETRIES = 3
BACKOFF_BASE = 2.0  # seconds
BACKOFF_CAP = 120.0  # seconds


# ---------------------------------------------------------------------------
# gh CLI detection and helpers
# ---------------------------------------------------------------------------

def _gh_available() -> bool:
    """Return True if the ``gh`` CLI is installed and authenticated."""
    gh = shutil.which("gh")
    if not gh:
        return False
    try:
        proc = subprocess.run(
            [gh, "auth", "status"],
            capture_output=True, timeout=10,
        )
        return proc.returncode == 0
    except (subprocess.TimeoutExpired, OSError):
        return False


# Cache the result so we only probe once per process.
_USE_GH: bool | None = None


def _should_use_gh() -> bool:
    global _USE_GH
    if _USE_GH is None:
        _USE_GH = _gh_available()
    return _USE_GH


def _gh_api_get(endpoint: str, params: dict | None = None) -> dict | None:
    """Call ``gh api --method GET`` and return parsed JSON, or *None* on failure.

    Using ``--method GET`` is essential: without it, ``-f`` flags cause
    ``gh api`` to switch to POST, which breaks read-only endpoints like
    ``/search/code``.
    """
    gh = shutil.which("gh")
    if not gh:
        return None
    cmd = [
        gh, "api", "--method", "GET", endpoint,
        "--header", "Accept: application/vnd.github.v3+json",
    ]
    for key, value in (params or {}).items():
        cmd += ["-f", f"{key}={value}"]
    try:
        proc = subprocess.run(
            cmd, capture_output=True, text=True,
            timeout=REQUEST_TIMEOUT + 5,
        )
        if proc.returncode != 0:
            return None
        return _json.loads(proc.stdout)
    except (subprocess.TimeoutExpired, OSError, _json.JSONDecodeError):
        return None


def _gh_fetch_blob(repo: str, path: str) -> str | None:
    """Fetch file content via ``gh api /repos/{repo}/contents/{path}``.

    This works for any file accessible through the GitHub API and handles
    auth automatically via the ``gh`` credential store.
    """
    gh = shutil.which("gh")
    if not gh:
        return None
    import base64

    api_path = f"/repos/{repo}/contents/{path}"
    try:
        proc = subprocess.run(
            [gh, "api", "--method", "GET", api_path],
            capture_output=True, text=True,
            timeout=REQUEST_TIMEOUT + 5,
        )
        if proc.returncode != 0:
            return None
        data = _json.loads(proc.stdout)
        if data.get("encoding") == "base64":
            return base64.b64decode(data["content"]).decode("utf-8", errors="replace")
    except (subprocess.TimeoutExpired, OSError, _json.JSONDecodeError,
            KeyError, UnicodeDecodeError):
        pass
    return None


# ---------------------------------------------------------------------------
# Stdlib / built-in package sets and name stop words
# ---------------------------------------------------------------------------

# Python standard library modules (the most commonly imported ones).
# This doesn't need to be exhaustive — just enough to filter noise.
_PYTHON_STDLIB: frozenset[str] = frozenset({
    # Pseudo-modules / always present
    "__future__", "__main__", "__builtin__", "__builtins__",
    # Core / always-imported
    "abc", "argparse", "ast", "asyncio", "atexit", "base64",
    "bisect", "builtins",
    "calendar", "cgi", "cmath", "cmd", "code", "codecs",
    "collections", "colorsys", "compileall", "concurrent",
    "configparser", "contextlib", "contextvars", "copy", "copyreg",
    "csv", "ctypes", "curses",
    "dataclasses", "datetime", "dbm", "decimal", "difflib", "dis",
    "distutils", "doctest",
    "email", "encodings", "enum", "errno",
    "faulthandler", "fcntl", "filecmp", "fileinput", "fnmatch",
    "fractions", "ftplib", "functools",
    "gc", "getopt", "getpass", "gettext", "glob", "grp", "gzip",
    "hashlib", "heapq", "hmac", "html", "http",
    "idlelib", "imaplib", "imghdr", "imp", "importlib", "inspect",
    "io", "ipaddress", "itertools",
    "json",
    "keyword",
    "lib2to3", "linecache", "locale", "logging", "lzma",
    "mailbox", "mailcap", "marshal", "math", "mimetypes", "mmap",
    "modulefinder", "multiprocessing",
    "netrc", "numbers",
    "operator", "optparse", "os",
    "pathlib", "pdb", "pickle", "pickletools", "pipes", "pkgutil",
    "platform", "plistlib", "poplib", "posixpath", "pprint",
    "profile", "pstats", "pty", "pwd", "py_compile", "pyclbr",
    "pydoc",
    "queue", "quopri",
    "random", "re", "readline", "reprlib", "rlcompleter", "runpy",
    "sched", "secrets", "select", "selectors", "shelve", "shlex",
    "shutil", "signal", "site", "smtpd", "smtplib", "sndhdr",
    "socket", "socketserver", "sqlite3", "ssl", "stat",
    "statistics", "string", "struct", "subprocess", "sunau",
    "symtable", "sys", "sysconfig", "syslog",
    "tabnanny", "tarfile", "telnetlib", "tempfile", "termios",
    "test", "textwrap", "threading", "time", "timeit", "tkinter",
    "token", "tokenize", "tomllib", "trace", "traceback",
    "tracemalloc", "tty", "turtle", "turtledemo", "types",
    "typing",
    "unicodedata", "unittest", "urllib", "uu", "uuid",
    "venv",
    "warnings", "wave", "weakref", "webbrowser",
    "xml", "xmlrpc",
    "zipapp", "zipfile", "zipimport", "zlib",
    # Also catch sub-packages used as top-level import names
    "posixpath", "ntpath", "genericpath",
    "collections_abc",
    # typing_extensions is third-party but acts like stdlib
    "typing_extensions",
})

# Node.js built-in modules
_NODE_BUILTINS: frozenset[str] = frozenset({
    "assert", "async_hooks", "buffer", "child_process", "cluster",
    "console", "constants", "crypto",
    "dgram", "diagnostics_channel", "dns", "domain",
    "events",
    "fs",
    "http", "http2", "https",
    "inspector",
    "module",
    "net",
    "os",
    "path", "perf_hooks", "process", "punycode",
    "querystring",
    "readline", "repl",
    "stream", "string_decoder",
    "timers", "tls", "trace_events", "tty",
    "url", "util",
    "v8", "vm",
    "wasi", "worker_threads",
    "zlib",
    # Node also allows "node:<name>" prefix; we strip it in the extractor
})

# Java standard library top-level packages
_JAVA_STDLIB: frozenset[str] = frozenset({
    "java", "javax", "jdk", "sun", "com.sun",
})

# Swift / Apple SDK frameworks (the most common ones)
_SWIFT_FRAMEWORKS: frozenset[str] = frozenset({
    "Foundation", "UIKit", "AppKit", "SwiftUI", "Combine",
    "CoreData", "CoreGraphics", "CoreLocation", "CoreImage",
    "CoreText", "CoreAnimation", "CoreFoundation", "CoreML",
    "MapKit", "Metal", "MetalKit", "SceneKit", "SpriteKit",
    "AVFoundation", "AVKit", "ARKit", "GameKit", "GameplayKit",
    "HealthKit", "HomeKit", "CloudKit", "StoreKit", "WatchKit",
    "Accelerate", "Security", "CryptoKit", "LocalAuthentication",
    "Network", "MultipeerConnectivity",
    "Photos", "PhotosUI", "Vision", "NaturalLanguage",
    "UserNotifications", "NotificationCenter",
    "WebKit", "SafariServices", "AuthenticationServices",
    "Contacts", "ContactsUI", "EventKit", "EventKitUI",
    "MessageUI", "Messages",
    "os", "Darwin", "ObjectiveC", "Swift", "Dispatch",
    "XCTest", "XCUITest",
})


def is_stdlib_package(package: str, ecosystem: str) -> bool:
    """Return True if *package* is a standard-library / built-in module."""
    if ecosystem == "pypi":
        return package in _PYTHON_STDLIB
    elif ecosystem == "npm":
        clean = package.removeprefix("node:")
        return clean in _NODE_BUILTINS
    elif ecosystem == "maven":
        return any(package.startswith(prefix) for prefix in _JAVA_STDLIB)
    elif ecosystem == "cocoapods":
        return package in _SWIFT_FRAMEWORKS
    return False


# Names that are low-signal for polysemy analysis.
# These appear so frequently and generically that co-occurrence with them
# tells us nothing interesting.
STOP_NAMES: frozenset[str] = frozenset({
    # --- Python typing constructs ---
    "Any", "Dict", "FrozenSet", "List", "Optional", "Set", "Tuple",
    "Type", "Union", "Callable", "Sequence", "Mapping", "MutableMapping",
    "MutableSequence", "MutableSet", "Iterator", "Iterable", "Generator",
    "Coroutine", "Awaitable", "AsyncIterator", "AsyncIterable",
    "ClassVar", "Final", "Literal", "TypeVar", "TypeAlias",
    "Protocol", "runtime_checkable", "overload", "cast", "no_type_check",
    "NamedTuple", "TypedDict", "Generic", "IO", "TextIO", "BinaryIO",
    "Pattern", "Match", "AnyStr",
    # --- Python abc / dataclass / enum re-exports ---
    "ABC", "ABCMeta", "abstractmethod",
    "dataclass", "field",
    "Enum", "IntEnum", "StrEnum", "Flag", "IntFlag", "auto",
    # --- Python logging level names (re-exported everywhere) ---
    "DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL",
    # --- Trivial / ubiquitous short names ---
    "T", "K", "V", "R", "E", "S", "U", "P",
    # --- Common stdlib names that leak through as "names" ---
    "os", "sys", "re", "json", "math", "time", "logging",
    "path", "print", "open", "range", "len", "str", "int",
    "float", "bool", "list", "dict", "set", "tuple", "type",
    "None", "True", "False",
    "self", "cls",
    # --- Java / general ---
    "String", "Object", "Class", "Integer", "Boolean", "Long",
    "Double", "Float", "Byte", "Short", "Character", "Void",
    "Override", "Deprecated", "SuppressWarnings",
    "Test", "Before", "After", "BeforeEach", "AfterEach",
    # --- JavaScript / TypeScript ---
    "default", "module", "exports", "require",
    "Component", "Injectable", "Module",  # Angular noise
    "React", "useState", "useEffect", "useRef", "useMemo",
    "useCallback", "useContext",  # React hooks (everywhere)
})


def is_stop_name(name: str) -> bool:
    """Return True if *name* is a low-signal stop word."""
    return name in STOP_NAMES


@dataclass
class ImportedName:
    """A single name imported in a source file."""

    name: str
    package: str  # the package it was imported from
    qualified: str = ""  # e.g., "requests.Session" or just "Session"


@dataclass
class FileImports:
    """All imports found in a single source file."""

    repo: str  # "owner/repo"
    path: str  # file path within repo
    ecosystem: str
    imports: list[ImportedName] = field(default_factory=list)
    packages_imported: set[str] = field(default_factory=set)


def _get_headers() -> dict[str, str]:
    """Build request headers with optional GitHub token (httpx fallback)."""
    headers = {
        "Accept": "application/vnd.github.v3+json",
        "User-Agent": "depnav-sampler",
    }
    token = os.environ.get("GITHUB_TOKEN")
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return headers


def _get_auth_description() -> str:
    """Return a human-readable string describing the auth method in use."""
    if _should_use_gh():
        return "gh CLI"
    if os.environ.get("GITHUB_TOKEN"):
        return "GITHUB_TOKEN"
    return "unauthenticated"


def search_imports(
    package_name: str,
    ecosystem: str,
    max_results: int = 30,
) -> list[dict]:
    """Search GitHub for files that import a given package.

    Uses ``gh api`` when available, otherwise falls back to httpx.
    Returns a list of search result items (repo, path, url, etc.).
    """
    query = _build_search_query(package_name, ecosystem)
    if not query:
        return []

    use_gh = _should_use_gh()
    results: list[dict] = []
    page = 1
    per_page = min(max_results, 100)

    while len(results) < max_results:
        time.sleep(SEARCH_RATE_LIMIT_DELAY)

        data: dict | None = None

        if use_gh:
            data = _gh_api_get(
                "/search/code",
                params={"q": query, "per_page": str(per_page), "page": str(page)},
            )
        else:
            headers = _get_headers()
            url = f"{GITHUB_API}/search/code"
            params = {
                "q": query,
                "per_page": per_page,
                "page": page,
            }
            data = _httpx_search_with_retries(url, params, headers)

        if data is None:
            break

        items = data.get("items", [])
        if not items:
            break
        results.extend(items)

        if len(items) < per_page:
            break
        page += 1

    return results[:max_results]


def _httpx_search_with_retries(
    url: str, params: dict, headers: dict,
) -> dict | None:
    """Execute a GitHub search request with exponential backoff on errors."""
    import random

    for attempt in range(1, MAX_SEARCH_RETRIES + 1):
        try:
            resp = httpx.get(
                url, params=params, headers=headers,
                timeout=REQUEST_TIMEOUT, follow_redirects=True,
            )
            if resp.status_code in (403, 429):
                retry_after = int(resp.headers.get("Retry-After", "60"))
                log.warning(
                    "HTTP %d on search attempt %d/%d — waiting %ds",
                    resp.status_code, attempt, MAX_SEARCH_RETRIES, retry_after,
                )
                time.sleep(retry_after)
                continue
            if resp.status_code in (500, 502, 503, 504):
                delay = min(BACKOFF_BASE * (2 ** (attempt - 1)), BACKOFF_CAP)
                delay += delay * 0.3 * (2 * random.random() - 1)  # noqa: S311
                log.warning(
                    "HTTP %d on search attempt %d/%d — retrying in %.1fs",
                    resp.status_code, attempt, MAX_SEARCH_RETRIES, delay,
                )
                time.sleep(delay)
                continue
            resp.raise_for_status()
            return resp.json()
        except (httpx.TimeoutException, httpx.ConnectError) as exc:
            delay = min(BACKOFF_BASE * (2 ** (attempt - 1)), BACKOFF_CAP)
            log.warning(
                "%s on search attempt %d/%d — retrying in %.1fs",
                type(exc).__name__, attempt, MAX_SEARCH_RETRIES, delay,
            )
            time.sleep(delay)

    log.error("All %d search retries exhausted", MAX_SEARCH_RETRIES)
    return None


def fetch_file_content(item: dict) -> str | None:
    """Fetch the raw content of a file from a GitHub search result item.

    Uses ``gh api`` when available; otherwise falls back to httpx with
    the git blob API and then the raw URL.
    """
    use_gh = _should_use_gh()
    time.sleep(CONTENT_RATE_LIMIT_DELAY)

    import base64

    repo = item.get("repository", {}).get("full_name", "")
    path = item.get("path", "")

    if use_gh:
        # Use the contents API via gh — handles auth and works for any file.
        if repo and path:
            text = _gh_fetch_blob(repo, path)
            if text is not None:
                return text
    else:
        # --- Try git blob API via httpx ---
        git_url = item.get("git_url")
        if git_url:
            headers = _get_headers()
            try:
                resp = httpx.get(
                    git_url, headers=headers,
                    timeout=REQUEST_TIMEOUT, follow_redirects=True,
                )
                resp.raise_for_status()
                data = resp.json()
                if data.get("encoding") == "base64":
                    return base64.b64decode(data["content"]).decode("utf-8", errors="replace")
            except (httpx.HTTPError, KeyError, UnicodeDecodeError):
                pass

        # --- Fallback: raw URL ---
        if repo and path:
            raw_url = f"https://raw.githubusercontent.com/{repo}/HEAD/{path}"
            headers = _get_headers()
            try:
                resp = httpx.get(
                    raw_url, headers={**headers, "Accept": "text/plain"},
                    timeout=REQUEST_TIMEOUT, follow_redirects=True,
                )
                resp.raise_for_status()
                return resp.text
            except httpx.HTTPError:
                pass

    return None


def extract_file_imports(
    content: str,
    ecosystem: str,
) -> list[ImportedName]:
    """Extract all import statements from file content.

    Returns a list of ImportedName with package and name info.
    """
    if ecosystem == "pypi":
        return _extract_python_imports(content)
    elif ecosystem == "npm":
        return _extract_node_imports(content)
    elif ecosystem == "maven":
        return _extract_java_imports(content)
    elif ecosystem == "cocoapods":
        return _extract_swift_imports(content)
    return []


def sample_package_usage(
    package_name: str,
    ecosystem: str,
    max_files: int = 30,
) -> list[FileImports]:
    """Sample real-world files that import a package from GitHub.

    For each file found, extracts ALL imports (not just the target package)
    to build co-occurrence data.

    Returns a list of FileImports, one per unique file.
    """
    items = search_imports(package_name, ecosystem, max_results=max_files)
    seen_files: set[str] = set()
    results: list[FileImports] = []

    for item in items:
        repo = item.get("repository", {}).get("full_name", "")
        path = item.get("path", "")
        file_key = f"{repo}:{path}"

        if file_key in seen_files:
            continue
        seen_files.add(file_key)

        content = fetch_file_content(item)
        if not content:
            continue

        imports = extract_file_imports(content, ecosystem)
        if not imports:
            continue

        packages = {imp.package for imp in imports}
        results.append(FileImports(
            repo=repo,
            path=path,
            ecosystem=ecosystem,
            imports=imports,
            packages_imported=packages,
        ))

    return results


# --- Search query builders ---


def _build_search_query(package_name: str, ecosystem: str) -> str:
    """Build a GitHub code search query for a package's imports."""
    if ecosystem == "pypi":
        # Search for "import <pkg>" or "from <pkg> import"
        normalized = package_name.replace("-", "_").replace(".", "_")
        return f'language:python "import {normalized}"'
    elif ecosystem == "npm":
        # Search for require('<pkg>') or from '<pkg>'
        return f'language:javascript "require(\'{package_name}\')" OR "from \'{package_name}\'"'
    elif ecosystem == "maven":
        # Java imports use the group ID as package prefix
        # e.g., com.google.guava -> "import com.google"
        parts = package_name.split(":")
        if len(parts) >= 1:
            group = parts[0]
            return f'language:java "import {group}"'
        return ""
    elif ecosystem == "cocoapods":
        return f'language:swift "import {package_name}"'
    return ""


# --- Import extractors per ecosystem ---


def _extract_python_imports(content: str) -> list[ImportedName]:
    """Extract Python import statements.

    Handles:
        import foo
        import foo.bar
        from foo import bar, baz
        from foo.bar import Thing
    """
    imports: list[ImportedName] = []

    # "from <pkg> import <names>"
    for match in re.finditer(
        r"^(?:from)\s+([\w.]+)\s+import\s+(.+?)(?:\s*#.*)?$",
        content, re.MULTILINE,
    ):
        module = match.group(1)
        pkg = module.split(".")[0]
        if not pkg:
            continue  # skip relative imports (from . import ...)
        names_str = match.group(2).strip()

        # Handle multiline imports (parenthesized)
        if "(" in names_str and ")" not in names_str:
            # Find the closing paren
            start = match.end()
            paren_end = content.find(")", start)
            if paren_end != -1:
                names_str = names_str.lstrip("(") + content[start:paren_end]

        names_str = names_str.strip("() ")
        for name_part in names_str.split(","):
            name_part = name_part.strip()
            if not name_part or name_part == "*":
                continue
            # Handle "Name as alias" — use the original name
            parts = re.split(r"\s+as\s+", name_part)
            name = parts[0].strip()
            if name and name.isidentifier() and not name.startswith("_"):
                imports.append(ImportedName(
                    name=name,
                    package=pkg,
                    qualified=f"{module}.{name}",
                ))

    # "import <pkg>" or "import <pkg>.bar"
    for match in re.finditer(
        r"^import\s+([\w.]+(?:\s*,\s*[\w.]+)*)(?:\s*#.*)?$",
        content, re.MULTILINE,
    ):
        modules_str = match.group(1)
        for mod in modules_str.split(","):
            mod = mod.strip()
            if not mod:
                continue
            parts = re.split(r"\s+as\s+", mod)
            module = parts[0].strip()
            pkg = module.split(".")[0]
            # The "name" is the module itself (or its last component)
            name = module.split(".")[-1]
            if name and name.isidentifier() and not name.startswith("_"):
                imports.append(ImportedName(
                    name=name,
                    package=pkg,
                    qualified=module,
                ))

    return imports


def _extract_node_imports(content: str) -> list[ImportedName]:
    """Extract Node.js/TypeScript import statements.

    Handles:
        const foo = require('bar')
        const { a, b } = require('bar')
        import foo from 'bar'
        import { a, b } from 'bar'
        import * as foo from 'bar'
    """
    imports: list[ImportedName] = []

    # ES module: import { a, b } from 'pkg'
    for match in re.finditer(
        r"""import\s+\{([^}]+)\}\s+from\s+['"]([^'"]+)['"]""",
        content,
    ):
        names_str = match.group(1)
        pkg = match.group(2)
        if pkg.startswith("."):
            continue  # skip relative imports
        for name_part in names_str.split(","):
            name_part = name_part.strip()
            parts = re.split(r"\s+as\s+", name_part)
            name = parts[0].strip()
            if name and name[0].isalpha():
                imports.append(ImportedName(name=name, package=pkg))

    # ES module: import Name from 'pkg'
    for match in re.finditer(
        r"""import\s+(\w+)\s+from\s+['"]([^'"]+)['"]""",
        content,
    ):
        name = match.group(1)
        pkg = match.group(2)
        if not pkg.startswith(".") and name[0].isalpha():
            imports.append(ImportedName(name=name, package=pkg))

    # ES module: import * as Name from 'pkg'
    for match in re.finditer(
        r"""import\s+\*\s+as\s+(\w+)\s+from\s+['"]([^'"]+)['"]""",
        content,
    ):
        name = match.group(1)
        pkg = match.group(2)
        if not pkg.startswith("."):
            imports.append(ImportedName(name=name, package=pkg))

    # CommonJS: const Name = require('pkg')
    for match in re.finditer(
        r"""(?:const|let|var)\s+(\w+)\s*=\s*require\s*\(\s*['"]([^'"]+)['"]\s*\)""",
        content,
    ):
        name = match.group(1)
        pkg = match.group(2)
        if not pkg.startswith("."):
            imports.append(ImportedName(name=name, package=pkg))

    # CommonJS: const { a, b } = require('pkg')
    for match in re.finditer(
        r"""(?:const|let|var)\s+\{([^}]+)\}\s*=\s*require\s*\(\s*['"]([^'"]+)['"]\s*\)""",
        content,
    ):
        names_str = match.group(1)
        pkg = match.group(2)
        if pkg.startswith("."):
            continue
        for name_part in names_str.split(","):
            name_part = name_part.strip()
            parts = re.split(r"\s*:\s*", name_part)  # destructuring rename
            name = parts[0].strip()
            if name and name[0].isalpha():
                imports.append(ImportedName(name=name, package=pkg))

    return imports


def _extract_java_imports(content: str) -> list[ImportedName]:
    """Extract Java/Kotlin import statements.

    Handles:
        import com.google.guava.collect.ImmutableList;
        import static com.google.guava.base.Preconditions.checkNotNull;
    """
    imports: list[ImportedName] = []

    for match in re.finditer(
        r"^import\s+(?:static\s+)?([\w.]+)\s*;",
        content, re.MULTILINE,
    ):
        qualified = match.group(1)
        parts = qualified.split(".")
        if len(parts) < 2:
            continue
        # The last component is the class/name
        name = parts[-1]
        # The package is everything up to (typically) the class
        # For Maven, the group ID is usually the first 2-3 parts
        # e.g., com.google.guava.collect.ImmutableList -> group ~= com.google.guava
        if name and name[0].isupper() and name != "*":
            imports.append(ImportedName(
                name=name,
                package=".".join(parts[:-1]),
                qualified=qualified,
            ))

    return imports


def _extract_swift_imports(content: str) -> list[ImportedName]:
    """Extract Swift import statements.

    Handles:
        import Foundation
        import Alamofire
        import struct Alamofire.HTTPMethod
    """
    imports: list[ImportedName] = []

    for match in re.finditer(
        r"^import\s+(?:struct\s+|class\s+|enum\s+|protocol\s+|func\s+|var\s+|typealias\s+)?([\w.]+)",
        content, re.MULTILINE,
    ):
        qualified = match.group(1)
        parts = qualified.split(".")
        pkg = parts[0]
        name = parts[-1] if len(parts) > 1 else parts[0]
        if name and not name.startswith("_"):
            imports.append(ImportedName(
                name=name,
                package=pkg,
                qualified=qualified,
            ))

    return imports
