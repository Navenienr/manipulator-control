"""Список ESP32, которые уже нашёл процесс связи."""

from fastapi import APIRouter

from robot_pc.link.state import read_state

router = APIRouter(prefix="/controllers", tags=["discovery"])


@router.get("")
async def list_controllers() -> dict:
    return read_state()
