"""Разрешение участку работать до указанного времени."""

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class LicenseLease:
    cell_id: str
    manipulator_limit: int
    not_before_ms: int
    expires_at_ms: int
