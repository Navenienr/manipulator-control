"""Подпись новых разрешений. На резервной голове signing_enabled остаётся выключенным."""

from messages.lease import LicenseLease


class LeaseIssuer:
    def __init__(self, signing_enabled: bool) -> None:
        self.signing_enabled = signing_enabled

    def issue(self, cell_id: str, manipulator_limit: int, not_before_ms: int, expires_at_ms: int) -> LicenseLease:
        if not self.signing_enabled:
            raise PermissionError("standby head does not sign leases")
        return LicenseLease(cell_id, manipulator_limit, not_before_ms, expires_at_ms)
