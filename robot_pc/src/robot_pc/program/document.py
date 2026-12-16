"""Разбор, проверка и выгрузка файла программы."""

import json
from dataclasses import dataclass

JOINTS = (
    {"id": "q1", "name": "Основание", "min_deg": -170, "max_deg": 170},
    {"id": "q2", "name": "Плечо", "min_deg": -170, "max_deg": 170},
    {"id": "q3", "name": "Локоть", "min_deg": -140, "max_deg": 140},
    {"id": "q4", "name": "Запястье 1", "min_deg": -170, "max_deg": 170},
    {"id": "q5", "name": "Запястье 2", "min_deg": -120, "max_deg": 120},
    {"id": "q6", "name": "Запястье 3", "min_deg": -170, "max_deg": 170},
)

_DOCUMENT_KEYS = {"version", "name", "speed_deg_s", "speed_mm_s", "joints", "points", "return_via"}
_POINT_KEYS = {"id", "name", "deg", "via"}


class DocumentError(ValueError):
    def __init__(self, fields: list[str]):
        self.fields = fields
        super().__init__(", ".join(fields))


@dataclass(frozen=True)
class Point:
    id: str
    name: str
    deg: tuple[float, ...]
    via: str | None = None


@dataclass(frozen=True)
class Document:
    name: str
    speed_deg_s: float
    speed_mm_s: float
    points: tuple[Point, ...]
    return_via: str | None = None


def parse(data: object) -> Document:
    fields: list[str] = []
    if not isinstance(data, dict):
        raise DocumentError(["document"])
    for key in data:
        if key not in _DOCUMENT_KEYS:
            fields.append(key)
    if type(data.get("version")) is not int or data.get("version") != 1:
        fields.append("version")
    name = _text(data.get("name"), "name", fields)
    speed_deg_s = _speed(data.get("speed_deg_s"), "speed_deg_s", 1, 120, fields)
    speed_mm_s = _speed(data.get("speed_mm_s"), "speed_mm_s", 1, 500, fields)
    _check_joints(data.get("joints"), fields)
    points = _points(data.get("points"), fields)
    return_via = _return_via(data, fields)
    if fields:
        raise DocumentError(fields)
    assert name is not None and speed_deg_s is not None and speed_mm_s is not None and points is not None
    return Document(name, speed_deg_s, speed_mm_s, tuple(points), return_via)


def dump(document: Document) -> dict:
    points = []
    for index, point in enumerate(document.points):
        item = {
            "id": point.id,
            "name": point.name,
            "deg": [round(angle, 1) for angle in point.deg],
        }
        if index > 0:
            item["via"] = point.via
        points.append(item)
    payload = {
        "version": 1,
        "name": document.name,
        "speed_deg_s": document.speed_deg_s,
        "speed_mm_s": document.speed_mm_s,
        "joints": [dict(joint) for joint in JOINTS],
        "points": points,
    }
    if document.return_via:
        payload["return_via"] = document.return_via
    return payload


def dumps(document: Document) -> bytes:
    return (json.dumps(dump(document), ensure_ascii=False, indent=2) + "\n").encode("utf-8")


def _text(value: object, field: str, fields: list[str]) -> str | None:
    if not isinstance(value, str) or not value.strip() or len(value) > 40:
        fields.append(field)
        return None
    return value


def _speed(value: object, field: str, low: float, high: float, fields: list[str]) -> float | None:
    if not _number(value) or not low <= float(value) <= high:
        fields.append(field)
        return None
    return float(value)


def _number(value: object) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _check_joints(value: object, fields: list[str]) -> None:
    if not isinstance(value, list) or len(value) != len(JOINTS):
        fields.append("joints")
        return
    for index, (got, expected) in enumerate(zip(value, JOINTS)):
        prefix = f"joints[{index}]"
        if not isinstance(got, dict):
            fields.append(prefix)
            continue
        for key in got:
            if key not in expected:
                fields.append(f"{prefix}.{key}")
        for key, want in expected.items():
            if key not in got:
                fields.append(f"{prefix}.{key}")
                continue
            if key == "name" or key == "id":
                if got[key] != want:
                    fields.append(f"{prefix}.{key}")
            elif not _number(got[key]) or float(got[key]) != float(want):
                fields.append(f"{prefix}.{key}")


def _points(value: object, fields: list[str]) -> list[Point] | None:
    if not isinstance(value, list) or not value:
        fields.append("points")
        return None
    points: list[Point] = []
    seen: set[str] = set()
    for index, raw in enumerate(value):
        prefix = f"points[{index}]"
        if not isinstance(raw, dict):
            fields.append(prefix)
            continue
        allowed = _POINT_KEYS if index else _POINT_KEYS - {"via"}
        for key in raw:
            if key not in allowed:
                fields.append(f"{prefix}.{key}")
        point_id = raw.get("id")
        if not isinstance(point_id, str) or not point_id.strip() or len(point_id) > 40:
            fields.append(f"{prefix}.id")
            point_id = None
        elif point_id in seen:
            fields.append(f"{prefix}.id")
        else:
            seen.add(point_id)
        name = _text(raw.get("name"), f"{prefix}.name", fields)
        deg = _deg(raw.get("deg"), prefix, fields)
        via = _via(raw, index, prefix, fields)
        if point_id is not None and name is not None and deg is not None and via is not False:
            points.append(Point(point_id, name, deg, via if index else None))
    if len(points) != len(value):
        return None
    return points


def _deg(value: object, prefix: str, fields: list[str]) -> tuple[float, ...] | None:
    if not isinstance(value, list) or len(value) != 6:
        fields.append(f"{prefix}.deg")
        return None
    angles: list[float] = []
    ok = True
    for joint, angle in enumerate(value):
        limit = JOINTS[joint]
        if not _number(angle) or not _finite(angle) or not limit["min_deg"] <= float(angle) <= limit["max_deg"]:
            fields.append(f"{prefix}.deg[{joint}]")
            ok = False
        else:
            angles.append(round(float(angle), 1))
    if not ok:
        return None
    return tuple(angles)


def _via(raw: dict, index: int, prefix: str, fields: list[str]) -> str | None | bool:
    if index == 0:
        return None
    via = raw.get("via")
    if via not in ("joints", "line"):
        fields.append(f"{prefix}.via")
        return False
    return via


def _return_via(data: dict, fields: list[str]) -> str | None:
    if "return_via" not in data or data["return_via"] is None:
        return None
    if data["return_via"] not in ("joints", "line"):
        fields.append("return_via")
        return None
    return data["return_via"]


def _finite(value: object) -> bool:
    number = float(value)  # type: ignore[arg-type]
    return number == number and number not in (float("inf"), float("-inf"))
