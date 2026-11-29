"""Последнее разрешение участка. Новые цели после expires_at_ms не принимаются."""

from messages.lease import LicenseLease


class LeaseCache:
    def __init__(self) -> None:
        self.lease: LicenseLease | None = None

    def allows_new_goal(self, now_ms: int) -> bool:
        if self.lease is None:
            return False
        return self.lease.not_before_ms <= now_ms < self.lease.expires_at_ms
