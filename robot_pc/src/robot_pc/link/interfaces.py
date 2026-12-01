"""Какие интерфейсы ПК слушают маяк. Сейчас это Wi-Fi: прошивка Arduino говорит по нему. Ethernet включается отдельно."""

import subprocess
import sys
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class NetInterface:
    name: str
    kind: str
    ipv4: str | None
    up: bool


ETHERNET_GRACE_MS = 3_000
SEARCH_ETHERNET = False


def select_media(
    interfaces: list[NetInterface],
    *,
    elapsed_ms: int,
    found_medium: str | None,
    ethernet: bool = SEARCH_ETHERNET,
) -> list[NetInterface]:
    """Пока ищем плату в Wi-Fi. С ethernet=True сначала кабель, через 3 с без маяка ещё и Wi-Fi."""

    wifi = _usable(interfaces, "wifi")
    if not ethernet:
        return wifi
    wired = _usable(interfaces, "ethernet")
    if not wired:
        return wifi
    if found_medium == "ethernet":
        return wired
    if found_medium == "wifi" or elapsed_ms >= ETHERNET_GRACE_MS:
        return wired + wifi
    return wired


def list_interfaces() -> list[NetInterface]:
    if sys.platform == "darwin":
        return _darwin_interfaces()
    if sys.platform == "linux":
        return _linux_interfaces()
    return []


def parse_hardware_ports(text: str) -> list[tuple[str, str]]:
    ports: list[tuple[str, str]] = []
    hardware_port = ""
    for line in text.splitlines():
        if line.startswith("Hardware Port:"):
            hardware_port = line.split(":", 1)[1].strip()
        elif line.startswith("Device:") and hardware_port:
            ports.append((hardware_port, line.split(":", 1)[1].strip()))
            hardware_port = ""
    return ports


def kind_of_hardware_port(name: str) -> str | None:
    normalized = name.lower()
    if "wi-fi" in normalized or "wifi" in normalized or "airport" in normalized:
        return "wifi"
    if "ethernet" in normalized:
        return "ethernet"
    return None


def _usable(interfaces: list[NetInterface], kind: str) -> list[NetInterface]:
    return [item for item in interfaces if item.kind == kind and item.up and item.ipv4]


def _darwin_interfaces() -> list[NetInterface]:
    listing = subprocess.run(
        ["networksetup", "-listallhardwareports"],
        check=False,
        capture_output=True,
        text=True,
    )
    found: list[NetInterface] = []
    for hardware_port, device in parse_hardware_ports(listing.stdout):
        kind = kind_of_hardware_port(hardware_port)
        if kind is None:
            continue
        found.append(
            NetInterface(
                name=device,
                kind=kind,
                ipv4=_darwin_ipv4(device),
                up=_darwin_is_active(device),
            )
        )
    return found


def _darwin_ipv4(device: str) -> str | None:
    result = subprocess.run(
        ["ipconfig", "getifaddr", device],
        check=False,
        capture_output=True,
        text=True,
    )
    address = result.stdout.strip()
    if result.returncode != 0 or not address:
        return None
    return address


def _darwin_is_active(device: str) -> bool:
    result = subprocess.run(
        ["ifconfig", device],
        check=False,
        capture_output=True,
        text=True,
    )
    return "status: active" in result.stdout


def _linux_interfaces(root=None) -> list[NetInterface]:
    from pathlib import Path

    sysfs = Path("/sys/class/net") if root is None else root
    if not sysfs.exists():
        return []
    found: list[NetInterface] = []
    for device in sorted(sysfs.iterdir()):
        if device.name == "lo" or not device.is_dir():
            continue
        wireless = (device / "wireless").exists()
        kind = "wifi" if wireless else "ethernet"
        operstate = _read_text(device / "operstate")
        address = _linux_ipv4(device.name)
        found.append(
            NetInterface(
                name=device.name,
                kind=kind,
                ipv4=address,
                up=operstate == "up" and address is not None,
            )
        )
    return found


def _linux_ipv4(name: str) -> str | None:
    import fcntl
    import socket
    import struct

    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        packed = fcntl.ioctl(sock.fileno(), 0x8915, struct.pack("256s", name.encode()[:15]))
    except OSError:
        return None
    finally:
        sock.close()
    return socket.inet_ntoa(packed[20:24])


def _read_text(path) -> str:
    try:
        return path.read_text().strip()
    except OSError:
        return ""
