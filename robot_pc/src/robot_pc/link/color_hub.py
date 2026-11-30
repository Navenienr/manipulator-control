"""TCP-приём платы и широковещательное объявление сервера цвета."""

import asyncio
import contextlib
import logging
import socket

from robot_pc.link.color import ANNOUNCE_PORT, TCP_PORT, broadcast_announce, encode_color

log = logging.getLogger(__name__)


class ColorHub:
    def __init__(
        self,
        tcp_port: int = TCP_PORT,
        announce_port: int = ANNOUNCE_PORT,
        address_check_interval: float = 1.0,
    ) -> None:
        self.tcp_port = tcp_port
        self.announce_port = announce_port
        self.address_check_interval = address_check_interval
        self.color = (0, 0, 0)
        self.writer: asyncio.StreamWriter | None = None
        self.board_ip: str | None = None
        self.server_ip: str | None = None
        self.announced_ips: list[str] = []
        self.listening = False
        self._server: asyncio.AbstractServer | None = None
        self._announce_task: asyncio.Task[None] | None = None
        self._lock = asyncio.Lock()

    async def start(self, host: str = "0.0.0.0", *, announce: bool = True) -> None:
        try:
            self._server = await asyncio.start_server(self._client, host, self.tcp_port)
        except OSError:
            log.exception("color tcp port %s is busy", self.tcp_port)
            self.listening = False
            return
        sockets = self._server.sockets or []
        if sockets:
            self.tcp_port = sockets[0].getsockname()[1]
        self.listening = True
        log.info(
            "color server listening on %s:%s, announce udp %s",
            host,
            self.tcp_port,
            self.announce_port,
        )
        if announce:
            self._announce_task = asyncio.create_task(self._announce_loop(), name="color-announce")

    async def stop(self) -> None:
        task = self._announce_task
        self._announce_task = None
        if task is not None:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task
        server = self._server
        self._server = None
        async with self._lock:
            writer = self.writer
            self.writer = None
            self.board_ip = None
            self.server_ip = None
        _drop(writer)
        if server is not None:
            server.close()
            await server.wait_closed()
        self.listening = False

    def status(self) -> dict:
        red, green, blue = self.color
        writer = self.writer
        connected = writer is not None and not writer.is_closing()
        return {
            "listening": self.listening,
            "tcp_port": self.tcp_port,
            "announce_port": self.announce_port,
            "board_connected": connected,
            "board_ipv4": self.board_ip if connected else None,
            "server_ipv4": self.server_ip if connected else None,
            "announced": list(self.announced_ips),
            "color": {"r": red, "g": green, "b": blue},
        }

    async def set_color(self, red: int, green: int, blue: int) -> bool:
        color = (_byte(red), _byte(green), _byte(blue))
        async with self._lock:
            self.color = color
            sent = await self._write_locked()
            if sent:
                log.info("color %s %s %s -> %s", color[0], color[1], color[2], self.board_ip)
            return sent

    async def _announce_loop(self) -> None:
        while True:
            try:
                found = await asyncio.to_thread(broadcast_announce, self.tcp_port, self.announce_port)
            except asyncio.CancelledError:
                raise
            except Exception:
                log.exception("color announce failed")
                found = []
            if found != self.announced_ips:
                log.info(
                    "color announce %s tcp %s udp %s",
                    ", ".join(found) or "no interface",
                    self.tcp_port,
                    self.announce_port,
                )
            self.announced_ips = list(found)
            await asyncio.sleep(1)

    async def _client(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        peer = writer.get_extra_info("peername")
        local = writer.get_extra_info("sockname")
        async with self._lock:
            previous = self.writer
            self.writer = writer
            self.board_ip = peer[0] if peer else None
            self.server_ip = local[0] if local else None
            _prepare_socket(writer)
            if previous is not None and previous is not writer:
                _drop(previous)
            wrote = await self._write_locked()
            if wrote:
                log.info(
                    "board %s connected to %s, color %s %s %s",
                    self.board_ip,
                    self.server_ip,
                    self.color[0],
                    self.color[1],
                    self.color[2],
                )
            else:
                return
        watch = asyncio.create_task(self._watch_address(writer), name="color-address")
        try:
            while True:
                data = await reader.read(256)
                if not data:
                    break
        except Exception:
            pass
        finally:
            watch.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await watch
            board = None
            current = False
            async with self._lock:
                if self.writer is writer:
                    current = True
                    board = self.board_ip
                    self.writer = None
                    self.board_ip = None
                    self.server_ip = None
            _drop(writer)
            if current:
                log.info("board %s disconnected", board)

    async def _watch_address(self, writer: asyncio.StreamWriter) -> None:
        """Старый адрес компьютера не должен оставаться «подключённой платой»."""

        while True:
            await asyncio.sleep(self.address_check_interval)
            async with self._lock:
                if self.writer is not writer:
                    return
                if _announcement_still_matches(self.announced_ips, self.server_ip):
                    continue
                board = self.board_ip
                self.writer = None
                self.board_ip = None
                self.server_ip = None
            log.info("board %s dropped, server address changed", board)
            _drop(writer)
            return

    async def _write_locked(self) -> bool:
        writer = self.writer
        if writer is None:
            return False
        try:
            writer.write(encode_color(*self.color))
            await asyncio.wait_for(writer.drain(), 2)
            return True
        except Exception:
            log.warning("color send failed", exc_info=True)
            if self.writer is writer:
                self.writer = None
                self.board_ip = None
                self.server_ip = None
            _drop(writer)
            return False


def _byte(value: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError("color channel must be an int")
    if value < 0 or value > 255:
        raise ValueError("color channel out of range")
    return value


def _announcement_still_matches(announced: list[str], server_ip: str | None) -> bool:
    if not announced:
        return True
    return server_ip in announced


def _prepare_socket(writer: asyncio.StreamWriter) -> None:
    sock = writer.get_extra_info("socket")
    if sock is None:
        return
    _set_option(sock, socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
    _set_option(sock, socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)
    # Короткий простой, потом пара проверок. Это кадры TCP, не строки цвета.
    if hasattr(socket, "TCP_KEEPALIVE"):
        _set_option(sock, socket.IPPROTO_TCP, socket.TCP_KEEPALIVE, 1)
    if hasattr(socket, "TCP_KEEPIDLE"):
        _set_option(sock, socket.IPPROTO_TCP, socket.TCP_KEEPIDLE, 1)
    if hasattr(socket, "TCP_KEEPINTVL"):
        _set_option(sock, socket.IPPROTO_TCP, socket.TCP_KEEPINTVL, 1)
    if hasattr(socket, "TCP_KEEPCNT"):
        _set_option(sock, socket.IPPROTO_TCP, socket.TCP_KEEPCNT, 2)


def _set_option(sock: socket.socket, level: int, option: int, value: int) -> None:
    try:
        sock.setsockopt(level, option, value)
    except OSError:
        return


def _drop(writer: asyncio.StreamWriter | None) -> None:
    if writer is None:
        return
    try:
        transport = writer.transport
        if transport is not None:
            transport.abort()
            return
        writer.close()
    except Exception:
        return
