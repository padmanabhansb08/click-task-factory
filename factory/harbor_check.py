"""Run Harbor's validation matrix (nop -> 0.0, oracle -> 1.0) on task packages."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import time
from pathlib import Path

from factory.config import Config

EXPECTED = {"nop": 0.0, "oracle": 1.0}


def _find_rewards(obj, found: list) -> None:
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k in ("reward", "rewards") and isinstance(v, (int, float)) and not isinstance(v, bool):
                found.append(float(v))
            elif k == "rewards" and isinstance(v, dict) and isinstance(v.get("reward"), (int, float)):
                found.append(float(v["reward"]))
            else:
                _find_rewards(v, found)
    elif isinstance(obj, list):
        for v in obj:
            _find_rewards(v, found)


def read_reward(out_dir: Path) -> float | None:
    """Prefer the verifier's reward.txt; fall back to any result.json."""
    for p in sorted(out_dir.rglob("reward.txt")):
        try:
            return float(p.read_text().strip())
        except ValueError:
            pass
    for p in sorted(out_dir.rglob("result.json")):
        found: list[float] = []
        try:
            _find_rewards(json.loads(p.read_text(encoding="utf-8")), found)
        except json.JSONDecodeError:
            continue
        if found:
            return found[0]
    return None


def run_matrix(cfg: Config, task_dir: Path, log=print) -> dict:
    results = {}
    for agent, expected in EXPECTED.items():
        out = cfg.path("reports") / "harbor" / task_dir.name / agent
        if out.exists():
            shutil.rmtree(out, ignore_errors=True)
        out.mkdir(parents=True, exist_ok=True)
        cmd = ["harbor", "run", "-p", str(task_dir), "-a", agent, "-k", "1", "-o", str(out), "--no-delete", "-y"]
        t0 = time.time()
        env = {**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1"}
        proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8",
                              errors="replace", timeout=3600, env=env)
        (out / "harbor_stdout.log").write_text((proc.stdout or "") + "\n" + (proc.stderr or ""),
                                               encoding="utf-8")
        reward = read_reward(out)
        ok = reward is not None and abs(reward - expected) < 1e-9
        results[agent] = {
            "reward": reward, "expected": expected, "ok": ok,
            "exit_code": proc.returncode, "elapsed_sec": round(time.time() - t0, 1),
            "command": " ".join(cmd),
        }
        log(f"  harbor {agent:<6} reward={reward} expected={expected} {'OK' if ok else 'MISMATCH'}")
    return results
