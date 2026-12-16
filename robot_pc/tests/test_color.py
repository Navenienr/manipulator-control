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
    ALPHABET,
    ANNOUNCE_PORT,
    HELLO_PORT,
    TCP_PORT,
    broadcast_announce,
    code_ok,
    encode_announce,
    encode_code,
    encode_color,
    encode_hello,
    encode_reset,
    encode_want,
    exchange,
    make_code,
    parse_announce,
    parse_hello,
    local_ips_for_dest,
    parse_ifconfig,
    parse_ip_addr,
    parse_reply,
    send_datagram,
    valid_ipv4,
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
    assert HELLO_PORT == 37222
    assert len({ANNOUNCE_PORT, TCP_PORT, HELLO_PORT, BEACON_PORT, BLINK_PORT}) == 5


def test_pair_codes_use_mixed_alphabet_and_roundtrip():
    for char in "0O1IlUVuv":
        assert char not in ALPHABET
    assert not code_ok("2345678V")
    sample = make_code()
    assert code_ok(sample)
    assert not code_ok("0" + sample[1:])
    assert parse_hello(encode_hello(sample, "10.0.0.8")) == (sample, "10.0.0.8")
    assert parse_hello(b"HELLO 1 00000000 10.0.0.8") is None
    assert parse_announce(encode_hello(sample, "10.0.0.8")) is None
    assert parse_reply(b"READY 1 " + sample.encode()) == ("READY", sample)
    assert encode_want(sample) == f"WANT 1 {sample}".encode()
    assert encode_code(sample, sample) == f"CODE 1 {sample} {sample}".encode()
    assert encode_reset(sample, sample) == f"RESET 1 {sample} {sample}".encode()
    assert parse_reply(b"NEW 1 " + sample.encode()) == ("NEW", sample)


def test_hello_is_listed_without_opening_tcp():
    asyncio.run(_hello_is_listed())


async def _hello_is_listed():
    hub = ColorHub(tcp_port=0, announce_port=0, hello_port=0)
    await hub.start(host="127.0.0.1", announce=False)
    try:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            sock.sendto(encode_hello("Ab3Kx9Qm", "10.1.2.3"), ("127.0.0.1", hub.hello_port))
            assert await _until(
                lambda: any(item["id"] == "Ab3Kx9Qm" for item in hub.status()["boards"]),
            )
        finally:
            sock.close()
        assert hub.status()["boards"] == [{"id": "Ab3Kx9Qm", "ipv4": "10.1.2.3", "connected": False}]
        assert hub.status()["board_connected"] is False
    finally:
        await hub.stop()


def test_wrong_code_is_denied_and_does_not_open_tcp():
    asyncio.run(_wrong_code_is_denied())


async def _wrong_code_is_denied():
    from pydantic import ValidationError

    from robot_pc.api.routes.color import UnlockBody

    board_id = "Ab3Kx9Qm"
    first = "Mn8pQrSt"
    with pytest.raises(ValidationError):
        UnlockBody(id=board_id, code="00000000")
    with pytest.raises(ValidationError):
        UnlockBody(id=board_id, code="2345678")
    page = (ROOT / "robot_pc" / "src" / "robot_pc" / "web" / "color.html").read_text(encoding="utf-8")
    assert "Код не подошёл. На экране платы новый код." in page

    port = _free_port()
    challenge = {"value": first}
    stop = threading.Event()
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.bind(("127.0.0.1", port))
    sock.settimeout(0.2)

    def serve():
        while not stop.is_set():
            try:
                data, addr = sock.recvfrom(256)
            except socket.timeout:
                continue
            parts = data.decode("ascii").split()
            if len(parts) < 3 or parts[2] != board_id:
                continue
            if parts[0] == "WANT":
                reply = f"READY 1 {board_id}"
            elif parts[0] == "CODE" and parts[3] == challenge["value"]:
                reply = f"OK 1 {board_id}"
            elif parts[0] == "RESET" and parts[3] == challenge["value"]:
                reply = "NEW 1 pYcFRmwG"
            elif parts[0] in ("CODE", "RESET"):
                challenge["value"] = "Zx7cWbNm" if challenge["value"] == first else "Hk4mNsWx"
                reply = f"DENY 1 {board_id}"
            else:
                continue
            sock.sendto(reply.encode("ascii"), addr)

    thread = threading.Thread(target=serve, daemon=True)
    thread.start()
    hub = ColorHub(tcp_port=0, announce_port=port, hello_port=0, board_ttl=30)
    await hub.start(host="127.0.0.1", announce=False)
    try:
        hub.note_hello(board_id, "127.0.0.1")
        assert await hub.begin_pair(board_id, "connect") == "ready"
        hub._boards.clear()
        assert await hub.submit_pair(board_id, "23456789") == "deny"
        assert hub.status()["boards"] == [{"id": board_id, "ipv4": "127.0.0.1", "connected": False}]
        hub.note_hello(board_id, "127.0.0.1")
        _reader, writer = await asyncio.open_connection("127.0.0.1", hub.tcp_port)
        await asyncio.sleep(0.1)
        assert hub.status()["board_connected"] is False
        writer.close()

        assert await hub.submit_pair(board_id, "23456789") == "deny"
        assert hub.status()["auth_result"] == "deny"
        assert hub.status()["board_connected"] is False
        assert hub.status()["boards"] == [{"id": board_id, "ipv4": "127.0.0.1", "connected": False}]
        assert challenge["value"] != first

        assert await hub.submit_pair(board_id, first) == "deny"
        assert hub.status()["board_connected"] is False
        good = challenge["value"]
        assert await hub.submit_pair(board_id, good) == "ok"
        _reader, writer = await asyncio.open_connection("127.0.0.1", hub.tcp_port)
        assert await _until(lambda: hub.status()["board_connected"])
        assert hub.status()["board_ipv4"] == "127.0.0.1"

        assert await hub.begin_pair(board_id, "reset") == "ready"
        assert hub.status()["board_connected"] is False
        assert await hub.submit_pair(board_id, "23456789") == "deny"
        assert [row["id"] for row in hub.status()["boards"]] == [board_id]
        assert await hub.submit_pair(board_id, challenge["value"]) == "reset"
        assert [row["id"] for row in hub.status()["boards"]] == ["pYcFRmwG"]
        writer.close()
    finally:
        stop.set()
        sock.close()
        thread.join(1)
        await hub.stop()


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
    assert "HELLO_PORT = 37222" in config
    assert 'ID_FILE = "board_id.txt"' in config
    assert f'CODE_ALPHABET = "{ALPHABET}"' in config
    assert "take_announce" in main and "same_subnet" in main
    assert "WANT" in main and "enter code" in main and "HELLO 1" in main
    assert "pair deny" in main and "DENY 1" in main
    assert "id button" in main and "bootsel_down" in main and "bootsel_button" in main
    assert "37020" not in config and "37020" not in main
    assert "37021" not in config and "37021" not in main
    assert "READY 1" in main and "OK 1" in main and "NEW 1" in main
    assert "DENY 1" in main and "CODE" in main and "RESET" in main
    assert "CHALLENGE_MS = 60000" in config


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


def test_color_defaults_use_the_firmware_ports():
    hub = ColorHub()
    assert hub.tcp_port == TCP_PORT
    assert hub.announce_port == ANNOUNCE_PORT
    assert hub.hello_port == HELLO_PORT
    assert hub.announce_interval == 1


def test_color_page_keeps_working_without_a_board():
    hub = ColorHub(tcp_port=0, announce_port=0, hello_port=0)
    port = _free_port()
    server = uvicorn.Server(
        uvicorn.Config(
            create_app(hub, announce=False),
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
        page = urllib.request.urlopen(f"http://127.0.0.1:{port}/color/lamp", timeout=2)
        body = page.read().decode()
        assert "Red" in body and "Green" in body and "Blue" in body
        assert "White" in body and "Off" in body
        assert 'id="r"' in body and 'id="g"' in body and 'id="b"' in body
        home = urllib.request.urlopen(f"http://127.0.0.1:{port}/", timeout=2)
        home_body = home.read().decode()
        assert "/program/pose" in home_body and "/program/run" in home_body
        old = urllib.request.urlopen(f"http://127.0.0.1:{port}/color", timeout=2)
        assert "ПК манипулятора" in old.read().decode()
        health = json.load(urllib.request.urlopen(f"http://127.0.0.1:{port}/health", timeout=2))
        assert health["status"] == "ok"

        cookie = _login(port)
        status = _json(port, "/color/status", cookie)
        assert status["listening"] is True
        assert status["tcp_port"] == hub.tcp_port != 0
        assert status["hello_port"] == hub.hello_port != 0
        assert status["board_connected"] is False
        assert status["board_ipv4"] is None

        request = urllib.request.Request(
            f"http://127.0.0.1:{port}/color/set",
            data=json.dumps({"r": 10, "g": 20, "b": 30}).encode(),
            headers={"Content-Type": "application/json", "Cookie": cookie},
            method="POST",
        )
        result = json.load(urllib.request.urlopen(request, timeout=2))
        assert result["ok"] is True
        assert result["sent"] is False
        assert result["connected"] is False
        status = _json(port, "/color/status", cookie)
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
        status = _json(port, "/color/status", cookie)
        assert status["color"] == {"r": 10, "g": 20, "b": 30}
    finally:
        server.should_exit = True
        thread.join(5)


def test_color_frames_reject_a_foreign_or_unusable_address():
    assert valid_ipv4("192.168.0.193")
    assert not valid_ipv4("192.168.00.1")
    assert not valid_ipv4("192.168.0.256")
    assert not valid_ipv4("10.0.0")
    assert parse_announce(b"COLOR 1 10.0.0.1 37221 extra") is None
    assert parse_announce("COLOR 1 10.0.0.1 37221".encode("utf-16")) is None
    assert parse_announce(b"COLOR 1 10.0.0.1 65535") == ("10.0.0.1", 65535)
    assert parse_announce(b"COLOR 1 10.0.0.1 65536") is None
    with pytest.raises(ValueError):
        encode_announce("10.0.0.1", True)
    with pytest.raises(ValueError):
        encode_announce("10.0.0.1", 65536)
    sample = "Ab3Kx9Qm"
    assert encode_hello(sample, "127.0.0.1") == b"HELLO 1 Ab3Kx9Qm 127.0.0.1"
    assert parse_hello(encode_hello(sample, "127.0.0.1")) is None
    assert parse_hello(b"HELLO 1 Ab3Kx9Qm 224.0.0.1") is None
    assert parse_hello(b"HELLO 1 Ab3Kx9Qm 0.1.2.3") is None
    assert parse_hello(b"HELLO 2 Ab3Kx9Qm 10.1.2.3") is None
    assert parse_hello(encode_beacon(ControllerBeacon("arm-1", "02:00:00:00:00:01", "10.1.2.3", 0))) is None
    assert parse_reply(None) is None
    assert parse_reply(b"NOPE 1 " + sample.encode()) is None
    assert parse_reply(b"OK 2 " + sample.encode()) is None
    assert parse_reply(b"DENY 1 00000000") is None
    with pytest.raises(ValueError):
        encode_want("00000000")
    with pytest.raises(ValueError):
        encode_code(sample, "short")
    with pytest.raises(ValueError):
        encode_reset(sample, sample + "x")
    assert parse_ifconfig("\tinet 127.0.0.1 netmask 0xff000000 broadcast 127.255.255.255") == []
    duplicated = "\tinet 10.0.0.8 netmask 0xffffff00 broadcast 10.0.0.255"
    assert parse_ifconfig("\n".join([duplicated, duplicated])) == [("10.0.0.8", "10.0.0.255")]


def test_local_ips_for_dest_prefers_the_board_subnet():
    announced = ["10.0.0.8", "192.168.1.5", "192.168.1.6"]
    assert local_ips_for_dest("192.168.1.50", announced) == [
        "192.168.1.5",
        "192.168.1.6",
        "10.0.0.8",
    ]
    assert local_ips_for_dest("10.0.0.12", announced) == ["10.0.0.8", "192.168.1.5", "192.168.1.6"]


def test_begin_pair_uses_the_subnet_that_reaches_the_board(monkeypatch):
    attempts: list[str] = []

    def fake_exchange(local_ip, dest_ip, dest_port, payload, timeout=1.5):
        attempts.append(local_ip)
        if local_ip == "192.168.1.5":
            return b"READY 1 Ab3Kx9Qm"
        return None

    monkeypatch.setattr("robot_pc.link.color_hub.exchange", fake_exchange)
    asyncio.run(_begin_pair_uses_the_subnet_that_reaches_the_board(attempts))


async def _begin_pair_uses_the_subnet_that_reaches_the_board(attempts):
    hub = ColorHub(tcp_port=0, announce_port=37220, hello_port=None, board_ttl=30)
    await hub.start(host="127.0.0.1", announce=False)
    try:
        hub.announced_ips = ["10.0.0.8", "192.168.1.5"]
        hub.note_hello(
            "Ab3Kx9Qm",
            "192.168.1.50",
            source_ip="192.168.1.50",
            via_ip="192.168.1.5",
        )
        assert await hub.begin_pair("Ab3Kx9Qm", "connect") == "ready"
        assert attempts[0] == "192.168.1.5"
        assert "10.0.0.8" not in attempts
    finally:
        await hub.stop()


def test_exchange_returns_none_when_the_board_is_silent():
    receiver = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    receiver.bind(("127.0.0.1", 0))
    port = receiver.getsockname()[1]
    try:
        assert exchange("127.0.0.1", "127.0.0.1", port, encode_want("Ab3Kx9Qm"), timeout=0.1) is None
    finally:
        receiver.close()


def test_failed_announce_reports_no_interface(monkeypatch):
    monkeypatch.setattr("robot_pc.link.color.send_datagram", lambda *_args, **_kwargs: False)
    assert broadcast_announce(37221, 37220, targets=[("10.0.0.8", "10.0.0.255")]) == []


def test_hello_socket_ignores_a_beacon_and_a_loopback_claim():
    asyncio.run(_hello_socket_ignores_a_beacon_and_a_loopback_claim())


async def _hello_socket_ignores_a_beacon_and_a_loopback_claim():
    hub = ColorHub(tcp_port=0, announce_port=0, hello_port=0)
    await hub.start(host="127.0.0.1", announce=False)
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        dest = ("127.0.0.1", hub.hello_port)
        sock.sendto(encode_beacon(ControllerBeacon("arm-1", "02:00:00:00:00:01", "10.1.2.3", 0)), dest)
        sock.sendto(b"HELLO 1 Ab3Kx9Qm 127.0.0.1", dest)
        sock.sendto(b"HELLO 1 Ab3Kx9Qm 224.0.0.1", dest)
        sock.sendto(b"HELLO 1 Ab3Kx9Qm 0.1.2.3", dest)
        await asyncio.sleep(0.1)
        assert hub.status()["boards"] == []
        sock.sendto(encode_hello("Ab3Kx9Qm", "10.1.2.3"), dest)
        assert await _until(lambda: hub.status()["boards"] == [{"id": "Ab3Kx9Qm", "ipv4": "10.1.2.3", "connected": False}])
    finally:
        sock.close()
        await hub.stop()


def test_stale_hello_drops_unless_a_pair_is_still_open():
    asyncio.run(_stale_hello_drops_unless_a_pair_is_still_open())


async def _stale_hello_drops_unless_a_pair_is_still_open():
    board_id = "Ab3Kx9Qm"
    hub = ColorHub(tcp_port=0, announce_port=0, hello_port=None, board_ttl=0.05)
    await hub.start(host="127.0.0.1", announce=False)
    try:
        with pytest.raises(ValueError):
            await hub.begin_pair(board_id, "jog")
        assert await hub.begin_pair(board_id, "connect") == "missing"
        with pytest.raises(ValueError):
            await hub.submit_pair(board_id, "00000000")
        hub.note_hello(board_id, "10.1.2.3")
        hub.pending_id = board_id
        hub.pending_action = "connect"
        hub.pending_ip = "10.1.2.3"
        hub.pending_at = time.monotonic()
        await asyncio.sleep(0.08)
        assert hub.status()["boards"] == [{"id": board_id, "ipv4": "10.1.2.3", "connected": False}]
        hub.pending_at = time.monotonic() - hub.pair_hold - 1
        assert hub.status()["boards"] == []
        assert await hub.submit_pair(board_id, "23456789") == "missing"
    finally:
        await hub.stop()


def test_stranger_tcp_is_refused_while_the_code_is_open(monkeypatch):
    replies = {"payload": b"READY 1 Ab3Kx9Qm"}

    def fake_exchange(*_args, **_kwargs):
        return replies["payload"]

    monkeypatch.setattr("robot_pc.link.color_hub.exchange", fake_exchange)
    asyncio.run(_stranger_tcp_is_refused_while_the_code_is_open(replies))


async def _stranger_tcp_is_refused_while_the_code_is_open(replies):
    board_id = "Ab3Kx9Qm"
    hub = ColorHub(tcp_port=0, announce_port=0, hello_port=None, board_ttl=30)
    await hub.start(host="127.0.0.1", announce=False)
    try:
        hub.note_hello(board_id, "10.1.2.3")
        assert await hub.begin_pair(board_id, "connect") == "ready"
        _reader, writer = await asyncio.open_connection("127.0.0.1", hub.tcp_port)
        await asyncio.sleep(0.1)
        assert hub.status()["board_connected"] is False
        writer.close()
        replies["payload"] = f"OK 1 {board_id}".encode()
        assert await hub.submit_pair(board_id, "23456789") == "ok"
        assert hub.status()["board_connected"] is False
        replies["payload"] = b"not-a-reply"
        assert await hub.begin_pair(board_id, "connect") == "silent"
        assert await hub.submit_pair(board_id, "23456789") == "idle"
        replies["payload"] = f"READY 1 {board_id}".encode()
        assert await hub.begin_pair(board_id, "connect") == "ready"
        replies["payload"] = f"DENY 1 {board_id}".encode()
        assert await hub.submit_pair(board_id, "23456789") == "deny"
        assert hub.status()["pending_id"] == board_id
        assert hub.status()["auth_result"] == "deny"
    finally:
        await hub.stop()


def test_busy_color_ports_do_not_take_the_process_down():
    asyncio.run(_busy_color_ports_do_not_take_the_process_down())


async def _busy_color_ports_do_not_take_the_process_down():
    tcp_holder = socket.socket()
    tcp_holder.bind(("127.0.0.1", 0))
    tcp_holder.listen(1)
    udp_holder = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    udp_holder.bind(("127.0.0.1", 0))
    try:
        blocked = ColorHub(tcp_port=tcp_holder.getsockname()[1], hello_port=None)
        await blocked.start(host="127.0.0.1", announce=False)
        assert blocked.listening is False
        await blocked.stop()

        hello_port = udp_holder.getsockname()[1]
        hub = ColorHub(tcp_port=0, hello_port=hello_port)
        await hub.start(host="127.0.0.1", announce=False)
        assert hub.listening is True
        assert hub.hello_port == hello_port
        assert hub._hello is None
        await hub.stop()
    finally:
        tcp_holder.close()
        udp_holder.close()


def test_announce_loop_publishes_and_clears_after_a_failure(monkeypatch):
    calls = {"n": 0, "ports": ()}

    def broadcast(tcp_port, announce_port):
        calls["n"] += 1
        calls["ports"] = (tcp_port, announce_port)
        if calls["n"] == 1:
            return ["10.0.0.8"]
        raise RuntimeError("ifconfig failed")

    monkeypatch.setattr("robot_pc.link.color_hub.broadcast_announce", broadcast)
    asyncio.run(_announce_loop_publishes_and_clears_after_a_failure(calls))


async def _announce_loop_publishes_and_clears_after_a_failure(calls):
    hub = ColorHub(tcp_port=0, announce_port=37220, hello_port=None, announce_interval=0.02)
    await hub.start(host="127.0.0.1", announce=True)
    try:
        assert await _until(lambda: hub.status()["announced"] == ["10.0.0.8"])
        assert await _until(lambda: calls["n"] >= 2 and hub.status()["announced"] == [])
        assert calls["ports"] == (hub.tcp_port, 37220)
    finally:
        await hub.stop()


def test_pair_routes_retry_a_silent_board_and_keep_the_browser_off_it(monkeypatch):
    replies = iter([None, b"READY 1 Ab3Kx9Qm", b"DENY 1 Ab3Kx9Qm", b"OK 1 Ab3Kx9Qm"])

    def exchange(*_args, **_kwargs):
        return next(replies)

    monkeypatch.setattr("robot_pc.link.color_hub.exchange", exchange)
    hub = ColorHub(tcp_port=0, announce_port=9, hello_port=0)
    port = _free_port()
    server = uvicorn.Server(
        uvicorn.Config(
            create_app(hub, announce=False),
            host="127.0.0.1",
            port=port,
            log_level="warning",
            access_log=False,
        )
    )
    server.install_signal_handlers = lambda: None
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    board_id = "Ab3Kx9Qm"

    def post(path, payload):
        request = urllib.request.Request(
            f"http://127.0.0.1:{port}{path}",
            data=json.dumps(payload).encode(),
            headers={"Content-Type": "application/json", "Cookie": _login(port)},
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=2) as response:
                return response.status, json.load(response)
        except urllib.error.HTTPError as exc:
            return exc.code, None

    try:
        assert _until_sync(lambda: server.started and hub.hello_port not in (None, 0), 5)
        code, body = post("/color/unlock", {"id": board_id, "code": "23456789"})
        assert code == 200 and body == {"ok": False, "result": "idle"}
        code, body = post("/color/pair", {"id": board_id, "action": "connect"})
        assert code == 200 and body == {"ok": False, "result": "missing"}
        assert post("/color/pair", {"id": board_id, "action": "jog"})[0] == 422
        assert post("/color/unlock", {"id": board_id, "code": "short"})[0] == 422

        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            sock.sendto(encode_hello(board_id, "10.1.2.3"), ("127.0.0.1", hub.hello_port))
        finally:
            sock.close()
        assert _until_sync(
            lambda: any(item["id"] == board_id for item in hub.status()["boards"]),
            2,
        )
        code, body = post("/color/pair", {"id": board_id, "action": "connect"})
        assert code == 200 and body == {"ok": True, "result": "ready"}
        code, body = post("/color/unlock", {"id": board_id, "code": "23456789"})
        assert code == 200 and body == {"ok": False, "result": "deny"}
        code, body = post("/color/unlock", {"id": board_id, "code": "23456789"})
        assert code == 200 and body == {"ok": True, "result": "ok"}
        status = _json(port, "/color/status", _login(port))
        assert status["board_connected"] is False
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


def _json(port: int, path: str, cookie: str):
    request = urllib.request.Request(
        f"http://127.0.0.1:{port}{path}",
        headers={"Cookie": cookie},
    )
    return json.load(urllib.request.urlopen(request, timeout=2))


def _login(port: int, login: str = "operator", password: str = "operator") -> str:
    request = urllib.request.Request(
        f"http://127.0.0.1:{port}/session/login",
        data=json.dumps({"login": login, "password": password}).encode(),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=2) as response:
        return response.headers["Set-Cookie"].split(";", 1)[0]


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
