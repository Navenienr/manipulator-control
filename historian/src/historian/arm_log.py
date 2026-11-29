"""События манипулятора. Отход по сторожу пишется без работника, причина WATCHDOG."""

from messages.events import ArmEvent


class ArmLog:
    def __init__(self) -> None:
        self._events: dict[str, ArmEvent] = {}

    def accept(self, event: ArmEvent) -> None:
        self._events.setdefault(event.event_id, event)
