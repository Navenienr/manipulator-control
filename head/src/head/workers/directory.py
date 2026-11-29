"""Каталог работников. В архив уходит копия имени и уровня на момент действия."""

from messages.workers import WorkerLevel


class WorkerDirectory:
    def levels(self) -> list[WorkerLevel]:
        return list(WorkerLevel)
