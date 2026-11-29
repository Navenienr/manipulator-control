"""Выпуск lease, отзыв и правки работников."""

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class AuditRecord:
    record_id: str
    at_ms: int
    actor_id: str
    action: str
