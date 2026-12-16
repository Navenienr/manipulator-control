import asyncio
import socket
import struct
from pathlib import Path

import pytest
from fastapi import HTTPException

from robot_pc.api.routes.panel import BlinkRequest, blink
from robot_pc.contracts.discovery import ControllerBeacon, ControllerPresence
from robot_pc.link.blink import BLINK, MAGIC, PORT, VERSION, encode_blink, send_blink
from robot_pc.link.interfaces import NetInterface
from robot_pc.link.state import write_state

ROOT = Path(__file__).resolve().parents[2]


def test_blink_packet_matches_the_firmware_header():
    header = (ROOT / "controller" / "esp32" / "include" / "blink.h").read_text(encoding="utf-8")
    assert encode_blink() == struct.pack(">4sBB", MAGIC, VERSION, BLINK) == b"ARMC\x01\x01"
    assert PORT == 37021
    assert f"ARM_BLINK_PORT {PORT}" in header
    assert "ARM_BLINK_VERSION 1" in header
    assert "ARM_BLINK_COMMAND 1" in header
    assert "ARMC" in header
    page = (ROOT / "robot_pc" / "src" / "robot_pc" / "web" / "index.html").read_text(encoding="utf-8")
    assert "/blink" in page
    assert 'item.online ? "" : "disabled"' in page


def test_blink_datagram_reaches_the_given_address():
    receiver = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    receiver.bind(("127.0.0.1", 0))
    receiver.settimeout(1)
    port = receiver.getsockname()[1]
    try:
        send_blink("127.0.0.1", port)
        payload, address = receiver.recvfrom(32)
    finally:
        receiver.close()
    assert payload == encode_blink()
    assert address[0] == "127.0.0.1"


def test_panel_blinks_only_an_online_controller(tmp_path, monkeypatch):
    path = tmp_path / "controllers.json"
    monkeypatch.setenv("ROBOT_PC_DISCOVERY_STATE", str(path))
    sent = []

    def capture(ipv4, port=PORT):
        sent.append((ipv4, port, encode_blink()))

    monkeypatch.setattr("robot_pc.api.routes.panel.send_blink", capture)
    _write_controller(path, online=True, ipv4="192.168.10.20")
    result = asyncio.run(blink(BlinkRequest(device_id="arm-1"), _signed_in()))
    assert result == {"status": "sent", "device_id": "arm-1", "ipv4": "192.168.10.20"}
    assert sent == [("192.168.10.20", 37021, b"ARMC\x01\x01")]

    sent.clear()
    _write_controller(path, online=False, ipv4="192.168.10.20")
    with pytest.raises(HTTPException) as offline:
        asyncio.run(blink(BlinkRequest(device_id="arm-1"), _signed_in()))
    assert offline.value.status_code == 409

    _write_controller(path, online=True, ipv4="")
    with pytest.raises(HTTPException) as no_address:
        asyncio.run(blink(BlinkRequest(device_id="arm-1"), _signed_in()))
    assert no_address.value.status_code == 409

    with pytest.raises(HTTPException) as unknown:
        asyncio.run(blink(BlinkRequest(device_id="missing"), _signed_in()))
    assert unknown.value.status_code == 404
    assert sent == []


def _signed_in():
    class Access:
        def lookup(self, token):
            return {"login": "operator"} if token == "ok" else None

    class Request:
        headers = {}
        cookies = {"robot_pc_session": "ok"}

        class app:
            class state:
                access = Access()

    return Request()


def _write_controller(path, *, online: bool, ipv4: str) -> None:
    write_state(
        path,
        listening=[NetInterface("en0", "wifi", "192.168.0.2", True)],
        controllers=[
            ControllerPresence(
                beacon=ControllerBeacon("arm-1", "02:00:00:00:00:01", ipv4, 0),
                last_seen_ms=1,
                online=online,
                medium="wifi",
                interface="en0",
            )
        ],
    )
