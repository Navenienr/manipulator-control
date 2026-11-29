"""Публичные ключи участков. ПК робота к голове за разрешением не ходит."""

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class EnrolledCell:
    cell_id: str
    public_key: str
