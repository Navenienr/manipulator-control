"""Страница цвета. Браузер ходит только сюда, плата сама открывает TCP."""

from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Request
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, BeforeValidator, Field

router = APIRouter(tags=["color"])
_PAGE = Path(__file__).resolve().parents[2] / "web" / "color.html"


def _plain_int(value: object) -> object:
    # bool в Python — наследник int, иначе JSON true становится каналом 1.
    if isinstance(value, bool):
        raise ValueError("color channel must be an int")
    return value


_Channel = Annotated[int, BeforeValidator(_plain_int), Field(ge=0, le=255)]


class ColorBody(BaseModel):
    r: _Channel
    g: _Channel
    b: _Channel


@router.get("/color")
@router.get("/color/")
async def color_page() -> FileResponse:
    return FileResponse(_PAGE, headers={"Cache-Control": "no-store"})


@router.get("/color/status")
async def color_status(request: Request) -> JSONResponse:
    return JSONResponse(request.app.state.color.status(), headers={"Cache-Control": "no-store"})


@router.post("/color/set")
async def color_set(body: ColorBody, request: Request) -> dict:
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
