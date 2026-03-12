# polysemy-cloud

A study into Python and Node libraries and frameworks to find the hot-spots for where names are very context dependent.

`depnav` (Library Dependency Navigator) analyzes name collisions across Python (PyPI), Node.js (npm), CocoaPods, and Maven ecosystems. It downloads package source code, extracts exported names (classes, functions, constants, etc.), and finds where different libraries export the same name — the "polysemy" hot-spots.

## Build and run locally

The project uses **uv** as its package manager and **hatchling** as the build backend. Python 3.11+ is required.

```bash
uv sync                       # install all dependencies + dev deps
uv run depnav --help          # run the CLI
uv run pytest                 # run the 50 tests
```

All `depnav` commands should be run via `uv run depnav` (the bare `depnav` command is not installed on `PATH`).

## CLI commands

The `depnav` tool has nine commands:

- **`analyze <target>`** — Analyze a single package, GitHub URL, or local directory. It fetches each dependency's source, extracts exported names, and reports clashes. Use `--ecosystem pypi|npm|cocoapods|maven` when passing a package name.
- **`scan-top`** — Fetch the top N packages from an ecosystem and do a full clash/co-occurrence analysis across them. This is the main research command. Supports `--dry-run` and `--ecosystem all`.
- **`cooccurrence`** — Build just the co-occurrence matrix (which packages tend to be used together). Supports `--dry-run` and `--ecosystem all`.
- **`cross-analyze`** — Takes two or more JSON reports from `scan-top` (from different ecosystems) and finds names that appear across ecosystems, building concept clusters and polysemy scores.
- **`list-packages`** — List the top packages that would be analyzed for an ecosystem, without downloading or processing anything. Useful for previewing what `scan-top` or `cooccurrence` will operate on. Supports `--ecosystem all`.
- **`sample-usage`** — Sample real-world import co-occurrences from GitHub. For each top package, searches GitHub for files that import it, extracts ALL imports from each file, and builds name-level co-occurrence data. This is the key command for studying polysemy in practice — it shows which names from different packages actually appear together in real code. Uses the `gh` CLI automatically when available, or falls back to `GITHUB_TOKEN`.
- **`visualize`** — Generate word clouds, heatmaps, and co-occurrence graphs from a report JSON.
- **`report`** — Display a report file as text or JSON.

### Dry-run and preview

To see which packages would be downloaded before committing to a full run:

```bash
uv run depnav list-packages -e npm -l 20
uv run depnav scan-top -e maven --dry-run
uv run depnav cooccurrence -e cocoapods -l 50 --dry-run
```

### Running across all ecosystems

Pass `--ecosystem all` to run across pypi, npm, cocoapods, and maven sequentially:

```bash
uv run depnav scan-top -e all --dry-run          # preview everything
uv run depnav scan-top -e all -l 50              # full scan, 50 packages per ecosystem
uv run depnav list-packages -e all               # list all curated/fetched package names
```

### Sampling real-world usage from GitHub

The `sample-usage` command goes beyond package metadata to study how names are actually used together in real code. It searches GitHub for files that import each top package, then extracts every import from those files to build name-level co-occurrence data.

GitHub authentication is resolved automatically: the `gh` CLI is used when it's installed and authenticated (no extra setup), otherwise `GITHUB_TOKEN` is read from the environment. Without either, unauthenticated requests are heavily rate-limited.

```bash
# If gh CLI is installed and authenticated, just run:
uv run depnav sample-usage -e pypi -l 5 --dry-run   # preview what would be sampled
uv run depnav sample-usage -e pypi -l 10 -f 20      # sample 20 files for each of the top 10 PyPI packages
uv run depnav sample-usage -e npm -l 15 -f 30       # sample 30 files for each of the top 15 npm packages

# Otherwise, set a token manually:
export GITHUB_TOKEN=ghp_...
uv run depnav sample-usage -e pypi -l 10 -f 20
```

The `-f` flag controls how many GitHub files to sample per package (default: 30). The output includes a JSON report and a text summary showing shared names (names imported from multiple packages) and their co-occurrence context — which other names tend to appear alongside them. This data is what drives the polysemy analysis: when the same name `T` is imported from packages `A` and `B`, the co-occurrence patterns help determine whether it's the same concept, a shared upstream dependency, or true polysemy.

Note: GitHub code search is rate-limited to 10 requests/minute for authenticated users. The sampler sleeps 6.5 seconds between search API calls, so sampling 20 packages takes roughly 2–3 minutes for the search phase alone.

## How packages are downloaded

The tool downloads package source code automatically via the registry APIs:

- **PyPI** — fetches metadata from `https://pypi.org/pypi/{name}/json`, then downloads the sdist tarball. Top packages come from the `hugovk/top-pypi-packages` public dataset.
- **npm** — fetches metadata from `https://registry.npmjs.org/{name}`, then downloads the tarball from the `dist` field. Top packages are a curated list in `npm_top_packages.py`.
- **CocoaPods** — uses the CocoaPods trunk API. Top pods come from a curated list in `cocoapods_top_packages.py`.
- **Maven** — uses Maven Central search. Top artifacts come from a curated list in `maven_top_packages.py`.

All downloads are cached locally in a `.depnav_cache/` directory with rate limiting (0.5s between API calls) so you can re-run analyses without re-downloading everything. GitHub URLs and local paths are also supported as targets — the resolver auto-detects the ecosystem from project files like `pyproject.toml`, `package.json`, `Podfile`, or `build.gradle`.
