"""Список ESP32, которые уже нашёл процесс связи."""

from fastapi import APIRouter, Request

from robot_pc.link.state import read_state
from robot_pc.program.access import require_login

router = APIRouter(prefix="/controllers", tags=["discovery"])


@router.get("")
async def list_controllers(request: Request):
    denied = require_login(request)
    if denied is not None:
        return denied
    return read_state()
