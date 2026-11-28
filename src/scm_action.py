#!/usr/bin/env python3
"""SlopCodeMonitor GitHub Action — Deterministic AST Review-Friction & Supply-Chain Gate.

Scans Python and TypeScript/JavaScript source trees using deterministic structural heuristics
(control-flow nesting depth, oversized functions, silent exception swallowing, undeclared
imports vs lockfiles/manifests) and contextualizes repository scores against the 7,135-repo
empirical baselines published at https://slopcodemonitor.ai/.
"""
from __future__ import annotations

import argparse
import ast
import json
import os
import re
import sys
import urllib.request
from pathlib import Path

STDLIB_MODULES = getattr(sys, "stdlib_module_names", set()) | {
    "__future__", "typing", "pathlib", "dataclasses", "collections", "itertools",
    "functools", "json", "os", "sys", "re", "subprocess", "unittest", "ast",
    "urllib", "http", "socket", "time", "datetime", "math", "hashlib", "base64",
    "shutil", "tempfile", "glob", "csv", "io", "logging", "argparse", "sqlite3",
}

PYPI_IMPORT_ALIASES = {
    "pillow": "PIL",
    "pyyaml": "yaml",
    "beautifulsoup4": "bs4",
    "scikit-learn": "sklearn",
    "opencv-python": "cv2",
    "pyjwt": "jwt",
    "python-dotenv": "dotenv",
    "psycopg2-binary": "psycopg2",
}

LANGUAGE_BENCHMARKS = {
    "python": ("Python", 13.31, "https://slopcodemonitor.ai/benchmark-language-python.html"),
    "typescript": ("TypeScript", 2.36, "https://slopcodemonitor.ai/benchmark-language-typescript.html"),
    "javascript": ("JavaScript", 2.10, "https://slopcodemonitor.ai/benchmark-language-javascript-b27ad06d12.html"),
    "rust": ("Rust", 1.71, "https://slopcodemonitor.ai/benchmark-language-rust.html"),
    "go": ("Go", 1.40, "https://slopcodemonitor.ai/benchmark-language-go-6cc8519b91.html"),
    "java": ("Java", 1.95, "https://slopcodemonitor.ai/benchmark-language-java-c1ba60ce13.html"),
}

SKIP_DIRS = {".git", ".hg", ".svn", "node_modules", ".venv", "venv", "dist", "build", "__pycache__", ".tox", ".mypy_cache"}


class PythonASTScanner(ast.NodeVisitor):
    def __init__(self, rel_path: str):
        self.rel_path = rel_path
        self._depth = 0
        self.max_depth = 0
        self.findings: list[dict] = []
        self.imports: set[str] = set()

    def _step_depth(self, node: ast.AST):
        self._depth += 1
        if self._depth > self.max_depth:
            self.max_depth = self._depth
        if self._depth == 6:
            self.findings.append({
                "file": self.rel_path,
                "line": getattr(node, "lineno", 1),
                "kind": "deep_nesting",
                "detail": f"Control-flow nesting depth reached {self._depth} (>= 6 slows human PR review)",
            })
        self.generic_visit(node)
        self._depth -= 1

    visit_If = visit_For = visit_AsyncFor = visit_While = visit_Try = visit_With = _step_depth

    def _check_func(self, node: ast.FunctionDef | ast.AsyncFunctionDef):
        end_line = getattr(node, "end_lineno", node.lineno)
        span = max(1, end_line - node.lineno + 1)
        if span > 100:
            self.findings.append({
                "file": self.rel_path,
                "line": node.lineno,
                "kind": "oversized_function",
                "detail": f"Function `{node.name}` spans {span} lines (> 100 LOC cognitive ownership threshold)",
            })
        self.generic_visit(node)

    visit_FunctionDef = visit_AsyncFunctionDef = _check_func

    def visit_ExceptHandler(self, node: ast.ExceptHandler):
        is_broad = node.type is None or (
            isinstance(node.type, ast.Name) and node.type.id in ("Exception", "BaseException")
        )
        is_silent = len(node.body) == 1 and isinstance(
            node.body[0], (ast.Pass, ast.Continue)
        ) or (
            len(node.body) == 1
            and isinstance(node.body[0], ast.Expr)
            and isinstance(node.body[0].value, ast.Constant)
            and node.body[0].value.value is Ellipsis
        )
        if is_broad and is_silent:
            self.findings.append({
                "file": self.rel_path,
                "line": node.lineno,
                "kind": "silent_broad_except",
                "detail": "Broad exception handler silently swallows errors (`pass`/`...`), masking runtime failures",
            })
        self.generic_visit(node)

    def visit_Import(self, node: ast.Import):
        for alias in node.names:
            top = alias.name.split(".")[0]
            if top:
                self.imports.add(top)

    def visit_ImportFrom(self, node: ast.ImportFrom):
        if node.level == 0 and node.module:
            top = node.module.split(".")[0]
            if top:
                self.imports.add(top)


def _add_src_children(src_dir: Path, declared: set[str]) -> None:
    for sub in src_dir.iterdir():
        if sub.is_dir():
            declared.add(sub.name)
        elif sub.suffix == ".py":
            declared.add(sub.stem)


def _scan_ts_lines(rel: str, lines: list[str]) -> list[dict]:
    hits = []
    for idx, ln in enumerate(lines, 1):
        if re.search(r"catch\s*\([^)]*\)\s*\{\s*\}", ln):
            hits.append({
                "file": rel,
                "line": idx,
                "kind": "empty_catch_block",
                "detail": "Empty `catch {}` block silently discards runtime exceptions",
            })
    return hits


def collect_declared_python_deps(root: Path) -> tuple[bool, set[str]]:
    """Return (has_manifest, normalized_import_names) from requirements*.txt / pyproject.toml."""
    declared: set[str] = set()
    found_manifest = False

    for req_file in root.glob("requirements*.txt"):
        found_manifest = True
        for raw in req_file.read_text(encoding="utf-8", errors="ignore").splitlines():
            line = raw.split("#", 1)[0].strip()
            if not line or line.startswith("-"):
                continue
            pkg = re.split(r"[<>=!~;\[\s]", line, maxsplit=1)[0].strip().lower()
            if pkg:
                declared.add(pkg.replace("-", "_"))
                if pkg in PYPI_IMPORT_ALIASES:
                    declared.add(PYPI_IMPORT_ALIASES[pkg])

    pyproj = root / "pyproject.toml"
    if pyproj.is_file():
        found_manifest = True
        txt = pyproj.read_text(encoding="utf-8", errors="ignore")
        dep_pattern = re.compile(r"""["']([A-Za-z0-9_.\-]+)\s*(?:[<>=!~\[][^"']*)?["']""")
        for m in dep_pattern.finditer(txt):
            pkg = m.group(1).strip().lower()
            if len(pkg) >= 2 and not pkg.startswith("."):
                declared.add(pkg.replace("-", "_"))
                if pkg in PYPI_IMPORT_ALIASES:
                    declared.add(PYPI_IMPORT_ALIASES[pkg])

    for child in root.iterdir():
        if child.name.startswith(".") or child.name in SKIP_DIRS:
            continue
        if child.is_dir():
            declared.add(child.name)
            if child.name == "src":
                _add_src_children(child, declared)
        elif child.suffix == ".py":
            declared.add(child.stem)

    return found_manifest, declared


def scan_directory(root: Path) -> dict:
    py_files = 0
    ts_js_files = 0
    total_loc = 0
    findings: list[dict] = []
    all_py_imports: set[str] = set()

    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]
        for fn in sorted(filenames):
            fpath = Path(dirpath) / fn
            rel = str(fpath.relative_to(root))
            if fn.endswith(".py"):
                py_files += 1
                src = fpath.read_text(encoding="utf-8", errors="ignore")
                total_loc += len(src.splitlines())
                try:
                    visitor = PythonASTScanner(rel)
                    visitor.visit(ast.parse(src, filename=rel))
                    findings.extend(visitor.findings)
                    all_py_imports |= visitor.imports
                except SyntaxError:
                    pass
            elif fn.endswith((".ts", ".tsx", ".js", ".jsx")):
                ts_js_files += 1
                lines = fpath.read_text(encoding="utf-8", errors="ignore").splitlines()
                total_loc += len(lines)
                findings.extend(_scan_ts_lines(rel, lines))

    has_manifest, declared = collect_declared_python_deps(root)
    if has_manifest and py_files > 0:
        for imp in sorted(all_py_imports):
            norm = imp.replace("-", "_")
            if imp in STDLIB_MODULES or norm.lower() in {d.lower() for d in declared}:
                continue
            findings.append({
                "file": "pyproject.toml / requirements.txt",
                "line": 1,
                "kind": "undeclared_import",
                "detail": f"Top-level import `{imp}` not found in declared manifests (verify transitive/slopsquatted dependency)",
            })

    kloc = max(total_loc / 1000.0, 0.25)
    raw_density = (len(findings) * 4.5) / kloc
    score = round(min(100.0, raw_density), 1)
    if score < 15.0:
        band = "low"
    elif score < 35.0:
        band = "medium"
    elif score < 65.0:
        band = "high"
    else:
        band = "critical"

    primary_lang = "python" if py_files >= ts_js_files else "typescript"
    return {
        "scanned_files": py_files + ts_js_files,
        "python_files": py_files,
        "ts_js_files": ts_js_files,
        "total_loc": total_loc,
        "score": score,
        "band": band,
        "primary_language": primary_lang,
        "findings_count": len(findings),
        "findings": findings[:30],
    }


def lookup_remote_baseline(repo_slug: str | None) -> dict | None:
    if not repo_slug:
        return None
    try:
        req = urllib.request.Request(
            "https://slopcodemonitor.ai/badges/manifest.json",
            headers={"User-Agent": "slopcodemonitor-action/1.0"},
        )
        with urllib.request.urlopen(req, timeout=8) as r:
            manifest = json.loads(r.read().decode("utf-8"))
        return manifest.get("repos", {}).get(repo_slug.lower())
    except Exception:
        return None


def render_markdown_summary(result: dict, repo_slug: str | None, remote_entry: dict | None) -> str:
    lang_label, lang_mean, lang_url = LANGUAGE_BENCHMARKS.get(
        result["primary_language"], LANGUAGE_BENCHMARKS["python"]
    )
    lines = [
        "## SlopCodeMonitor — Static Review-Risk & Supply-Chain Summary",
        "",
        f"- **Local Heuristic Score**: **`{result['score']} / 100`** (`{result['band'].upper()}` band across `{result['scanned_files']}` files / `{result['total_loc']:,}` LOC)",
        f"- **{lang_label} OSS Cohort Baseline (7,135-Repo Observatory)**: Mean **`{lang_mean:.2f} / 100`** ([{lang_label} Benchmark]({lang_url}))",
        f"- **Static Review Prompts Surfaced**: `{result['findings_count']}`",
    ]
    if remote_entry:
        rep_url = "https://slopcodemonitor.ai/" + remote_entry["report"].lstrip("/")
        bdg_url = "https://slopcodemonitor.ai/" + remote_entry["badge"].lstrip("/")
        lines.append(
            f"- **Published Observatory Profile (`{remote_entry['name']}`)**: "
            f"[![SlopCodeMonitor]({bdg_url})]({rep_url}) ([Full AST Report]({rep_url}))"
        )
    else:
        lines.append(
            "- **Explore 7,135 OSS Baselines & Grab a README Badge**: "
            "[slopcodemonitor.ai](https://slopcodemonitor.ai/) · "
            "[Interactive Explorer](https://huggingface.co/spaces/Evan-Mercer-Dev/slopcodemonitor-explorer)"
        )

    if result["findings"]:
        lines.extend(["", "### Top Review-Friction & Dependency Prompts", "", "| Location | Signal Type | Engineering Prompt |", "| :--- | :--- | :--- |"])
        for f in result["findings"][:15]:
            lines.append(f"| `{f['file']}:{f['line']}` | `{f['kind']}` | {f['detail']} |")
    else:
        lines.extend(["", "No structural review-friction or undeclared import prompts detected in scanned files."])

    lines.extend([
        "",
        "> *Deterministic AST heuristics guide human PR review and supply-chain verification; they are not proof of AI authorship or confirmed vulnerabilities. Methodology: [slopcodemonitor.ai/#risk-payload-methodology](https://slopcodemonitor.ai/#risk-payload-methodology).*",
    ])
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="SlopCodeMonitor deterministic AST & dependency gate")
    parser.add_argument("--path", default=".", help="Target directory to scan")
    parser.add_argument("--fail-on-score", type=float, default=101.0, help="Fail exit code 1 if score >= threshold (default: disabled/report-only)")
    parser.add_argument("--repo", default=os.environ.get("GITHUB_REPOSITORY", ""), help="Optional owner/repo slug for observatory lookup")
    parser.add_argument("--json-out", default="", help="Optional path to write JSON report")
    args = parser.parse_args(argv)

    root = Path(args.path).resolve()
    res = scan_directory(root)
    remote = lookup_remote_baseline(args.repo) if args.repo else None
    _, _, bench_url = LANGUAGE_BENCHMARKS.get(res["primary_language"], LANGUAGE_BENCHMARKS["python"])
    summary_md = render_markdown_summary(res, args.repo, remote)

    print(summary_md)

    if args.json_out:
        Path(args.json_out).write_text(json.dumps(res, indent=2), encoding="utf-8")

    step_summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if step_summary:
        with open(step_summary, "a", encoding="utf-8") as sf:
            sf.write(summary_md)

    gh_out = os.environ.get("GITHUB_OUTPUT")
    if gh_out:
        with open(gh_out, "a", encoding="utf-8") as of:
            of.write(f"score={res['score']}\n")
            of.write(f"band={res['band']}\n")
            of.write(f"findings-count={res['findings_count']}\n")
            of.write(f"benchmark-url={bench_url}\n")

    if res["score"] >= args.fail_on_score:
        print(f"::error::SlopCodeMonitor score {res['score']} reached fail-on-score threshold {args.fail_on_score}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
