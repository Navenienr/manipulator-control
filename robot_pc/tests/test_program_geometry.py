import math

import pytest

from robot_pc.program.geometry import GeometryError, follow, line_waypoints, tcp_mm


def _gap(point, start, end) -> float:
    span = [end[i] - start[i] for i in range(3)]
    length = sum(item * item for item in span) or 1
    fraction = sum((point[i] - start[i]) * span[i] for i in range(3)) / length
    fraction = min(1.0, max(0.0, fraction))
    projection = [start[i] + fraction * span[i] for i in range(3)]
    return math.dist(point, projection)


def test_five_line_samples_stay_on_the_segment():
    start = [0, -45, 60, 0, 45, 0]
    end = [40, -20, 70, -15, 55, 25]
    waypoints, length = line_waypoints(start, end)
    assert length > 40
    assert len(waypoints) >= 5
    origin, goal = tcp_mm(start), tcp_mm(end)
    for angles in waypoints:
        assert _gap(tcp_mm(angles), origin, goal) <= 1


def test_inverse_keeps_a_continuous_branch():
    reference = [10, -30, 40, 15, 50, -20]
    target = [value + (1 if index % 2 == 0 else -1) for index, value in enumerate(reference)]
    solved = follow(target, reference)
    assert max(abs(left - right) for left, right in zip(solved, target)) < 1


def test_straight_elbow_is_singular():
    with pytest.raises(GeometryError) as caught:
        follow([0, -45, 60, 0, 0, 0], [0, -45, 60, 0, 45, 0])
    assert caught.value.code == "singular"
