"""Persistent, non-secret application preferences."""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
import json
from PySide6.QtCore import QStandardPaths
from .providers import DEFAULT_PROVIDER


@dataclass
class AppConfig:
    provider: str = DEFAULT_PROVIDER
    base_url: str = "https://api.openai.com/v1"
    model: str = "gpt-4o-mini"
    language: str = "English"
    hotkey: str = "Ctrl+T"
    custom_commands: list[dict[str, str]] = field(default_factory=list)
    key_ids: dict[str, list[str]] = field(default_factory=dict)

    @staticmethod
    def config_path() -> Path:
        root = Path(QStandardPaths.writableLocation(QStandardPaths.AppConfigLocation))
        return root / "settings.json"

    @classmethod
    def load(cls) -> "AppConfig":
        try:
            values = json.loads(cls.config_path().read_text(encoding="utf-8"))
            allowed = ("provider", "base_url", "model", "language", "hotkey", "custom_commands", "key_ids")
            return cls(**{key: values[key] for key in allowed if key in values})
        except (OSError, ValueError, TypeError):
            return cls()

    def save(self) -> None:
        path = self.config_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"provider": self.provider, "base_url": self.base_url, "model": self.model,
                                    "language": self.language, "hotkey": self.hotkey,
                                    "custom_commands": self.custom_commands or [], "key_ids": self.key_ids or {}}, indent=2), encoding="utf-8")
