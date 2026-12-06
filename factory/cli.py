"""Command-line entry point: python -m factory <command>.

  prepare   clone the repo at the base commit, scan it, build the execution image
  build     generate (or replay) candidates, validate each one, package passing ones
  harbor    run Harbor's nop/oracle matrix on every packaged task
  report    write reports/summary.md and reports/summary.json
  all       prepare + build + harbor + report
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

from factory.config import Config
from factory.generators import AnthropicGenerator, make_generator
from factory.harbor_check import run_matrix
from factory.package import package_task
from factory.validate import failure_feedback, validate_candidate
from factory.workspace import docker_available, ensure_clone, ensure_image, save_scan


def log(msg: str) -> None:
    print(f"[{time.strftime('%H:%M:%S')}] {msg}", flush=True)


def _state_path(cfg: Config) -> Path:
    return cfg.path("reports") / "state.json"


def load_state(cfg: Config) -> dict:
    p = _state_path(cfg)
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {"tasks": {}}


def save_state(cfg: Config, state: dict) -> None:
    _state_path(cfg).write_text(json.dumps(state, indent=2), encoding="utf-8")


def pick_backend(cfg: Config, requested: str | None) -> str:
    backend = requested or cfg.pipeline["validation_backend"]
    if backend == "docker" and not docker_available():
        log("WARNING: Docker is not reachable; falling back to local validation")
        backend = "local"
    return backend


def cmd_prepare(cfg: Config, args) -> int:
    repo = ensure_clone(cfg)
    log(f"repo ready at {repo} ({cfg.base_commit})")
    digest = save_scan(cfg, repo)
    log(f"scanned {len(digest['modules'])} modules, {len(digest['tests'])} test files")
    if pick_backend(cfg, args.backend) == "docker":
        log(f"execution image: {ensure_image(cfg, log)}")
    return 0


def _record(state: dict, cfg: Config, cand: Path, verdict: dict, attempts: int) -> bool:
    meta = json.loads((cand / "feature.json").read_text(encoding="utf-8"))
    entry = {
        "title": meta["title"], "category": meta["category"], "attempts": attempts,
        "validation_ok": verdict["ok"], "backend": verdict.get("backend"),
        "counts": verdict.get("counts"),
        "mutation_score": (verdict.get("mutation") or {}).get("score"),
        "mutation_killed": (verdict.get("mutation") or {}).get("killed"),
        "mutation_total": (verdict.get("mutation") or {}).get("total"),
        "failed_checks": [k for k, v in verdict.get("checks", {}).items() if not v["ok"]],
    }
    if verdict["ok"]:
        entry["task_dir"] = str(package_task(cfg, cand, verdict).relative_to(cfg.root))
    state["tasks"][meta["id"]] = {**state["tasks"].get(meta["id"], {}), **entry}
    return verdict["ok"]


def cmd_build(cfg: Config, args) -> int:
    backend = pick_backend(cfg, args.backend)
    gen = make_generator(cfg, args.generator)
    state = load_state(cfg)
    target = args.count or cfg.pipeline["target_tasks"]
    log(f"generator={gen.name} backend={backend} target={target}")

    if gen.name == "replay":
        cands = gen.candidates(target)
        if args.only:
            cands = [c for c in cands if c.name in args.only]
        for cand in cands:
            log(f"validating {cand.name} ...")
            verdict = validate_candidate(cfg, cand.name, cand, backend, log)
            ok = _record(state, cfg, cand, verdict, 1)
            save_state(cfg, state)
            c = verdict.get("counts") or {}
            m = verdict.get("mutation") or {}
            log(f"  {'PASS' if ok else 'FAIL'} f2p={c.get('fail_to_pass')} p2p={c.get('pass_to_pass')} "
                f"mutation={m.get('killed')}/{m.get('total')}"
                + ("" if ok else f"\n{failure_feedback(verdict)}"))
    else:
        assert isinstance(gen, AnthropicGenerator)
        repo = ensure_clone(cfg)
        digest = save_scan(cfg, repo)
        used = [v["category"] for v in state["tasks"].values() if v.get("validation_ok")]
        produced = len(used)
        ideas = gen.propose(digest, (target - produced) * 2, used)
        for idea in ideas:
            if produced >= target:
                break
            cand = cfg.path("candidates") / idea["id"]
            feedback = ""
            for attempt in range(1, cfg.pipeline["max_attempts"] + 1):
                log(f"{idea['id']} attempt {attempt}")
                try:
                    gen.implement(idea, repo, cand, feedback)
                except Exception as e:  # malformed model output -> retry
                    feedback = f"- generation error: {e}"
                    continue
                verdict = validate_candidate(cfg, idea["id"], cand, backend, log)
                if _record(state, cfg, cand, verdict, attempt):
                    produced += 1
                    break
                feedback = failure_feedback(verdict)
            save_state(cfg, state)

    ok = [k for k, v in state["tasks"].items() if v.get("validation_ok")]
    log(f"{len(ok)} task(s) validated and packaged: {', '.join(ok)}")
    return 0 if ok else 1


def cmd_harbor(cfg: Config, args) -> int:
    state = load_state(cfg)
    bad = 0
    for task_id, entry in sorted(state["tasks"].items()):
        if not entry.get("task_dir") or (args.only and task_id not in args.only):
            continue
        log(f"harbor matrix: {task_id}")
        entry["harbor"] = run_matrix(cfg, cfg.root / entry["task_dir"], log)
        bad += not all(r["ok"] for r in entry["harbor"].values())
        save_state(cfg, state)
    return 1 if bad else 0


def cmd_report(cfg: Config, args) -> int:
    state = load_state(cfg)
    rows = []
    for task_id, e in sorted(state["tasks"].items()):
        h = e.get("harbor", {})
        rows.append({
            "task": task_id, "category": e["category"], "title": e["title"],
            "f2p": (e.get("counts") or {}).get("fail_to_pass"),
            "p2p": (e.get("counts") or {}).get("pass_to_pass"),
            "mutation": f"{e.get('mutation_killed')}/{e.get('mutation_total')}",
            "mutation_score": e.get("mutation_score"),
            "local_validation": "pass" if e.get("validation_ok") else "FAIL",
            "nop": h.get("nop", {}).get("reward"), "oracle": h.get("oracle", {}).get("reward"),
            "matrix_ok": all(r.get("ok") for r in h.values()) if h else None,
        })
    out = cfg.path("reports")
    (out / "summary.json").write_text(json.dumps(rows, indent=2), encoding="utf-8")
    md = [
        f"# Validation summary: {cfg.repo['name']} @ {cfg.repo['base_ref']} (`{cfg.base_commit}`)",
        "",
        "| Task | Category | F2P | P2P | Mutants killed | Local checks | Harbor nop (exp 0.0) | Harbor oracle (exp 1.0) |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for r in rows:
        md.append(f"| `{r['task']}` | {r['category']} | {r['f2p']} | {r['p2p']} | {r['mutation']} "
                  f"| {r['local_validation']} | {r['nop']} | {r['oracle']} |")
    (out / "summary.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    print("\n".join(md))
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m factory", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--config", type=Path)
    sub = ap.add_subparsers(dest="command", required=True)
    for name in ("prepare", "build", "harbor", "report", "all"):
        p = sub.add_parser(name)
        p.add_argument("--backend", choices=["docker", "local"])
        p.add_argument("--generator", choices=["replay", "anthropic"])
        p.add_argument("--count", type=int)
        p.add_argument("--only", nargs="*")
    args = ap.parse_args(argv)
    cfg = Config.load(args.config)

    if args.command == "all":
        rc = cmd_prepare(cfg, args) or cmd_build(cfg, args)
        rc = rc or cmd_harbor(cfg, args)
        cmd_report(cfg, args)
        return rc
    return {"prepare": cmd_prepare, "build": cmd_build, "harbor": cmd_harbor,
            "report": cmd_report}[args.command](cfg, args)


if __name__ == "__main__":
    sys.exit(main())
