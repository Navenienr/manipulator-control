"""Сессия участка с ПК руки. Команды старой эпохи ПК отклоняет."""

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class SessionEpoch:
    cell_id: str
    manipulator_id: str
    epoch: int
    holder: str
