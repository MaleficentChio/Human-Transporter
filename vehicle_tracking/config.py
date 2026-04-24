"""Configuration loading for the vehicle tracking MVP."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Dict


@dataclass
class AppConfig:
    """Runtime configuration."""

    database_path: str
    postal_code_data_path: str
    grab_maps_api_key: str
    grab_maps_base_url: str


def load_config() -> AppConfig:
    """Load configuration from environment and optional local env file."""
    env = dict(os.environ)
    env_file = Path(".env.local")
    if env_file.exists():
        env.update(_parse_env_file(env_file))

    return AppConfig(
        database_path=env.get("VEHICLE_TRACKING_DB", "data/vehicle_tracking.db"),
        postal_code_data_path=env.get("POSTAL_CODE_DATA_PATH", "LatestPostalCode.csv"),
        grab_maps_api_key=env.get("GRAB_MAPS_API_KEY", ""),
        grab_maps_base_url=env.get("GRAB_MAPS_BASE_URL", "https://maps.grab.com"),
    )


def _parse_env_file(path: Path) -> Dict[str, str]:
    """Parse a small KEY=VALUE env file."""
    values: Dict[str, str] = {}
    for line in path.read_text().splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in stripped:
            continue
        key, value = stripped.split("=", 1)
        values[key.strip()] = value.strip().strip("\"'")
    return values
