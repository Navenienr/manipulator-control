import asyncio
import json
import socket
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

import pytest
import uvicorn

from robot_pc.api.app import create_app
from robot_pc.link.beacon import PORT as BEACON_PORT
from robot_pc.link.beacon import encode_beacon
from robot_pc.link.blink import PORT as BLINK_PORT
from robot_pc.link.color import (
    ANNOUNCE_PORT,
    TCP_PORT,
    broadcast_announce,
    encode_announce,
    encode_color,
    parse_announce,
    parse_ifconfig,
    parse_ip_addr,
    send_datagram,
)
from robot_pc.link.color_hub import ColorHub
from robot_pc.contracts.discovery import ControllerBeacon

ROOT = Path(__file__).resolve().parents[2]


def test_announce_roundtrip_and_rejects_the_wifi_beacon():
    payload = encode_announce("192.168.0.193", 37221)
    assert payload == b"COLOR 1 192.168.0.193 37221"
    assert parse_announce(payload) == ("192.168.0.193", 37221)
    assert parse_announce(b"COLOR 1 10.0.0.1 0") is None
    assert parse_announce(b"COLOR 2 10.0.0.1 80") is None
    beacon = encode_beacon(ControllerBeacon("arm-1", "02:00:00:00:00:01", "10.0.0.2", 0))
    assert parse_announce(beacon) is None
    with pytest.raises(ValueError):
        encode_announce("10.0.0.1", 0)
    assert encode_color(255, 0, 64) == b"255 0 64\n"


def test_color_ports_do_not_reuse_the_wifi_beacon():
    assert ANNOUNCE_PORT == 37220
    assert TCP_PORT == 37221
    assert ANNOUNCE_PORT != BEACON_PORT
    assert TCP_PORT != BLINK_PORT
    assert ANNOUNCE_PORT != TCP_PORT


def test_ifconfig_parser_uses_the_broadcast_address():
    text = "\n".join(
        [
            "lo0: flags=8049<UP,LOOPBACK,RUNNING,MULTICAST> mtu 16384",
            "\tinet 127.0.0.1 netmask 0xff000000",
            "en0: flags=8863<UP,BROADCAST,SMART,RUNNING,SIMPLEX,MULTICAST> mtu 1500",
            "\tinet 192.168.0.193 netmask 0xfffffe00 broadcast 192.168.1.255",
            "utun244: flags=8051<UP,POINTOPOINT,RUNNING,MULTICAST> mtu 8500",
            "\tinet 198.18.0.2 --> 198.18.0.1 netmask 0xffff0000",
        ]
    )
    assert parse_ifconfig(text) == [("192.168.0.193", "192.168.1.255")]


def test_ip_addr_parser_reads_brd():
    text = "\n".join(
        [
            "1: lo    inet 127.0.0.1/8 scope host lo",
            "2: eth0    inet 10.0.0.8/24 brd 10.0.0.255 scope global eth0",
        ]
    )
    assert parse_ip_addr(text) == [("10.0.0.8", "10.0.0.255")]


def test_broadcast_announces_each_interface_own_address(monkeypatch):
    sent = []

    def fake_send(local_ip, dest_ip, dest_port, payload):
        sent.append((local_ip, dest_ip, dest_port, payload))
        return dest_ip != "255.255.255.255"

    monkeypatch.setattr("robot_pc.link.color.send_datagram", fake_send)
    found = broadcast_announce(37221, 37220, targets=[("192.168.0.193", "192.168.1.255")])
    assert found == ["192.168.0.193"]
    assert sent[0] == (
        "192.168.0.193",
        "192.168.1.255",
        37220,
        b"COLOR 1 192.168.0.193 37221",
    )
    assert sent[1][1] == "255.255.255.255"
    assert b"192.168.1.255" not in sent[0][3]


def test_datagram_reaches_a_listener():
    receiver = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    receiver.bind(("127.0.0.1", 0))
    port = receiver.getsockname()[1]
    receiver.settimeout(1)
    try:
        assert send_datagram("127.0.0.1", "127.0.0.1", port, encode_announce("10.1.2.3", 37221))
        payload, address = receiver.recvfrom(128)
    finally:
        receiver.close()
    assert parse_announce(payload) == ("10.1.2.3", 37221)
    assert address[0] == "127.0.0.1"


def test_firmware_waits_for_an_announcement_and_dials_out():
    config = (ROOT / "controller" / "w5500_evb_pico" / "config.py").read_text(encoding="utf-8")
    main = (ROOT / "controller" / "w5500_evb_pico" / "main.py").read_text(encoding="utf-8")
    assert f"ANNOUNCE_PORT = {ANNOUNCE_PORT}" in config
    assert 'ANNOUNCE_MAGIC = "COLOR"' in config
    assert 'ANNOUNCE_VERSION = "1"' in config
    assert "SPI_SCK = 2" in config
    assert "SPI_MOSI = 3" in config
    assert "SPI_MISO = 4" in config
    assert "W5500_CS = 5" in config
    assert "W5500_RST = 6" in config
    assert "SPI_BAUDRATE = 5_000_000" in config
    assert "RGB_PIN = 16" in config
    assert "OLED_SDA = 26" in config
    assert "OLED_SCL = 27" in config
    assert "OLED_ADDR = 0x3C" in config
    assert "37221" not in config
    assert "37221" not in main
    assert "192.168." not in main
    assert "192.168." not in config
    assert "connect(" in main
    assert "SOCK_DGRAM" in main
    assert "ws2812" in main


def test_color_body_rejects_bool_and_keeps_a_normal_color():
    from pydantic import ValidationError

    from robot_pc.api.routes.color import ColorBody

    with pytest.raises(ValidationError):
        ColorBody(r=True, g=0, b=0)
    body = ColorBody(r=0, g=1, b=2)
    assert (body.r, body.g, body.b) == (0, 1, 2)


def test_set_color_rejects_out_of_range():
    async def inner():
        hub = ColorHub(tcp_port=0)
        with pytest.raises(ValueError):
            await hub.set_color(256, 0, 0)
        with pytest.raises(ValueError):
            await hub.set_color(True, 0, 0)

    asyncio.run(inner())


def test_color_is_stored_until_the_board_connects_and_then_pushed():
    asyncio.run(_stored_then_pushed())


async def _stored_then_pushed():
    hub = ColorHub(tcp_port=0, announce_port=0)
    await hub.start(host="127.0.0.1", announce=False)
    try:
        assert await hub.set_color(9, 8, 7) is False
        assert hub.status()["board_connected"] is False
        assert hub.status()["color"] == {"r": 9, "g": 8, "b": 7}

        reader, writer = await asyncio.open_connection("127.0.0.1", hub.tcp_port)
        line = await asyncio.wait_for(reader.readline(), 1)
        assert line == b"9 8 7\n"
        assert hub.status()["board_connected"] is True
        assert hub.status()["board_ipv4"] == "127.0.0.1"

        assert await hub.set_color(255, 0, 64) is True
        line = await asyncio.wait_for(reader.readline(), 1)
        assert line == b"255 0 64\n"

        reader_b, writer_b = await asyncio.open_connection("127.0.0.1", hub.tcp_port)
        closed = await _read_or_reset(reader)
        assert closed == b""
        line = await asyncio.wait_for(reader_b.readline(), 1)
        assert line == b"255 0 64\n"
        assert hub.status()["board_connected"] is True

        writer_b.close()
        await writer_b.wait_closed()
        assert await _until(lambda: not hub.status()["board_connected"])
        assert await hub.set_color(1, 2, 3) is False
        assert hub.status()["color"] == {"r": 1, "g": 2, "b": 3}
        writer.close()
    finally:
        await hub.stop()


def test_reset_clears_the_saved_board_address():
    asyncio.run(_reset_clears_the_saved_board_address())


async def _reset_clears_the_saved_board_address():
    hub = ColorHub(tcp_port=0, announce_port=0)
    await hub.start(host="127.0.0.1", announce=False)
    try:
        await hub.set_color(4, 5, 6)
        _reader, writer = await asyncio.open_connection("127.0.0.1", hub.tcp_port)
        assert await _until(lambda: hub.status()["board_connected"])
        assert hub.status()["board_ipv4"] == "127.0.0.1"
        assert hub.status()["server_ipv4"] == "127.0.0.1"
        sock = hub.writer.get_extra_info("socket")
        assert sock.getsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE) != 0
        idle = getattr(socket, "TCP_KEEPALIVE", None) or getattr(socket, "TCP_KEEPIDLE", None)
        if idle is not None:
            assert sock.getsockopt(socket.IPPROTO_TCP, idle) == 1
        writer.transport.abort()
        assert await _until(lambda: not hub.status()["board_connected"])
        status = hub.status()
        assert status["board_ipv4"] is None
        assert status["server_ipv4"] is None
        assert status["color"] == {"r": 4, "g": 5, "b": 6}
    finally:
        await hub.stop()


def test_changed_announcement_drops_the_old_session():
    asyncio.run(_changed_announcement_drops_the_old_session())


async def _changed_announcement_drops_the_old_session():
    hub = ColorHub(tcp_port=0, announce_port=0, address_check_interval=0.05)
    await hub.start(host="127.0.0.1", announce=False)
    try:
        _reader, writer = await asyncio.open_connection("127.0.0.1", hub.tcp_port)
        assert await _until(lambda: hub.status()["board_connected"])
        hub.announced_ips = []
        await asyncio.sleep(0.2)
        assert hub.status()["board_connected"] is True
        hub.announced_ips = ["127.0.0.1"]
        await asyncio.sleep(0.2)
        assert hub.status()["board_connected"] is True
        hub.announced_ips = ["10.0.0.8"]
        assert await _until(lambda: not hub.status()["board_connected"], timeout=1)
        status = hub.status()
        assert status["board_ipv4"] is None
        assert status["server_ipv4"] is None
        writer.close()
    finally:
        await hub.stop()


def test_color_page_keeps_working_without_a_board():
    port = _free_port()
    server = uvicorn.Server(
        uvicorn.Config(
            create_app(),
            host="127.0.0.1",
            port=port,
            log_level="warning",
            access_log=False,
        )
    )
    server.install_signal_handlers = lambda: None
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    try:
        assert _until_sync(lambda: server.started, 5)
        page = urllib.request.urlopen(f"http://127.0.0.1:{port}/color", timeout=2)
        body = page.read().decode()
        assert "Red" in body and "Green" in body and "Blue" in body
        assert "White" in body and "Off" in body
        assert 'id="r"' in body and 'id="g"' in body and 'id="b"' in body
        home = urllib.request.urlopen(f"http://127.0.0.1:{port}/", timeout=2)
        assert "ПК манипулятора" in home.read().decode()
        health = json.load(urllib.request.urlopen(f"http://127.0.0.1:{port}/health", timeout=2))
        assert health["status"] == "ok"

        status = json.load(urllib.request.urlopen(f"http://127.0.0.1:{port}/color/status", timeout=2))
        assert status["listening"] is True
        assert status["tcp_port"] == TCP_PORT
        assert status["announce_port"] == ANNOUNCE_PORT
        assert status["board_connected"] is False
        assert status["board_ipv4"] is None

        request = urllib.request.Request(
            f"http://127.0.0.1:{port}/color/set",
            data=json.dumps({"r": 10, "g": 20, "b": 30}).encode(),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        result = json.load(urllib.request.urlopen(request, timeout=2))
        assert result["ok"] is True
        assert result["sent"] is False
        assert result["connected"] is False
        status = json.load(urllib.request.urlopen(f"http://127.0.0.1:{port}/color/status", timeout=2))
        assert status["color"] == {"r": 10, "g": 20, "b": 30}

        bad = urllib.request.Request(
            f"http://127.0.0.1:{port}/color/set",
            data=json.dumps({"r": 999, "g": 0, "b": 0}).encode(),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with pytest.raises(urllib.error.HTTPError) as caught:
            urllib.request.urlopen(bad, timeout=2)
        assert caught.value.code == 422

        flagged = urllib.request.Request(
            f"http://127.0.0.1:{port}/color/set",
            data=json.dumps({"r": True, "g": 0, "b": 0}).encode(),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with pytest.raises(urllib.error.HTTPError) as caught:
            urllib.request.urlopen(flagged, timeout=2)
        assert caught.value.code == 422
        status = json.load(urllib.request.urlopen(f"http://127.0.0.1:{port}/color/status", timeout=2))
        assert status["color"] == {"r": 10, "g": 20, "b": 30}
    finally:
        server.should_exit = True
        thread.join(5)


async def _read_or_reset(reader):
    try:
        return await asyncio.wait_for(reader.readline(), 1)
    except (ConnectionError, asyncio.IncompleteReadError):
        return b""


async def _until(predicate, timeout=1.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        await asyncio.sleep(0.01)
    return False


def _until_sync(predicate, timeout):
    deadline = time.time() + timeout
    while time.time() < deadline:
        if predicate():
            return True
        time.sleep(0.02)
    return False


def _free_port():
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    return port
