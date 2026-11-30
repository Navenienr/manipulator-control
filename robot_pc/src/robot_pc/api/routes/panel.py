"""Локальная страница: адреса сервера и плат, сигнал помигать."""

from pathlib import Path

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel

from robot_pc.api.status import server_status
from robot_pc.link.blink import send_blink
from robot_pc.link.state import read_state

router = APIRouter(tags=["panel"])
_PAGE = Path(__file__).resolve().parents[2] / "web" / "index.html"


class BlinkRequest(BaseModel):
    device_id: str


@router.get("/")
async def panel() -> FileResponse:
    return FileResponse(_PAGE)


@router.get("/status")
async def status() -> dict:
    return server_status()


@router.post("/blink")
async def blink(body: BlinkRequest) -> dict[str, str]:
    controller = _online_controller(body.device_id)
    send_blink(controller["ipv4"])
    return {"status": "sent", "device_id": body.device_id, "ipv4": controller["ipv4"]}


def _online_controller(device_id: str) -> dict:
    for controller in read_state().get("controllers", []):
        if controller.get("device_id") != device_id:
            continue
        if not controller.get("online"):
            raise HTTPException(status_code=409, detail="controller is offline")
        if not controller.get("ipv4"):
            raise HTTPException(status_code=409, detail="controller has no address")
        return controller
    raise HTTPException(status_code=404, detail="controller is unknown")
