"""Модель одного звена: кольцо из 8 полиномов и один слот общего отхода."""

from __future__ import annotations

from dataclasses import dataclass

from robot_pc.link.polynomial import position

RING_CAPACITY = 8
WATCHDOG_US = 150_000
RETREAT_MARGIN_US = 20_000


@dataclass
class Piece:
    seq: int
    t0_us: int
    t1_us: int
    coefficients: tuple[float, float, float, float, float, float]


@dataclass
class Retreat:
    generation: int
    t_h_us: int
    t_end_us: int
    coefficients: tuple[float, float, float, float, float, float]


class JointModel:
    def __init__(self, angle: float) -> None:
        self.angle = float(angle)
        self.ring: list[Piece] = []
        self.retreat: Retreat | None = None
        self.state = "Idle"
        self._seen: set[int] = set()
        self._heartbeat_us: int | None = None
        self._pending: int | None = None
        self._latched = float(angle)

    def arm_retreat(self, retreat: Retreat, now_us: int) -> bool:
        if self.state in ("Stopping", "Fault", "Retreating", "HoldingSafe"):
            return False
        if retreat.t_h_us < now_us + RETREAT_MARGIN_US:
            return False
        if retreat.t_end_us <= retreat.t_h_us:
            return False
        self.retreat = retreat
        if self.state == "Idle":
            self.state = "Armed"
        return True

    def push_piece(self, piece: Piece) -> bool:
        if piece.seq in self._seen:
            return True
        if self.retreat is None or self._pending is not None:
            return False
        if self.state in ("Stopping", "Fault", "Retreating", "HoldingSafe", "Holding"):
            return False
        if len(self.ring) >= RING_CAPACITY:
            return False
        self.ring.append(piece)
        self._seen.add(piece.seq)
        if self.state == "Armed":
            self.state = "Executing"
        return True

    def heartbeat(self, now_us: int) -> None:
        self._heartbeat_us = now_us

    def request_retreat(self, generation: int) -> None:
        if self.retreat is None or self.retreat.generation != generation:
            return
        if self.state in ("Fault", "HoldingSafe", "Retreating"):
            return
        self._pending = generation

    def estop(self, now_us: int) -> None:
        self._follow(now_us)
        self._latched = self.angle
        self.ring.clear()
        self.retreat = None
        self._pending = None
        self.state = "Fault"

    def hold(self, now_us: int) -> None:
        self._follow(now_us)
        self._latched = self.angle
        self.ring.clear()
        self._pending = None
        self.state = "Holding"

    def tick(self, now_us: int) -> str | None:
        event = None
        silent = self._heartbeat_us is not None and now_us - self._heartbeat_us > WATCHDOG_US
        if silent and self._pending is None and self.state not in ("Fault", "HoldingSafe", "Retreating", "Holding"):
            if self.retreat is None:
                self._latched = self.angle
                self.ring.clear()
                self.state = "Holding"
                event = "hold"
            else:
                self._pending = self.retreat.generation
                event = "watchdog"
        if self._pending is not None and self.retreat is not None and now_us >= self.retreat.t_h_us:
            if self.state != "Retreating":
                self.ring.clear()
                self.state = "Retreating"
                event = "retreat"
        self._follow(now_us)
        return event

    def _follow(self, now_us: int) -> None:
        if self.state == "Retreating" and self.retreat is not None:
            retreat = self.retreat
            if now_us >= retreat.t_end_us:
                self.angle = position(retreat.coefficients, retreat.t_end_us - retreat.t_h_us)
                self._latched = self.angle
                self.state = "HoldingSafe"
                return
            elapsed = now_us - retreat.t_h_us
            if elapsed < 0:
                return
            self.angle = position(retreat.coefficients, elapsed)
            return
        if self.state == "Executing":
            piece = self._piece_at(now_us)
            if piece is None:
                return
            elapsed = min(max(0, now_us - piece.t0_us), piece.t1_us - piece.t0_us)
            self.angle = position(piece.coefficients, elapsed)
            if now_us >= piece.t1_us:
                self.ring = [item for item in self.ring if item.t1_us > now_us]
                if not self.ring and self._pending is None:
                    self.state = "Armed" if self.retreat is not None else "Idle"
            return
        if self.state in ("Fault", "Holding", "HoldingSafe"):
            self.angle = self._latched

    def _piece_at(self, now_us: int) -> Piece | None:
        current = None
        for piece in self.ring:
            if piece.t0_us <= now_us:
                current = piece
        if current is not None:
            return current
        return self.ring[0] if self.ring else None
