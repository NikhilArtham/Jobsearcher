from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml

REPO_ROOT = Path(__file__).resolve().parent.parent


def load_yaml(relative_or_abs_path: str | Path) -> dict[str, Any]:
    path = Path(relative_or_abs_path)
    if not path.is_absolute():
        path = REPO_ROOT / path
    with path.open("r", encoding="utf-8") as handle:
        data = yaml.safe_load(handle)
    if not isinstance(data, dict):
        raise ValueError(f"Expected YAML mapping in {path}, got {type(data).__name__}")
    return data


def load_config(
    profile_path: str | Path = "config/profile.yaml",
    settings_path: str | Path = "config/settings.yaml",
) -> tuple[dict[str, Any], dict[str, Any]]:
    profile = load_yaml(profile_path)
    settings = load_yaml(settings_path)
    return profile, settings
