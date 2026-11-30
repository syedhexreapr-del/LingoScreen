#!/usr/bin/env python3
"""Import a SwiftSlate command export into the current user's LingoScreen settings."""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from PySide6.QtCore import QCoreApplication

from core.commands import convert_swiftslate_commands, merge_imported_commands
from core.config import AppConfig


def main() -> int:
    if len(sys.argv) != 2:
        print("Usage: python scripts/import_swiftslate_commands.py <commands.json>", file=sys.stderr)
        return 2
    source = Path(sys.argv[1]).expanduser()
    try:
        raw_commands = json.loads(source.read_text(encoding="utf-8"))
        if not isinstance(raw_commands, list):
            raise ValueError("The JSON root must be a list of commands.")
        imported = convert_swiftslate_commands(raw_commands)
    except (OSError, json.JSONDecodeError, ValueError) as exc:
        print(f"Could not import command file: {exc}", file=sys.stderr)
        return 1

    app = QCoreApplication(sys.argv[:1])
    app.setApplicationName("LingoScreen")
    app.setOrganizationName("LingoScreen")
    config = AppConfig.load()
    config.custom_commands = merge_imported_commands(config.custom_commands or [], imported)
    try:
        config.save()
    except OSError:
        print("Could not save LingoScreen preferences.", file=sys.stderr)
        return 1
    print(f"Imported {len(imported)} commands into {AppConfig.config_path()}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
