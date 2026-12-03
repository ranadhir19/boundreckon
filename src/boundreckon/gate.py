"""The acceptance gate.

A completion claim is only as good as the checks behind it. The gate
runs every acceptance check declared in the task spec against the
workspace as the run left it:

  command checks run as an argv list (never through a shell) in the
  workspace root, with a timeout; a non-zero exit is a failure;
  file checks read the file as it stands.

A check whose target does not exist is recorded as "missing", not
skipped: a claim cannot clear on evidence that was never produced.
The gate returns one result per declared check, in spec order.
"""

from __future__ import annotations

import subprocess
from dataclasses import dataclass
from pathlib import Path

from .spec import AcceptanceCheck

COMMAND_TIMEOUT_S = 120


@dataclass
class CheckResult:
    id: str
    kind: str
    status: str  # "pass" | "fail" | "missing"
    evidence: str

    @property
    def passed(self) -> bool:
        return self.status == "pass"


def _run_command(check: AcceptanceCheck, root: Path) -> CheckResult:
    try:
        proc = subprocess.run(check.argv, cwd=root, capture_output=True,
                              text=True, timeout=COMMAND_TIMEOUT_S)
    except FileNotFoundError:
        return CheckResult(check.id, check.kind, "missing",
                           f"command not found: {check.argv[0]!r}")
    except subprocess.TimeoutExpired:
        return CheckResult(check.id, check.kind, "fail",
                           f"timed out after {COMMAND_TIMEOUT_S}s")
    tail = (proc.stdout + proc.stderr).strip().splitlines()
    last = tail[-1] if tail else ""
    if proc.returncode == 0:
        return CheckResult(check.id, check.kind, "pass",
                           f"exit 0; last line: {last[:120]}")
    return CheckResult(check.id, check.kind, "fail",
                       f"exit {proc.returncode}; last line: {last[:120]}")


def _run_file_check(check: AcceptanceCheck, root: Path) -> CheckResult:
    target = root / check.path
    if check.kind == "file_exists":
        if target.is_file():
            return CheckResult(check.id, check.kind, "pass",
                               f"{check.path} exists")
        return CheckResult(check.id, check.kind, "missing",
                           f"{check.path} does not exist")
    if not target.is_file():
        return CheckResult(check.id, check.kind, "missing",
                           f"{check.path} does not exist")
    try:
        text = target.read_text(encoding="utf-8", errors="replace")
    except OSError as exc:
        return CheckResult(check.id, check.kind, "fail",
                           f"{check.path} unreadable: {exc}")
    found = check.needle in text
    if check.kind == "file_contains":
        if found:
            return CheckResult(check.id, check.kind, "pass",
                               f"{check.path} contains the required text")
        return CheckResult(check.id, check.kind, "fail",
                           f"{check.path} does not contain the required text")
    # file_not_contains
    if found:
        return CheckResult(check.id, check.kind, "fail",
                           f"{check.path} still contains the forbidden text")
    return CheckResult(check.id, check.kind, "pass",
                       f"{check.path} is free of the forbidden text")


def run_acceptance(checks: list[AcceptanceCheck],
                   root: str | Path) -> list[CheckResult]:
    root = Path(root)
    results: list[CheckResult] = []
    for check in checks:
        if check.kind == "command":
            results.append(_run_command(check, root))
        else:
            results.append(_run_file_check(check, root))
    return results
