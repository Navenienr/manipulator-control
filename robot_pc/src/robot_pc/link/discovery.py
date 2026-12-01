"""Ищет плату в Wi-Fi. Поиск по Ethernet включается флагом SEARCH_ETHERNET."""

import asyncio
import logging

from robot_pc.link import interfaces as net
from robot_pc.link.interfaces import NetInterface, list_interfaces, select_media
from robot_pc.link.listener import listen, monotonic_ms
from robot_pc.link.registry import ControllerRegistry
from robot_pc.link.state import state_path, write_state

log = logging.getLogger(__name__)


async def run_discovery(registry: ControllerRegistry | None = None) -> None:
    found = registry or ControllerRegistry()
    tasks: dict[str, asyncio.Task] = {}
    started_ms = monotonic_ms()
    path = state_path()
    try:
        while True:
            now_ms = monotonic_ms()
            interfaces = list_interfaces()
            chosen = select_media(
                interfaces,
                elapsed_ms=now_ms - started_ms,
                found_medium=found.online_medium(now_ms),
                ethernet=net.SEARCH_ETHERNET,
            )
            await _sync_listeners(tasks, chosen, found)
            write_state(path, listening=chosen, controllers=found.snapshot(now_ms))
            await asyncio.sleep(0.2)
    finally:
        for task in tasks.values():
            task.cancel()
        if tasks:
            await asyncio.gather(*tasks.values(), return_exceptions=True)


async def _listen_guarded(registry: ControllerRegistry, interface: NetInterface) -> None:
    try:
        await listen(registry, interface=interface.name, medium=interface.kind)
    except OSError:
        log.exception("beacon socket failed on %s", interface.name)
        await asyncio.sleep(2)


async def _sync_listeners(
    tasks: dict[str, asyncio.Task],
    chosen: list[NetInterface],
    registry: ControllerRegistry,
) -> None:
    desired = {item.name: item for item in chosen}
    for name in list(tasks):
        if name not in desired or tasks[name].done():
            tasks.pop(name).cancel()
    for name, interface in desired.items():
        if name in tasks:
            continue
        log.info("listening for the controller on %s (%s)", interface.name, interface.kind)
        tasks[name] = asyncio.create_task(
            _listen_guarded(registry, interface),
            name=f"beacon-{name}",
        )
