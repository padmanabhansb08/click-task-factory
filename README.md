# Coding Task Factory: Track 1 (Innodata AI Hackathon)

An automated pipeline that turns **`pallets/click` at release 8.5.1**
(`cf19179e8e2fd54c601378cec9e0d21bb12b6fb1`) into **validated Harbor task
packages** for feature-development work. Every task is checked by the factory
inside the same Docker image Harbor uses before it is packaged:

- its feature tests fail before the change,
- they pass after the change, repeatably,
- the change breaks no existing test, and
- mutation testing shows the feature tests catch broken implementations.

| Task | Category (variation axis) | What the agent must build |
|---|---|---|
| `click-command-aliases` | dispatch | `aliases=[...]` on commands: resolution, canonical names, help listing, collision rules |
| `click-duration-type` | value parsing | `click.Duration`: `1h30m` → `timedelta`, unit-ordering rules, bounds, metavar |
| `click-option-conflicts` | cross-parameter validation | `conflicts_with=[...]`: explicit-source rules (CLI/env vs default/default_map) |
| `click-response-files` | argv preprocessing | `@file` expansion: shlex, comments, nesting, cycle detection, `@@` escape, `--` |
| `click-option-help-groups` | help rendering | `help_group=` sections in `--help`, ordering and hidden-option rules |

Results: [`reports/summary.md`](reports/summary.md). Design:
[`TECHNICAL.md`](TECHNICAL.md).

---

## Requirements

- Docker (running)
- Python ≥ 3.11 (the pipeline uses only the standard library)
- Harbor 0.25.x: `pip install "harbor==0.25.*"`
- Git
- Optional: `ANTHROPIC_API_KEY`, only for generating *new* tasks with a model

## Quick start (reproduces everything)

```bash
pip install -r requirements.txt
python -m factory all            # prepare → build → harbor matrix → report
```

Or step by step:

```bash
python -m factory prepare        # clone click @ base commit, scan repo, build execution image
python -m factory build          # validate every candidate in Docker, package passing ones into tasks/
python -m factory harbor         # Harbor nop (expect 0.0) + oracle (expect 1.0) for every task
python -m factory report         # reports/summary.md + reports/summary.json
```

Useful flags: `--only <task-id> ...`, `--backend local` (validate in a local
venv when Docker is unavailable), and `--generator anthropic` (generate new
candidates with a model; needs `ANTHROPIC_API_KEY`).

### Checking one task by hand

```bash
harbor run -p tasks/click-duration-type -a nop    -k 1 -o out/nop    --no-delete -y   # → 0.0
harbor run -p tasks/click-duration-type -a oracle -k 1 -o out/oracle --no-delete -y   # → 1.0
```

## Repository layout

```
factory.toml              repo, base commit, pipeline settings
factory/                  the pipeline (python -m factory)
  cli.py                  prepare / build / harbor / report / all
  workspace.py            clone @ base commit, Dockerfile, image build, AST repo scan
  generators.py           replay generator + model-backed generator (propose → implement → retry)
  validate.py             runs the in-environment validator (Docker or local)
  package.py              writes Harbor task packages
  harbor_check.py         runs the nop/oracle matrix and reads rewards
  assets/
    validate_in_env.py    fail→pass, regressions, determinism, mutation testing (runs in container)
    grade.py              Harbor verifier: restore tests, run F2P + P2P, compute reward
    outcomes_plugin.py    pytest plugin: per-test outcomes as JSON (shared by validator and grader)
candidates/<id>/          generator output cache: feature.json, instruction.md, test_feature.py, solution.patch
tasks/<id>/               packaged Harbor tasks (the deliverable)
reports/                  validation verdicts, mutation results, Harbor logs, summary
```

## Task package format

```
tasks/<id>/
  instruction.md          the only file the evaluated agent sees
  task.toml               metadata incl. repo, base_commit (40 chars), license, counts, mutation score
  environment/Dockerfile  python:3.12-slim + click fetched at the exact base commit, pip install -e .
  solution/solve.sh       git apply /solution/solution.patch
  solution/solution.patch reference implementation
  tests/test.sh           Harbor entry point → grade.py
  tests/grade.py          restores original tests from base_commit, runs F2P and P2P, writes reward
  tests/test_feature.py   new feature tests
  tests/fail_to_pass.json SWE-bench style list of feature test IDs
  tests/pass_to_pass.json SWE-bench style list of regression test IDs
  tests/config.json       base commit, test dir, feature test destination
  tests/outcomes_plugin.py
```

**Reward:** 0.0 if any `pass_to_pass` test fails. Otherwise it is the share of
`fail_to_pass` tests that pass, so 1.0 when all of them pass.

## Tools and models used

- **Claude Code with Claude Opus 5.5 (`claude-opus-5-5`)** wrote the pipeline
  code and generated the five cached candidates in `candidates/`: feature
  ideas, instructions, tests and reference patches.
- **Claude Code with Claude Sonnet 5.5 (`claude-sonnet-5-5`)** was used in the
  same session for the first analysis of the guide, and later to run the
  validation and Harbor checks, write the summary report, edit the
  documentation and set up git. It did not write any task content.
- The pipeline's `anthropic` generator mode is configured for
  `claude-opus-5-5`. It was not run for the shipped tasks.
- Harbor 0.25.0, Docker, pytest 9.2.0 and Python 3.12.
