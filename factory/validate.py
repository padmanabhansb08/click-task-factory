"""Host-side driver for assets/validate_in_env.py (Docker or local venv)."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

from factory.config import ASSETS, Config
from factory.workspace import ensure_clone, ensure_image


def feature_dest(cfg: Config, task_id: str) -> str:
    return f"{cfg.repo['tests_dir']}/test_feature_{task_id.replace('-', '_')}.py"


def validate_candidate(cfg: Config, task_id: str, cand_dir: Path, backend: str, log=print) -> dict:
    out_dir = cfg.path("reports") / "validation" / task_id
    out_dir.mkdir(parents=True, exist_ok=True)
    # Clear old results but keep the directory itself: on Windows a folder that
    # was just bind-mounted into a container can stay locked for a moment.
    for child in out_dir.iterdir():
        if child.is_dir():
            shutil.rmtree(child, ignore_errors=True)
        else:
            child.unlink(missing_ok=True)
    common = [
        "--base-commit", cfg.base_commit,
        "--feature-dest", feature_dest(cfg, task_id),
        "--tests-dir", cfg.repo["tests_dir"],
        "--source-prefix", cfg.repo["source_prefix"],
        "--mutants", str(cfg.pipeline["mutants_per_task"]),
        "--repeat", str(cfg.pipeline["determinism_reruns"]),
    ]

    if backend == "docker":
        image = ensure_image(cfg, log)
        cmd = [
            "docker", "run", "--rm", "--network", "none",
            "-v", f"{ASSETS}:/factory:ro",
            "-v", f"{cand_dir.resolve()}:/candidate:ro",
            "-v", f"{out_dir.resolve()}:/out",
            image, "python", "/factory/validate_in_env.py",
            "--repo", "/app", "--candidate", "/candidate", "--out", "/out", *common,
        ]
        env = None
    else:
        repo = ensure_clone(cfg)
        cmd = [
            sys.executable, str(ASSETS / "validate_in_env.py"),
            "--repo", str(repo), "--candidate", str(cand_dir.resolve()), "--out", str(out_dir), *common,
        ]
        env = dict(os.environ)
        env["PYTHONPATH"] = os.pathsep.join(
            p for p in (str(repo / cfg.repo["source_prefix"]), env.get("PYTHONPATH", "")) if p
        )

    proc = subprocess.run(cmd, capture_output=True, text=True, env=env, timeout=3600)
    (out_dir / "validator_stdout.log").write_text(proc.stdout + "\n" + proc.stderr, encoding="utf-8")
    verdict_path = out_dir / "verdict.json"
    if not verdict_path.exists():
        return {"ok": False, "checks": {"validator_crashed": {"ok": False, "detail": proc.stderr[-2000:]}}}
    verdict = json.loads(verdict_path.read_text(encoding="utf-8"))
    verdict["backend"] = backend
    return verdict


def failure_feedback(verdict: dict) -> str:
    """Compact description of failed checks, fed back to the generator."""
    lines = []
    for name, c in verdict.get("checks", {}).items():
        if not c["ok"]:
            lines.append(f"- {name}: {json.dumps(c['detail'])[:800]}")
    m = verdict.get("mutation") or {}
    survived = [x for x in m.get("mutants", []) if x.get("status") == "survived"]
    for s in survived[:5]:
        lines.append(f"- surviving mutant in {s['path']}:{s['line']} ({s['kind']}): `{s['new'].strip()}`")
    return "\n".join(lines) or "unknown failure"
