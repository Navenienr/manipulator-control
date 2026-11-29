"""Канал к ПК манипулятора. В буфер звеньев участок не пишет."""

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class PcSession:
    manipulator_id: str
    epoch: int
    device_id: str
