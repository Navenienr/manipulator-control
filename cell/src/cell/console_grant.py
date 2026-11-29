"""Жетон пульта. Цель и jog принимает только OPERATOR этой руки."""

from dataclasses import dataclass

from messages.workers import WorkerLevel


@dataclass(frozen=True, slots=True)
class ConsoleGrant:
    manipulator_id: str
    worker_id: str
    level: WorkerLevel

    def can_command(self) -> bool:
        return self.level is WorkerLevel.OPERATOR
