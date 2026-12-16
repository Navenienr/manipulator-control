"""Полином пятой степени на отрезке времени. Концы с нулевой скоростью и ускорением."""

from __future__ import annotations

US = 1_000_000


def rest_coefficients(start: float, end: float, duration_us: int) -> tuple[float, float, float, float, float, float]:
    if duration_us <= 0:
        raise ValueError("duration")
    duration_s = duration_us / US
    delta = end - start
    return (
        start,
        0.0,
        0.0,
        10 * delta / duration_s**3,
        -15 * delta / duration_s**4,
        6 * delta / duration_s**5,
    )


def position(coefficients: tuple[float, ...], elapsed_us: int) -> float:
    tau = max(0, elapsed_us) / US
    total = 0.0
    power = 1.0
    for coefficient in coefficients:
        total += coefficient * power
        power *= tau
    return total


def velocity(coefficients: tuple[float, ...], elapsed_us: int) -> float:
    tau = max(0, elapsed_us) / US
    return (
        coefficients[1]
        + 2 * coefficients[2] * tau
        + 3 * coefficients[3] * tau**2
        + 4 * coefficients[4] * tau**3
        + 5 * coefficients[5] * tau**4
    )


def acceleration(coefficients: tuple[float, ...], elapsed_us: int) -> float:
    tau = max(0, elapsed_us) / US
    return (
        2 * coefficients[2]
        + 6 * coefficients[3] * tau
        + 12 * coefficients[4] * tau**2
        + 20 * coefficients[5] * tau**3
    )


def within_limits(
    coefficients: tuple[float, ...],
    duration_us: int,
    max_deg_s: float,
    max_deg_s2: float,
) -> bool:
    steps = 32
    for index in range(steps + 1):
        elapsed = duration_us * index // steps
        if abs(velocity(coefficients, elapsed)) > max_deg_s + 1e-6:
            return False
        if abs(acceleration(coefficients, elapsed)) > max_deg_s2 + 1e-6:
            return False
    return True


def minimum_duration_us(start: float, end: float, max_deg_s: float, max_deg_s2: float) -> int:
    if max_deg_s <= 0 or max_deg_s2 <= 0:
        raise ValueError("limits")
    span = abs(end - start)
    if span == 0:
        return 1_000
    low = 1_000
    high = 1_000
    while True:
        coefficients = rest_coefficients(start, end, high)
        if within_limits(coefficients, high, max_deg_s, max_deg_s2):
            break
        high *= 2
        if high > 60 * US:
            raise ValueError("duration")
    while low + 100 < high:
        mid = (low + high) // 2
        coefficients = rest_coefficients(start, end, mid)
        if within_limits(coefficients, mid, max_deg_s, max_deg_s2):
            high = mid
        else:
            low = mid
    return high
