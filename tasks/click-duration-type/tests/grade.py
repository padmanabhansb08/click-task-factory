#!/usr/bin/env python3
"""Harbor verifier for a generated task (copied to /tests/grade.py).

1. Restore the repository's original test files from the base commit, so an
   agent cannot weaken regression tests, then drop in the feature tests.
2. Run the feature tests (fail_to_pass) and the regression tests
   (pass_to_pass) in separate pytest sessions.
3. Reward: 0.0 if any regression test fails; otherwise the share of passing
   feature tests (1.0 when all pass). Written to /logs/verifier/reward.txt.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

TESTS = Path(__file__).resolve().parent
LOGS = Path(os.environ.get("VERIFIER_LOGS", "/logs/verifier"))
REPO = Path(os.environ.get("REPO_DIR", "/app"))


def load(name: str):
    return json.loads((TESTS / name).read_text(encoding="utf-8"))


def run_pytest(label: str, targets: list[str]) -> dict[str, str]:
    out = LOGS / f"outcomes_{label}.json"
    env = dict(os.environ)
    env["PYTHONPATH"] = os.pathsep.join(
        p for p in (str(TESTS), env.get("PYTHONPATH", "")) if p
    )
    env["OUTCOMES_JSON"] = str(out)
    cmd = [
        sys.executable, "-m", "pytest",
        "-p", "outcomes_plugin", "-p", "no:cacheprovider",
        "-q", "-rfE", "--continue-on-collection-errors", *targets,
    ]
    with open(LOGS / f"pytest_{label}.log", "w", encoding="utf-8") as log:
        subprocess.run(cmd, cwd=REPO, env=env, stdout=log, stderr=subprocess.STDOUT)
    if not out.exists():
        return {}
    return json.loads(out.read_text(encoding="utf-8"))


def main() -> int:
    LOGS.mkdir(parents=True, exist_ok=True)
    cfg = load("config.json")
    f2p: list[str] = load("fail_to_pass.json")
    p2p: list[str] = load("pass_to_pass.json")

    # 1. Restore pristine test files and install the feature tests.
    restore = subprocess.run(
        ["git", "checkout", "-q", cfg["base_commit"], "--", cfg["tests_dir"]],
        cwd=REPO, capture_output=True, text=True,
    )
    dest = REPO / cfg["feature_test_path"]
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(TESTS / "test_feature.py", dest)

    # 2. Run both groups.
    feature_files = sorted({i.split("::")[0] for i in f2p})
    regression_files = sorted({i.split("::")[0] for i in p2p})
    feat = run_pytest("fail_to_pass", feature_files)
    reg = run_pytest("pass_to_pass", regression_files)

    # 3. Reward.
    f2p_passed = [i for i in f2p if feat.get(i) == "passed"]
    p2p_failed = [i for i in p2p if reg.get(i) != "passed"]

    if p2p_failed:
        reward = 0.0
    elif f2p:
        reward = len(f2p_passed) / len(f2p)
    else:
        reward = 0.0

    summary = {
        "reward": reward,
        "fail_to_pass": {"total": len(f2p), "passed": len(f2p_passed)},
        "pass_to_pass": {"total": len(p2p), "failed": len(p2p_failed)},
        "failed_feature_tests": [i for i in f2p if i not in f2p_passed],
        "failed_regression_tests": p2p_failed[:200],
        "test_restore_ok": restore.returncode == 0,
    }
    (LOGS / "grading.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    (LOGS / "reward.txt").write_text(f"{reward}\n", encoding="utf-8")
    print(json.dumps({k: summary[k] for k in ("reward", "fail_to_pass", "pass_to_pass")}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
