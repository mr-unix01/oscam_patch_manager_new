"""Centralized sound effects preference."""

import json
from pathlib import Path


def sound_effects_enabled():
    config_file = Path(__file__).resolve().parent / "config.json"

    try:
        with config_file.open("r", encoding="utf-8-sig") as handle:
            config = json.load(handle)

        return (
            isinstance(config, dict)
            and config.get("sound_effects_enabled", False) is True
        )
    except (OSError, ValueError, TypeError):
        return False
