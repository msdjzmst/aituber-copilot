from __future__ import annotations

import importlib.resources
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, Field


class ConfigNotFoundError(FileNotFoundError):
    """An explicit --config path does not exist."""


def packaged_text(name: str) -> str:
    """Read a file shipped inside aituber.resources."""
    return (
        importlib.resources.files("aituber.resources")
        .joinpath(name)
        .read_text(encoding="utf-8")
    )


def load_app_config(explicit: str | Path | None) -> AppConfig:
    """Load YAML. An explicit missing path is an error.

    With no path, use config/settings.example.yaml when it is in the working
    directory. Otherwise use the copy packaged with the wheel.
    """
    if explicit is not None:
        path = Path(explicit)
        if not path.is_file():
            raise ConfigNotFoundError(f"config file not found: {path}")
        return AppConfig.load(path)
    local = Path("config/settings.example.yaml")
    if local.is_file():
        return AppConfig.load(local)
    data = yaml.safe_load(packaged_text("settings.example.yaml")) or {}
    return AppConfig(raw=data)


class AppConfig(BaseModel):
    raw: dict[str, Any] = Field(default_factory=dict)

    @classmethod
    def load(cls, path: str | Path) -> "AppConfig":
        p = Path(path)
        data = yaml.safe_load(p.read_text(encoding="utf-8")) if p.exists() else {}
        return cls(raw=data or {})

    def get(self, *keys: str, default: Any = None) -> Any:
        cur: Any = self.raw
        for key in keys:
            if not isinstance(cur, dict) or key not in cur:
                return default
            cur = cur[key]
        return cur
