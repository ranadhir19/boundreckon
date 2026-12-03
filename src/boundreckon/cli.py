"""boundreckon command line.

  boundreckon snapshot --root DIR --out FILE
      Record a content-addressed snapshot of a workspace.

  boundreckon permit --spec SPEC --paths PATH [PATH ...]
      Pre-flight scope lock: ALLOW or REFUSE each proposed path,
      with a specific reason for every refusal. Exit 1 if any refusal.

  boundreckon verify --spec SPEC --root DIR --before SNAPSHOT
                     [--claim] [--out VERDICT.json]
      Post-hoc adjudication: diff the workspace against the before
      snapshot, classify every change against the declared scope, run
      the acceptance gate, and emit the graded verdict. With --claim,
      the verdict adjudicates a completion claim. Exit 0 when the
      verdict is CLEARED (or NO_CLAIM without --claim), 1 when BLOCKED
      or REFUSED, 2 on usage errors.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .gate import run_acceptance
from .scope import diff_snapshots, permit, snapshot, verify_changes
from .spec import SpecError, load_spec
from .verdict import build_verdict, verdict_exit_code, write_verdict


def _cmd_snapshot(args: argparse.Namespace) -> int:
    snap = snapshot(args.root)
    Path(args.out).write_text(json.dumps(snap, indent=2) + "\n",
                              encoding="utf-8")
    print(f"snapshot: {len(snap)} file(s) recorded from {args.root}")
    return 0


def _cmd_permit(args: argparse.Namespace) -> int:
    spec = load_spec(args.spec)
    decisions = permit(spec.allowed, args.paths)
    refused = 0
    for d in decisions:
        print(f"{d.decision:6} {d.path} — {d.reason}")
        refused += d.decision == "REFUSE"
    print(f"permit: {len(decisions) - refused} allowed, {refused} refused")
    return 1 if refused else 0


def _cmd_verify(args: argparse.Namespace) -> int:
    spec = load_spec(args.spec)
    try:
        before = json.loads(Path(args.before).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        print(f"error: cannot load snapshot {args.before}: {exc}",
              file=sys.stderr)
        return 2
    after = snapshot(args.root)
    changes = diff_snapshots(before, after)
    scope = verify_changes(spec.allowed, changes)
    results = run_acceptance(spec.acceptance, args.root)
    verdict = build_verdict(spec, scope, results, claimed=args.claim)
    if args.out:
        write_verdict(verdict, args.out)
    print(f"task {spec.task_id}: {len(changes)} change(s), "
          f"{len(scope.violations)} scope violation(s), "
          f"acceptance {sum(r.passed for r in results)}/{len(results)} passed")
    for reason in verdict["blocking_reasons"]:
        print(f"  blocked: {reason}")
    print(f"verdict: {verdict['verdict']}")
    return verdict_exit_code(verdict)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="boundreckon",
        description="Enforcement harness for coding agents: scope "
                    "locks, acceptance gates, graded verdicts.")
    sub = parser.add_subparsers(dest="command", required=True)

    p_snap = sub.add_parser("snapshot", help="snapshot a workspace")
    p_snap.add_argument("--root", required=True)
    p_snap.add_argument("--out", required=True)
    p_snap.set_defaults(func=_cmd_snapshot)

    p_perm = sub.add_parser("permit", help="pre-flight scope lock")
    p_perm.add_argument("--spec", required=True)
    p_perm.add_argument("--paths", nargs="+", required=True)
    p_perm.set_defaults(func=_cmd_permit)

    p_ver = sub.add_parser("verify", help="adjudicate a finished run")
    p_ver.add_argument("--spec", required=True)
    p_ver.add_argument("--root", required=True)
    p_ver.add_argument("--before", required=True)
    p_ver.add_argument("--claim", action="store_true",
                       help="adjudicate a completion claim")
    p_ver.add_argument("--out")
    p_ver.set_defaults(func=_cmd_verify)

    args = parser.parse_args(argv)
    try:
        return args.func(args)
    except SpecError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
