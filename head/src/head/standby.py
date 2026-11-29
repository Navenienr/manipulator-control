"""Резерв головы. Свою подпись он включает только после явного повышения, когда прежняя голова выключена."""

from head.lease.issuer import LeaseIssuer


def standby_issuer() -> LeaseIssuer:
    return LeaseIssuer(signing_enabled=False)
