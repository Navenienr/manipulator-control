"""Супервизор модели: общий отход до рабочего куска, обрыв по номеру звена, jog."""

from __future__ import annotations

from robot_pc.link.joint_model import JointModel, Piece, Retreat
from robot_pc.link.polynomial import minimum_duration_us, position, rest_coefficients

HORIZON_US = 150_000
LEAD_US = 300_000
JOG_HORIZON_US = 80_000
JOG_SILENCE_US = 300_000


class Supervisor:
    def __init__(
        self,
        start: list[float],
        safe: list[float],
        max_deg_s: float,
        max_deg_s2: float,
    ) -> None:
        if len(start) != len(safe) or not start:
            raise ValueError("arm")
        self.joints = [JointModel(angle) for angle in start]
        self.safe = [float(angle) for angle in safe]
        self.max_deg_s = max_deg_s
        self.max_deg_s2 = max_deg_s2
        self.generation = 0
        self._seq = 1
        self._dropped: set[int] = set()
        self._goal = [float(angle) for angle in start]
        self._moving = False
        self._jog_until: int | None = None

    def drop(self, index: int) -> None:
        self._dropped.add(index)

    def service(self, now_us: int, goal: list[float] | None = None) -> None:
        if goal is not None:
            self._goal = [float(angle) for angle in goal]
            self._moving = True
            self._jog_until = None
        self._beat(now_us)
        events = [joint.tick(now_us) for joint in self.joints]
        if "watchdog" in events or "retreat" in events:
            self._moving = False
            self._jog_until = None
            generation = next(joint.retreat.generation for joint in self.joints if joint.retreat is not None)
            for joint in self.joints:
                joint.request_retreat(generation)
            for joint in self.joints:
                joint.tick(now_us)
            return
        if self._jog_until is not None and now_us > self._jog_until:
            self.release_jog(now_us)
            return
        if self._moving or self._jog_until is not None:
            self._plan(now_us, self._goal, JOG_HORIZON_US if self._jog_until is not None else HORIZON_US)

    def estop(self, now_us: int) -> None:
        self._moving = False
        self._jog_until = None
        for joint in self.joints:
            joint.estop(now_us)

    def jog(self, now_us: int, step: list[float]) -> None:
        self._jog_until = now_us + JOG_SILENCE_US
        self._moving = False
        self._goal = [joint.angle + delta for joint, delta in zip(self.joints, step, strict=True)]
        self._plan(now_us, self._goal, JOG_HORIZON_US)

    def release_jog(self, now_us: int) -> None:
        self._jog_until = None
        for joint in self.joints:
            if joint.state in ("Executing", "Armed"):
                joint.hold(now_us)

    def _beat(self, now_us: int) -> None:
        for index, joint in enumerate(self.joints):
            if index not in self._dropped:
                joint.heartbeat(now_us)

    def _plan(self, now_us: int, goal: list[float], horizon_us: int) -> None:
        if any(joint.ring for joint in self.joints):
            horizon_end = max(joint.ring[-1].t1_us for joint in self.joints if joint.ring)
            if horizon_end >= now_us + LEAD_US:
                self._refresh_retreat(now_us, horizon_end)
                return
        t0 = now_us
        if any(joint.ring for joint in self.joints):
            t0 = max(joint.ring[-1].t1_us for joint in self.joints if joint.ring)
        t_h = t0 + horizon_us
        if t_h < now_us + 20_000:
            return
        ends = [
            _approach(joint.angle if not joint.ring else _end_angle(joint.ring[-1]), target, horizon_us, self.max_deg_s, self.max_deg_s2)
            for joint, target in zip(self.joints, goal, strict=True)
        ]
        duration = max(
            minimum_duration_us(end, safe, self.max_deg_s, self.max_deg_s2)
            for end, safe in zip(ends, self.safe, strict=True)
        )
        self.generation += 1
        retreats = [
            Retreat(self.generation, t_h, t_h + duration, rest_coefficients(end, safe, duration))
            for end, safe in zip(ends, self.safe, strict=True)
        ]
        if not all(joint.arm_retreat(retreat, now_us) for joint, retreat in zip(self.joints, retreats, strict=True)):
            self.generation -= 1
            return
        for joint, end in zip(self.joints, ends, strict=True):
            start = joint.angle if not joint.ring else _end_angle(joint.ring[-1])
            piece = Piece(self._seq, t0, t_h, rest_coefficients(start, end, t_h - t0))
            self._seq += 1
            joint.push_piece(piece)

    def _refresh_retreat(self, now_us: int, t_h: int) -> None:
        if t_h < now_us + 20_000:
            return
        ends = [_end_angle(joint.ring[-1]) if joint.ring else joint.angle for joint in self.joints]
        duration = max(
            minimum_duration_us(end, safe, self.max_deg_s, self.max_deg_s2)
            for end, safe in zip(ends, self.safe, strict=True)
        )
        self.generation += 1
        retreats = [
            Retreat(self.generation, t_h, t_h + duration, rest_coefficients(end, safe, duration))
            for end, safe in zip(ends, self.safe, strict=True)
        ]
        if not all(joint.arm_retreat(retreat, now_us) for joint, retreat in zip(self.joints, retreats, strict=True)):
            self.generation -= 1


def _end_angle(piece: Piece) -> float:
    return position(piece.coefficients, piece.t1_us - piece.t0_us)


def _approach(start: float, goal: float, duration_us: int, max_deg_s: float, max_deg_s2: float) -> float:
    if abs(goal - start) < 1e-9:
        return goal
    if minimum_duration_us(start, goal, max_deg_s, max_deg_s2) <= duration_us:
        return goal
    low = start
    high = goal
    best = start
    for _ in range(24):
        mid = (low + high) / 2
        duration = minimum_duration_us(start, mid, max_deg_s, max_deg_s2)
        if duration <= duration_us:
            best = mid
            low = mid
        else:
            high = mid
    return best
