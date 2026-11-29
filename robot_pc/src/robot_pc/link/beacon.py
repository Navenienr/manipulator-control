"""Разбор UDP-маяка контроллера. Слушатель сети живёт в listener.py."""


def parse_beacon(payload: bytes):
    """Вернёт ControllerBeacon, когда формат пакета будет зафиксирован."""
    raise NotImplementedError(payload)
