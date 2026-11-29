"""Команды локального пульта процессу связи. В буфер звеньев они не попадают."""

from dataclasses import dataclass
from enum import Enum


class ConsoleCommandKind(str, Enum):
    MOVE_TO = "move_to"
    JOG_START = "jog_start"
    JOG_STOP = "jog_stop"
    ESTOP = "estop"
    RESET_FAULT = "reset_fault"


@dataclass(frozen=True, slots=True)
class ConsoleCommand:
    kind: ConsoleCommandKind
    device_id: str
    correlation_id: str
