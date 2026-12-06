"""Repository clone, execution image, and repository scan."""

from __future__ import annotations

import ast
import json
import shutil
import subprocess
from pathlib import Path

from factory.config import Config

DOCKERFILE = """\
FROM {python_image}

ENV PIP_NO_CACHE_DIR=1 \\
    PIP_DISABLE_PIP_VERSION_CHECK=1 \\
    PYTHONDONTWRITEBYTECODE=1 \\
    PYTHONUNBUFFERED=1

RUN apt-get update \\
    && apt-get install -y --no-install-recommends git ca-certificates less \\
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# {repo_name} at {base_ref} (exact commit, no later upstream changes)
RUN git init -q . \\
    && git remote add origin {repo_url} \\
    && git fetch -q --depth 1 origin {base_commit} \\
    && git -c advice.detachedHead=false checkout -q FETCH_HEAD \\
    && test "$(git rev-parse HEAD)" = "{base_commit}"

RUN pip install -e . "pytest=={pytest_version}"
"""


def run(cmd: list[str], cwd: Path | None = None, check: bool = True, **kw) -> subprocess.CompletedProcess:
    proc = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, **kw)
    if check and proc.returncode != 0:
        raise RuntimeError(f"$ {' '.join(map(str, cmd))}\n{proc.stdout}\n{proc.stderr}")
    return proc


def render_dockerfile(cfg: Config) -> str:
    r = cfg.repo
    return DOCKERFILE.format(
        python_image=r["python_image"], repo_name=r["name"], base_ref=r["base_ref"],
        repo_url=r["url"], base_commit=cfg.base_commit, pytest_version=r["pytest_version"],
    )


def ensure_clone(cfg: Config) -> Path:
    """Local clone at the base commit with LF line endings (patches are LF)."""
    dest = cfg.path("work") / "repo"
    if not (dest / ".git").exists():
        if dest.exists():
            shutil.rmtree(dest)
        run(["git", "clone", "-q", "--config", "core.autocrlf=false", cfg.repo["url"], str(dest)])
    run(["git", "-c", "advice.detachedHead=false", "checkout", "-q", "-f", cfg.base_commit], cwd=dest)
    run(["git", "clean", "-fdq"], cwd=dest)
    return dest


def docker_available() -> bool:
    try:
        return run(["docker", "info", "--format", "{{.ServerVersion}}"], check=False).returncode == 0
    except FileNotFoundError:
        return False


def image_tag(cfg: Config) -> str:
    import hashlib

    digest = hashlib.sha256(render_dockerfile(cfg).encode()).hexdigest()[:8]
    return f"{cfg.image_tag}-{digest}"


def ensure_image(cfg: Config, log=print) -> str:
    tag = image_tag(cfg)
    if run(["docker", "image", "inspect", tag], check=False).returncode == 0:
        return tag
    ctx = cfg.path("work") / "image"
    ctx.mkdir(parents=True, exist_ok=True)
    (ctx / "Dockerfile").write_text(render_dockerfile(cfg), encoding="utf-8", newline="\n")
    log(f"building execution image {tag} ...")
    run(["docker", "build", "-q", "-t", tag, str(ctx)], timeout=1800)
    return tag


# --------------------------------------------------------------------------- scan


def scan_repository(repo: Path, source_prefix: str = "src/") -> dict:
    """Cheap static digest of the repo, given to the generator so proposals
    target real extension points (classes, public functions, existing tests)."""
    src = repo / source_prefix
    modules = {}
    for py in sorted(src.rglob("*.py")):
        rel = py.relative_to(repo).as_posix()
        try:
            tree = ast.parse(py.read_text(encoding="utf-8"))
        except SyntaxError:
            continue
        classes = {}
        functions = []
        for node in tree.body:
            if isinstance(node, ast.ClassDef):
                classes[node.name] = [
                    n.name for n in node.body
                    if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and not n.name.startswith("__")
                ]
            elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and not node.name.startswith("_"):
                functions.append(node.name)
        modules[rel] = {
            "lines": len(py.read_text(encoding="utf-8").splitlines()),
            "classes": classes,
            "functions": functions,
        }
    tests = sorted(p.relative_to(repo).as_posix() for p in (repo / "tests").rglob("test_*.py"))
    exports = []
    init = src / repo.name / "__init__.py"
    for candidate in [init, *src.glob("*/__init__.py")]:
        if candidate.exists():
            exports = [
                line.split(" as ")[-1].strip()
                for line in candidate.read_text(encoding="utf-8").splitlines()
                if line.startswith("from .") and " as " in line
            ]
            break
    return {"modules": modules, "tests": tests, "public_api": exports}


def save_scan(cfg: Config, repo: Path) -> dict:
    digest = scan_repository(repo, cfg.repo["source_prefix"])
    out = cfg.path("reports") / "repo_scan.json"
    out.write_text(json.dumps(digest, indent=1), encoding="utf-8")
    return digest
