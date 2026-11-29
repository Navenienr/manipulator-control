"""Живой снимок участка для мнемосхемы. Архив для этого экрана не читается."""

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class JointSnapshot:
    joint_id: str
    mode: str
    buffer_depth: int


@dataclass(frozen=True, slots=True)
class ManipulatorSnapshot:
    manipulator_id: str
    supervisor_mode: str
    alarm: str | None
    operator_id: str | None
    epoch: int
    joints: tuple[JointSnapshot, ...]


@dataclass(frozen=True, slots=True)
class CellSnapshot:
    cell_id: str
    observed_at_ms: int
    manipulators: tuple[ManipulatorSnapshot, ...]
