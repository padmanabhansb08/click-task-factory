#!/usr/bin/env python3
"""Validate one candidate task inside its execution environment.

Runs in the task's Docker image (default) or against a local clone. Steps:

  1. base commit + feature tests   -> every feature test that fails here is a
                                      fail_to_pass candidate
  2. base commit + full suite      -> regression baseline
  3. apply solution.patch          -> feature tests must all pass, and pass
                                      deterministically (re-run N times)
  4. solution + full suite         -> no regression may break
  5. mutation testing              -> mutate lines the solution added and check
                                      the feature tests catch each mutant

Writes a JSON verdict (lists for fail_to_pass.json / pass_to_pass.json, all
check results, mutation score) to --out. Standard library only.
"""

from __future__ import annotations

import argparse
import json
import os
import random
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent


def sh(cmd: list[str], cwd: Path, check: bool = True) -> subprocess.CompletedProcess:
    proc = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True)
    if check and proc.returncode != 0:
        raise RuntimeError(f"{' '.join(cmd)} failed:\n{proc.stdout}\n{proc.stderr}")
    return proc


def run_pytest(repo: Path, targets: list[str], out_dir: Path, label: str,
               timeout: int = 1800) -> dict[str, str]:
    out = out_dir / f"outcomes_{label}.json"
    if out.exists():
        out.unlink()
    env = dict(os.environ)
    env["PYTHONPATH"] = os.pathsep.join(p for p in (str(HERE), env.get("PYTHONPATH", "")) if p)
    env["OUTCOMES_JSON"] = str(out)
    cmd = [sys.executable, "-m", "pytest", "-p", "outcomes_plugin", "-p", "no:cacheprovider",
           "-q", "--continue-on-collection-errors", *targets]
    with open(out_dir / f"pytest_{label}.log", "w", encoding="utf-8") as log:
        try:
            subprocess.run(cmd, cwd=repo, env=env, stdout=log, stderr=subprocess.STDOUT,
                           timeout=timeout)
        except subprocess.TimeoutExpired:
            return {"<timeout>": "error"}
    if not out.exists():
        return {"<no-report>": "error"}
    return json.loads(out.read_text(encoding="utf-8"))


# --------------------------------------------------------------------------- mutation


_SWAPS = [
    (r"==", "!="), (r"!=", "=="), (r"<=", ">"), (r">=", "<"),
    (r"(?<![<>=!-])<(?![<=])", ">="), (r"(?<![<>=!-])>(?![>=])", "<="),
    (r"\bnot in\b", "in"), (r"(?<!not )\bin\b(?= )", "not in"),
    (r"\bis not\b", "is"), (r"\bis\b(?! not)", "is not"),
    (r"\bTrue\b", "False"), (r"\bFalse\b", "True"),
    (r"\band\b", "or"), (r"\bor\b", "and"),
    (r"\bif not\b", "if"), (r"\bcontinue\b", "break"),
    (r"\+= ", "-= "), (r"(?<=\d)\s\*\s(?=\d)", " + "),
]


def patch_added_lines(patch_text: str, source_prefix: str) -> list[tuple[str, int, str]]:
    """Return (path, 1-based line number in new file, text) for added code lines."""
    result = []
    path = None
    new_line = 0
    for line in patch_text.splitlines():
        if line.startswith("+++ "):
            name = line[4:].strip()
            name = name[2:] if name.startswith("b/") else name
            path = name if name.startswith(source_prefix) and name.endswith(".py") else None
        elif line.startswith("@@"):
            m = re.search(r"\+(\d+)", line)
            new_line = int(m.group(1)) if m else 0
        elif path is None:
            continue
        elif line.startswith("+"):
            text = line[1:]
            stripped = text.strip()
            if stripped and not stripped.startswith(("#", '"""', "'''", ":", "..")) \
                    and not stripped.startswith(("def ", "class ", "import ", "from ")):
                result.append((path, new_line, text))
            new_line += 1
        elif line.startswith("-"):
            continue
        else:
            new_line += 1
    return result


def non_code_spans(source: str) -> dict[int, list[tuple[int, int]]]:
    """Column spans per line covered by string literals, f-string text and
    comments. Mutating inside those only produces noise mutants."""
    import io
    import tokenize

    kinds = {tokenize.STRING, tokenize.COMMENT}
    for name in ("FSTRING_START", "FSTRING_MIDDLE", "FSTRING_END"):
        if hasattr(tokenize, name):
            kinds.add(getattr(tokenize, name))
    spans: dict[int, list[tuple[int, int]]] = {}
    try:
        for tok in tokenize.generate_tokens(io.StringIO(source).readline):
            if tok.type in kinds:
                (sl, sc), (el, ec) = tok.start, tok.end
                for ln in range(sl, el + 1):
                    spans.setdefault(ln, []).append((sc if ln == sl else 0, ec if ln == el else 10**9))
    except (tokenize.TokenError, SyntaxError):
        pass
    return spans


def make_mutants(lines: list[tuple[str, int, str]], limit: int, seed: int,
                 spans_by_path: dict[str, dict[int, list[tuple[int, int]]]] | None = None) -> list[dict]:
    mutants = []
    spans_by_path = spans_by_path or {}
    for path, lineno, text in lines:
        spans = spans_by_path.get(path, {}).get(lineno, [])

        def in_code(a: int, b: int) -> bool:
            return not any(a < s1 and b > s0 for s0, s1 in spans)

        stripped = text.strip()
        indent = text[: len(text) - len(text.lstrip())]
        first = len(indent)
        if not stripped or not in_code(first, first + 1):
            continue  # docstring / comment / string continuation line
        for pattern, repl in _SWAPS:
            for m in re.finditer(pattern, text):
                if in_code(m.start(), m.end()):
                    new = text[: m.start()] + repl + text[m.end():]
                    mutants.append({"path": path, "line": lineno, "kind": f"swap {pattern!s} -> {repl}",
                                    "old": text, "new": new})
                    break
        if stripped.startswith("return ") and stripped != "return None" and not stripped.endswith(("(", "[", "{")):
            mutants.append({"path": path, "line": lineno, "kind": "return None",
                            "old": text, "new": f"{indent}return None"})
        if stripped.startswith("raise ") and not stripped.endswith(("(", "[", "{")):
            mutants.append({"path": path, "line": lineno, "kind": "drop raise",
                            "old": text, "new": f"{indent}pass"})
        if re.match(r"^[A-Za-z_][\w\.\[\]\"']*\s*(\+|-)?=\s", stripped) and not stripped.endswith(("(", "[", "{", ",")):
            mutants.append({"path": path, "line": lineno, "kind": "drop assignment",
                            "old": text, "new": f"{indent}pass"})
        for m in re.finditer(r"(?<![\w.])(\d+)(?![\w.])", text):
            if in_code(m.start(), m.end()) and not stripped.startswith(("return", "raise")):
                new = text[: m.start()] + str(int(m.group(1)) + 1) + text[m.end():]
                mutants.append({"path": path, "line": lineno, "kind": "constant +1",
                                "old": text, "new": new})
                break
    # Spread the sample across lines: round-robin by line, deterministic order.
    rng = random.Random(seed)
    by_line: dict[tuple[str, int], list[dict]] = {}
    for mut in mutants:
        by_line.setdefault((mut["path"], mut["line"]), []).append(mut)
    for group in by_line.values():
        rng.shuffle(group)
    keys = list(by_line)
    rng.shuffle(keys)
    picked = []
    while keys and len(picked) < limit:
        for key in list(keys):
            if not by_line[key]:
                keys.remove(key)
                continue
            picked.append(by_line[key].pop())
            if len(picked) >= limit:
                break
    for i, mut in enumerate(picked):
        mut["id"] = i
    return picked


def run_mutation(repo: Path, patch_text: str, feature_targets: list[str], f2p: list[str],
                 out_dir: Path, limit: int, seed: int, source_prefix: str) -> dict:
    lines = patch_added_lines(patch_text, source_prefix)
    spans_by_path = {
        path: non_code_spans((repo / path).read_text(encoding="utf-8"))
        for path in {p for p, _, _ in lines}
    }
    mutants = make_mutants(lines, limit, seed, spans_by_path)
    results = []
    for mut in mutants:
        file_path = repo / mut["path"]
        original = file_path.read_text(encoding="utf-8")
        file_lines = original.split("\n")
        idx = mut["line"] - 1
        if idx >= len(file_lines) or file_lines[idx] != mut["old"]:
            results.append({**mut, "status": "skipped (line mismatch)"})
            continue
        file_lines[idx] = mut["new"]
        file_path.write_text("\n".join(file_lines), encoding="utf-8")
        try:
            outcomes = run_pytest(repo, feature_targets, out_dir, "mutant", timeout=300)
        finally:
            file_path.write_text(original, encoding="utf-8")
        failing = [i for i in f2p if outcomes.get(i) != "passed"]
        status = "killed" if failing or any(v in ("collection_error", "error") for v in outcomes.values()) else "survived"
        results.append({**mut, "status": status, "failing_tests": failing[:5]})
    considered = [r for r in results if r["status"] in ("killed", "survived")]
    killed = sum(r["status"] == "killed" for r in considered)
    return {
        "total": len(considered),
        "killed": killed,
        "score": round(killed / len(considered), 3) if considered else None,
        "mutants": results,
    }


# --------------------------------------------------------------------------- main


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    ap.add_argument("--base-commit", required=True)
    ap.add_argument("--candidate", required=True, help="dir with solution.patch + test_feature.py")
    ap.add_argument("--feature-dest", required=True, help="repo-relative path for the feature tests")
    ap.add_argument("--tests-dir", default="tests")
    ap.add_argument("--source-prefix", default="src/")
    ap.add_argument("--out", required=True)
    ap.add_argument("--mutants", type=int, default=12)
    ap.add_argument("--repeat", type=int, default=3)
    ap.add_argument("--seed", type=int, default=1234)
    args = ap.parse_args()

    repo = Path(args.repo)
    cand = Path(args.candidate)
    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    patch_path = cand / "solution.patch"
    patch_text = patch_path.read_text(encoding="utf-8")
    t0 = time.time()
    checks: dict[str, dict] = {}

    def check(name: str, ok: bool, detail=None):
        checks[name] = {"ok": bool(ok), "detail": detail}

    # Pristine base checkout.
    sh(["git", "checkout", "-q", "-f", args.base_commit], repo)
    sh(["git", "clean", "-fdq", "-e", "*.egg-info"], repo)
    head = sh(["git", "rev-parse", "HEAD"], repo).stdout.strip()
    check("base_commit_checked_out", head == args.base_commit, head)

    dest = repo / args.feature_dest
    shutil.copyfile(cand / "test_feature.py", dest)
    feature_targets = [args.feature_dest]

    # 1 + 2. Base runs.
    base_feat = run_pytest(repo, feature_targets, out_dir, "base_feature")
    base_all = run_pytest(repo, [args.tests_dir, f"--ignore={args.feature_dest}"], out_dir, "base_suite")
    base_suite_failures = sorted(k for k, v in base_all.items() if v in ("failed", "error", "collection_error"))
    check("base_suite_green", not base_suite_failures, base_suite_failures[:20])

    # 3. Apply solution.
    applied = sh(["git", "apply", "--whitespace=nowarn", str(patch_path)], repo, check=False)
    check("solution_applies", applied.returncode == 0, applied.stderr.strip()[:500])
    if applied.returncode != 0:
        verdict = {"ok": False, "checks": checks, "elapsed_sec": round(time.time() - t0, 1)}
        (out_dir / "verdict.json").write_text(json.dumps(verdict, indent=2), encoding="utf-8")
        print(json.dumps({"ok": False, "reason": "patch does not apply"}))
        return 1

    sol_runs = [run_pytest(repo, feature_targets, out_dir, f"solution_feature_{i}") for i in range(args.repeat)]
    sol_feat = sol_runs[0]
    sol_all = run_pytest(repo, [args.tests_dir, f"--ignore={args.feature_dest}"], out_dir, "solution_suite")

    feature_ids = sorted(k for k in sol_feat if "::" in k)
    f2p = [i for i in feature_ids if base_feat.get(i) != "passed" and sol_feat.get(i) == "passed"]
    feature_p2p = [i for i in feature_ids if base_feat.get(i) == "passed" and sol_feat.get(i) == "passed"]
    not_passing = [i for i in feature_ids if sol_feat.get(i) != "passed"]
    flaky = sorted({i for run in sol_runs[1:] for i in feature_ids if run.get(i) != sol_feat.get(i)})
    regressions = sorted(k for k, v in base_all.items() if v == "passed" and sol_all.get(k) != "passed")
    p2p = sorted(k for k, v in base_all.items() if v == "passed" and sol_all.get(k) == "passed")

    check("feature_tests_collected", len(feature_ids) >= 3, len(feature_ids))
    check("all_feature_tests_pass_with_solution", not not_passing, not_passing)
    check("enough_fail_to_pass", len(f2p) >= 3, len(f2p))
    check("feature_tests_deterministic", not flaky, flaky)
    check("no_regressions", not regressions, regressions[:20])
    check("nop_reward_would_be_zero", len(f2p) > 0 and all(base_feat.get(i) != "passed" for i in f2p), None)

    # 5. Mutation testing against the patched tree.
    mutation = run_mutation(repo, patch_text, feature_targets, f2p, out_dir,
                            args.mutants, args.seed, args.source_prefix) if args.mutants else None
    if mutation and mutation["total"]:
        check("mutation_score_at_least_0.6", mutation["score"] >= 0.6, mutation["score"])

    # Reset the clone.
    sh(["git", "checkout", "-q", "-f", args.base_commit], repo)
    sh(["git", "clean", "-fdq", "-e", "*.egg-info"], repo)

    ok = all(c["ok"] for c in checks.values())
    verdict = {
        "ok": ok,
        "checks": checks,
        "fail_to_pass": f2p,
        "pass_to_pass": sorted(p2p + feature_p2p),
        "feature_tests_passing_at_base": feature_p2p,
        "counts": {
            "feature_tests": len(feature_ids), "fail_to_pass": len(f2p),
            "pass_to_pass": len(p2p) + len(feature_p2p),
            "base_suite_passed": sum(v == "passed" for v in base_all.values()),
        },
        "mutation": mutation,
        "elapsed_sec": round(time.time() - t0, 1),
    }
    (out_dir / "verdict.json").write_text(json.dumps(verdict, indent=2), encoding="utf-8")
    print(json.dumps({"ok": ok, "counts": verdict["counts"],
                      "mutation_score": mutation and mutation["score"],
                      "failed_checks": [k for k, v in checks.items() if not v["ok"]]}))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
