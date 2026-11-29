"""Пассивный резерв участка. Команды на ПК он шлёт только после promote эпохи."""

from enum import Enum


class CellRole(str, Enum):
    ACTIVE = "active"
    PASSIVE = "passive"
