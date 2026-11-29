from robot_pc.contracts.commands import ConsoleCommand, ConsoleCommandKind
from robot_pc.contracts.discovery import ControllerBeacon


def test_beacon_keeps_identity_separate_from_address():
    beacon = ControllerBeacon(
        device_id="arm-1",
        mac="02:00:00:00:00:01",
        ipv4="192.168.10.20",
        control_port=0,
    )
    assert beacon.device_id == "arm-1"
    assert beacon.control_port == 0


def test_console_command_names_the_arm():
    command = ConsoleCommand(
        kind=ConsoleCommandKind.ESTOP,
        device_id="arm-1",
        correlation_id="cmd-1",
    )
    assert command.device_id == "arm-1"
