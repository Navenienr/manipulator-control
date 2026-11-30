"""Кадр маяка ESP32. Тот же размер и порядок полей, что в controller/esp32/include/beacon.h."""

import struct

from robot_pc.contracts.discovery import ControllerBeacon

MAGIC = b"ARMB"
VERSION = 1
PORT = 37020
PACKET_SIZE = 74
_ID_LEN = 32
_MAC_LEN = 18
_IPV4_LEN = 16


def encode_beacon(beacon: ControllerBeacon) -> bytes:
    device_id = _fixed(beacon.device_id, _ID_LEN)
    mac = _fixed(beacon.mac, _MAC_LEN)
    ipv4 = _fixed(beacon.ipv4, _IPV4_LEN)
    if not 0 <= beacon.control_port <= 65535:
        raise ValueError("control_port is out of range")
    return struct.pack(
        ">4sBBH32s18s16s",
        MAGIC,
        VERSION,
        0,
        beacon.control_port,
        device_id,
        mac,
        ipv4,
    )


def parse_beacon(payload: bytes) -> ControllerBeacon | None:
    if len(payload) != PACKET_SIZE:
        return None
    magic, version, _flags, control_port, device_id, mac, ipv4 = struct.unpack(
        ">4sBBH32s18s16s",
        payload,
    )
    if magic != MAGIC or version != VERSION:
        return None
    identity = _text(device_id)
    if not identity:
        return None
    return ControllerBeacon(
        device_id=identity,
        mac=_text(mac),
        ipv4=_text(ipv4),
        control_port=control_port,
    )


def _fixed(value: str, size: int) -> bytes:
    raw = value.encode("utf-8")
    if len(raw) > size - 1:
        raise ValueError(f"field is longer than {size - 1} bytes")
    return raw.ljust(size, b"\0")


def _text(raw: bytes) -> str:
    return raw.split(b"\0", 1)[0].decode("utf-8", errors="replace").strip()
