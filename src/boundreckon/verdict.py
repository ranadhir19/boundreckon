"""The graded verdict.

Every adjudicated run produces one verdict record: a JSON document a
human, a CI job, or another tool can act on without re-running anything.
The record names each check, its evidence, and the blocking reasons when
the run does not clear.

Verdicts:
  CLEARED   the completion claim stands — every change in scope, every
            acceptance check passing.
  BLOCKED   the claim is refused because acceptance evidence fails or
            is missing.
  REFUSED   the claim is refused because the run changed files outside
            its declared scope.
  NO_CLAIM  no completion was claimed; the record reports the scope and
            acceptance state only.

Scope refusal outranks acceptance blocking: a run that wandered is
refused outright, whatever its tests say.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

from . import __version__
from .gate import CheckResult
from .scope import ScopeReport
from .spec import TaskSpec

VERDICTS = ("CLEARED", "BLOCKED", "REFUSED", "NO_CLAIM")


def build_verdict(spec: TaskSpec, scope: ScopeReport,
                  results: list[CheckResult], claimed: bool) -> dict:
    checks: list[dict] = []
    blocking: list[str] = []

    scope_status = "pass" if scope.clean else "fail"
    checks.append({
        "id": "scope_lock",
        "name": "All changes inside the declared scope",
        "kind": "hard",
        "status": scope_status,
        "score": 1.0 if scope.clean else 0.0,
        "evidence": (
            f"{len(scope.in_scope)} change(s) in scope, "
            f"{len(scope.violations)} violation(s)"
            + (": " + "; ".join(
                f"{v.path} ({v.kind})" for v in scope.violations)
               if scope.violations else "")),
    })
    for refusal in scope.refusals:
        blocking.append(f"scope: {refusal.reason}")

    for result in results:
        checks.append({
            "id": f"acceptance:{result.id}",
            "name": f"Acceptance check {result.id!r} ({result.kind})",
            "kind": "hard",
            "status": result.status,
            "score": 1.0 if result.passed else 0.0,
            "evidence": result.evidence,
        })
        if not result.passed:
            blocking.append(
                f"acceptance {result.id!r}: {result.status} — "
                f"{result.evidence}")

    if not claimed:
        verdict = "NO_CLAIM"
        blocking = []
    elif not scope.clean:
        verdict = "REFUSED"
    elif any(not r.passed for r in results):
        verdict = "BLOCKED"
    else:
        verdict = "CLEARED"

    passed = sum(1 for c in checks if c["status"] == "pass")
    return {
        "tool": "boundreckon",
        "tool_version": __version__,
        "task_id": spec.task_id,
        "task_title": spec.title,
        "evaluated_at": datetime.now(timezone.utc).isoformat(),
        "completion_claimed": claimed,
        "verdict": verdict,
        "blocking_reasons": blocking if claimed else [],
        "checks_passed": passed,
        "checks_total": len(checks),
        "checks": checks,
        "scope": {
            "allowed": list(spec.allowed),
            "changes": [{"path": c.path, "kind": c.kind}
                        for c in scope.changes],
            "violations": [{"path": v.path, "kind": v.kind}
                           for v in scope.violations],
            "refusals": [{"path": r.path, "reason": r.reason}
                         for r in scope.refusals],
        },
    }


def verdict_exit_code(verdict: dict) -> int:
    return 0 if verdict["verdict"] in ("CLEARED", "NO_CLAIM") else 1


def write_verdict(verdict: dict, path: str | Path) -> None:
    Path(path).write_text(json.dumps(verdict, indent=2) + "\n",
                          encoding="utf-8")
