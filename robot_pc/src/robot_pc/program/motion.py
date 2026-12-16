"""Длительность участка и полином пятой степени. В буфер звена кадры не пишутся."""

def blend(u: float) -> float:
    """s(u) = 10u³ − 15u⁴ + 6u⁵. На концах 0 и 1."""
    return 10 * u**3 - 15 * u**4 + 6 * u**5


def blend_velocity(u: float) -> float:
    return 30 * u**2 - 60 * u**3 + 30 * u**4


def blend_acceleration(u: float) -> float:
    return 60 * u - 180 * u**2 + 120 * u**3


def joints_duration(start: list[float] | tuple[float, ...], end: list[float] | tuple[float, ...], speed_deg_s: float) -> float:
    span = max(abs(b - a) for a, b in zip(start, end))
    if span == 0:
        return 0.0
    return span / speed_deg_s


def joints_sample(start: list[float] | tuple[float, ...], end: list[float] | tuple[float, ...], u: float) -> list[float]:
    bounded = min(1.0, max(0.0, u))
    weight = blend(bounded)
    return [a + (b - a) * weight for a, b in zip(start, end)]
