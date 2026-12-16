import json
from copy import deepcopy

import pytest

from robot_pc.program.document import Document, parse
from robot_pc.program.player import Player, ProgramSession, describe
from robot_pc.program.store import ProgramStore, demo_file


def _document() -> Document:
    return parse(json.loads(demo_file().read_text(encoding="utf-8")))


def test_new_player_rests_on_the_first_point(tmp_path):
    session = ProgramSession(ProgramStore(tmp_path / "arm-program.json"))
    pose = session.player.pose(0)
    assert pose["state"] == "idle"
    assert pose["point_index"] == 0
    assert pose["deg"] == pytest.approx(list(session.player.document.points[0].deg))


def test_step_walks_the_points_and_run_finishes():
    document = _document()
    player = Player(document)
    first, second = player.plan[0].duration, player.plan[1].duration
    assert player.step(0)[0] == "ok"
    arrived = player.pose(first)
    assert arrived["state"] == "holding"
    assert arrived["point_index"] == 1
    assert arrived["deg"] == pytest.approx(list(document.points[1].deg))
    assert player.step(first)[0] == "ok"
    finished_step = player.pose(first + second)
    assert finished_step["point_index"] == 2
    assert finished_step["state"] == "holding"
    assert finished_step["deg"] == pytest.approx(list(document.points[2].deg))


def test_stop_freezes_and_run_continues_to_the_end():
    document = _document()
    player = Player(document)
    duration = player.plan[0].duration
    assert player.run(0)[0] == "ok"
    middle = player.pose(duration / 2)
    assert middle["state"] == "running"
    for left, right, value in zip(document.points[0].deg, document.points[1].deg, middle["deg"]):
        low, high = min(left, right), max(left, right)
        assert low - 1e-6 <= value <= high + 1e-6
    frozen = player.stop(duration / 2)
    later = player.pose(duration / 2 + 50)
    assert later["state"] == "stopped"
    assert later["deg"] == pytest.approx(frozen["deg"])
    assert player.run(duration / 2 + 50)[0] == "ok"
    done_at = duration / 2 + 50 + duration + player.plan[1].duration + 1
    done = player.pose(done_at)
    assert done["state"] == "holding"
    assert done["point_index"] == 2
    assert done["deg"] == pytest.approx(list(document.points[2].deg))
    assert player.run(done_at) == ("program_finished", None)
    same = player.pose(done_at + 5)
    assert same["state"] == "holding"
    assert same["deg"] == pytest.approx(done["deg"])


def test_one_point_cannot_start():
    document = _document()
    player = Player(Document(document.name, document.speed_deg_s, document.speed_mm_s, (document.points[0],)))
    before = player.pose(0)
    assert player.run(1) == ("too_few_points", None)
    assert player.step(1) == ("too_few_points", None)
    after = player.pose(2)
    assert after["state"] == "idle"
    assert after["deg"] == pytest.approx(before["deg"])


def test_write_after_stop_replaces_the_file(tmp_path):
    session = ProgramSession(ProgramStore(tmp_path / "arm-program.json"))
    assert session.run()[0] == 200
    session.stop()
    payload = session.document()
    payload["speed_deg_s"] = 12
    code, body = session.put(payload)
    assert code == 200
    assert body["speed_deg_s"] == 12
    assert session.player.state == "idle"
    assert json.loads(session.file_bytes().decode())["speed_deg_s"] == 12


def test_write_while_running_is_rejected(tmp_path):
    session = ProgramSession(ProgramStore(tmp_path / "arm-program.json"))
    original = session.file_bytes()
    pose = session.player.pose(0)
    assert session.run()[0] == 200
    code, body = session.put(session.document())
    assert code == 409
    assert body["detail"] == "playing"
    assert session.file_bytes() == original
    assert session.player.pose(0)["state"] == "running"
    assert session.player.pose(0)["point_index"] == pose["point_index"]


def test_unreachable_line_does_not_change_the_pose(tmp_path):
    session = ProgramSession(ProgramStore(tmp_path / "arm-program.json"))
    original = session.file_bytes()
    before = session.player.pose(0)
    payload = deepcopy(session.document())
    payload["points"] = [
        {"id": "a", "name": "А", "deg": [0, -20, 40, 0, 40, 0]},
        {"id": "b", "name": "Б", "deg": [170, -40, 70, 0, 50, 0], "via": "line"},
    ]
    code, body = session.put(payload)
    assert code == 422
    assert body["detail"] == "unreachable"
    assert body["segment"] == 0
    assert session.file_bytes() == original
    after = session.player.pose(1)
    assert after["state"] == before["state"]
    assert after["deg"] == pytest.approx(before["deg"])
    assert after["point_index"] == before["point_index"]


def test_return_home_ends_on_the_first_pose_and_keeps_each_figure():
    document = _document()
    closing = Document(document.name, document.speed_deg_s, document.speed_mm_s, document.points, "joints")
    player = Player(closing)
    assert len(player.plan) == 3
    rest = player.pose(0)
    assert len(rest["figures_mm"]) == 3
    for figure, mark in zip(rest["figures_mm"], rest["marks_mm"]):
        assert figure[-1] == pytest.approx(mark)
    assert rest["returning"] is False
    assert player.run(0)[0] == "ok"
    departed = sum(segment.duration for segment in player.plan[:2])
    midway = player.pose(departed + player.plan[2].duration / 2)
    assert midway["returning"] is True
    assert midway["via"] == "joints"
    done_at = sum(segment.duration for segment in player.plan) + 1
    done = player.pose(done_at)
    assert done["state"] == "holding"
    assert done["point_index"] == 0
    assert done["returning"] is False
    assert done["deg"] == pytest.approx(list(document.points[0].deg))
    assert player.run(done_at)[0] == "ok"


def test_unreachable_return_does_not_change_the_file(tmp_path):
    session = ProgramSession(ProgramStore(tmp_path / "arm-program.json"))
    original = session.file_bytes()
    payload = deepcopy(session.document())
    payload["points"] = [
        {"id": "a", "name": "А", "deg": [0, -20, 40, 0, 40, 0]},
        {"id": "b", "name": "Б", "deg": [170, -40, 70, 0, 50, 0], "via": "joints"},
    ]
    payload["return_via"] = "line"
    code, body = session.put(payload)
    assert code == 422
    assert body["detail"] == "unreachable"
    assert body["segment"] == 1
    assert session.file_bytes() == original


def test_pose_splits_the_path_around_the_cursor():
    player = Player(_document())
    rest = player.pose(0)
    assert rest["passed_mm"] == []
    assert rest["active_index"] == 0
    assert rest["path_mm"][0]["via"] == "joints"
    assert len(rest["ahead_mm"]) == 5
    assert _bow(rest["ahead_mm"]) > 1
    line = rest["path_mm"][1]["samples"]
    span = _chord(line[0], line[-1])
    for point in line:
        assert _offset(point, line[0], line[-1], span) < 1
    duration = player.plan[0].duration
    assert player.run(0)[0] == "ok"
    middle = player.pose(duration / 2)
    assert middle["passed_mm"][-1] == pytest.approx(middle["tcp_mm"])
    assert middle["ahead_mm"][0] == pytest.approx(middle["tcp_mm"])
    done = player.pose(duration + player.plan[1].duration + 1)
    assert done["ahead_mm"] == []
    assert done["passed_mm"][-1] == pytest.approx(done["tcp_mm"])
    assert done["active_index"] == 1


def _chord(left, right) -> float:
    return sum((a - b) ** 2 for a, b in zip(left, right)) ** 0.5


def _offset(point, start, end, span: float) -> float:
    ax, ay, az = end[0] - start[0], end[1] - start[1], end[2] - start[2]
    bx, by, bz = point[0] - start[0], point[1] - start[1], point[2] - start[2]
    cx = by * az - bz * ay
    cy = bz * ax - bx * az
    cz = bx * ay - by * ax
    return (cx * cx + cy * cy + cz * cz) ** 0.5 / span


def _bow(points) -> float:
    span = _chord(points[0], points[-1])
    return max(_offset(point, points[0], points[-1], span) for point in points[1:-1])


def test_describe_reports_arrival_time_and_a_midpoint(tmp_path):
    session = ProgramSession(ProgramStore(tmp_path / "arm-program.json"))
    document = session.player.document
    home = describe(document, 0)
    assert home["duration_s"] == 0
    assert len(home["tcp_mm"]) == 3
    side = describe(document, 1)
    assert side["duration_s"] > 0
    assert side["total_s"] >= side["duration_s"]
    middle = describe(document, 1, 0.5)
    assert middle["deg"] != pytest.approx(list(document.points[0].deg))
    payload = deepcopy(session.document())
    payload["points"] = [
        {"id": "a", "name": "А", "deg": [0, -20, 40, 0, 40, 0]},
        {"id": "b", "name": "Б", "deg": [170, -40, 70, 0, 50, 0], "via": "line"},
    ]
    broken = parse(payload)
    report = describe(broken, 1)
    assert report["detail"] == "unreachable"
    assert report["segment"] == 0
    assert session.file_bytes() == session.store.read_bytes()
