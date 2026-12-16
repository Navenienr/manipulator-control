import json
import os
from copy import deepcopy
from pathlib import Path

import pytest

from robot_pc.program.document import dumps, parse
from robot_pc.program.player import ProgramSession
from robot_pc.program.store import ProgramStore, demo_file


def test_round_trip_writes_the_same_bytes(tmp_path):
    store = ProgramStore(tmp_path / "arm-program.json")
    document = parse(json.loads(demo_file().read_text(encoding="utf-8")))
    assert parse(json.loads(dumps(document))) == document
    store.write_document(document)
    assert store.read_bytes() == dumps(document)
    assert store.load() == document
    session = ProgramSession(store)
    assert session.file_bytes() == store.path.read_bytes()


def test_failed_replace_keeps_the_previous_file(tmp_path, monkeypatch):
    store = ProgramStore(tmp_path / "arm-program.json")
    store.write_bytes(b'{"version":1}\n')

    def boom(*_args, **_kwargs):
        raise OSError("disk")

    monkeypatch.setattr(os, "replace", boom)
    with pytest.raises(OSError):
        store.write_bytes(b"new\n")
    assert store.path.read_bytes() == b'{"version":1}\n'


def test_bad_documents_do_not_replace_the_file(tmp_path):
    session = ProgramSession(ProgramStore(tmp_path / "arm-program.json"))
    original = session.file_bytes()
    payload = session.document()

    def reject(body, field):
        code, response = session.put(body)
        assert code == 422
        assert response["detail"] == "invalid_document"
        assert field in response["fields"]
        assert session.file_bytes() == original

    wrong_version = deepcopy(payload)
    wrong_version["version"] = 2
    reject(wrong_version, "version")

    extra = deepcopy(payload)
    extra["owner"] = "цех"
    reject(extra, "owner")

    empty_name = deepcopy(payload)
    empty_name["name"] = " "
    reject(empty_name, "name")

    angle = deepcopy(payload)
    angle["points"][0]["deg"][0] = 180
    reject(angle, "points[0].deg[0]")

    duplicate = deepcopy(payload)
    duplicate["points"][1]["id"] = duplicate["points"][0]["id"]
    reject(duplicate, "points[1].id")

    bad_return = deepcopy(payload)
    bad_return["return_via"] = "jog"
    reject(bad_return, "return_via")


def test_bad_upload_keeps_the_file(tmp_path):
    session = ProgramSession(ProgramStore(tmp_path / "arm-program.json"))
    original = session.file_bytes()
    code, response = session.upload(b"{")
    assert code == 400
    assert response["detail"] == "bad_upload"
    assert session.file_bytes() == original
    code, response = session.upload(b"[1, 2]")
    assert code == 400
    assert response["detail"] == "bad_upload"
    assert session.file_bytes() == original


def test_program_page_mentions_the_player_routes():
    page = Path(__file__).resolve().parents[1] / "src" / "robot_pc" / "web" / "program.html"
    text = page.read_text(encoding="utf-8")
    for path in ("/program/document", "/program/pose", "/program/run", "/program/step", "/program/stop"):
        assert path in text
