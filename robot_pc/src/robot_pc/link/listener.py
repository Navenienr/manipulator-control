"""Приём маяков на интерфейсе, куда воткнут робот. Таймаут маяка — только offline, не отход."""


async def listen(registry, *, host: str, port: int) -> None:
    raise NotImplementedError((registry, host, port))
