"""Страница цвета. Браузер ходит только сюда, плата сама открывает TCP."""

import logging
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Request
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, BeforeValidator, Field

from robot_pc.link.color import code_ok
from robot_pc.program.access import deny, require_login

log = logging.getLogger(__name__)
router = APIRouter(tags=["color"])
_PAGE = Path(__file__).resolve().parents[2] / "web" / "color.html"


def _plain_int(value: object) -> object:
    # bool в Python — наследник int, иначе JSON true становится каналом 1.
    if isinstance(value, bool):
        raise ValueError("color channel must be an int")
    return value


_Channel = Annotated[int, BeforeValidator(_plain_int), Field(ge=0, le=255)]


def _pair_code(value: object) -> str:
    if not isinstance(value, str) or not code_ok(value):
        raise ValueError("bad code")
    return value


def _pair_action(value: object) -> str:
    if value not in ("connect", "reset"):
        raise ValueError("bad action")
    return value


_Code = Annotated[str, BeforeValidator(_pair_code)]
_Action = Annotated[str, BeforeValidator(_pair_action)]


class ColorBody(BaseModel):
    r: _Channel
    g: _Channel
    b: _Channel


class PairBody(BaseModel):
    id: _Code
    action: _Action


class UnlockBody(BaseModel):
    id: _Code
    code: _Code


@router.get("/color/lamp")
@router.get("/color/lamp/")
async def color_page() -> FileResponse:
    return FileResponse(_PAGE, headers={"Cache-Control": "no-store"})


@router.get("/color/status")
async def color_status(request: Request) -> JSONResponse:
    denied = require_login(request)
    if denied is not None:
        return denied
    return JSONResponse(request.app.state.color.status(), headers={"Cache-Control": "no-store"})


@router.post("/color/pair")
async def color_pair(body: PairBody, request: Request):
    denied = deny(request, "board")
    if denied is not None:
        return denied
    result = await request.app.state.color.begin_pair(body.id, body.action)
    log.info("color pair %s %s -> %s", body.id, body.action, result)
    return {"ok": result == "ready", "result": result}


@router.post("/color/unlock")
async def color_unlock(body: UnlockBody, request: Request):
    denied = deny(request, "board")
    if denied is not None:
        return denied
    result = await request.app.state.color.submit_pair(body.id, body.code)
    log.info("color unlock %s -> %s", body.id, result)
    return {"ok": result in ("ok", "reset"), "result": result}


@router.post("/color/set")
async def color_set(body: ColorBody, request: Request):
    denied = deny(request, "board")
    if denied is not None:
        return denied
    hub = request.app.state.color
    sent = await hub.set_color(body.r, body.g, body.b)
    state = hub.status()
    return {
        "ok": True,
        "sent": sent,
        "connected": state["board_connected"],
        "r": body.r,
        "g": body.g,
        "b": body.b,
    }
