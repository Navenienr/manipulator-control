"""Приём очереди участка. Повтор того же event_id новую запись не создаёт."""

from messages.events import ArmEvent, WorkerEvent

from historian.arm_log import ArmLog
from historian.worker_log import WorkerLog


class Ingest:
    def __init__(self, arms: ArmLog, workers: WorkerLog) -> None:
        self._arms = arms
        self._workers = workers

    def arm(self, event: ArmEvent) -> None:
        self._arms.accept(event)

    def worker(self, event: WorkerEvent) -> None:
        self._workers.accept(event)
