"""Стоп участка или цеха по уже существующей цепи: SCADA, участок, ПК, звенья."""

from dataclasses import dataclass
from enum import Enum


class EstopScope(str, Enum):
    CELL = "cell"
    SHOP = "shop"


@dataclass(frozen=True, slots=True)
class EstopOrder:
    scope: EstopScope
    target_id: str
    correlation_id: str
