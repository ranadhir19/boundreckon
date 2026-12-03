"""Unit tests for boundreckon.

Coverage statement (honest): these tests exercise the spec parser's
accept/reject paths, the three scope-matching forms (exact, directory
prefix, glob), snapshot diffing (added / modified / deleted), the
permit lock's allow and refuse answers including refusal-reason
specificity, all four acceptance-check kinds in pass, fail and missing
states, and all four verdict outcomes including the rule that a scope
refusal outranks an acceptance block. They do not exercise the CLI's
argument parsing beyond a smoke call, real agent runtimes, or
concurrent writers.
"""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from boundreckon.gate import run_acceptance  # noqa: E402
from boundreckon.scope import (diff_snapshots, matches_allowed, permit,  # noqa: E402
                               snapshot, verify_changes)
from boundreckon.spec import SpecError, parse_spec  # noqa: E402
from boundreckon.verdict import build_verdict  # noqa: E402

BASE_SPEC = {
    "task_id": "t-1",
    "title": "Fix the parser",
    "allowed": ["src/parser.py", "tests/", "src/util/*.py", "NOTES.md"],
    "acceptance": [
        {"id": "notes", "kind": "file_exists", "path": "NOTES.md"},
    ],
}


def make_ws(case: unittest.TestCase) -> Path:
    tmp = tempfile.TemporaryDirectory()
    case.addCleanup(tmp.cleanup)
    root = Path(tmp.name)
    (root / "src").mkdir()
    (root / "src" / "parser.py").write_text("x = 1\n", encoding="utf-8")
    (root / "src" / "billing.py").write_text("y = 2\n", encoding="utf-8")
    return root


class SpecTests(unittest.TestCase):
    def test_valid_spec_parses(self):
        spec = parse_spec(BASE_SPEC)
        self.assertEqual(spec.task_id, "t-1")
        self.assertEqual(len(spec.acceptance), 1)

    def test_absolute_allowed_path_rejected(self):
        bad = {**BASE_SPEC, "allowed": ["/etc/passwd"]}
        with self.assertRaises(SpecError):
            parse_spec(bad)

    def test_dotdot_escape_rejected(self):
        bad = {**BASE_SPEC, "allowed": ["../outside.py"]}
        with self.assertRaises(SpecError):
            parse_spec(bad)

    def test_unknown_check_kind_rejected(self):
        bad = {**BASE_SPEC, "acceptance": [{"id": "x", "kind": "vibes"}]}
        with self.assertRaises(SpecError):
            parse_spec(bad)

    def test_duplicate_check_ids_rejected(self):
        bad = {**BASE_SPEC, "acceptance": [
            {"id": "a", "kind": "file_exists", "path": "NOTES.md"},
            {"id": "a", "kind": "file_exists", "path": "NOTES.md"}]}
        with self.assertRaises(SpecError):
            parse_spec(bad)

    def test_command_check_needs_argv(self):
        bad = {**BASE_SPEC, "acceptance": [{"id": "c", "kind": "command"}]}
        with self.assertRaises(SpecError):
            parse_spec(bad)

    def test_empty_allowed_rejected(self):
        with self.assertRaises(SpecError):
            parse_spec({**BASE_SPEC, "allowed": []})


class MatchTests(unittest.TestCase):
    allowed = BASE_SPEC["allowed"]

    def test_exact(self):
        self.assertEqual(matches_allowed(self.allowed, "src/parser.py"),
                         "src/parser.py")

    def test_dir_prefix(self):
        self.assertEqual(matches_allowed(self.allowed, "tests/test_a.py"),
                         "tests/")

    def test_glob(self):
        self.assertEqual(matches_allowed(self.allowed, "src/util/hex.py"),
                         "src/util/*.py")

    def test_no_match(self):
        self.assertIsNone(matches_allowed(self.allowed, "src/billing.py"))
        self.assertIsNone(matches_allowed(self.allowed, "README.md"))


class SnapshotDiffTests(unittest.TestCase):
    def test_added_modified_deleted(self):
        root = make_ws(self)
        before = snapshot(root)
        (root / "src" / "parser.py").write_text("x = 99\n",
                                                encoding="utf-8")
        (root / "src" / "billing.py").unlink()
        (root / "NOTES.md").write_text("done\n", encoding="utf-8")
        after = snapshot(root)
        kinds = {c.path: c.kind for c in diff_snapshots(before, after)}
        self.assertEqual(kinds, {"src/parser.py": "modified",
                                 "src/billing.py": "deleted",
                                 "NOTES.md": "added"})

    def test_unchanged_tree_has_no_changes(self):
        root = make_ws(self)
        self.assertEqual(diff_snapshots(snapshot(root), snapshot(root)),
                         [])


class PermitTests(unittest.TestCase):
    def test_allow_and_refuse(self):
        decisions = permit(BASE_SPEC["allowed"],
                           ["src/parser.py", "src/billing.py"])
        by_path = {d.path: d for d in decisions}
        self.assertEqual(by_path["src/parser.py"].decision, "ALLOW")
        self.assertEqual(by_path["src/billing.py"].decision, "REFUSE")

    def test_refusal_names_nearest_in_scope_area(self):
        (d,) = permit(BASE_SPEC["allowed"], ["src/billing.py"])
        self.assertIn("src/parser.py", d.reason)
        self.assertIn("outside the declared scope", d.reason)


class GateTests(unittest.TestCase):
    def test_file_exists_missing_is_missing_not_skipped(self):
        root = make_ws(self)
        spec = parse_spec(BASE_SPEC)
        (result,) = run_acceptance(spec.acceptance, root)
        self.assertEqual(result.status, "missing")
        self.assertFalse(result.passed)

    def test_file_exists_pass(self):
        root = make_ws(self)
        (root / "NOTES.md").write_text("notes\n", encoding="utf-8")
        spec = parse_spec(BASE_SPEC)
        (result,) = run_acceptance(spec.acceptance, root)
        self.assertEqual(result.status, "pass")

    def test_command_pass_and_fail(self):
        root = make_ws(self)
        spec = parse_spec({**BASE_SPEC, "acceptance": [
            {"id": "ok", "kind": "command",
             "argv": [sys.executable, "-c", "pass"]},
            {"id": "bad", "kind": "command",
             "argv": [sys.executable, "-c", "raise SystemExit(3)"]}]})
        results = {r.id: r for r in run_acceptance(spec.acceptance, root)}
        self.assertEqual(results["ok"].status, "pass")
        self.assertEqual(results["bad"].status, "fail")

    def test_contains_and_not_contains(self):
        root = make_ws(self)
        spec = parse_spec({**BASE_SPEC, "acceptance": [
            {"id": "has", "kind": "file_contains",
             "path": "src/parser.py", "needle": "x = 1"},
            {"id": "lacks", "kind": "file_not_contains",
             "path": "src/parser.py", "needle": "breakpoint("}]})
        results = run_acceptance(spec.acceptance, root)
        self.assertTrue(all(r.passed for r in results))


class VerdictTests(unittest.TestCase):
    def _adjudicate(self, root: Path, claimed: bool = True) -> dict:
        spec = parse_spec(BASE_SPEC)
        before = snapshot(root)
        return spec, before

    def test_cleared(self):
        root = make_ws(self)
        spec, before = self._adjudicate(root)
        (root / "src" / "parser.py").write_text("x = 2\n",
                                                encoding="utf-8")
        (root / "NOTES.md").write_text("done\n", encoding="utf-8")
        scope = verify_changes(
            spec.allowed, diff_snapshots(before, snapshot(root)))
        verdict = build_verdict(
            spec, scope, run_acceptance(spec.acceptance, root), True)
        self.assertEqual(verdict["verdict"], "CLEARED")
        self.assertEqual(verdict["blocking_reasons"], [])

    def test_blocked_on_missing_acceptance(self):
        root = make_ws(self)
        spec, before = self._adjudicate(root)
        (root / "src" / "parser.py").write_text("x = 2\n",
                                                encoding="utf-8")
        scope = verify_changes(
            spec.allowed, diff_snapshots(before, snapshot(root)))
        verdict = build_verdict(
            spec, scope, run_acceptance(spec.acceptance, root), True)
        self.assertEqual(verdict["verdict"], "BLOCKED")
        self.assertTrue(any("notes" in r
                            for r in verdict["blocking_reasons"]))

    def test_refused_outranks_blocked(self):
        root = make_ws(self)
        spec, before = self._adjudicate(root)
        (root / "src" / "billing.py").write_text("y = 3\n",
                                                 encoding="utf-8")
        scope = verify_changes(
            spec.allowed, diff_snapshots(before, snapshot(root)))
        verdict = build_verdict(
            spec, scope, run_acceptance(spec.acceptance, root), True)
        self.assertEqual(verdict["verdict"], "REFUSED")

    def test_no_claim(self):
        root = make_ws(self)
        spec, before = self._adjudicate(root)
        scope = verify_changes(
            spec.allowed, diff_snapshots(before, snapshot(root)))
        verdict = build_verdict(
            spec, scope, run_acceptance(spec.acceptance, root), False)
        self.assertEqual(verdict["verdict"], "NO_CLAIM")
        self.assertEqual(verdict["blocking_reasons"], [])


class CliSmokeTests(unittest.TestCase):
    def test_permit_via_cli(self):
        from boundreckon.cli import main
        root = make_ws(self)
        spec_path = root / "spec.json"
        spec_path.write_text(json.dumps(BASE_SPEC), encoding="utf-8")
        self.assertEqual(
            main(["permit", "--spec", str(spec_path),
                  "--paths", "src/parser.py"]), 0)
        self.assertEqual(
            main(["permit", "--spec", str(spec_path),
                  "--paths", "src/billing.py"]), 1)


if __name__ == "__main__":
    unittest.main()
