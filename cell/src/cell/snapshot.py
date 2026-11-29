"""Снимок 1–2 Гц в SCADA. Поиск ESP32 участок не выполняет."""

from messages.snapshot import CellSnapshot


class SnapshotPublisher:
    def __init__(self) -> None:
        self.last: CellSnapshot | None = None

    def publish(self, snapshot: CellSnapshot) -> None:
        self.last = snapshot
