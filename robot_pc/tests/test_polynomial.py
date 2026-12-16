from robot_pc.link.polynomial import position, rest_coefficients, velocity, within_limits


def test_rest_polynomial_is_still_at_both_ends():
    coefficients = rest_coefficients(10, 40, 1_000_000)
    assert position(coefficients, 0) == 10
    assert position(coefficients, 1_000_000) == 40
    assert velocity(coefficients, 0) == 0
    assert velocity(coefficients, 1_000_000) == 0


def test_middle_stays_between_the_ends():
    coefficients = rest_coefficients(-5, 15, 500_000)
    middle = position(coefficients, 250_000)
    assert -5 < middle < 15


def test_short_span_breaks_the_speed_limit():
    coefficients = rest_coefficients(0, 100, 100_000)
    assert within_limits(coefficients, 100_000, max_deg_s=10, max_deg_s2=10_000) is False
