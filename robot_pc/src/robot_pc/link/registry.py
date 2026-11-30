"""Список найденных ESP32. Привязка device_id к руке делается явно, не по первому маяку."""

from robot_pc.contracts.discovery import ControllerBeacon, ControllerPresence

OFFLINE_AFTER_MS = 3_000


class ControllerRegistry:
    def __init__(self) -> None:
        self._devices: dict[str, ControllerPresence] = {}

    def observe(
        self,
        beacon: ControllerBeacon,
        *,
        seen_ms: int,
        medium: str,
        interface: str,
        source_ip: str,
    ) -> None:
        current = self._devices.get(beacon.device_id)
        if _keep_ethernet(current, medium, seen_ms):
            return
        reachable = ControllerBeacon(
            device_id=beacon.device_id,
            mac=beacon.mac,
            ipv4=source_ip or beacon.ipv4,
            control_port=beacon.control_port,
        )
        self._devices[beacon.device_id] = ControllerPresence(
            beacon=reachable,
            last_seen_ms=seen_ms,
            online=True,
            medium=medium,
            interface=interface,
        )

    def expire(self, now_ms: int) -> None:
        for device_id, presence in list(self._devices.items()):
            online = now_ms - presence.last_seen_ms < OFFLINE_AFTER_MS
            if online == presence.online:
                continue
            self._devices[device_id] = ControllerPresence(
                beacon=presence.beacon,
                last_seen_ms=presence.last_seen_ms,
                online=online,
                medium=presence.medium,
                interface=presence.interface,
            )

    def online_medium(self, now_ms: int) -> str | None:
        self.expire(now_ms)
        online = [item for item in self._devices.values() if item.online]
        if any(item.medium == "ethernet" for item in online):
            return "ethernet"
        if online:
            return "wifi"
        return None

    def snapshot(self, now_ms: int) -> list[ControllerPresence]:
        self.expire(now_ms)
        return list(self._devices.values())


def _keep_ethernet(current: ControllerPresence | None, medium: str, seen_ms: int) -> bool:
    if current is None or current.medium != "ethernet" or medium == "ethernet":
        return False
    return seen_ms - current.last_seen_ms < OFFLINE_AFTER_MS
