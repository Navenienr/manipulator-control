"""Монотонная эпоха владельца сессии с ПК."""


class EpochClock:
    def __init__(self) -> None:
        self.value = 0

    def promote(self) -> int:
        self.value += 1
        return self.value
