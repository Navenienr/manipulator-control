"""Цель от зрения планировщику. Кадр и сырой вывод модели здесь не передаются."""

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class VisionTarget:
    kind: str
    confidence: float
    frame_ms: int
