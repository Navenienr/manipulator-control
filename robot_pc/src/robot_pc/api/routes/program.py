"""Пульт точек: страница, файл и поза. Браузер ходит только сюда."""

from pathlib import Path

from fastapi import APIRouter, Request
from fastapi.responses import FileResponse, JSONResponse, Response

from robot_pc.program.access import deny, require_login
from robot_pc.program.document import DocumentError, parse
from robot_pc.program.geometry import links_mm, tcp_mm
from robot_pc.program.player import ProgramSession, describe

router = APIRouter(tags=["program"])
_PAGE = Path(__file__).resolve().parents[2] / "web" / "program.html"


def session_of(request: Request) -> ProgramSession:
    session = getattr(request.app.state, "program", None)
    if session is None:
        session = ProgramSession.open()
        request.app.state.program = session
    return session


def _body(code: int, payload: dict):
    if code == 200:
        return payload
    return JSONResponse(status_code=code, content=payload)


@router.get("/")
@router.get("/program")
async def program_page() -> FileResponse:
    return FileResponse(_PAGE, headers={"Cache-Control": "no-store"})


@router.get("/program/document")
async def read_document(request: Request):
    denied = require_login(request)
    if denied is not None:
        return denied
    return session_of(request).document()


@router.put("/program/document")
async def write_document(payload: dict, request: Request):
    denied = deny(request, "program")
    if denied is not None:
        return denied
    code, body = session_of(request).put(payload)
    return _body(code, body)


@router.get("/program/document/file")
async def download_document(request: Request) -> Response:
    denied = require_login(request)
    if denied is not None:
        return denied
    session = session_of(request)
    return Response(
        content=session.file_bytes(),
        media_type="application/json",
        headers={
            "Content-Disposition": 'attachment; filename="arm-program.json"',
            "Cache-Control": "no-store",
        },
    )


@router.post("/program/document/file")
async def upload_document(request: Request):
    # Тело — сам JSON. Имя выбранного файла в путь не превращается.
    denied = deny(request, "program")
    if denied is not None:
        return denied
    code, body = session_of(request).upload(await request.body())
    return _body(code, body)


@router.post("/program/run")
async def run_program(request: Request):
    denied = deny(request, "program")
    if denied is not None:
        return denied
    code, body = session_of(request).run()
    return _body(code, body)


@router.post("/program/step")
async def step_program(request: Request):
    denied = deny(request, "program")
    if denied is not None:
        return denied
    code, body = session_of(request).step()
    return _body(code, body)


@router.post("/program/stop")
async def stop_program(request: Request):
    denied = deny(request, "program")
    if denied is not None:
        return denied
    return session_of(request).stop()


@router.post("/program/inspect")
async def inspect_program(payload: dict, request: Request):
    denied = require_login(request)
    if denied is not None:
        return denied
    if not isinstance(payload, dict):
        return JSONResponse(status_code=422, content={"detail": "invalid_document", "fields": ["document"]})
    body = {key: value for key, value in payload.items() if key not in ("point", "cursor")}
    try:
        document = parse(body)
    except DocumentError as exc:
        return JSONResponse(status_code=422, content={"detail": "invalid_document", "fields": exc.fields})
    point = payload.get("point", 0)
    cursor = payload.get("cursor")
    try:
        point_index = int(point)
    except (TypeError, ValueError):
        point_index = 0
    fraction = None
    if cursor is not None:
        try:
            fraction = float(cursor)
        except (TypeError, ValueError):
            return JSONResponse(status_code=422, content={"detail": "bad_pose"})
    return describe(document, point_index, fraction)


@router.post("/program/preview")
async def preview_pose(payload: dict, request: Request):
    denied = require_login(request)
    if denied is not None:
        return denied
    deg = payload.get("deg") if isinstance(payload, dict) else None
    if not isinstance(deg, list) or len(deg) != 6:
        return JSONResponse(status_code=422, content={"detail": "bad_pose"})
    try:
        angles = tuple(float(value) for value in deg)
    except (TypeError, ValueError):
        return JSONResponse(status_code=422, content={"detail": "bad_pose"})
    if not all(abs(value) <= 360 for value in angles):
        return JSONResponse(status_code=422, content={"detail": "bad_pose"})
    links = [[float(item) for item in point] for point in links_mm(angles)]
    return {"deg": list(angles), "links_mm": links, "tcp_mm": [float(item) for item in tcp_mm(angles)]}


@router.post("/program/fault")
async def test_fault(request: Request):
    denied = deny(request, "program")
    if denied is not None:
        return denied
    return JSONResponse(status_code=422, content={"detail": "test_fault"})


@router.get("/program/pose")
async def program_pose(request: Request):
    denied = require_login(request)
    if denied is not None:
        return denied
    return session_of(request).pose()
