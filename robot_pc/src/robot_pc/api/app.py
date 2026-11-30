"""Сборка локального пульта."""

from contextlib import asynccontextmanager

from fastapi import FastAPI

from robot_pc.api.routes import console, discovery, health, panel, video
from robot_pc.api.routes.color import router as color_router
from robot_pc.link.color_hub import ColorHub


def create_app() -> FastAPI:
    hub = ColorHub()

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        await hub.start()
        try:
            yield
        finally:
            await hub.stop()

    app = FastAPI(title="Manipulator PC", lifespan=lifespan)
    app.state.color = hub
    app.include_router(panel.router)
    app.include_router(health.router)
    app.include_router(discovery.router)
    app.include_router(video.router)
    app.include_router(console.router)
    app.include_router(color_router)
    return app
