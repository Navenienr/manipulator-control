"""Локальная очередь в архив. Событие сдано только после подтверждения."""

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class OutboxItem:
    event_id: str
    payload_kind: str
    acknowledged: bool


class Outbox:
    def __init__(self) -> None:
        self._items: dict[str, OutboxItem] = {}

    def enqueue(self, event_id: str, payload_kind: str) -> None:
        self._items.setdefault(event_id, OutboxItem(event_id, payload_kind, acknowledged=False))

    def acknowledge(self, event_id: str) -> None:
        current = self._items[event_id]
        self._items[event_id] = OutboxItem(current.event_id, current.payload_kind, acknowledged=True)
