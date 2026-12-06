"""Candidate generators.

A *candidate* is a directory holding:
    feature.json      id, title, category, summary, difficulty, files_touched, tags
    instruction.md    the requirement document the coding agent sees
    test_feature.py   hidden feature tests (become fail_to_pass)
    solution.patch    reference implementation against the base commit

ReplayGenerator   reads candidates/ (what produced the shipped tasks; no key)
AnthropicGenerator proposes features from the repository scan, implements
                   them as search/replace edits plus tests, and retries with
                   validator feedback until the candidate passes.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import urllib.request
from pathlib import Path

from factory.config import Config

# Variation axes: each task in a batch must take a different one, so tasks
# differ in behaviour, rules and interactions, not just in naming.
CATEGORIES = [
    "dispatch",          # how commands/subcommands are resolved and invoked
    "value-parsing",     # new parameter type / conversion rules
    "cross-validation",  # rules spanning several parameters
    "argv-preprocessing",# transforming the raw command line before parsing
    "help-rendering",    # how help/usage output is laid out
    "testing-utilities", # CliRunner / result helpers
    "prompting",         # interactive input behaviour
    "environment",       # env-var / default-map driven configuration
]


class ReplayGenerator:
    name = "replay"

    def __init__(self, cfg: Config):
        self.cfg = cfg
        self.root = cfg.path("candidates")

    def candidates(self, n: int) -> list[Path]:
        dirs = sorted(p for p in self.root.iterdir() if (p / "feature.json").exists())
        return dirs[:n]

    def generate(self, *a, **k):  # noqa: D401 - nothing to do, already cached
        raise RuntimeError("Replay generator only replays cached candidates.")


# --------------------------------------------------------------------------- model-backed


PROPOSE_PROMPT = """You design realistic feature-development tasks for the open-source repository {repo} \
at commit {commit}. Below is a digest of the code (modules, classes, methods, public API, test files).

Propose {n} NEW features a maintainer could plausibly accept. Rules:
- Each feature must add new behaviour or change existing behaviour. No bug fixes, no refactors.
- The feature must not already exist in the repository.
- Each must use a DIFFERENT category from this list: {categories}. Avoid categories already used: {used}.
- Must be implementable in under ~150 lines in the library source and testable with pytest, offline.
- No security exploits, no network access, no credentials.

Return ONLY a JSON list of objects with keys: id (kebab-case, prefixed with "{prefix}-"), title, category, \
summary (3-5 sentences describing exact behaviour rules), files_touched, difficulty (easy|medium|hard), tags.

DIGEST:
{digest}
"""

IMPLEMENT_PROMPT = """Implement this feature for {repo} at commit {commit}.

FEATURE:
{feature}

Relevant source files follow. Produce:
1. "instruction_md": a complete requirement document for a developer who cannot see the tests. State the \
public API (names, parameters, defaults), every behaviour rule, exact error message formats the tests check, \
edge cases, and what is out of scope. Use Markdown with an Example section.
2. "test_file": a pytest module (imports only pytest and the library) with 10-20 focused tests that FAIL on the \
current code and PASS with your implementation. Cover each rule and edge case; assert exact outputs.
3. "edits": a list of {{"path", "old", "new"}} search/replace edits to library source files. "old" must match \
the current file exactly and uniquely (include enough context). Do not edit existing tests.

{feedback}
Return ONLY a JSON object with keys instruction_md, test_file, edits.

FILES:
{files}
"""


def _extract_json(text: str):
    m = re.search(r"```(?:json)?\s*(.*?)```", text, re.S)
    if m:
        text = m.group(1)
    start = min([i for i in (text.find("{"), text.find("[")) if i >= 0], default=0)
    return json.loads(text[start:])


class AnthropicGenerator:
    name = "anthropic"

    def __init__(self, cfg: Config):
        self.cfg = cfg
        self.model = cfg.pipeline["model"]
        self.key = os.environ.get("ANTHROPIC_API_KEY")
        self.base = os.environ.get("ANTHROPIC_BASE_URL", "https://api.anthropic.com").rstrip("/")
        if not self.key:
            raise RuntimeError("ANTHROPIC_API_KEY is not set; use generator = \"replay\" or export a key.")

    def _call(self, prompt: str, max_tokens: int = 16000) -> str:
        body = json.dumps({
            "model": self.model,
            "max_tokens": max_tokens,
            "messages": [{"role": "user", "content": prompt}],
        }).encode()
        req = urllib.request.Request(
            f"{self.base}/v1/messages", data=body, method="POST",
            headers={"x-api-key": self.key, "anthropic-version": "2023-06-01",
                     "content-type": "application/json"},
        )
        with urllib.request.urlopen(req, timeout=600) as resp:
            data = json.loads(resp.read())
        return "".join(b.get("text", "") for b in data["content"])

    def propose(self, digest: dict, n: int, used: list[str]) -> list[dict]:
        prefix = self.cfg.repo["name"].split("/")[-1]
        prompt = PROPOSE_PROMPT.format(
            repo=self.cfg.repo["name"], commit=self.cfg.base_commit, n=n,
            categories=", ".join(CATEGORIES), used=", ".join(used) or "none",
            prefix=prefix, digest=json.dumps(digest)[:60000],
        )
        ideas = _extract_json(self._call(prompt, 4000))
        seen, unique = set(used), []
        for idea in ideas:
            if idea.get("category") not in seen:
                seen.add(idea["category"])
                unique.append(idea)
        return unique

    def implement(self, idea: dict, repo: Path, out_dir: Path, feedback: str = "") -> Path:
        files = {}
        for rel in idea.get("files_touched", [])[:4]:
            p = repo / rel
            if p.exists():
                files[rel] = p.read_text(encoding="utf-8")
        prompt = IMPLEMENT_PROMPT.format(
            repo=self.cfg.repo["name"], commit=self.cfg.base_commit,
            feature=json.dumps(idea, indent=1),
            feedback=f"A previous attempt failed validation:\n{feedback}\nFix these problems.\n" if feedback else "",
            files="\n\n".join(f"### {k}\n```python\n{v}\n```" for k, v in files.items()),
        )
        result = _extract_json(self._call(prompt))

        # Apply the edits in a clean tree and let git produce the patch.
        subprocess.run(["git", "checkout", "-q", "-f", self.cfg.base_commit], cwd=repo, check=True)
        subprocess.run(["git", "clean", "-fdq"], cwd=repo, check=True)
        for edit in result["edits"]:
            path = repo / edit["path"]
            text = path.read_text(encoding="utf-8")
            if text.count(edit["old"]) != 1:
                raise ValueError(f"edit target not unique/found in {edit['path']}")
            path.write_text(text.replace(edit["old"], edit["new"]), encoding="utf-8", newline="\n")
        patch = subprocess.run(["git", "diff", "--no-color"], cwd=repo, capture_output=True, text=True, check=True).stdout
        subprocess.run(["git", "checkout", "-q", "-f", self.cfg.base_commit], cwd=repo, check=True)

        if out_dir.exists():
            shutil.rmtree(out_dir)
        out_dir.mkdir(parents=True)
        meta = {**idea, "generator": f"anthropic:{self.model}"}
        (out_dir / "feature.json").write_text(json.dumps(meta, indent=1), encoding="utf-8")
        (out_dir / "instruction.md").write_text(result["instruction_md"], encoding="utf-8", newline="\n")
        (out_dir / "test_feature.py").write_text(result["test_file"], encoding="utf-8", newline="\n")
        (out_dir / "solution.patch").write_text(patch, encoding="utf-8", newline="\n")
        return out_dir


def make_generator(cfg: Config, name: str | None = None):
    name = name or cfg.pipeline["generator"]
    if name == "replay":
        return ReplayGenerator(cfg)
    if name == "anthropic":
        return AnthropicGenerator(cfg)
    raise ValueError(f"unknown generator {name!r}")
