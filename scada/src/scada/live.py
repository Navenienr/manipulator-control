"""Последние снимки. Узел серый, если снимок старше 3 секунд."""

from messages.snapshot import CellSnapshot

STALE_AFTER_MS = 3_000


class LiveBoard:
    def __init__(self) -> None:
        self._cells: dict[str, CellSnapshot] = {}

    def observe(self, snapshot: CellSnapshot) -> None:
        self._cells[snapshot.cell_id] = snapshot

    def is_stale(self, cell_id: str, now_ms: int) -> bool:
        snapshot = self._cells.get(cell_id)
        if snapshot is None:
            return True
        return now_ms - snapshot.observed_at_ms > STALE_AFTER_MS
