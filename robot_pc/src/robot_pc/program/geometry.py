"""Учебная 6R со сферическим запястьем. Длины живут только здесь."""

import math

# d, a, alpha. Миллиметры и радианы. Суставной угол приходит отдельно.
DH = (
    (100.0, 0.0, math.radians(90)),
    (0.0, 200.0, 0.0),
    (0.0, 200.0, 0.0),
    (0.0, 0.0, math.radians(90)),
    (0.0, 0.0, math.radians(-90)),
    (40.0, 0.0, 0.0),
)

_LIMITS = (
    (-170.0, 170.0),
    (-170.0, 170.0),
    (-140.0, 140.0),
    (-170.0, 170.0),
    (-120.0, 120.0),
    (-170.0, 170.0),
)
LINE_STEP_MM = 10.0
_SINGULAR = 1e-6


class GeometryError(ValueError):
    def __init__(self, code: str):
        self.code = code
        super().__init__(code)


def tcp_mm(deg: list[float] | tuple[float, ...]) -> tuple[float, float, float]:
    return _position(_frames(deg)[-1])


def links_mm(deg: list[float] | tuple[float, ...]) -> list[tuple[float, float, float]]:
    frames = _frames(deg)
    return [(0.0, 0.0, 0.0), *(_position(frame) for frame in frames)]


def line_waypoints(
    start: list[float] | tuple[float, ...],
    end: list[float] | tuple[float, ...],
) -> tuple[tuple[tuple[float, ...], ...], float]:
    """Образцы прямой: положение по отрезку, ориентация равномерно, шаг 10 мм."""
    start_t = _frames(start)[-1]
    end_t = _frames(end)[-1]
    length = _span(_position(start_t), _position(end_t))
    if length <= _SINGULAR:
        return (tuple(_degrees(start)), tuple(_degrees(end))), 0.0
    samples = [0.0]
    cursor = LINE_STEP_MM
    while cursor < length - 1e-6:
        samples.append(cursor)
        cursor += LINE_STEP_MM
    samples.append(length)
    start_r = _rotation(start_t)
    end_r = _rotation(end_t)
    waypoints = [tuple(_degrees(start))]
    reference = list(start)
    for distance in samples[1:-1]:
        fraction = distance / length
        target = _pose(_lerp(_position(start_t), _position(end_t), fraction), _slerp(start_r, end_r, fraction))
        solved = inverse(target, reference)
        waypoints.append(tuple(solved))
        reference = solved
    waypoints.append(tuple(_degrees(end)))
    return tuple(waypoints), length


def follow(target_deg: list[float] | tuple[float, ...], reference: list[float] | tuple[float, ...]) -> list[float]:
    """Та же ветвь обратной кинематики, что и у опорных углов."""
    return inverse(_frames(target_deg)[-1], reference)


def piece_spans(length: float, pieces: int) -> tuple[float, ...]:
    if pieces <= 0:
        return ()
    spans: list[float] = []
    left = length
    for index in range(pieces):
        if index == pieces - 1:
            spans.append(max(0.0, left))
        else:
            step = min(LINE_STEP_MM, left)
            spans.append(step)
            left -= step
    return tuple(spans)


def inverse(target: tuple, reference: list[float] | tuple[float, ...]) -> list[float]:
    solutions = _solutions(target)
    ranked = sorted(solutions, key=lambda angles: _joint_gap(angles, reference))
    return ranked[0]


def _solutions(target: tuple) -> list[list[float]]:
    rotation = _rotation(target)
    position = _position(target)
    approach = (rotation[0][2], rotation[1][2], rotation[2][2])
    wrist = tuple(position[i] - DH[5][0] * approach[i] for i in range(3))
    shoulder = (0.0, 0.0, DH[0][0])
    radial = math.hypot(wrist[0], wrist[1])
    height = wrist[2] - shoulder[2]
    reach = math.hypot(radial, height)
    upper, fore = DH[1][1], DH[2][1]
    cosine = (reach * reach - upper * upper - fore * fore) / (2 * upper * fore)
    if cosine > 1 + 1e-8 or cosine < -1 - 1e-8:
        raise GeometryError("unreachable")
    if radial <= _SINGULAR:
        raise GeometryError("singular")
    cosine = min(1.0, max(-1.0, cosine))
    sine = math.sqrt(max(0.0, 1 - cosine * cosine))
    if sine <= _SINGULAR:
        raise GeometryError("singular")
    base = math.atan2(wrist[1], wrist[0])
    found: list[list[float]] = []
    singular = False
    for elbow in (sine, -sine):
        q3 = math.atan2(elbow, cosine)
        q2 = math.atan2(height, radial) - math.atan2(fore * elbow, upper + fore * cosine)
        arm = _rotation(_partial((base, q2, q3)))
        relative = _mul3(_transpose(arm), rotation)
        try:
            wrists = _wrist(relative)
        except GeometryError:
            singular = True
            continue
        for q4, q5, q6 in wrists:
            angles = [_deg(base), _deg(q2), _deg(q3), _deg(q4), _deg(q5), _deg(q6)]
            if _inside(angles):
                found.append(angles)
    if found:
        return found
    if singular:
        raise GeometryError("singular")
    raise GeometryError("unreachable")


def _wrist(rotation: tuple) -> list[tuple[float, float, float]]:
    sine = math.hypot(rotation[0][2], rotation[1][2])
    cosine = rotation[2][2]
    if sine <= _SINGULAR:
        raise GeometryError("singular")
    q5 = math.atan2(sine, cosine)
    q4 = math.atan2(-rotation[1][2], -rotation[0][2])
    q6 = math.atan2(-rotation[2][1], rotation[2][0])
    return [(q4, q5, q6), (_flip(q4), -q5, _flip(q6))]


def _partial(angles: tuple[float, float, float]):
    transform = _identity()
    for index, angle in enumerate(angles):
        transform = _mul(transform, _dh(angle, *DH[index]))
    return transform


def _frames(deg: list[float] | tuple[float, ...]):
    transform = _identity()
    frames = []
    for index, angle in enumerate(deg):
        transform = _mul(transform, _dh(math.radians(float(angle)), *DH[index]))
        frames.append(transform)
    return frames


def _dh(theta: float, d: float, a: float, alpha: float):
    ct, st = math.cos(theta), math.sin(theta)
    ca, sa = math.cos(alpha), math.sin(alpha)
    return (
        (ct, -st * ca, st * sa, a * ct),
        (st, ct * ca, -ct * sa, a * st),
        (0.0, sa, ca, d),
        (0.0, 0.0, 0.0, 1.0),
    )


def _identity():
    return ((1.0, 0.0, 0.0, 0.0), (0.0, 1.0, 0.0, 0.0), (0.0, 0.0, 1.0, 0.0), (0.0, 0.0, 0.0, 1.0))


def _mul(left, right):
    return tuple(
        tuple(sum(left[row][k] * right[k][col] for k in range(4)) for col in range(4))
        for row in range(4)
    )


def _mul3(left, right):
    return tuple(
        tuple(sum(left[row][k] * right[k][col] for k in range(3)) for col in range(3))
        for row in range(3)
    )


def _transpose(rotation):
    return tuple(tuple(rotation[row][col] for row in range(3)) for col in range(3))


def _rotation(transform):
    return tuple(tuple(transform[row][col] for col in range(3)) for row in range(3))


def _position(transform) -> tuple[float, float, float]:
    return (transform[0][3], transform[1][3], transform[2][3])


def _pose(position, rotation):
    return (
        (rotation[0][0], rotation[0][1], rotation[0][2], position[0]),
        (rotation[1][0], rotation[1][1], rotation[1][2], position[1]),
        (rotation[2][0], rotation[2][1], rotation[2][2], position[2]),
        (0.0, 0.0, 0.0, 1.0),
    )


def _lerp(start, end, fraction: float):
    return tuple(start[i] + (end[i] - start[i]) * fraction for i in range(3))


def _slerp(start, end, fraction: float):
    if fraction <= 0:
        return start
    if fraction >= 1:
        return end
    relative = _mul3(_transpose(start), end)
    axis, angle = _rotvec(relative)
    return _mul3(start, _axis_angle(axis, angle * fraction))


def _rotvec(rotation):
    cosine = max(-1.0, min(1.0, (rotation[0][0] + rotation[1][1] + rotation[2][2] - 1) / 2))
    angle = math.acos(cosine)
    if angle < 1e-10:
        return (1.0, 0.0, 0.0), 0.0
    if math.pi - angle < 1e-5:
        axis = (
            math.sqrt(max(0.0, (rotation[0][0] + 1) / 2)),
            math.sqrt(max(0.0, (rotation[1][1] + 1) / 2)),
            math.sqrt(max(0.0, (rotation[2][2] + 1) / 2)),
        )
        return _unit(axis), angle
    scale = 2 * math.sin(angle)
    axis = (
        (rotation[2][1] - rotation[1][2]) / scale,
        (rotation[0][2] - rotation[2][0]) / scale,
        (rotation[1][0] - rotation[0][1]) / scale,
    )
    return _unit(axis), angle


def _axis_angle(axis, angle: float):
    x, y, z = axis
    c, s = math.cos(angle), math.sin(angle)
    v = 1 - c
    return (
        (c + x * x * v, x * y * v - z * s, x * z * v + y * s),
        (y * x * v + z * s, c + y * y * v, y * z * v - x * s),
        (z * x * v - y * s, z * y * v + x * s, c + z * z * v),
    )


def _unit(axis):
    norm = math.sqrt(sum(item * item for item in axis)) or 1.0
    return tuple(item / norm for item in axis)


def _span(position, other) -> float:
    return math.dist(position, other)


def _deg(radians: float) -> float:
    return math.degrees(radians)


def _degrees(values) -> list[float]:
    return [float(value) for value in values]


def _flip(radians: float) -> float:
    return math.atan2(math.sin(radians + math.pi), math.cos(radians + math.pi))


def _inside(angles: list[float]) -> bool:
    return all(low <= angle <= high for angle, (low, high) in zip(angles, _LIMITS))


def _joint_gap(angles: list[float], reference) -> float:
    return sum((angle - float(previous)) ** 2 for angle, previous in zip(angles, reference))
