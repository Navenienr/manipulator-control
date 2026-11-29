"""Тренд 1 Гц для графика руки и отчёта смены."""

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class TrendSample:
    at_ms: int
    manipulator_id: str
    joint_positions: tuple[float, ...]
    mode: str
