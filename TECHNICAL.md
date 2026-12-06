# Technical explanation

## 1. Goal and constraints

The factory must take one of the three starter repositories at a real, stable
commit and produce feature-development tasks automatically. Every task must
satisfy Harbor's matrix: **nop → 0.0** and **oracle → 1.0**. The judges weight
repeatability and validity highest, so the design rule is: **a task is never
packaged until the factory has proven its validity itself**, in the same
container image Harbor will build.

## 2. Choices and assumptions

| Decision | Choice | Why |
|---|---|---|
| Repository | `pallets/click` | Pure Python and fast tests (~20 s for 2,400+). The domain has many independent extension points (dispatch, types, validation, argv, help). |
| Base commit | tag `8.5.1` = `cf19179e8e2fd54c601378cec9e0d21bb12b6fb1` | Latest release. The suite is green in the container. None of the five features exist upstream, which we checked against `main` at generation time. |
| Pipeline language | Python 3.11+, standard library only | Fewer moving parts for judges. Harbor is the only dependency. |
| Execution image | `python:3.12-slim` with git and `less`, repo fetched by exact SHA, `pip install -e .`, pytest pinned | Deterministic, with no later upstream changes. `less` is needed by click's own pager tests; the factory found this when the base suite was red in the container. |
| Test identity | A pytest plugin (`outcomes_plugin.py`) records one outcome per node ID | The validator and Harbor's grader classify tests **with the same code**, so `fail_to_pass.json` and `pass_to_pass.json` mean the same thing in both places. |

## 3. Pipeline

```
prepare ─▶ clone @ base SHA ─▶ AST scan of src/ (classes, methods, public API, test files)
        └▶ build execution image (tag = repo + SHA + hash of the Dockerfile)

build ─▶ generator ──▶ candidate (feature.json, instruction.md, test_feature.py, solution.patch)
             ▲                         │
             │ failure feedback        ▼
             └──────────── validate_in_env.py (inside the task image, --network none)
                              1. base + feature tests        → F2P = failing tests
                              2. base + full suite           → regression baseline (must be green)
                              3. git apply solution.patch    → must apply cleanly
                              4. feature tests ×3            → all pass, identical each run
                              5. solution + full suite       → zero regressions; P2P = passing in both
                              6. mutation testing            → ≥ 60 % of mutants killed
                         ──▶ package (Harbor 0.25 layout) ──▶ tasks/<id>/

harbor ─▶ harbor run -a nop    → expect 0.0
       └▶ harbor run -a oracle → expect 1.0      ──▶ reports/summary.md
```

### Generators

- **`anthropic`** (generate new tasks):
  1. *Propose*: the model gets the repository scan and the variation
     categories already used, and proposes features in **new** categories.
  2. *Implement*: the model returns `instruction_md`, `test_file` and
     search/replace `edits`. The edits are applied to a clean checkout and
     `git diff` produces the patch, so the model never hand-writes a unified
     diff.
  3. *Validate*: failed checks and surviving mutants are fed back for up to
     `max_attempts` retries.

  Accepted candidates are cached in `candidates/`.
- **`replay`** (default): rebuilds the task packages from the cached
  candidates. Judges can reproduce every shipped task without an API key, and
  re-running is deterministic. Model output is non-deterministic, so caching
  the accepted output is what makes the pipeline repeatable.

### The verifier (`tests/grade.py`)

1. It runs `git checkout <base_commit> -- tests`, restoring the original
   regression tests so an agent cannot weaken them, then installs the feature
   tests.
2. It runs the F2P tests and the P2P tests in separate pytest sessions, so a
   broken feature-test import cannot hide regression results.
3. The reward is 0.0 if any P2P test fails. Otherwise it is
   `passed_F2P / total_F2P`. Details go to `/logs/verifier/grading.json`.

## 4. Variation strategy

Each task in a batch must use a different **variation axis**, which is a
different part of the library and a different kind of reasoning:

| Axis | Task | What the agent must reason about |
|---|---|---|
| dispatch | command aliases | name resolution, canonical vs alias names, registration invariants |
| value parsing | Duration type | grammar (ordered units, fractions, bare numbers), bounds, error text |
| cross-validation | conflicts_with | parameter *sources* (CLI/env vs default/default_map), resilient parsing |
| argv preprocessing | response files | recursive expansion, cycle detection, escaping, `--` boundary, file I/O errors |
| help rendering | help groups | output layout: section order, hidden options, interaction with Group |

The tasks differ in behaviour, rules and interactions, not in wording. They
touch different functions (`Group.resolve_command`/`add_command`,
`types.py`, `Command.parse_args`, `Command.make_context`/`Context`,
`Command.format_options`). They also differ in difficulty (easy → hard).

## 5. Validation evidence

- `reports/validation/<id>/verdict.json` holds every check, the F2P and P2P
  lists, per-mutant results and timings.
- `reports/validation/<id>/pytest_*.log` holds the raw pytest logs for every
  run.
- `reports/harbor/<id>/{nop,oracle}/` holds Harbor job output and logs.
- `reports/summary.md` is the one-page matrix.

### Mutation testing

For every task, the factory mutates lines **added by the reference patch**:
operator swaps, `and`/`or`, `True`/`False`, `return None`, dropped `raise`,
dropped assignment, and constant +1. Mutants inside string literals,
docstrings and comments are skipped (found with the tokenizer). A mutant is
*killed* when any F2P test fails. The task is rejected below a 60 % kill rate.

Mutation testing found a real gap during development. In
`click-response-files`, changing `continue` to `break` survived because no
test passed more than one argument after `--`. The test was strengthened and
the mutant is now killed. In the final run every sampled mutant was killed
(see the table below); per-mutant detail is in each `verdict.json`.

The first run also showed the mutator's own weakness: it was changing words
inside docstrings and error-message strings (for example "is" to "is not"),
which produced meaningless survivors. It now uses Python's tokenizer to skip
strings and comments, so mutants only change executable code. The sample is
12 mutants per task (6 for `click-option-help-groups`, which adds fewer
mutable lines).

### Final results (pallets/click 8.5.1, run in Docker, Harbor 0.25.0)

| Task | F2P | P2P | Mutants killed | Harbor nop | Harbor oracle |
|---|---|---|---|---|---|
| `click-command-aliases` | 15 | 2435 | 12/12 | 0.0 | 1.0 |
| `click-duration-type` | 33 | 2434 | 12/12 | 0.0 | 1.0 |
| `click-option-conflicts` | 13 | 2435 | 12/12 | 0.0 | 1.0 |
| `click-option-help-groups` | 10 | 2434 | 6/6 | 0.0 | 1.0 |
| `click-response-files` | 16 | 2435 | 12/12 | 0.0 | 1.0 |

The nop rewards are 0.0 because no feature test passes (0 of N) while no
regression test fails. They are not crashes. Each run's `grading.json` is under
`reports/harbor/<task>/<agent>/`.

### Manual fixes (documented)

- The base suite was red inside `python:3.12-slim` because of a missing `less`
  binary (24 pager tests). Fix: added `less` to the image. This is
  environment-level, not per task.
- Two test expectations were corrected while authoring:
  - the argument error hint is `'[NAMES]...'`, not `'NAMES...'`;
  - click 8.5 deprecated `CliRunner.isolated_filesystem`, so the tests use
    `tmp_path`.
- No task package was edited by hand. Everything in `tasks/` is generated.

## 6. Reused components

- Harbor 0.25: the task format, `nop`/`oracle` agents and Docker runtime.
- The SWE-bench convention of `fail_to_pass.json` and `pass_to_pass.json`.
- Click's own test suite as the regression set (2,400+ tests).
- pytest, the repository's own test runner.

## 7. Models and tools

- **Claude Code with Claude Opus 5.5 (`claude-opus-5-5`)** wrote the pipeline
  and generated the five cached candidates: feature selection,
  instructions, tests and reference implementations. It did this in an
  interactive session acting as the "propose → implement" stage. The
  pipeline then validated and packaged them with no further edits.
- **Claude Code with Claude Sonnet 5.5 (`claude-sonnet-5-5`)** was used in the
  same session for the first analysis of the guide, and later to run the
  validation and Harbor checks, write the summary report, edit the
  documentation and set up git. It did not write any task content.
- The pipeline's `anthropic` generator targets `claude-opus-5-5` through the
  Messages API. It is included for generating further batches. The shipped
  tasks come from the `replay` cache; the generator mode was not run for them.

## 8. Limitations

- Mutation testing samples 6 to 12 mutants per task, not every possible one,
  and equivalent mutants are not detected automatically.
- The validation checks run in Linux containers. The pipeline itself was run
  on Windows 11 with Docker Desktop.
- The `anthropic` generator mode has not been run end-to-end here because no
  API key was available. It goes through exactly the same validation gate, so
  any candidate it produces is still checked before packaging.
- Only Python repositories are supported today (the validator relies on
  pytest). Supporting zod or jsoncpp would need a different outcomes
  collector (vitest JSON reporter, ctest `--output-junit`).
