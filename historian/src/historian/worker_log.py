"""События работников. Связь с движением — общий correlation_id."""

from messages.events import WorkerEvent


class WorkerLog:
    def __init__(self) -> None:
        self._events: dict[str, WorkerEvent] = {}

    def accept(self, event: WorkerEvent) -> None:
        self._events.setdefault(event.event_id, event)
