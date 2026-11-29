"""Журнал архива. Полиномы и кадры 50 Гц сюда не входят."""

from dataclasses import dataclass

from messages.workers import WorkerLevel


@dataclass(frozen=True, slots=True)
class ArmEvent:
    event_id: str
    kind: str
    at_ms: int
    shop_id: str
    cell_id: str
    manipulator_id: str
    correlation_id: str | None
    result: str


@dataclass(frozen=True, slots=True)
class WorkerEvent:
    event_id: str
    at_ms: int
    worker_id: str
    worker_name: str
    level: WorkerLevel
    scope_id: str
    action: str
    correlation_id: str | None
