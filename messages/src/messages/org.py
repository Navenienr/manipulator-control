"""Дерево предприятия. Звено в дерево допуска не входит."""

from dataclasses import dataclass
from enum import Enum


class OrgKind(str, Enum):
    ENTERPRISE = "enterprise"
    SHOP = "shop"
    CELL = "cell"
    MANIPULATOR = "manipulator"


@dataclass(frozen=True, slots=True)
class OrgNode:
    node_id: str
    kind: OrgKind
    parent_id: str | None
    name: str
