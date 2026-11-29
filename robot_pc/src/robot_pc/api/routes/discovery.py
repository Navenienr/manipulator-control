"""Список ESP32, которые уже нашёл процесс связи."""

from fastapi import APIRouter

router = APIRouter(prefix="/controllers", tags=["discovery"])


@router.get("")
async def list_controllers() -> dict[str, list]:
    return {"controllers": []}
