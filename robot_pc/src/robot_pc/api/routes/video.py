"""Раздача уже готового кадра. Захват и красота картинки появятся в процессе зрения."""

from fastapi import APIRouter

router = APIRouter(prefix="/video", tags=["video"])


@router.get("/live")
async def live() -> dict[str, str]:
    return {"status": "pending", "detail": "vision process will publish the latest frame"}
