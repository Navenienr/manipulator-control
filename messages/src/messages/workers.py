"""Уровень работника на момент действия. Позднее повышение историю не переписывает."""

from enum import Enum


class WorkerLevel(str, Enum):
    ENTERPRISE_ADMIN = "enterprise_admin"
    SHOP_MANAGER = "shop_manager"
    CELL_FOREMAN = "cell_foreman"
    OPERATOR = "operator"
    TECHNICIAN = "technician"
    VIEWER = "viewer"
