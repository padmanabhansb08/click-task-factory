from __future__ import annotations

import tomllib
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ASSETS = Path(__file__).resolve().parent / "assets"


@dataclass
class Config:
    raw: dict
    root: Path

    @classmethod
    def load(cls, path: Path | None = None) -> "Config":
        path = path or ROOT / "factory.toml"
        with open(path, "rb") as f:
            return cls(tomllib.load(f), path.parent)

    @property
    def repo(self) -> dict:
        return self.raw["repo"]

    @property
    def pipeline(self) -> dict:
        return self.raw["pipeline"]

    def path(self, key: str) -> Path:
        p = self.root / self.raw["paths"][key]
        p.mkdir(parents=True, exist_ok=True)
        return p

    @property
    def base_commit(self) -> str:
        commit = self.repo["base_commit"]
        if len(commit) != 40:
            raise ValueError("base_commit must be the full 40-character hash")
        return commit

    @property
    def image_tag(self) -> str:
        slug = self.repo["name"].replace("/", "-").lower()
        return f"taskfactory-{slug}:{self.base_commit[:12]}"
