"""Путь файла программы, чтение и атомарная запись."""

import json
import os
from pathlib import Path

from robot_pc.program.document import Document, dumps, parse


def demo_file() -> Path:
    return Path(__file__).resolve().parents[3] / "programs" / "demo.json"


def default_path() -> Path:
    override = os.environ.get("ROBOT_PC_PROGRAM_FILE")
    if override:
        return Path(override)
    return Path.home() / ".robot_pc" / "arm-program.json"


class ProgramStore:
    def __init__(self, path: Path | None = None):
        self.path = path if path is not None else default_path()

    def ensure(self) -> None:
        if self.path.exists():
            return
        self.write_bytes(demo_file().read_bytes())

    def read_bytes(self) -> bytes:
        self.ensure()
        return self.path.read_bytes()

    def load(self) -> Document:
        return parse(json.loads(self.read_bytes().decode("utf-8")))

    def write_document(self, document: Document) -> bytes:
        payload = dumps(document)
        self.write_bytes(payload)
        return payload

    def write_bytes(self, payload: bytes) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_name(f".{self.path.name}.{os.getpid()}.tmp")
        temporary.write_bytes(payload)
        try:
            os.replace(temporary, self.path)
        finally:
            if temporary.exists():
                temporary.unlink()
