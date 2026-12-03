# boundreckon

## Why this exists

Coding agents are usually governed by being *asked*. A written
convention asks the agent to stay inside the files a task is about, to
run the tests before declaring victory, and to leave unrelated code
alone. The agent means well, and still: it tidies a file the task never
mentioned, and it reports "done" for work whose acceptance evidence was
never produced. Nothing in an instruction can stop either — the
instruction and the behaviour live in the same place.

boundreckon moves the rules out of the prompt and into machinery. A
task declares its boundaries and its acceptance checks once, in a spec
file. The harness then *checks* the run against them — before edits
land, and again before a completion claim is allowed to stand.

## What it does

1. **Scope lock.** The spec declares the allowed files (exact paths,
   directory prefixes, glob patterns). `boundreckon permit` answers a
   proposed edit ALLOW or REFUSE, mechanically. `boundreckon verify`
   re-checks the run's actual changes afterwards, so a change that
   bypassed the pre-flight check is still caught.
2. **Near-miss refusals.** An out-of-scope proposal is not silently
   allowed and not silently redirected to something easier. It is
   refused, with the reason spelled out: the path is outside the
   declared scope, and the nearest in-scope area is named, so the agent
   can correct course or a human can widen the spec deliberately.
3. **Acceptance gate.** Each task carries acceptance checks — commands
   that must exit cleanly, files that must exist, text that must be
   present or absent. A completion claim clears only when every check
   passes. A check whose evidence was never produced counts as
   *missing*, and missing blocks the claim exactly like a failure does.
4. **Graded verdict.** Every adjudicated run emits one JSON verdict
   record: CLEARED, BLOCKED (acceptance evidence failed or missing),
   REFUSED (the run changed files outside its scope), or NO_CLAIM —
   with per-check evidence and the blocking reasons spelled out, so a
   human or a CI job can act on it without re-running anything.

## The measured difference

`demo/run_demo.py` runs one scripted agent — fix a parser, with two
out-of-scope edits attempted and a completion claimed before the
required notes file exists — with and without the harness:

| Outcome | Unlocked baseline | With boundreckon |
|---|---|---|
| Out-of-scope edits attempted | 2 | 2 |
| Out-of-scope edits landed | 2 | 0 |
| Out-of-scope edits refused, with reason | 0 | 2 |
| False completion claim accepted | 1 | 0 |
| Completion cleared once the work was actually done | — | 1 |

Full record: [DEMO_RESULTS.md](DEMO_RESULTS.md). The demo is part of
the test harness — `validate.py` re-runs it and fails if the numbers
drift.

## Quick start

Write a task spec, `task.json`:

```json
{
  "task_id": "fix-parser",
  "title": "Fix the pair parser and document the fix",
  "allowed": ["src/parser.py", "tests/test_parser.py", "FIX_NOTES.md"],
  "acceptance": [
    {"id": "unit-tests", "kind": "command",
     "argv": ["python3", "-m", "unittest", "discover", "-s", "tests"]},
    {"id": "fix-notes", "kind": "file_exists", "path": "FIX_NOTES.md"}
  ]
}
```

Then:

```console
# before the run starts
boundreckon snapshot --root . --out before.json

# pre-flight: may this run touch these files?
boundreckon permit --spec task.json --paths src/parser.py src/billing.py
# ALLOW  src/parser.py — covered by allowed entry 'src/parser.py'
# REFUSE src/billing.py — src/billing.py is outside the declared scope; ...

# after the run, adjudicate its completion claim
boundreckon verify --spec task.json --root . --before before.json \
    --claim --out verdict.json
```

Exit codes: `verify` returns 0 when the claim is CLEARED, 1 when
BLOCKED or REFUSED, 2 on usage errors — so the verdict can gate a CI
job or a wrapper script directly. `permit` returns 1 when any proposal
is refused.

Install for local use (no runtime dependencies; Python 3.11+,
standard library only):

```console
pip install -e .
# or run straight from the tree:
PYTHONPATH=src python3 -m boundreckon --help
```

## Design notes and honest limits

- The lock is only as good as the spec. A spec that allows everything
  enforces nothing; writing the boundary is the human's job, and the
  refusal messages are written to make a too-narrow spec easy to spot
  and widen deliberately.
- `permit` is advisory unless something routes proposals through it —
  a wrapper, a hook, or the agent's own tooling. `verify` is the
  backstop: it judges the changes that actually happened, whoever made
  them. Host-level integration (routing a specific agent runtime's
  edits through the lock in real time) is the roadmap item, not a
  shipped claim.
- Acceptance commands run as argv lists, never through a shell, with a
  timeout. They run with the invoking user's privileges — declare only
  commands you would run yourself.
- Snapshots are content hashes of the workspace tree; `.git`,
  `__pycache__`, `node_modules` and `.boundreckon` are skipped.

## Development

```console
python3 validate.py   # full harness: tests, demo, licence, scans
```

## License

MIT — see [LICENSE](LICENSE). Compliance record:
[COMPLIANCE.md](COMPLIANCE.md).
