"""Сводка для локальной страницы: сам ПК и найденные платы."""

import socket

from robot_pc.link.interfaces import list_interfaces
from robot_pc.link.state import discovery_running, read_state


def server_status() -> dict:
    discovery = read_state()
    return {
        "server": {
            "hostname": socket.gethostname(),
            "interfaces": [
                {
                    "name": item.name,
                    "kind": item.kind,
                    "up": item.up,
                    "ipv4": item.ipv4,
                }
                for item in list_interfaces()
            ],
        },
        "discovery": {
            "running": discovery_running(),
            "listening": discovery.get("listening", []),
            "controllers": discovery.get("controllers", []),
        },
    }
