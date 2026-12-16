import json
import socket
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

import uvicorn

from robot_pc.api.app import create_app
from robot_pc.link.color_hub import ColorHub


def _free_port() -> int:
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    return port


def _until_sync(predicate, timeout: float) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.02)
    return False


def _login(port: int, login: str = "operator", password: str = "operator") -> str:
    request = urllib.request.Request(
        f"http://127.0.0.1:{port}/session/login",
        data=json.dumps({"login": login, "password": password}).encode(),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=2) as response:
        return response.headers["Set-Cookie"].split(";", 1)[0]


def test_groups_gate_program_and_board(tmp_path, monkeypatch):
    monkeypatch.setenv("ROBOT_PC_PROGRAM_FILE", str(tmp_path / "arm-program.json"))
    hub = ColorHub(tcp_port=0, announce_port=0, hello_port=0)
    port = _free_port()
    server = uvicorn.Server(
        uvicorn.Config(create_app(hub, announce=False), host="127.0.0.1", port=port, log_level="warning", access_log=False)
    )
    server.install_signal_handlers = lambda: None
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()

    def post(path, payload=None, cookie=None):
        headers = {"Content-Type": "application/json"}
        if cookie:
            headers["Cookie"] = cookie
        request = urllib.request.Request(
            f"http://127.0.0.1:{port}{path}",
            data=b"{}" if payload is None else json.dumps(payload).encode(),
            headers=headers,
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=2) as response:
                return response.status, json.load(response)
        except urllib.error.HTTPError as exc:
            return exc.code, json.loads(exc.read().decode() or "{}")

    try:
        assert _until_sync(lambda: server.started, 5)
        page = urllib.request.urlopen(f"http://127.0.0.1:{port}/", timeout=2).read().decode()
        assert "Плата" in page and "/color/status" in page and "/session/login" in page
        assert 'id="app" hidden' in page
        assert get(port, "/program/document") == 401
        assert get(port, "/program/pose") == 401
        assert get(port, "/program/document/file") == 401
        assert get(port, "/color/status") == 401
        assert get(port, "/status") == 401
        assert get(port, "/controllers") == 401
        assert get(port, "/health") == 200
        assert post("/program/run")[0] == 401
        assert post("/session/login", {"login": "operator", "password": "нет"})[0] == 401

        operator = _login(port)
        viewer = _login(port, "viewer", "viewer")
        technician = _login(port, "technician", "technician")
        foreman = _login(port, "foreman", "foreman")

        assert post("/program/run", cookie=operator)[0] == 200
        assert post("/program/step", cookie=viewer) == (403, {"detail": "forbidden"})
        assert post("/program/stop", cookie=technician)[0] == 403
        assert post("/program/run", cookie=foreman)[0] == 403
        assert post("/color/set", {"r": 1, "g": 2, "b": 3}, technician)[0] == 200
        assert post("/color/set", {"r": 1, "g": 2, "b": 3}, viewer)[0] == 403
        session = json.load(urllib.request.urlopen(
            urllib.request.Request(f"http://127.0.0.1:{port}/session", headers={"Cookie": operator}),
            timeout=2,
        ))
        assert session["user"]["group"] == "operator"
        assert session["user"]["rights"] == ["board", "program"]
        assert get(port, "/program/document", viewer) == 200
        assert get(port, "/program/pose", viewer) == 200
        assert get(port, "/color/status", viewer) == 200
    finally:
        server.should_exit = True
        thread.join(5)


def get(port: int, path: str, cookie: str | None = None) -> int:
    headers = {"Cookie": cookie} if cookie else {}
    request = urllib.request.Request(f"http://127.0.0.1:{port}{path}", headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=2) as response:
            return response.status
    except urllib.error.HTTPError as exc:
        return exc.code


def test_page_mentions_the_board_and_the_login():
    page = (Path(__file__).resolve().parents[1] / "src" / "robot_pc" / "web" / "program.html").read_text(encoding="utf-8")
    assert "/color/pair" in page and "/color/unlock" in page and "/session/logout" in page
