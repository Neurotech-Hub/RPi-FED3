"""Load/save persisted FED role -> serial port bindings (pi/devices.yaml)."""

from __future__ import annotations

from pathlib import Path
from typing import Dict, Optional

import yaml

ROLES = ("A", "B")
DEFAULT_PATH = Path(__file__).resolve().parent / "devices.yaml"


def load_devices(path: Path = DEFAULT_PATH) -> Dict[str, Optional[str]]:
    """Return {'A': port|None, 'B': port|None}. Missing file => both unbound."""
    bindings: Dict[str, Optional[str]] = {r: None for r in ROLES}
    if not path.exists():
        return bindings
    try:
        data = yaml.safe_load(path.read_text()) or {}
    except yaml.YAMLError as exc:
        raise ValueError(f"{path}: invalid YAML: {exc}") from exc
    devices = data.get("devices") or {}
    if not isinstance(devices, dict):
        raise ValueError(f"{path}: 'devices' must be a mapping")
    for role in ROLES:
        entry = devices.get(role)
        if isinstance(entry, dict):
            port = entry.get("port")
            if port:
                bindings[role] = str(port)
    return bindings


def save_devices(bindings: Dict[str, Optional[str]], path: Path = DEFAULT_PATH) -> None:
    out = {
        "devices": {
            role: ({"port": bindings[role]} if bindings.get(role) else {"port": None})
            for role in ROLES
        }
    }
    header = (
        "# Persisted FED role -> serial port bindings (managed by the web UI).\n"
        "# Prefer /dev/serial/by-id/... paths on the Pi.\n"
    )
    path.write_text(header + yaml.safe_dump(out, sort_keys=False))
