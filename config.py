"""
config.py — JARVIS v4.1 Configuration

Patches vs v4.0:
• FIX #1  — loads .env at import time via python-dotenv so secrets stay out
  of config.yaml and git history. Values in config.yaml can reference env
  vars with ${VAR_NAME} syntax and they are substituted at load time.
• FIX #2  — validate() now checks for required keys and emits clear startup
  errors rather than silent None values deep in the code.
• FIX #2  — ensure_dirs() creates all runtime directories so a bare
  `python main.py` works without running setup.bat/setup.sh first.
• FIX #3  — logging uses RotatingFileHandler with a 5 MB size cap so log
  files never grow unbounded during long-running sessions.
"""

from __future__ import annotations

import copy
import logging
import os
import re
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Any

import yaml

# FIX #1 — load .env before anything else reads os.environ
try:
    from dotenv import load_dotenv
    load_dotenv(dotenv_path=Path(__file__).parent / ".env", override=False)
except ImportError:
    pass  # python-dotenv is optional; secrets can still be set via real env vars

_DEFAULT_CONFIG = Path(__file__).parent / "config.yaml"

# ── Required keys — missing any of these is a startup error ──────────────
_REQUIRED_KEYS = [
    "llm.ollama_url",
    "llm.fast_model",
    "llm.deep_model",
    "memory.db_path",
    "safety.allowed_paths",
    "safety.confirm_on",
    "logging.log_dir",
]

# ── Directories to create on startup ─────────────────────────────────────
_RUNTIME_DIRS = [
    "data",
    "data/screenshots",
    "data/rag_index",
    "logs",
    "plugins",
]


def _interpolate_env(value: Any) -> Any:
    """Recursively substitute ${VAR_NAME} in string values with env vars."""
    if isinstance(value, str):
        def _replace(m):
            var = m.group(1)
            env_val = os.environ.get(var)
            if env_val is None:
                return m.group(0)  # leave unreplaced if not set
            return env_val
        return re.sub(r"\$\{([^}]+)\}", _replace, value)
    if isinstance(value, dict):
        return {k: _interpolate_env(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_interpolate_env(v) for v in value]
    return value


class Config:
    def __init__(self, path: str | Path | None = None) -> None:
        self._path = Path(path or _DEFAULT_CONFIG)
        self._data: dict = {}
        self.load()

    def load(self) -> None:
        if not self._path.exists():
            raise FileNotFoundError(
                f"config.yaml not found at: {self._path}\n"
                "Run JARVIS from the project root directory."
            )
        with open(self._path, "r", encoding="utf-8") as f:
            raw = yaml.safe_load(f) or {}
        # FIX #1 — substitute env vars after loading YAML
        self._data = _interpolate_env(raw)

    def save(self) -> None:
        with open(self._path, "w", encoding="utf-8") as f:
            yaml.dump(self._data, f, default_flow_style=False, allow_unicode=True)

    def get(self, key: str, default: Any = None) -> Any:
        parts = key.split(".")
        node = self._data
        for part in parts:
            if not isinstance(node, dict) or part not in node:
                return default
            node = node[part]
        return node

    def set(self, key: str, value: Any, save: bool = False) -> None:
        parts = key.split(".")
        node = self._data
        for part in parts[:-1]:
            node = node.setdefault(part, {})
        node[parts[-1]] = value
        if save:
            self.save()

    def section(self, key: str) -> dict:
        return copy.deepcopy(self._data.get(key, {}))

    def __getitem__(self, key: str) -> Any:
        return self._data[key]

    def __contains__(self, key: str) -> bool:
        return key in self._data

    # ── Convenience properties ────────────────────────────────────────────

    @property
    def is_first_run(self) -> bool:
        return bool(self.get("app.first_run", True))

    def mark_first_run_complete(self) -> None:
        self.set("app.first_run", False, save=True)

    @property
    def ollama_url(self) -> str:
        return self.get("llm.ollama_url", "http://localhost:11434")

    @property
    def default_model(self) -> str:
        return self.get("llm.default_model", "qwen3:8b")

    @property
    def fast_model(self) -> str:
        return self.get("llm.fast_model", "qwen3:8b")

    @property
    def deep_model(self) -> str:
        return self.get("llm.deep_model", "qwen3:14b")

    @property
    def vision_model(self) -> str:
        return self.get("llm.vision_model", "llava:latest")

    @property
    def theme(self) -> str:
        return self.get("app.theme", "dark")

    @property
    def cdp_port(self) -> int:
        return int(self.get("browser.cdp_port", 9222))

    @property
    def allowed_paths(self) -> list[str]:
        return [
            os.path.expanduser(p)
            for p in self.get("safety.allowed_paths", ["~", "."])
        ]

    @property
    def confirm_on(self) -> list[str]:
        return self.get("safety.confirm_on", ["delete", "shell", "write_file"])

    # ── FIX #2 — schema validation ────────────────────────────────────────

    def validate(self) -> list[str]:
        """
        Return a list of human-readable error strings for any missing or
        clearly wrong config values. An empty list means all good.
        Errors here should be shown to the user at startup and block launch.
        """
        errors: list[str] = []

        for key in _REQUIRED_KEYS:
            if self.get(key) is None:
                errors.append(f"Required config key '{key}' is missing from config.yaml")

        ollama = self.get("llm.ollama_url", "")
        if ollama and not ollama.startswith(("http://", "https://")):
            errors.append(f"llm.ollama_url looks wrong: '{ollama}' (should start with http://)")

        window = self.get("memory.window")
        if window is not None:
            try:
                if int(window) < 1:
                    errors.append("memory.window must be >= 1")
            except (TypeError, ValueError):
                errors.append(f"memory.window must be an integer, got: {window!r}")

        return errors

    # ── FIX #2 — runtime directory creation ──────────────────────────────

    def ensure_dirs(self) -> None:
        """
        Create all runtime directories that JARVIS needs.
        Safe to call multiple times — uses exist_ok=True.
        Call this early in main.py before any tools try to write files.
        """
        for d in _RUNTIME_DIRS:
            Path(d).mkdir(parents=True, exist_ok=True)
        # Also create a plugins/.gitkeep so the empty folder is tracked
        gitkeep = Path("plugins/.gitkeep")
        if not gitkeep.exists():
            gitkeep.touch()

    # ── FIX #3 — rotating log handler ────────────────────────────────────

    def configure_logging(self) -> None:
        """
        Set up logging with a RotatingFileHandler (5 MB cap, keeps last N files)
        so log files never grow unbounded during long sessions.
        """
        log_dir = Path(self.get("logging.log_dir", "logs"))
        log_dir.mkdir(parents=True, exist_ok=True)

        level_name = self.get("logging.level", "INFO").upper()
        level = getattr(logging, level_name, logging.INFO)

        max_files = int(self.get("logging.max_log_files", 7))
        max_bytes = 5 * 1024 * 1024  # 5 MB per file

        root = logging.getLogger()
        root.setLevel(level)

        # Rotating file handler
        fh = RotatingFileHandler(
            log_dir / "jarvis.log",
            maxBytes=max_bytes,
            backupCount=max_files,
            encoding="utf-8",
        )
        fh.setLevel(level)
        fh.setFormatter(logging.Formatter(
            "%(asctime)s %(levelname)-8s %(name)s — %(message)s"
        ))

        # Console handler
        ch = logging.StreamHandler()
        ch.setLevel(level)
        ch.setFormatter(logging.Formatter("%(levelname)-8s %(name)s — %(message)s"))

        # Avoid adding duplicate handlers on reload
        if not root.handlers:
            root.addHandler(fh)
            root.addHandler(ch)
        else:
            # Replace existing handlers (e.g. after reload_config())
            root.handlers.clear()
            root.addHandler(fh)
            root.addHandler(ch)


_instance: Config | None = None


def get_config(path: str | Path | None = None) -> Config:
    global _instance
    if _instance is None:
        _instance = Config(path)
    return _instance


def reload_config() -> Config:
    global _instance
    _instance = None
    return get_config()
