"""Последний готовый кадр для пульта. Захват камеры этот модуль не делает."""

from dataclasses import dataclass


@dataclass(slots=True)
class LatestFrame:
    captured_ms: int
    payload: bytes
    content_type: str
