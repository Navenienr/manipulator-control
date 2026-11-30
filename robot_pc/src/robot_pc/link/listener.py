"""Приём маяков на одном интерфейсе. Тишина маяка помечает плату offline и не запускает отход."""

import asyncio
import socket
import sys
import time

from robot_pc.link.beacon import PORT, parse_beacon
from robot_pc.link.registry import ControllerRegistry

_IP_BOUND_IF = 25


async def listen(
    registry: ControllerRegistry,
    *,
    interface: str,
    medium: str,
    port: int = PORT,
    host: str = "0.0.0.0",
    bind_device: bool = True,
) -> None:
    sock = open_beacon_socket(interface if bind_device else None, port, host)
    loop = asyncio.get_running_loop()
    try:
        while True:
            payload, address = await loop.sock_recvfrom(sock, 256)
            beacon = parse_beacon(payload)
            if beacon is None:
                continue
            source_ip = address[0]
            registry.observe(
                beacon,
                seen_ms=monotonic_ms(),
                medium=medium,
                interface=interface,
                source_ip=source_ip,
            )
    finally:
        sock.close()


def open_beacon_socket(interface: str | None, port: int, host: str) -> socket.socket:
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    if hasattr(socket, "SO_REUSEPORT"):
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEPORT, 1)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
    if interface is not None:
        _bind_device(sock, interface)
    sock.bind((host, port))
    sock.setblocking(False)
    return sock


def _bind_device(sock: socket.socket, interface: str) -> None:
    if sys.platform == "darwin":
        index = socket.if_nametoindex(interface)
        sock.setsockopt(socket.IPPROTO_IP, _IP_BOUND_IF, index)
        return
    if sys.platform == "linux":
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_BINDTODEVICE, interface.encode() + b"\0")


def monotonic_ms() -> int:
    return int(time.monotonic() * 1000)
