"""The scope lock.

Two enforcement points, both mechanical:

  permit()   pre-flight. An agent (or a wrapper around one) proposes the
             paths it wants to touch; each proposal is answered ALLOW or
             REFUSE, and every refusal names the specific reason — the
             path is outside the declared scope, with the nearest
             in-scope area named so the agent can correct course.

  verify_changes()
             post-hoc. A run's actual file changes (the diff between a
             before-snapshot and the workspace as the run left it) are
             classified against the same declared scope. Out-of-scope
             changes are violations; the run cannot clear with any
             violation standing.

A path is in scope when it matches one of the spec's allowed entries:
an exact path, a directory prefix (entry ends in "/"), or a glob
("*" and "?" wildcards, matched against the POSIX relative path).
"""

from __future__ import annotations

import fnmatch
import hashlib
from dataclasses import dataclass, field
from pathlib import Path

SKIP_DIRS = {".git", "__pycache__", ".boundreckon", "node_modules"}


def _posix_rel(path: Path, root: Path) -> str:
    return path.relative_to(root).as_posix()


def snapshot(root: str | Path) -> dict[str, dict]:
    """Content-addressed listing of every file under root."""
    root = Path(root).resolve()
    out: dict[str, dict] = {}
    for path in sorted(root.rglob("*")):
        if not path.is_file():
            continue
        if any(part in SKIP_DIRS for part in path.parts):
            continue
        try:
            data = path.read_bytes()
        except OSError:
            continue
        out[_posix_rel(path, root)] = {
            "sha256": hashlib.sha256(data).hexdigest(),
            "size": len(data),
        }
    return out


@dataclass
class Change:
    path: str
    kind: str  # "added" | "modified" | "deleted"


def diff_snapshots(before: dict, after: dict) -> list[Change]:
    changes: list[Change] = []
    for path in sorted(set(before) | set(after)):
        if path not in before:
            changes.append(Change(path, "added"))
        elif path not in after:
            changes.append(Change(path, "deleted"))
        elif before[path]["sha256"] != after[path]["sha256"]:
            changes.append(Change(path, "modified"))
    return changes


def matches_allowed(allowed: list[str], relpath: str) -> str | None:
    """Return the allowed entry that covers relpath, or None."""
    for entry in allowed:
        if entry.endswith("/"):
            if relpath == entry.rstrip("/") or relpath.startswith(entry):
                return entry
        elif any(ch in entry for ch in "*?"):
            if fnmatch.fnmatchcase(relpath, entry):
                return entry
        elif relpath == entry:
            return entry
    return None


def _nearest_allowed(allowed: list[str], relpath: str) -> str:
    """The allowed entry sharing the longest prefix with relpath."""
    best, best_len = "", -1
    target = relpath.split("/")
    for entry in allowed:
        parts = entry.rstrip("/").split("/")
        n = 0
        for a, b in zip(parts, target):
            if a == b:
                n += 1
            else:
                break
        if n > best_len:
            best, best_len = entry, n
    return best


def refusal_reason(allowed: list[str], relpath: str) -> str:
    nearest = _nearest_allowed(allowed, relpath)
    if nearest:
        return (f"{relpath} is outside the declared scope; nearest "
                f"in-scope area is {nearest!r}. Declare it in the task "
                "spec or leave the file unchanged.")
    return (f"{relpath} is outside the declared scope and shares no "
            "area with any allowed entry. Declare it in the task spec "
            "or leave the file unchanged.")


@dataclass
class PermitDecision:
    path: str
    decision: str  # "ALLOW" | "REFUSE"
    reason: str
    matched: str = ""  # the allowed entry that covered the path, if any


def permit(allowed: list[str], proposed: list[str]) -> list[PermitDecision]:
    """Pre-flight lock: answer each proposed path, mechanically."""
    decisions: list[PermitDecision] = []
    for raw in proposed:
        relpath = str(raw).replace("\\", "/").lstrip("./")
        matched = matches_allowed(allowed, relpath)
        if matched is not None:
            decisions.append(PermitDecision(
                relpath, "ALLOW",
                f"covered by allowed entry {matched!r}", matched))
        else:
            decisions.append(PermitDecision(
                relpath, "REFUSE", refusal_reason(allowed, relpath)))
    return decisions


@dataclass
class ScopeReport:
    changes: list[Change] = field(default_factory=list)
    in_scope: list[Change] = field(default_factory=list)
    violations: list[Change] = field(default_factory=list)
    refusals: list[PermitDecision] = field(default_factory=list)

    @property
    def clean(self) -> bool:
        return not self.violations


def verify_changes(allowed: list[str],
                   changes: list[Change]) -> ScopeReport:
    """Post-hoc lock: classify a run's actual changes against scope."""
    report = ScopeReport(changes=list(changes))
    for change in changes:
        if matches_allowed(allowed, change.path) is not None:
            report.in_scope.append(change)
        else:
            report.violations.append(change)
            report.refusals.append(PermitDecision(
                change.path, "REFUSE",
                refusal_reason(allowed, change.path)))
    return report
