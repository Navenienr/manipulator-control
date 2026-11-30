"""Снимок поиска, который читает локальный пульт."""

import json
import os
import time
from pathlib import Path

from robot_pc.contracts.discovery import ControllerPresence
from robot_pc.link.interfaces import NetInterface


def state_path() -> Path:
    override = os.environ.get("ROBOT_PC_DISCOVERY_STATE")
    if override:
        return Path(override)
    return Path.home() / ".robot_pc" / "controllers.json"


def write_state(
    path: Path,
    *,
    listening: list[NetInterface],
    controllers: list[ControllerPresence],
) -> None:
    payload = {
        "listening": [{"name": item.name, "kind": item.kind} for item in listening],
        "controllers": [_controller(item) for item in controllers],
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".json.tmp")
    temporary.write_text(json.dumps(payload), encoding="utf-8")
    temporary.replace(path)


def discovery_running(path: Path | None = None, *, now_s: float | None = None) -> bool:
    target = path or state_path()
    if not target.exists():
        return False
    moment = time.time() if now_s is None else now_s
    return moment - target.stat().st_mtime < 2


def read_state(path: Path | None = None) -> dict:
    target = path or state_path()
    if not target.exists():
        return {"listening": [], "controllers": []}
    return json.loads(target.read_text(encoding="utf-8"))


def _controller(presence: ControllerPresence) -> dict:
    beacon = presence.beacon
    return {
        "device_id": beacon.device_id,
        "mac": beacon.mac,
        "ipv4": beacon.ipv4,
        "control_port": beacon.control_port,
        "online": presence.online,
        "last_seen_ms": presence.last_seen_ms,
        "medium": presence.medium,
        "interface": presence.interface,
    }
