"""Сборка локального пульта."""

from fastapi import FastAPI

from robot_pc.api.routes import console, discovery, health, video


def create_app() -> FastAPI:
    app = FastAPI(title="Manipulator PC")
    app.include_router(health.router)
    app.include_router(discovery.router)
    app.include_router(video.router)
    app.include_router(console.router)
    return app
