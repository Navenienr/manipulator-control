import asyncio
import socket

from robot_pc.contracts.discovery import ControllerBeacon
from robot_pc.link.beacon import PACKET_SIZE, encode_beacon, parse_beacon
from robot_pc.link.interfaces import NetInterface, kind_of_hardware_port, parse_hardware_ports, select_media
from robot_pc.link.listener import listen, monotonic_ms
from robot_pc.link.registry import ControllerRegistry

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
