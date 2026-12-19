"""Persistent configuration and recent repositories store."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any


DEFAULT_CONFIG_DIR = Path.home() / ".config" / "softiva-git-gtk"


class ConfigStore:
    def __init__(self, config_dir: Path | None = None) -> None:
        self.config_dir = config_dir or DEFAULT_CONFIG_DIR
        self.config_file = self.config_dir / "config.json"
        self._data: dict[str, Any] = {
            "recent_repos": [],
            "last_repo": None,
            "diff_mode": "unified",
            "diff_whole_file": True,
            "window_width": 1240,
            "window_height": 800,
        }
        self.load()

    def load(self) -> None:
        if not self.config_file.exists():
            return
        try:
            raw = json.loads(self.config_file.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                self._data.update(raw)
        except Exception:
            pass

    def save(self) -> None:
        self.config_dir.mkdir(parents=True, exist_ok=True)
        self.config_file.write_text(
            json.dumps(self._data, indent=2),
            encoding="utf-8",
        )

    @property
    def recent_repos(self) -> list[str]:
        repos = self._data.get("recent_repos", [])
        return [r for r in repos if isinstance(r, str) and os.path.isdir(r)]

    def add_recent_repo(self, path: str) -> None:
        norm = os.path.abspath(path)
        repos = [r for r in self.recent_repos if r != norm]
        repos.insert(0, norm)
        self._data["recent_repos"] = repos[:15]
        self._data["last_repo"] = norm
        self.save()

    @property
    def last_repo(self) -> str | None:
        repo = self._data.get("last_repo")
        if isinstance(repo, str) and os.path.isdir(repo):
            return repo
        return None

    @property
    def diff_mode(self) -> str:
        mode = self._data.get("diff_mode", "unified")
        return mode if mode in ("unified", "side_by_side") else "unified"

    @diff_mode.setter
    def diff_mode(self, value: str) -> None:
        self._data["diff_mode"] = value
        self.save()

    @property
    def diff_whole_file(self) -> bool:
        return bool(self._data.get("diff_whole_file", True))

    @diff_whole_file.setter
    def diff_whole_file(self, value: bool) -> None:
        self._data["diff_whole_file"] = bool(value)
        self.save()

    def get_window_size(self) -> tuple[int, int]:
        return (
            int(self._data.get("window_width", 1240)),
            int(self._data.get("window_height", 800)),
        )

    def set_window_size(self, width: int, height: int) -> None:
        self._data["window_width"] = max(800, width)
        self._data["window_height"] = max(560, height)
        self.save()
