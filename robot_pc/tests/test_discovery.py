import asyncio
import select
import socket
from pathlib import Path

import pytest

from robot_pc.api.routes.discovery import list_controllers
from robot_pc.api.status import server_status
from robot_pc.contracts.discovery import ControllerBeacon, ControllerPresence
from robot_pc.link.beacon import PACKET_SIZE, PORT, encode_beacon, parse_beacon
from robot_pc.link.blink import encode_blink
from robot_pc.link.color import encode_announce, parse_announce
from robot_pc.link.discovery import run_discovery
from robot_pc.link.interfaces import (
    NetInterface,
    _linux_interfaces,
    kind_of_hardware_port,
    parse_hardware_ports,
    select_media,
)
from robot_pc.link.listener import _bind_device, listen, monotonic_ms, open_beacon_socket
from robot_pc.link.registry import OFFLINE_AFTER_MS, ControllerRegistry
from robot_pc.link.state import discovery_running, read_state, write_state

ROOT = Path(__file__).resolve().parents[2]

PORTS = """
Hardware Port: Ethernet Adapter (en5)
Device: en5
Ethernet Address: 22:b8:84:05:85:1d

Hardware Port: Thunderbolt Bridge
Device: bridge0

Hardware Port: Wi-Fi
Device: en0
"""


def _iface(name: str, kind: str, *, up: bool = True, ipv4: str = "192.168.0.2") -> NetInterface:
    return NetInterface(name=name, kind=kind, ipv4=ipv4 if up else None, up=up)


def test_hardware_ports_keep_ethernet_and_wifi():
    ports = parse_hardware_ports(PORTS)
    assert ports == [("Ethernet Adapter (en5)", "en5"), ("Thunderbolt Bridge", "bridge0"), ("Wi-Fi", "en0")]
    assert kind_of_hardware_port("Ethernet Adapter (en5)") == "ethernet"
    assert kind_of_hardware_port("Wi-Fi") == "wifi"
    assert kind_of_hardware_port("Thunderbolt Bridge") is None


def test_current_search_uses_wifi_even_when_ethernet_is_up():
    interfaces = [_iface("en5", "ethernet"), _iface("en0", "wifi")]
    chosen = select_media(interfaces, elapsed_ms=0, found_medium=None)
    assert [item.name for item in chosen] == ["en0"]


def test_wifi_starts_after_ethernet_misses_the_board():
    interfaces = [_iface("en5", "ethernet"), _iface("en0", "wifi")]
    kwargs = {"ethernet": True, "found_medium": None}
    assert [item.name for item in select_media(interfaces, elapsed_ms=0, **kwargs)] == ["en5"]
    assert [item.name for item in select_media(interfaces, elapsed_ms=2999, **kwargs)] == ["en5"]
    assert [item.name for item in select_media(interfaces, elapsed_ms=3000, **kwargs)] == ["en5", "en0"]


def test_wifi_stays_idle_when_ethernet_already_found_the_board():
    interfaces = [_iface("en5", "ethernet"), _iface("en0", "wifi")]
    chosen = select_media(interfaces, elapsed_ms=10_000, found_medium="ethernet", ethernet=True)
    assert [item.name for item in chosen] == ["en5"]


def test_wifi_stays_open_after_the_board_answers_there():
    interfaces = [_iface("en5", "ethernet"), _iface("en0", "wifi")]
    chosen = select_media(interfaces, elapsed_ms=10_000, found_medium="wifi", ethernet=True)
    assert [item.name for item in chosen] == ["en5", "en0"]


def test_wifi_is_used_immediately_when_ethernet_is_down():
    interfaces = [_iface("en5", "ethernet", up=False), _iface("en0", "wifi")]
    chosen = select_media(interfaces, elapsed_ms=0, found_medium=None, ethernet=True)
    assert [item.name for item in chosen] == ["en0"]


def test_beacon_roundtrip_uses_the_firmware_size():
    encoded = encode_beacon(
        ControllerBeacon(device_id="arm-1", mac="02:00:00:00:00:01", ipv4="192.168.10.20", control_port=0)
    )
    assert len(encoded) == PACKET_SIZE == 74
    assert parse_beacon(encoded) == ControllerBeacon(
        device_id="arm-1",
        mac="02:00:00:00:00:01",
        ipv4="192.168.10.20",
        control_port=0,
    )
    assert parse_beacon(b"nope") is None


def test_registry_drops_offline_and_keeps_ethernet_over_a_fresh_wifi_copy():
    registry = ControllerRegistry()
    beacon = ControllerBeacon("arm-1", "02:00:00:00:00:01", "10.0.0.2", 0)
    registry.observe(beacon, seen_ms=1_000, medium="ethernet", interface="en5", source_ip="10.0.0.8")
    registry.observe(beacon, seen_ms=1_500, medium="wifi", interface="en0", source_ip="192.168.0.20")
    presence = registry.snapshot(2_000)[0]
    assert presence.medium == "ethernet"
    assert presence.beacon.ipv4 == "10.0.0.8"
    assert presence.online
    assert registry.snapshot(4_000)[0].online is False


def test_listener_records_a_beacon_from_the_socket():
    asyncio.run(_listener_records_a_beacon())


async def _listener_records_a_beacon():
    probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    probe.bind(("127.0.0.1", 0))
    port = probe.getsockname()[1]
    probe.close()
    registry = ControllerRegistry()
    task = asyncio.create_task(
        listen(
            registry,
            interface="lo0",
            medium="ethernet",
            port=port,
            host="127.0.0.1",
            bind_device=False,
        )
    )
    sender = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    packet = encode_beacon(ControllerBeacon("arm-1", "02:00:00:00:00:01", "127.0.0.1", 0))
    try:
        for _ in range(50):
            if task.done():
                raise task.exception() or AssertionError("listener stopped")
            sender.sendto(packet, ("127.0.0.1", port))
            if registry.snapshot(monotonic_ms()):
                break
            await asyncio.sleep(0.02)
        assert registry.snapshot(monotonic_ms())[0].beacon.device_id == "arm-1"
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        sender.close()


def test_beacon_layout_matches_the_esp32_header_and_rejects_a_bad_frame():
    header = (ROOT / "controller" / "esp32" / "include" / "beacon.h").read_text(encoding="utf-8")
    assert f"ARM_BEACON_PORT {PORT}" in header
    assert "ARM_BEACON_VERSION 1" in header
    assert f"ARM_BEACON_SIZE {PACKET_SIZE}" in header
    assert "ARMB" in header
    assert PACKET_SIZE == 4 + 1 + 1 + 2 + 32 + 18 + 16

    raw = encode_beacon(ControllerBeacon("arm-1", "02:00:00:00:00:01", "192.168.10.20", 515))
    assert raw[:4] == b"ARMB"
    assert raw[4] == 1
    assert raw[5] == 0
    assert raw[6:8] == (515).to_bytes(2, "big")
    assert raw[8:40].split(b"\0", 1)[0] == b"arm-1"
    assert parse_announce(raw) is None
    assert parse_beacon(encode_announce("192.168.10.20", 37221)) is None
    assert parse_beacon(encode_blink()) is None

    wrong_version = bytearray(raw)
    wrong_version[4] = 9
    assert parse_beacon(bytes(wrong_version)) is None
    wrong_magic = bytearray(raw)
    wrong_magic[:4] = b"ARMC"
    assert parse_beacon(bytes(wrong_magic)) is None
    assert parse_beacon(raw[:-1]) is None
    assert parse_beacon(raw + b"\0") is None
    blank = encode_beacon(ControllerBeacon(" ", "02:00:00:00:00:01", "10.0.0.1", 0))
    assert parse_beacon(blank) is None
    flagged = bytearray(encode_beacon(ControllerBeacon("arm-1", "m", "10.0.0.1", 0)))
    flagged[5] = 0xFF
    assert parse_beacon(bytes(flagged)).device_id == "arm-1"
    assert parse_beacon(encode_beacon(ControllerBeacon("arm-1", "m", "10.0.0.1", 65535))).control_port == 65535
    with pytest.raises(ValueError):
        encode_beacon(ControllerBeacon("a" * 32, "m", "10.0.0.1", 0))
    with pytest.raises(ValueError):
        encode_beacon(ControllerBeacon("arm-1", "m", "10.0.0.1", -1))
    with pytest.raises(ValueError):
        encode_beacon(ControllerBeacon("arm-1", "m", "10.0.0.1", 65536))


def test_registry_replaces_ethernet_only_after_the_beacon_goes_stale():
    registry = ControllerRegistry()
    ethernet = ControllerBeacon("arm-1", "02:00:00:00:00:01", "10.9.9.9", 0)
    wifi = ControllerBeacon("arm-1", "02:00:00:00:00:02", "192.168.0.9", 0)
    registry.observe(ethernet, seen_ms=1_000, medium="ethernet", interface="en5", source_ip="10.0.0.8")
    registry.observe(wifi, seen_ms=1_000 + OFFLINE_AFTER_MS - 1, medium="wifi", interface="en0", source_ip="192.168.0.20")
    assert registry.snapshot(1_000)[0].medium == "ethernet"
    assert registry.snapshot(1_000)[0].beacon.ipv4 == "10.0.0.8"
    registry.observe(wifi, seen_ms=1_000 + OFFLINE_AFTER_MS, medium="wifi", interface="en0", source_ip="192.168.0.20")
    presence = registry.snapshot(1_000 + OFFLINE_AFTER_MS)[0]
    assert presence.medium == "wifi"
    assert presence.beacon.ipv4 == "192.168.0.20"
    assert presence.beacon.mac == "02:00:00:00:00:02"

    fresh = ControllerRegistry()
    fresh.observe(ethernet, seen_ms=1_000, medium="ethernet", interface="en5", source_ip="")
    assert fresh.snapshot(1_000)[0].beacon.ipv4 == "10.9.9.9"
    other = ControllerBeacon("arm-2", "02:00:00:00:00:03", "10.0.0.3", 0)
    fresh.observe(other, seen_ms=1_100, medium="wifi", interface="en0", source_ip="192.168.0.30")
    assert fresh.online_medium(1_100) == "ethernet"
    assert {item.beacon.device_id for item in fresh.snapshot(1_100)} == {"arm-1", "arm-2"}
    assert fresh.online_medium(1_000 + OFFLINE_AFTER_MS) == "wifi"
    assert fresh.online_medium(1_100 + OFFLINE_AFTER_MS) is None
    assert len(fresh.snapshot(1_100 + OFFLINE_AFTER_MS)) == 2


def test_unusable_cable_does_not_block_wifi():
    assert kind_of_hardware_port("AirPort") == "wifi"
    assert parse_hardware_ports("Device: en9\n" + PORTS)[0][1] == "en5"
    cable_without_address = [_iface("en5", "ethernet", ipv4=None), _iface("en0", "wifi")]
    chosen = select_media(cable_without_address, elapsed_ms=0, found_medium=None, ethernet=True)
    assert [item.name for item in chosen] == ["en0"]
    both_down = [_iface("en5", "ethernet", up=False), _iface("en0", "wifi", up=False)]
    assert select_media(both_down, elapsed_ms=10_000, found_medium=None, ethernet=True) == []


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


def test_discovery_state_is_what_the_panel_reads(tmp_path, monkeypatch):
    path = tmp_path / "controllers.json"
    monkeypatch.setenv("ROBOT_PC_DISCOVERY_STATE", str(path))
    missing = tmp_path / "absent.json"
    assert read_state(missing) == {"listening": [], "controllers": []}
    assert discovery_running(missing) is False
    write_state(
        path,
        listening=[_iface("en0", "wifi")],
        controllers=[
            ControllerPresence(
                beacon=ControllerBeacon("arm-1", "02:00:00:00:00:01", "10.0.0.8", 0),
                last_seen_ms=10,
                online=True,
                medium="ethernet",
                interface="en5",
            )
        ],
    )
    assert discovery_running(path) is True
    assert discovery_running(path, now_s=path.stat().st_mtime + 5) is False
    listed = asyncio.run(list_controllers(_signed_in()))
    assert listed["listening"] == [{"name": "en0", "kind": "wifi"}]
    assert listed["controllers"][0]["device_id"] == "arm-1"
    assert listed["controllers"][0]["ipv4"] == "10.0.0.8"
    status = server_status()
    assert status["discovery"]["controllers"][0]["medium"] == "ethernet"


def test_discovery_listens_on_wifi_even_when_ethernet_is_up(tmp_path, monkeypatch):
    asyncio.run(_discovery_listens_on_wifi_even_when_ethernet_is_up(tmp_path, monkeypatch))


async def _discovery_listens_on_wifi_even_when_ethernet_is_up(tmp_path, monkeypatch):
    monkeypatch.setenv("ROBOT_PC_DISCOVERY_STATE", str(tmp_path / "controllers.json"))
    monkeypatch.setattr(
        "robot_pc.link.discovery.list_interfaces",
        lambda: [_iface("en5", "ethernet", ipv4="10.0.0.2"), _iface("en0", "wifi")],
    )
    seen = []

    async def fake_listen(_registry, *, interface, medium, **_kwargs):
        seen.append((interface, medium))
        await asyncio.Event().wait()

    monkeypatch.setattr("robot_pc.link.discovery.listen", fake_listen)
    task = asyncio.create_task(run_discovery())
    try:
        for _ in range(50):
            if seen and (tmp_path / "controllers.json").exists():
                break
            await asyncio.sleep(0.02)
        assert seen == [("en0", "wifi")]
        assert read_state(tmp_path / "controllers.json")["listening"] == [{"name": "en0", "kind": "wifi"}]
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)


def test_beacon_socket_error_does_not_stop_discovery(tmp_path, monkeypatch):
    asyncio.run(_beacon_socket_error_does_not_stop_discovery(tmp_path, monkeypatch))


async def _beacon_socket_error_does_not_stop_discovery(tmp_path, monkeypatch):
    monkeypatch.setenv("ROBOT_PC_DISCOVERY_STATE", str(tmp_path / "controllers.json"))
    monkeypatch.setattr("robot_pc.link.discovery.list_interfaces", lambda: [_iface("en0", "wifi")])
    attempts = []

    async def broken_listen(*_args, **_kwargs):
        attempts.append(1)
        raise OSError("beacon socket failed")

    monkeypatch.setattr("robot_pc.link.discovery.listen", broken_listen)
    restarted = asyncio.Event()
    real_sleep = asyncio.sleep

    async def record_sleep(delay):
        if delay >= 2:
            if len(attempts) >= 2:
                restarted.set()
                await real_sleep(3600)
            return
        await real_sleep(0)

    monkeypatch.setattr("robot_pc.link.discovery.asyncio.sleep", record_sleep)
    task = asyncio.create_task(run_discovery())
    try:
        await asyncio.wait_for(restarted.wait(), 1)
        assert task.done() is False
        assert len(attempts) >= 2
        assert read_state(tmp_path / "controllers.json")["listening"] == [{"name": "en0", "kind": "wifi"}]
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)


def test_listener_ignores_foreign_frames_and_keeps_the_source_address():
    asyncio.run(_listener_ignores_foreign_frames_and_keeps_the_source_address())


async def _listener_ignores_foreign_frames_and_keeps_the_source_address():
    probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    probe.bind(("127.0.0.1", 0))
    port = probe.getsockname()[1]
    probe.close()
    registry = ControllerRegistry()
    task = asyncio.create_task(
        listen(registry, interface="lo0", medium="ethernet", port=port, host="127.0.0.1", bind_device=False)
    )
    sender = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    packet = encode_beacon(ControllerBeacon("arm-1", "02:00:00:00:00:01", "10.9.9.9", 0))
    foreign = (b"nope", encode_announce("10.9.9.9", 37221), encode_blink())
    try:
        snapshot = []
        for _ in range(50):
            if task.done():
                raise task.exception() or AssertionError("listener stopped")
            for item in foreign:
                sender.sendto(item, ("127.0.0.1", port))
            sender.sendto(packet, ("127.0.0.1", port))
            snapshot = registry.snapshot(monotonic_ms())
            if snapshot:
                break
            await asyncio.sleep(0.02)
        assert snapshot[0].beacon.device_id == "arm-1"
        assert snapshot[0].beacon.ipv4 == "127.0.0.1"
        assert snapshot[0].medium == "ethernet"
        assert len(registry.snapshot(monotonic_ms())) == 1
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        sender.close()


def test_discovery_follows_ethernet_and_drops_a_dead_nic(tmp_path, monkeypatch):
    asyncio.run(_discovery_follows_ethernet_and_drops_a_dead_nic(tmp_path, monkeypatch))


async def _discovery_follows_ethernet_and_drops_a_dead_nic(tmp_path, monkeypatch):
    monkeypatch.setenv("ROBOT_PC_DISCOVERY_STATE", str(tmp_path / "controllers.json"))
    monkeypatch.setattr("robot_pc.link.interfaces.SEARCH_ETHERNET", True)
    clock = {"ms": 0}
    monkeypatch.setattr("robot_pc.link.discovery.monotonic_ms", lambda: clock["ms"])
    ifaces = {"items": [_iface("en5", "ethernet", ipv4="10.0.0.2"), _iface("en0", "wifi")]}
    monkeypatch.setattr("robot_pc.link.discovery.list_interfaces", lambda: list(ifaces["items"]))
    seen: list[str] = []
    released: list[str] = []
    registry_box: dict[str, ControllerRegistry] = {}

    async def fake_listen(registry, *, interface, medium, **_kwargs):
        assert medium in ("ethernet", "wifi")
        registry_box["registry"] = registry
        seen.append(interface)
        try:
            await asyncio.Event().wait()
        finally:
            released.append(interface)

    monkeypatch.setattr("robot_pc.link.discovery.listen", fake_listen)
    real_sleep = asyncio.sleep
    phase = {"n": 0}

    async def drive(delay):
        phase["n"] += 1
        step = phase["n"]
        if delay < 2 and step == 1:
            clock["ms"] = 3_000
        elif delay < 2 and step == 2:
            registry_box["registry"].observe(
                ControllerBeacon("arm-1", "02:00:00:00:00:01", "10.0.0.9", 0),
                seen_ms=clock["ms"],
                medium="ethernet",
                interface="en5",
                source_ip="10.0.0.8",
            )
        elif delay < 2 and step == 3:
            ifaces["items"] = [_iface("en0", "wifi")]
        await real_sleep(0)

    monkeypatch.setattr("robot_pc.link.discovery.asyncio.sleep", drive)
    task = asyncio.create_task(run_discovery())
    try:
        for _ in range(100):
            if seen == ["en5", "en0", "en0"] and released == ["en0", "en5"]:
                break
            await real_sleep(0.01)
        assert seen == ["en5", "en0", "en0"]
        assert released == ["en0", "en5"]
        assert read_state(tmp_path / "controllers.json")["listening"] == [{"name": "en0", "kind": "wifi"}]
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)


def test_beacon_socket_binds_to_the_named_interface():
    sock = open_beacon_socket("lo0", 0, "127.0.0.1")
    sender = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        port = sock.getsockname()[1]
        sender.sendto(b"ping", ("127.0.0.1", port))
        ready, _, _ = select.select([sock], [], [], 1)
        assert ready
        payload, address = sock.recvfrom(16)
    finally:
        sender.close()
        sock.close()
    assert payload == b"ping"
    assert address[0] == "127.0.0.1"
    with pytest.raises(OSError):
        open_beacon_socket("no-such-robot-iface", 0, "127.0.0.1")


def test_linux_beacon_socket_binds_by_device_name(monkeypatch):
    monkeypatch.setattr("robot_pc.link.listener.sys.platform", "linux")
    calls = []

    class FakeSocket:
        def setsockopt(self, level, option, value):
            calls.append((level, option, value))

    _bind_device(FakeSocket(), "eth0")
    assert calls == [(socket.SOL_SOCKET, socket.SO_BINDTODEVICE, b"eth0\0")]


def test_linux_sysfs_keeps_wifi_and_ethernet_apart(tmp_path, monkeypatch):
    root = tmp_path / "net"
    for name, state in (("lo", "up"), ("eth0", "up"), ("eth1", "down"), ("wlan0", "up")):
        device = root / name
        device.mkdir(parents=True)
        (device / "operstate").write_text(state)
    (root / "wlan0" / "wireless").mkdir()
    (root / "notes").write_text("skip")
    monkeypatch.setattr(
        "robot_pc.link.interfaces._linux_ipv4",
        lambda name: {"eth0": "10.0.0.8", "wlan0": "192.168.0.2", "eth1": "10.0.0.9"}.get(name),
    )
    found = {item.name: item for item in _linux_interfaces(root)}
    assert set(found) == {"eth0", "eth1", "wlan0"}
    assert found["eth0"].kind == "ethernet" and found["eth0"].up and found["eth0"].ipv4 == "10.0.0.8"
    assert found["wlan0"].kind == "wifi" and found["wlan0"].up
    assert found["eth1"].up is False
    assert _linux_interfaces(tmp_path / "missing") == []


def test_link_process_returns_when_interrupted(monkeypatch):
    started = {}

    async def stop():
        started["yes"] = True
        raise KeyboardInterrupt

    monkeypatch.setattr("robot_pc.link.__main__.run_discovery", stop)
    from robot_pc.link.__main__ import main

    main()
    assert started["yes"] is True
