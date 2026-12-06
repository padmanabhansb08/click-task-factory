# Walkthrough video script (about 4 minutes)

Record your screen with a terminal open in this folder. Docker must be
running.

## 1. The problem (20 s)

Show `factory.toml`. Say:

"We build a factory, not hand-made tasks. The input is pallets/click at
release 8.5.1, pinned to its full commit hash. The output is Harbor task
packages for new-feature work."

## 2. Run the pipeline (90 s)

Run these commands one at a time:

```
python -m factory prepare
python -m factory build
```

As it runs, point out:

- `prepare` clones at the exact SHA, scans the source with the AST, and builds
  the same Docker image Harbor uses.
- For each candidate, `build` runs the validator inside the container with no
  network:
  - the feature tests fail on the base commit,
  - they pass with the solution, three times in a row,
  - none of the 2,400+ existing tests regress,
  - mutation testing then breaks the solution on purpose to prove the tests
    notice.
- Only candidates that pass every check get packaged.

## 3. One task up close (45 s)

Open `tasks/click-response-files/`:

- `instruction.md` is the only file the agent sees. It is precise and has
  exact error messages.
- `tests/fail_to_pass.json` and `pass_to_pass.json` follow SWE-bench style.
- `task.toml` contains `base_commit`, the license and the mutation score.
- `tests/grade.py` restores the original tests first, so an agent cannot
  cheat by editing them.

## 4. Harbor matrix (60 s)

Run:

```
python -m factory harbor
```

Or, for one task live:

```
harbor run -p tasks/click-duration-type -a nop -k 1 -o out/nop --no-delete -y
harbor run -p tasks/click-duration-type -a oracle -k 1 -o out/oracle --no-delete -y
```

Show nop = 0.0 and oracle = 1.0.

## 5. Evidence (30 s)

Open `reports/summary.md`, which has all five tasks with F2P, P2P, mutation
score, nop and oracle. Then show the bug mutation testing caught in our own
tests: the `continue`→`break` mutant in response files (see `TECHNICAL.md` §5).

## 6. Variation (15 s)

"Five tasks on five different axes: dispatch, value parsing,
cross-parameter validation, argv preprocessing and help rendering. They
differ in behaviour, not in wording."
