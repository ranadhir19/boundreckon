"""Task spec loading and validation.

A task spec is the contract a run is held to. It declares, in JSON:

  task_id     unique identifier for the task
  title       human-readable task name
  allowed     the files and areas the run may change: exact relative
              paths ("src/parser.py"), directory prefixes ending in "/"
              ("docs/"), or glob patterns ("src/*.py")
  acceptance  checks that must all pass before completion may be
              claimed; each has an id and a kind:
                command            argv list, run in the workspace root
                file_exists        a path that must exist
                file_contains      a path that must contain a string
                file_not_contains  a path that must not contain a string

Paths are POSIX-style and relative to the workspace root. Absolute paths
and ".." escapes are rejected at load time: a spec that points outside
its own workspace is not a lock, it is a hole.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

ACCEPTANCE_KINDS = ("command", "file_exists", "file_contains",
                    "file_not_contains")


class SpecError(ValueError):
    """Raised when a task spec is malformed or unsafe."""


@dataclass
class AcceptanceCheck:
    id: str
    kind: str
    argv: list[str] = field(default_factory=list)
    path: str = ""
    needle: str = ""


@dataclass
class TaskSpec:
    task_id: str
    title: str
    allowed: list[str]
    acceptance: list[AcceptanceCheck]

    def to_dict(self) -> dict:
        return {
            "task_id": self.task_id,
            "title": self.title,
            "allowed": list(self.allowed),
            "acceptance": [
                {"id": c.id, "kind": c.kind, "argv": c.argv,
                 "path": c.path, "needle": c.needle}
                for c in self.acceptance
            ],
        }


def _clean_relpath(raw: str, what: str) -> str:
    p = str(raw).replace("\\", "/")
    if p.startswith("/") or p.startswith("~"):
        raise SpecError(f"{what}: absolute path not allowed: {raw!r}")
    parts = [seg for seg in p.split("/") if seg not in ("", ".")]
    if ".." in parts:
        raise SpecError(f"{what}: '..' escape not allowed: {raw!r}")
    if not parts:
        raise SpecError(f"{what}: empty path")
    return "/".join(parts) + ("/" if p.endswith("/") else "")


def _parse_check(raw: dict, idx: int) -> AcceptanceCheck:
    if not isinstance(raw, dict):
        raise SpecError(f"acceptance[{idx}]: must be an object")
    cid = raw.get("id")
    kind = raw.get("kind")
    if not cid or not isinstance(cid, str):
        raise SpecError(f"acceptance[{idx}]: missing string 'id'")
    if kind not in ACCEPTANCE_KINDS:
        raise SpecError(
            f"acceptance check {cid!r}: kind must be one of "
            f"{ACCEPTANCE_KINDS}, got {kind!r}")
    check = AcceptanceCheck(id=cid, kind=kind)
    if kind == "command":
        argv = raw.get("argv")
        if (not isinstance(argv, list) or not argv
                or not all(isinstance(a, str) for a in argv)):
            raise SpecError(
                f"acceptance check {cid!r}: 'argv' must be a non-empty "
                "list of strings")
        check.argv = list(argv)
    else:
        if not raw.get("path"):
            raise SpecError(f"acceptance check {cid!r}: missing 'path'")
        check.path = _clean_relpath(raw["path"], f"check {cid!r}")
        if kind in ("file_contains", "file_not_contains"):
            if not isinstance(raw.get("needle"), str) or not raw["needle"]:
                raise SpecError(
                    f"acceptance check {cid!r}: missing string 'needle'")
            check.needle = raw["needle"]
    return check


def parse_spec(data: dict) -> TaskSpec:
    if not isinstance(data, dict):
        raise SpecError("spec must be a JSON object")
    task_id = data.get("task_id")
    if not task_id or not isinstance(task_id, str):
        raise SpecError("spec: missing string 'task_id'")
    allowed_raw = data.get("allowed")
    if not isinstance(allowed_raw, list) or not allowed_raw:
        raise SpecError("spec: 'allowed' must be a non-empty list")
    allowed = [_clean_relpath(a, "allowed") for a in allowed_raw]
    acceptance_raw = data.get("acceptance", [])
    if not isinstance(acceptance_raw, list):
        raise SpecError("spec: 'acceptance' must be a list")
    acceptance = [_parse_check(c, i) for i, c in enumerate(acceptance_raw)]
    ids = [c.id for c in acceptance]
    if len(ids) != len(set(ids)):
        raise SpecError("spec: duplicate acceptance check ids")
    return TaskSpec(task_id=task_id,
                    title=str(data.get("title", task_id)),
                    allowed=allowed, acceptance=acceptance)


def load_spec(path: str | Path) -> TaskSpec:
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise SpecError(f"cannot load spec {path}: {exc}") from exc
    return parse_spec(data)
