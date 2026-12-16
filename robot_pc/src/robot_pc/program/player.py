"""Один проигрыватель на процесс пульта. Время передаёт маршрут."""

import json
import time
from dataclasses import dataclass

from robot_pc.program.document import Document, DocumentError, dump, parse
from robot_pc.program.geometry import (
    GeometryError,
    line_waypoints,
    links_mm,
    piece_spans,
    tcp_mm,
)
from robot_pc.program.motion import joints_duration, joints_sample
from robot_pc.program.store import ProgramStore


@dataclass
class Segment:
    via: str
    q_start: tuple[float, ...]
    q_end: tuple[float, ...]
    duration: float
    waypoints: tuple[tuple[float, ...], ...]
    spans: tuple[float, ...]
    error: str | None = None

    def sample(self, u: float) -> list[float]:
        if u <= 0:
            return [float(angle) for angle in self.q_start]
        if u >= 1:
            return [float(angle) for angle in self.q_end]
        if self.via != "line":
            return joints_sample(self.q_start, self.q_end, u)
        distance = u * sum(self.spans)
        cursor = 0.0
        for index, span in enumerate(self.spans):
            nxt = cursor + span
            if distance <= nxt or index == len(self.spans) - 1:
                local = 0.0 if span <= 1e-12 else (distance - cursor) / span
                return joints_sample(self.waypoints[index], self.waypoints[index + 1], local)
            cursor = nxt
        return [float(angle) for angle in self.q_end]


def build_plan(document: Document) -> list[Segment]:
    plan: list[Segment] = []
    for index in range(len(document.points) - 1):
        start = document.points[index]
        end = document.points[index + 1]
        plan.append(_segment(end.via or "joints", start.deg, end.deg, document))
    if document.return_via and len(document.points) >= 2:
        plan.append(_segment(document.return_via, document.points[-1].deg, document.points[0].deg, document))
    return plan


def motion_problem(document: Document) -> tuple[str, int] | None:
    for index, segment in enumerate(build_plan(document)):
        if segment.error:
            return segment.error, index
    return None


def describe(document: Document, point_index: int = 0, cursor: float | None = None) -> dict:
    """Поза черновика, время прихода в точку и место на ползунке. Файл не пишет."""

    plan = build_plan(document)
    problem = motion_problem(document)
    point_index = max(0, min(int(point_index), len(document.points) - 1))
    point = document.points[point_index]
    arrival = plan[point_index - 1].duration if point_index > 0 else 0.0
    deg = [float(angle) for angle in point.deg]
    shown = point_index
    if cursor is not None and plan:
        total = sum(segment.duration for segment in plan) or 1.0
        target = min(1.0, max(0.0, float(cursor))) * total
        spent = 0.0
        for index, segment in enumerate(plan):
            if spent + segment.duration >= target - 1e-9 or index == len(plan) - 1:
                local = 0.0 if segment.duration <= 1e-12 else (target - spent) / segment.duration
                deg = segment.sample(min(1.0, max(0.0, local)))
                shown = index if local < 1 else min(index + 1, len(document.points) - 1)
                break
            spent += segment.duration
    links = [[float(item) for item in point] for point in links_mm(deg)]
    return {
        "detail": None if problem is None else problem[0],
        "segment": None if problem is None else problem[1],
        "point_index": shown,
        "duration_s": float(arrival),
        "total_s": float(sum(segment.duration for segment in plan)),
        "tcp_mm": [float(item) for item in tcp_mm(deg)],
        "deg": [float(angle) for angle in deg],
        "links_mm": links,
    }


class Player:
    def __init__(self, document: Document):
        self.reset(document)

    def reset(self, document: Document) -> None:
        self.document = document
        self.plan = build_plan(document)
        self.state = "idle"
        self.point_index = 0
        self.segment_index = 0
        self.u = 0.0
        self.at_point = True
        self.deg = [float(angle) for angle in document.points[0].deg]

    def run(self, now: float) -> tuple[str, int | None]:
        return self._start(now, "running")

    def step(self, now: float) -> tuple[str, int | None]:
        return self._start(now, "stepping")

    def stop(self, now: float) -> dict:
        self._advance(now)
        if self.state in ("running", "stepping"):
            self.state = "stopped"
        return self.snapshot()

    def pose(self, now: float) -> dict:
        self._advance(now)
        return self.snapshot()

    def _start(self, now: float, mode: str) -> tuple[str, int | None]:
        self._advance(now)
        if len(self.document.points) < 2:
            return "too_few_points", None
        last = len(self.document.points) - 1
        if self.at_point and self.point_index >= last and not self.document.return_via:
            return "program_finished", None
        if self.state in ("running", "stepping"):
            return "playing", None
        start = self.point_index if self.at_point else self.segment_index
        end = start + 1 if mode == "stepping" else len(self.plan)
        for index in range(start, end):
            if self.plan[index].error:
                return self.plan[index].error, index
        self.state = mode
        self._origin_segment = start
        self._origin_u = 0.0 if self.at_point else self.u
        self._t0 = now
        return "ok", None

    def _advance(self, now: float) -> None:
        if self.state not in ("running", "stepping"):
            return
        elapsed = max(0.0, now - self._t0)
        seg_i = self._origin_segment
        entered = self._origin_u
        while True:
            segment = self.plan[seg_i]
            if segment.duration > 1e-12:
                progress = entered + elapsed / segment.duration
                if progress < 1 - 1e-9:
                    self.at_point = False
                    self.segment_index = seg_i
                    self.point_index = seg_i
                    self.u = progress
                    self.deg = segment.sample(progress)
                    return
                elapsed = max(0.0, elapsed - (1 - entered) * segment.duration)
            if self.state == "stepping" or seg_i + 1 >= len(self.plan):
                self._arrive(seg_i)
                return
            seg_i += 1
            entered = 0.0

    def _arrive(self, seg_i: int) -> None:
        segment = self.plan[seg_i]
        self.state = "holding"
        self.at_point = True
        self.deg = [float(angle) for angle in segment.q_end]
        if self.document.return_via and seg_i == len(self.plan) - 1:
            self.segment_index = 0
            self.point_index = 0
            self.u = 0.0
            return
        self.segment_index = seg_i
        self.point_index = seg_i + 1
        self.u = 1.0

    def snapshot(self) -> dict:
        links = [list(point) for point in links_mm(self.deg)]
        tcp = links[-1]
        path, passed, ahead, active = self._paths(tcp)
        return {
            "state": self.state,
            "point_index": self.point_index,
            "segment_index": self.segment_index,
            "u": self.u,
            "via": self._via(),
            "deg": [float(angle) for angle in self.deg],
            "tcp_mm": tcp,
            "links_mm": links,
            "marks_mm": [list(tcp_mm(point.deg)) for point in self.document.points],
            "figures_mm": [[list(point) for point in links_mm(item.deg)] for item in self.document.points],
            "returning": self._returning(),
            "trail_mm": [list(tcp_mm(angles)) for angles in self._trail()],
            "path_mm": path,
            "passed_mm": passed,
            "ahead_mm": ahead,
            "active_index": active,
        }

    def _paths(self, tcp: list[float]):
        path = [
            {"index": index, "via": segment.via, "samples": [point for _param, point in self._marked(segment)]}
            for index, segment in enumerate(self.plan)
        ]
        active = self._active_index()
        if active is None:
            return path, [], [], None
        marked = self._marked(self.plan[active])
        samples = [point for _param, point in marked]
        if self.at_point and self.point_index >= len(self.plan):
            return path, samples, [], active
        if self.at_point:
            return path, [], samples, active
        return path, *self._split(marked, self.u, tcp), active

    def _active_index(self) -> int | None:
        if not self.plan:
            return None
        if self.at_point and self.point_index >= len(self.plan):
            return len(self.plan) - 1
        if self.at_point:
            return self.point_index
        return self.segment_index

    def _marked(self, segment: Segment) -> list[tuple[float, list[float]]]:
        if segment.via == "line" and not segment.error and len(segment.waypoints) >= 2:
            points = [list(tcp_mm(angles)) for angles in segment.waypoints]
            lengths = [0.0]
            for left, right in zip(points, points[1:]):
                lengths.append(lengths[-1] + _gap(left, right))
            total = lengths[-1] or 1.0
            return [(length / total, point) for length, point in zip(lengths, points)]
        return [(u, list(tcp_mm(segment.sample(u)))) for u in (0.0, 0.25, 0.5, 0.75, 1.0)]

    def _split(self, marked: list[tuple[float, list[float]]], u: float, tcp: list[float]):
        cursor = [float(value) for value in tcp]
        if u <= 1e-9:
            rest = [point for param, point in marked if param > 1e-9]
            return [], [cursor, *rest]
        if u >= 1 - 1e-9:
            head = [point for param, point in marked if param < 1 - 1e-9]
            return [*head, cursor], []
        passed = [point for param, point in marked if param < u - 1e-6]
        ahead = [point for param, point in marked if param > u + 1e-6]
        return [*passed, cursor], [cursor, *ahead]

    def _returning(self) -> bool:
        if not self.document.return_via or not self.plan or self.at_point:
            return False
        return self.segment_index == len(self.plan) - 1

    def _via(self) -> str | None:
        points = self.document.points
        if len(points) < 2:
            return None
        if self._returning():
            return self.document.return_via
        if self.at_point and self.point_index == 0:
            return points[1].via
        if self.at_point:
            return points[self.point_index].via
        return points[self.segment_index + 1].via

    def _trail(self) -> list:
        if not self.plan:
            return []
        index = self.segment_index
        if self.at_point:
            index = self.point_index if self.point_index < len(self.plan) else len(self.plan) - 1
        segment = self.plan[index]
        if segment.via == "line" and not segment.error:
            return list(segment.waypoints)
        return [segment.sample(u) for u in (0.0, 0.25, 0.5, 0.75, 1.0)]


def _gap(left: list[float], right: list[float]) -> float:
    return sum((a - b) ** 2 for a, b in zip(left, right)) ** 0.5


def _segment(via: str, start, end, document: Document) -> Segment:
    if via == "line":
        return _line_segment(start, end, document.speed_mm_s)
    return Segment(
        via="joints",
        q_start=tuple(float(angle) for angle in start),
        q_end=tuple(float(angle) for angle in end),
        duration=joints_duration(start, end, document.speed_deg_s),
        waypoints=(tuple(float(angle) for angle in start), tuple(float(angle) for angle in end)),
        spans=(),
    )


def _line_segment(start, end, speed_mm_s: float) -> Segment:
    try:
        waypoints, length = line_waypoints(start, end)
        error = None
    except GeometryError as exc:
        waypoints, length = (tuple(float(angle) for angle in start), tuple(float(angle) for angle in end)), 0.0
        error = exc.code
    spans = piece_spans(length, max(0, len(waypoints) - 1))
    duration = 0.0 if error or length <= 1e-9 else length / speed_mm_s
    return Segment(
        via="line",
        q_start=tuple(float(angle) for angle in start),
        q_end=tuple(float(angle) for angle in end),
        duration=duration,
        waypoints=tuple(tuple(float(angle) for angle in item) for item in waypoints),
        spans=spans,
        error=error,
    )


class ProgramSession:
    """Файл и проигрыватель вместе: отказ не меняет байты."""

    def __init__(self, store: ProgramStore, clock=None):
        self.store = store
        self.clock = clock or time.monotonic
        self.player = Player(store.load())

    @classmethod
    def open(cls, path=None, clock=None) -> "ProgramSession":
        return cls(ProgramStore(path), clock)

    def now(self) -> float:
        return float(self.clock())

    def document(self) -> dict:
        return dump(self.player.document)

    def file_bytes(self) -> bytes:
        return self.store.read_bytes()

    def put(self, payload: object) -> tuple[int, dict]:
        if self.player.state in ("running", "stepping"):
            return 409, {"detail": "playing"}
        try:
            document = parse(payload)
        except DocumentError as exc:
            return 422, {"detail": "invalid_document", "fields": exc.fields}
        problem = motion_problem(document)
        if problem:
            code, segment = problem
            return 422, {"detail": code, "segment": segment}
        self.store.write_document(document)
        self.player.reset(document)
        return 200, dump(document)

    def upload(self, raw: bytes) -> tuple[int, dict]:
        try:
            payload = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            return 400, {"detail": "bad_upload"}
        if not isinstance(payload, dict):
            return 400, {"detail": "bad_upload"}
        return self.put(payload)

    def run(self) -> tuple[int, dict]:
        return self._command(self.player.run)

    def step(self) -> tuple[int, dict]:
        return self._command(self.player.step)

    def stop(self) -> dict:
        return self.player.stop(self.now())

    def pose(self) -> dict:
        return self.player.pose(self.now())

    def _command(self, action) -> tuple[int, dict]:
        now = self.now()
        status, segment = action(now)
        if status == "ok":
            return 200, self.player.pose(now)
        if status == "too_few_points":
            return 422, {"detail": status}
        if status in ("program_finished", "playing"):
            return 409, {"detail": status}
        return 422, {"detail": status, "segment": segment}
