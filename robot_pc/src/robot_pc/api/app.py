"""Сборка локального пульта."""

from contextlib import asynccontextmanager

from fastapi import FastAPI

from robot_pc.api.routes import console, discovery, health, panel, program, session, video
from robot_pc.api.routes.color import router as color_router
from robot_pc.link.color_hub import ColorHub
from robot_pc.program.access import AccessDesk


def create_app(hub: ColorHub | None = None, *, announce: bool = True) -> FastAPI:
    color = hub or ColorHub()

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        await color.start(announce=announce)
        try:
            yield
        finally:
            await color.stop()

    app = FastAPI(title="Manipulator PC", lifespan=lifespan)
    app.state.color = color
    app.state.access = AccessDesk()
    app.include_router(session.router)
    app.include_router(program.router)
    app.include_router(panel.router)
    app.include_router(health.router)
    app.include_router(discovery.router)
    app.include_router(video.router)
    app.include_router(console.router)
    app.include_router(color_router)
    return app
