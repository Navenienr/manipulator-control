"""Маяк контроллера руки и запись в списке найденных устройств."""

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class ControllerBeacon:
    """Пакет, который ESP32 шлёт раз в секунду по UDP."""

    device_id: str
    mac: str
    ipv4: str
    control_port: int


@dataclass(frozen=True, slots=True)
class ControllerPresence:
    """Как ПК помнит плату между маяками."""

    beacon: ControllerBeacon
    last_seen_ms: int
    online: bool
    medium: str
    interface: str
