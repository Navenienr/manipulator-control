"""Точка входа локального пульта."""

import uvicorn

from robot_pc.api.app import create_app


def main() -> None:
    uvicorn.run(create_app(), host="127.0.0.1", port=8080)


if __name__ == "__main__":
    main()
