"""Точка входа процесса связи."""

import asyncio
import logging

from robot_pc.link.discovery import run_discovery


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    try:
        asyncio.run(run_discovery())
    except KeyboardInterrupt:
        return


if __name__ == "__main__":
    main()
