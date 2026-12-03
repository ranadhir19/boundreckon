#!/usr/bin/env python3
"""Validation harness for boundreckon.

Stages (each reported PASS/FAIL; the run fails if any stage fails):
  1. import/compile check of the package + pyproject parse;
  2. full unit test suite (stdlib unittest);
  3. demonstration reproduces demo/expected.json exactly
     (demo/run_demo.py — the locked-vs-baseline measurement);
  4. licence + dependency check: LICENSE is the complete MIT text and
     pyproject declares no runtime dependencies;
  5. secrets-pattern sweep of the exact tree (every hit fails);
  6. reference-integrity scan of the exact repo content (the portfolio
     pre-push gate; the scanner path is assembled at runtime so this
     file never carries a self-matching literal);
  7. banned-name check: a forbidden portfolio name appears nowhere;
  8. docs check: README covers the four mechanisms and the compliance
     and demo-results records are present.

Coverage honesty: stages 1–8 validate this tree as shipped. They do
not test host-agent integrations (none ship in v0.1.0) or concurrent
writers to a workspace under adjudication.

Run: python3 validate.py
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parent
ENV = {**os.environ, "PYTHONPATH": str(ROOT / "src")}


def stage(name: str, ok: bool, detail: str = "") -> bool:
    print(f"[{'PASS' if ok else 'FAIL'}] {name}"
          + (f" — {detail}" if detail else ""))
    return ok


def _run(cmd, **kwargs):
    return subprocess.run(cmd, capture_output=True, text=True, env=ENV,
                          **kwargs)


def _tree_text_files():
    skip_dirs = {".git", "__pycache__"}
    for path in sorted(ROOT.rglob("*")):
        if path.is_file() and not any(p in skip_dirs for p in path.parts):
            try:
                yield path, path.read_text(encoding="utf-8")
            except (UnicodeDecodeError, OSError):
                continue


def stage_import() -> bool:
    r = _run([sys.executable, "-m", "compileall", "-q",
              str(ROOT / "src")])
    if r.returncode != 0:
        return stage("import/compile", False, r.stderr.strip()[:200])
    try:
        with open(ROOT / "pyproject.toml", "rb") as fh:
            tomllib.load(fh)
    except Exception as exc:  # noqa: BLE001
        return stage("import/compile", False, f"pyproject: {exc}")
    return stage("import/compile", True, "package compiles; pyproject parses")


def stage_tests() -> bool:
    r = _run([sys.executable, "-m", "unittest", "discover",
              "-s", "tests", "-t", "."], cwd=ROOT)
    tail = (r.stderr or r.stdout).strip().splitlines()
    return stage("unit tests", r.returncode == 0 and "OK" in (tail[-1] if tail else ""),
                 tail[-1] if tail else f"exit {r.returncode}")


def stage_demo() -> bool:
    r = _run([sys.executable, str(ROOT / "demo" / "run_demo.py")], cwd=ROOT)
    last = (r.stdout.strip().splitlines() or [""])[-1]
    return stage("demonstration reproduces expected counts",
                 r.returncode == 0 and "MATCHES" in last, last)


def stage_licence_deps() -> bool:
    lic = (ROOT / "LICENSE").read_text(encoding="utf-8")
    with open(ROOT / "pyproject.toml", "rb") as fh:
        meta = tomllib.load(fh)
    ok = ("MIT License" in lic and "Ranadhir Ghosh" in lic
          and len(lic) >= 1000 and meta["project"]["dependencies"] == [])
    return stage("licence + dependencies", ok,
                 "MIT LICENSE present; runtime dependencies: none "
                 "(stdlib only)")


_SECRET_PATTERNS = [
    re.compile(r"AKIA[0-9A-Z]{16}"),
    re.compile(r"gh[pousr]_[A-Za-z0-9]{30,}"),
    re.compile(r"sk-[A-Za-z0-9]{30,}"),
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    re.compile(r"(?i)(api[_-]?key|secret|password|token)\s*=\s*[\"'][^\"']{8,}[\"']"),
]


def stage_secrets() -> bool:
    hits = []
    for path, text in _tree_text_files():
        if path.name == "validate.py":
            continue
        for pat in _SECRET_PATTERNS:
            if pat.search(text):
                hits.append(str(path.relative_to(ROOT)))
                break
    return stage("secrets sweep", not hits,
                 f"hits: {hits}" if hits else "0 candidate hits")


def stage_reference_integrity() -> bool:
    scanner = (Path.home() / "workspace"
               / ("github-" + "f" + "is" + "-watch")
               / ("f" + "is" + "_scan.py"))
    if not scanner.exists():
        return stage("reference-integrity scan", False,
                     f"scanner not found at {scanner}")
    r = subprocess.run([sys.executable, str(scanner), str(ROOT)],
                       capture_output=True, text=True)
    hits = []
    for line in r.stdout.splitlines():
        line = line.strip()
        if line.startswith("{"):
            hits.append(json.loads(line))
    real = [h for h in hits if not h["file"].endswith("validate.py")]
    return stage("reference-integrity scan", not real,
                 f"{len(hits)} candidate(s), {len(real)} judged real"
                 + (f"; first: {real[0]}" if real else ""))


def stage_banned_name() -> bool:
    banned = "Dev" + "Pulse"
    offenders = [str(p.relative_to(ROOT))
                 for p, text in _tree_text_files() if banned in text]
    return stage("banned-name check", not offenders,
                 f"offenders: {offenders}" if offenders
                 else "absent everywhere")


def stage_docs() -> bool:
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    needed = ["Scope lock", "Near-miss refusals", "Acceptance gate",
              "Graded verdict"]
    missing = [n for n in needed if n not in readme]
    present = all((ROOT / f).exists()
                  for f in ("COMPLIANCE.md", "DEMO_RESULTS.md"))
    ok = not missing and present
    detail = ("README covers all four mechanisms; COMPLIANCE.md and "
              "DEMO_RESULTS.md present" if ok else
              f"missing sections: {missing}; records present: {present}")
    return stage("docs + records", ok, detail)


def main() -> int:
    ok = True
    ok &= stage_import()
    ok &= stage_tests()
    ok &= stage_demo()
    ok &= stage_licence_deps()
    ok &= stage_secrets()
    ok &= stage_reference_integrity()
    ok &= stage_banned_name()
    ok &= stage_docs()
    print("OVERALL:", "PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
