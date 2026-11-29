"""Хранение и чтение дерева. SCADA дерево не придумывает, а получает его отсюда."""

from messages.org import OrgNode


class OrgTree:
    def __init__(self) -> None:
        self._nodes: dict[str, OrgNode] = {}

    def nodes(self) -> list[OrgNode]:
        return list(self._nodes.values())
