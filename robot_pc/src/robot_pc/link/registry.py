"""Список найденных ESP32. Привязка device_id к руке делается явно, не по первому маяку."""

from robot_pc.contracts.discovery import ControllerPresence


class ControllerRegistry:
    def __init__(self) -> None:
        self._devices: dict[str, ControllerPresence] = {}

    def snapshot(self) -> list[ControllerPresence]:
        return list(self._devices.values())
