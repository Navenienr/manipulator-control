"""Объявление сервера цвета в локальной сети.

Плата слушает UDP и сама открывает TCP после кода с экрана.
Адрес платы здесь не нужен. Порты 37020 и 37021 заняты маяком Wi-Fi.
"""

import logging
import re
import secrets
import socket
import subprocess
import sys

log = logging.getLogger(__name__)

MAGIC = "COLOR"
VERSION = "1"
ANNOUNCE_PORT = 37220
TCP_PORT = 37221
HELLO_PORT = 37222
# Тот же набор, что в прошивке: цифры и латиница обоих регистров, без похожих 0 O 1 I l U V u v.
ALPHABET = "23456789ABCDEFGHJKLMNPQRSTWXYZabcdefghijkmnopqrstwxyz"

_IPV4 = re.compile(r"^(?:\d{1,3}\.){3}\d{1,3}$")
_warned: set[str] = set()


def valid_ipv4(value: str) -> bool:
    if not _IPV4.fullmatch(value):
        return False
    for part in value.split("."):
        if len(part) > 1 and part.startswith("0"):
            return False
        number = int(part)
        if number < 0 or number > 255:
            return False
    return True


def encode_announce(ipv4: str, tcp_port: int) -> bytes:
    if not valid_ipv4(ipv4):
        raise ValueError(f"bad ipv4 {ipv4}")
    if isinstance(tcp_port, bool) or not isinstance(tcp_port, int) or not 1 <= tcp_port <= 65535:
        raise ValueError(f"bad port {tcp_port}")
    return f"{MAGIC} {VERSION} {ipv4} {tcp_port}".encode("ascii")


def parse_announce(payload: bytes) -> tuple[str, int] | None:
    try:
        text = payload.decode("ascii").strip()
    except UnicodeDecodeError:
        return None
    parts = text.split()
    if len(parts) != 4 or parts[0] != MAGIC or parts[1] != VERSION or not valid_ipv4(parts[2]):
        return None
    try:
        port = int(parts[3])
    except ValueError:
        return None
    if not 1 <= port <= 65535:
        return None
    return parts[2], port


def encode_color(r: int, g: int, b: int) -> bytes:
    return f"{r} {g} {b}\n".encode("ascii")


def code_ok(value: str) -> bool:
    return len(value) == 8 and all(char in ALPHABET for char in value)


def make_code() -> str:
    return "".join(secrets.choice(ALPHABET) for _ in range(8))


def encode_hello(board_id: str, ipv4: str) -> bytes:
    if not code_ok(board_id) or not valid_ipv4(ipv4):
        raise ValueError("bad hello")
    return f"HELLO {VERSION} {board_id} {ipv4}".encode("ascii")


def parse_hello(payload: bytes) -> tuple[str, str] | None:
    try:
        parts = payload.decode("ascii").split()
    except UnicodeDecodeError:
        return None
    if len(parts) != 4 or parts[0] != "HELLO" or parts[1] != VERSION:
        return None
    if not code_ok(parts[2]) or not valid_ipv4(parts[3]):
        return None
    first = int(parts[3].split(".", 1)[0])
    if first == 0 or first == 127 or first >= 224:
        return None
    return parts[2], parts[3]


def encode_want(board_id: str) -> bytes:
    if not code_ok(board_id):
        raise ValueError("bad board id")
    return f"WANT {VERSION} {board_id}".encode("ascii")


def encode_code(board_id: str, code: str) -> bytes:
    if not code_ok(board_id) or not code_ok(code):
        raise ValueError("bad code")
    return f"CODE {VERSION} {board_id} {code}".encode("ascii")


def encode_reset(board_id: str, code: str) -> bytes:
    if not code_ok(board_id) or not code_ok(code):
        raise ValueError("bad code")
    return f"RESET {VERSION} {board_id} {code}".encode("ascii")


def parse_reply(payload: bytes | None) -> tuple[str, str] | None:
    if payload is None:
        return None
    try:
        parts = payload.decode("ascii").split()
    except UnicodeDecodeError:
        return None
    if len(parts) != 3 or parts[1] != VERSION or parts[0] not in ("READY", "DENY", "OK", "NEW"):
        return None
    if not code_ok(parts[2]):
        return None
    return parts[0], parts[2]


def local_ips_for_dest(
    dest_ip: str,
    announced: list[str],
    *,
    server_ip: str | None = None,
) -> list[str]:
    """С каких IPv4 ПК слать UDP к плате: сначала та же /24, что и адрес платы."""

    if not valid_ipv4(dest_ip):
        raise ValueError(f"bad dest {dest_ip}")
    ordered: list[str] = []
    seen: set[str] = set()
    if announced:
        prefix = dest_ip.rsplit(".", 1)[0]
        for ip in announced:
            if ip.rsplit(".", 1)[0] == prefix and ip not in seen:
                seen.add(ip)
                ordered.append(ip)
        for ip in announced:
            if ip not in seen:
                seen.add(ip)
                ordered.append(ip)
        return ordered
    if server_ip and valid_ipv4(server_ip):
        return [server_ip]
    return [""]


def exchange(local_ip: str, dest_ip: str, dest_port: int, payload: bytes, timeout: float = 1.5) -> bytes | None:
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.settimeout(timeout)
        if local_ip:
            sock.bind((local_ip, 0))
        sock.sendto(payload, (dest_ip, dest_port))
        data, _addr = sock.recvfrom(256)
        return data
    except OSError:
        return None
    finally:
        sock.close()


def parse_ifconfig(text: str) -> list[tuple[str, str]]:
    """Пары (свой IPv4, широковещательный) из вывода ifconfig."""

    found: list[tuple[str, str]] = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line.startswith("inet "):
            continue
        parts = line.split()
        if "broadcast" not in parts:
            continue
        index = parts.index("broadcast")
        if index + 1 >= len(parts) or len(parts) < 2:
            continue
        found.append((parts[1], parts[index + 1]))
    return _usable(found)


def parse_ip_addr(text: str) -> list[tuple[str, str]]:
    """Пары (свой IPv4, широковещательный) из `ip -4 -o addr`."""

    found: list[tuple[str, str]] = []
    for raw in text.splitlines():
        parts = raw.split()
        if "inet" not in parts or "brd" not in parts:
            continue
        inet_at = parts.index("inet")
        brd_at = parts.index("brd")
        if inet_at + 1 >= len(parts) or brd_at + 1 >= len(parts):
            continue
        found.append((parts[inet_at + 1].split("/", 1)[0], parts[brd_at + 1]))
    return _usable(found)


def announce_targets() -> list[tuple[str, str]]:
    if sys.platform == "darwin":
        completed = subprocess.run(["ifconfig"], check=False, capture_output=True, text=True)
        return parse_ifconfig(completed.stdout)
    if sys.platform == "linux":
        completed = subprocess.run(
            ["ip", "-4", "-o", "addr"],
            check=False,
            capture_output=True,
            text=True,
        )
        return parse_ip_addr(completed.stdout)
    return []


def send_datagram(local_ip: str, dest_ip: str, dest_port: int, payload: bytes) -> bool:
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        sock.settimeout(0.3)
        sock.bind((local_ip, 0))
        sock.sendto(payload, (dest_ip, dest_port))
        return True
    except OSError as exc:
        key = f"{local_ip}->{dest_ip}:{getattr(exc, 'errno', None)}"
        if key not in _warned:
            _warned.add(key)
            log.warning("announce %s -> %s:%s failed: %s", local_ip, dest_ip, dest_port, exc)
        return False
    finally:
        sock.close()


def broadcast_announce(
    tcp_port: int,
    announce_port: int,
    targets: list[tuple[str, str]] | None = None,
) -> list[str]:
    """Шлёт на каждый интерфейс его собственный IPv4 и TCP-порт. Возвращает эти IPv4."""

    chosen = announce_targets() if targets is None else targets
    payload_by_ip = {local_ip: encode_announce(local_ip, tcp_port) for local_ip, _broadcast in chosen}
    announced: list[str] = []
    for local_ip, broadcast_ip in chosen:
        payload = payload_by_ip[local_ip]
        via_subnet = send_datagram(local_ip, broadcast_ip, announce_port, payload)
        via_limited = send_datagram(local_ip, "255.255.255.255", announce_port, payload)
        if via_subnet or via_limited:
            announced.append(local_ip)
    return announced


def _usable(pairs: list[tuple[str, str]]) -> list[tuple[str, str]]:
    found: list[tuple[str, str]] = []
    seen: set[tuple[str, str]] = set()
    for local_ip, broadcast_ip in pairs:
        if not valid_ipv4(local_ip) or not valid_ipv4(broadcast_ip):
            continue
        if local_ip.startswith("127.") or local_ip.startswith("0.") or local_ip == "255.255.255.255":
            continue
        pair = (local_ip, broadcast_ip)
        if pair in seen:
            continue
        seen.add(pair)
        found.append(pair)
    return found
