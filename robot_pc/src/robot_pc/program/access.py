"""Вход на пульт по группе работника. Жетон живёт только в памяти процесса."""

import hashlib
import json
import os
import secrets
from pathlib import Path

from fastapi import Request
from fastapi.responses import JSONResponse

COOKIE = "robot_pc_session"

# Право program — пуск, шаг, стоп и запись файла. Право board — код платы и цвет.
GROUPS = {
    "operator": ("Оператор", frozenset({"program", "board"})),
    "technician": ("Техник", frozenset({"board"})),
    "cell_foreman": ("Мастер участка", frozenset()),
    "shop_manager": ("Мастер цеха", frozenset()),
    "enterprise_admin": ("Администратор предприятия", frozenset()),
    "viewer": ("Наблюдатель", frozenset()),
}


def users_path() -> Path:
    override = os.environ.get("ROBOT_PC_USERS_FILE")
    if override:
        return Path(override)
    return Path(__file__).resolve().parents[3] / "programs" / "users.json"


class AccessDesk:
    def __init__(self, path: Path | None = None):
        self.path = path or users_path()
        self._sessions: dict[str, dict] = {}

    def login(self, login: str, password: str) -> tuple[str, dict] | None:
        record = self._find(login)
        digest = hashlib.sha256(password.encode("utf-8")).hexdigest()
        if record is None or digest != record.get("password_sha256"):
            return None
        group = record["group"]
        title, rights = GROUPS[group]
        user = {
            "login": record["login"],
            "name": record["name"],
            "group": group,
            "title": title,
            "rights": sorted(rights),
        }
        token = secrets.token_urlsafe(24)
        self._sessions[token] = user
        return token, user

    def logout(self, token: str | None) -> None:
        if token:
            self._sessions.pop(token, None)

    def lookup(self, token: str | None) -> dict | None:
        if not token:
            return None
        user = self._sessions.get(token)
        return dict(user) if user else None

    def _find(self, login: str) -> dict | None:
        try:
            payload = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return None
        for record in payload.get("users", []):
            if not isinstance(record, dict) or record.get("login") != login:
                continue
            if record.get("group") not in GROUPS:
                return None
            if not isinstance(record.get("name"), str) or not isinstance(record.get("password_sha256"), str):
                return None
            return record
        return None


def token_from(request: Request) -> str | None:
    header = request.headers.get("authorization", "")
    if header.lower().startswith("bearer "):
        return header[7:].strip() or None
    return request.cookies.get(COOKIE) or None


def require_login(request: Request) -> JSONResponse | None:
    if request.app.state.access.lookup(token_from(request)) is None:
        return JSONResponse(status_code=401, content={"detail": "login_required"})
    return None


def deny(request: Request, right: str) -> JSONResponse | None:
    user = request.app.state.access.lookup(token_from(request))
    if user is None:
        return JSONResponse(status_code=401, content={"detail": "login_required"})
    if right not in user["rights"]:
        return JSONResponse(status_code=403, content={"detail": "forbidden"})
    return None
