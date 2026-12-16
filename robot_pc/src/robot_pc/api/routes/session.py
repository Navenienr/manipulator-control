"""Вход работника. Группа записана в списке, форма её не выбирает."""

from fastapi import APIRouter, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from robot_pc.program.access import COOKIE, token_from

router = APIRouter(tags=["session"])


class LoginBody(BaseModel):
    login: str = Field(min_length=1, max_length=40)
    password: str = Field(min_length=1, max_length=80)


@router.get("/session")
async def current_session(request: Request) -> dict:
    user = request.app.state.access.lookup(token_from(request))
    return {"user": user}


@router.post("/session/login")
async def login(body: LoginBody, request: Request, response: Response):
    signed = request.app.state.access.login(body.login, body.password)
    if signed is None:
        return JSONResponse(status_code=401, content={"detail": "bad_login"})
    token, user = signed
    response.set_cookie(COOKIE, token, httponly=True, samesite="lax", path="/")
    return user


@router.post("/session/logout")
async def logout(request: Request, response: Response) -> dict:
    request.app.state.access.logout(token_from(request))
    response.delete_cookie(COOKIE, path="/")
    return {"user": None}
