"""Пульт точек: страница, файл и поза. Браузер ходит только сюда."""

from pathlib import Path

from fastapi import APIRouter, Request
from fastapi.responses import FileResponse, JSONResponse, Response

from robot_pc.program.access import deny, require_login
from robot_pc.program.player import ProgramSession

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


@router.get("/program/pose")
async def program_pose(request: Request):
    denied = require_login(request)
    if denied is not None:
        return denied
    return session_of(request).pose()
