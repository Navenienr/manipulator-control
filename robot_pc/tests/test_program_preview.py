import json
import socket
import threading
import urllib.error
import urllib.request

import uvicorn

from robot_pc.api.app import create_app
from robot_pc.link.color_hub import ColorHub
from robot_pc.program.player import ProgramSession
from robot_pc.program.store import ProgramStore


def _free_port() -> int:
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    return port


def _until(server) -> None:
    deadline = __import__("time").monotonic() + 5
    while __import__("time").monotonic() < deadline:
        if server.started:
            return
        __import__("time").sleep(0.02)
    raise AssertionError("server did not start")


def _login(port: int, login: str = "operator", password: str = "operator") -> str:
    request = urllib.request.Request(
        f"http://127.0.0.1:{port}/session/login",
        data=json.dumps({"login": login, "password": password}).encode(),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=2) as response:
        return response.headers["Set-Cookie"].split(";", 1)[0]


def _post(port: int, path: str, payload: dict, cookie: str) -> tuple[int, dict]:
    request = urllib.request.Request(
        f"http://127.0.0.1:{port}{path}",
        data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json", "Cookie": cookie},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=2) as response:
            return response.status, json.load(response)
    except urllib.error.HTTPError as exc:
        return exc.code, json.loads(exc.read().decode() or "{}")


def test_preview_shows_the_new_pose_and_fault_keeps_the_file(tmp_path, monkeypatch):
    monkeypatch.setenv("ROBOT_PC_PROGRAM_FILE", str(tmp_path / "arm-program.json"))
    store = ProgramStore(tmp_path / "arm-program.json")
    ProgramSession(store)
    original = store.read_bytes()
    hub = ColorHub(tcp_port=0, announce_port=0, hello_port=0)
    port = _free_port()
    server = uvicorn.Server(
        uvicorn.Config(create_app(hub, announce=False), host="127.0.0.1", port=port, log_level="warning", access_log=False)
    )
    server.install_signal_handlers = lambda: None
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    try:
        _until(server)
        page = urllib.request.urlopen(f"http://127.0.0.1:{port}/", timeout=2).read().decode()
        assert 'id="tab-view"' in page and 'id="pane-view"' in page
        edit, view = page.split('id="pane-edit"', 1)[1].split('id="pane-view"', 1)
        assert "состояние всей руки" in edit and 'id="add"' not in edit and 'id="run"' not in edit
        assert 'id="add"' in view and 'id="view"' in view and 'id="run"' in view
        assert "/program/inspect" in page and "/program/fault" in page
        assert "Проверочная ошибка" in page
        assert 'id="scrub"' in page and "robot_pc_program_draft" in page
        assert "Левая кнопка крутит вид, правая сдвигает его." in page
        assert "event.button === 2" in page
        assert "selected = index; render(); showDraft();" in page
        operator = _login(port)
        viewer = _login(port, "viewer", "viewer")
        code, pose = _post(port, "/program/preview", {"deg": [0, -45, 60, 0, 45, 0]}, operator)
        assert code == 200
        assert len(pose["links_mm"]) == 7
        assert pose["tcp_mm"] == pose["links_mm"][-1]
        stored = json.loads(store.read_bytes().decode())
        stored["point"] = 1
        code, report = _post(port, "/program/inspect", stored, operator)
        assert code == 200
        assert report["duration_s"] > 0
        assert len(report["tcp_mm"]) == 3
        assert store.read_bytes() == original
        assert _post(port, "/program/preview", {"deg": [1, 2]}, operator)[0] == 422
        assert _post(port, "/program/fault", {}, viewer)[0] == 403
        code, body = _post(port, "/program/fault", {}, operator)
        assert code == 422
        assert body["detail"] == "test_fault"
        assert store.read_bytes() == original
    finally:
        server.should_exit = True
        thread.join(timeout=5)
