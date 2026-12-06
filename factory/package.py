"""Write a validated candidate out as a Harbor (0.25.x) task package."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

from factory.config import ASSETS, Config
from factory.validate import feature_dest
from factory.workspace import render_dockerfile

TEST_SH = """\
#!/bin/bash
# Harbor verifier entry point. Runs from the task working directory (/app).
set -uo pipefail
mkdir -p /logs/verifier
cd /app
if ! python /tests/grade.py; then
  echo "grader crashed" >&2
  [ -s /logs/verifier/reward.txt ] || echo 0 > /logs/verifier/reward.txt
fi
"""

SOLVE_SH = """\
#!/bin/bash
# Oracle: apply the reference implementation to the repository.
set -euo pipefail
cd /app
git apply --whitespace=nowarn /solution/solution.patch
git status --short
"""


def _toml_value(v) -> str:
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float)):
        return repr(v)
    if isinstance(v, (list, tuple)):
        return "[" + ", ".join(_toml_value(x) for x in v) + "]"
    return json.dumps(str(v))


def render_task_toml(cfg: Config, meta: dict, verdict: dict) -> str:
    r = cfg.repo
    mutation = verdict.get("mutation") or {}
    metadata = {
        "task_id": meta["id"],
        "title": meta["title"],
        "category": meta["category"],
        "difficulty": meta.get("difficulty", "medium"),
        "tags": meta.get("tags", []),
        "repo": r["name"],
        "repo_url": r["url"],
        "base_ref": r["base_ref"],
        "base_commit": cfg.base_commit,
        "license": r["license"],
        "language": r["language"],
        "test_runner": r["test_runner"],
        "task_type": "feature",
        "files_touched": meta.get("files_touched", []),
        "fail_to_pass_count": len(verdict["fail_to_pass"]),
        "pass_to_pass_count": len(verdict["pass_to_pass"]),
        "mutation_score": mutation.get("score") if mutation.get("score") is not None else -1,
        "generator": meta.get("generator", "unknown"),
    }
    lines = ['schema_version = "1.4"', "", "[metadata]"]
    lines += [f"{k} = {_toml_value(v)}" for k, v in metadata.items()]
    lines += [
        "",
        "[verifier]",
        "timeout_sec = 900.0",
        "",
        "[agent]",
        "timeout_sec = 1800.0",
        "",
        "[environment]",
        "build_timeout_sec = 900.0",
        "cpus = 2",
        "memory_mb = 4096",
        "",
    ]
    return "\n".join(lines)


def write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")


def package_task(cfg: Config, cand_dir: Path, verdict: dict) -> Path:
    meta = json.loads((cand_dir / "feature.json").read_text(encoding="utf-8"))
    task_id = meta["id"]
    task_dir = cfg.path("tasks") / task_id
    if task_dir.exists():
        shutil.rmtree(task_dir, ignore_errors=True)

    write_text(task_dir / "instruction.md", (cand_dir / "instruction.md").read_text(encoding="utf-8"))
    write_text(task_dir / "task.toml", render_task_toml(cfg, meta, verdict))
    write_text(task_dir / "environment" / "Dockerfile", render_dockerfile(cfg))

    write_text(task_dir / "solution" / "solve.sh", SOLVE_SH)
    shutil.copyfile(cand_dir / "solution.patch", task_dir / "solution" / "solution.patch")

    tests = task_dir / "tests"
    write_text(tests / "test.sh", TEST_SH)
    shutil.copyfile(ASSETS / "grade.py", tests / "grade.py")
    shutil.copyfile(ASSETS / "outcomes_plugin.py", tests / "outcomes_plugin.py")
    shutil.copyfile(cand_dir / "test_feature.py", tests / "test_feature.py")
    write_text(tests / "fail_to_pass.json", json.dumps(verdict["fail_to_pass"], indent=1) + "\n")
    write_text(tests / "pass_to_pass.json", json.dumps(verdict["pass_to_pass"], indent=1) + "\n")
    write_text(tests / "config.json", json.dumps({
        "base_commit": cfg.base_commit,
        "tests_dir": cfg.repo["tests_dir"],
        "feature_test_path": feature_dest(cfg, task_id),
    }, indent=1) + "\n")
    return task_dir
