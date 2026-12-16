"""TCP-приём платы и широковещательное объявление сервера цвета."""

import asyncio
import contextlib
import logging
import socket
import time

from robot_pc.link.color import (
    ANNOUNCE_PORT,
    HELLO_PORT,
    TCP_PORT,
    broadcast_announce,
    code_ok,
    encode_code,
    encode_color,
    encode_reset,
    encode_want,
    exchange,
    local_ips_for_dest,
    parse_hello,
    parse_reply,
)

log = logging.getLogger(__name__)


class ColorHub:
    def __init__(
        self,
        tcp_port: int = TCP_PORT,
        announce_port: int = ANNOUNCE_PORT,
        hello_port: int | None = HELLO_PORT,
        address_check_interval: float = 1.0,
        board_ttl: float = 5.0,
        announce_interval: float = 1.0,
    ) -> None:
        self.tcp_port = tcp_port
        self.announce_port = announce_port
        self.hello_port = hello_port
        self.address_check_interval = address_check_interval
        self.board_ttl = board_ttl
        self.announce_interval = announce_interval
        self.color = (0, 0, 0)
        self.writer: asyncio.StreamWriter | None = None
        self.board_ip: str | None = None
        self.server_ip: str | None = None
        self.announced_ips: list[str] = []
        self.listening = False
        self.guard = False
        self.expected_ip: str | None = None
        self.pending_id: str | None = None
        self.pending_action: str | None = None
        self.pending_ip: str | None = None
        self.pending_at: float | None = None
        self.pair_hold = 60.0
        self.auth_result: str | None = None
        self._boards: dict[str, dict[str, float | str]] = {}
        self._admit = 0
        self._conn_admit = 0
        self._server: asyncio.AbstractServer | None = None
        self._announce_task: asyncio.Task[None] | None = None
        self._hello: asyncio.DatagramTransport | None = None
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
        await self._listen_hello(host)

    async def _listen_hello(self, host: str) -> None:
        if self.hello_port is None:
            return
        loop = asyncio.get_running_loop()
        try:
            transport, _protocol = await loop.create_datagram_endpoint(
                lambda: _HelloProtocol(self),
                local_addr=(host, self.hello_port),
            )
        except OSError:
            log.exception("color hello port %s is busy", self.hello_port)
            return
        self._hello = transport
        sock = transport.get_extra_info("socket")
        if sock is not None:
            self.hello_port = sock.getsockname()[1]
        log.info("color hello listening on %s:%s", host, self.hello_port)

    async def stop(self) -> None:
        task = self._announce_task
        self._announce_task = None
        if task is not None:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task
        hello = self._hello
        self._hello = None
        if hello is not None:
            hello.close()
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
            "hello_port": self.hello_port,
            "boards": self._board_rows(),
            "pending_id": self.pending_id,
            "pending_action": self.pending_action,
            "auth_result": self.auth_result,
            "color": {"r": red, "g": green, "b": blue},
        }

    def note_hello(
        self,
        board_id: str,
        ipv4: str,
        *,
        source_ip: str | None = None,
        via_ip: str | None = None,
    ) -> None:
        reach = source_ip or ipv4
        previous = self._boards.get(board_id)
        entry: dict[str, float | str] = {"ip": reach, "claimed": ipv4, "seen": time.monotonic()}
        if via_ip:
            entry["via"] = via_ip
        self._boards[board_id] = entry
        if previous is None or previous.get("ip") != reach or previous.get("claimed") != ipv4:
            log.info("board hello %s %s via %s", board_id, reach, via_ip or "?")

    async def begin_pair(self, board_id: str, action: str) -> str:
        if action not in ("connect", "reset") or not code_ok(board_id):
            raise ValueError("bad pair request")
        async with self._lock:
            item = self._fresh_board(board_id)
            if item is None:
                return "missing"
            dest = str(item["ip"])
            writer = self.writer
            self.writer = None
            self.board_ip = None
            self.server_ip = None
            self.guard = True
            self._admit += 1
            self.expected_ip = None
            self.pending_id = None
            self.pending_action = None
            self.pending_ip = None
            self.pending_at = None
        _drop(writer)
        if writer is not None:
            await asyncio.sleep(0.6)
        via = str(item.get("via") or "")
        reply = await self._ask(dest, encode_want(board_id), via)
        parsed = parse_reply(reply)
        if parsed == ("READY", board_id):
            self.pending_id = board_id
            self.pending_action = action
            self.pending_ip = dest
            self.pending_at = time.monotonic()
            self.auth_result = "ready"
            return "ready"
        self.auth_result = "silent"
        return "silent"

    async def submit_pair(self, board_id: str, code: str) -> str:
        if not code_ok(board_id) or not code_ok(code):
            raise ValueError("bad code")
        if self.pending_id != board_id or self.pending_action not in ("connect", "reset"):
            return "idle"
        item = self._fresh_board(board_id)
        if item is None:
            return "missing"
        action = self.pending_action
        dest = str(item["ip"])
        if action == "connect":
            self._admit += 1
            self.expected_ip = dest
            payload = encode_code(board_id, code)
        else:
            payload = encode_reset(board_id, code)
        via = str(item.get("via") or "")
        reply = await self._ask(dest, payload, via)
        parsed = parse_reply(reply)
        if action == "connect" and parsed == ("OK", board_id):
            self.pending_id = None
            self.pending_action = None
            self.pending_ip = None
            self.pending_at = None
            self.auth_result = "ok"
            return "ok"
        self.expected_ip = None
        if action == "reset" and parsed is not None and parsed[0] == "NEW":
            self.pending_id = None
            self.pending_action = None
            self.pending_ip = None
            self.pending_at = None
            self.auth_result = "reset"
            self._boards.pop(board_id, None)
            self.note_hello(parsed[1], dest)
            return "reset"
        if parsed is not None and parsed[0] == "DENY" and parsed[1] == board_id:
            self.auth_result = "deny"
            self.pending_at = time.monotonic()
            return "deny"
        self.auth_result = "silent"
        return "silent"

    async def _ask(self, dest: str, payload: bytes, via: str = "") -> bytes | None:
        local_ips = self._exchange_locals(dest, via or None)
        for local_ip in local_ips:
            for _ in range(2):
                reply = await asyncio.to_thread(
                    exchange,
                    local_ip,
                    dest,
                    self.announce_port,
                    payload,
                )
                if reply is not None:
                    return reply
        return None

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
            await asyncio.sleep(self.announce_interval)

    async def _client(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        peer = writer.get_extra_info("peername")
        local = writer.get_extra_info("sockname")
        peer_ip = peer[0] if peer else None
        async with self._lock:
            if self.guard and peer_ip != self.expected_ip:
                reject = True
            else:
                reject = False
                previous = self.writer
                self.writer = writer
                self._conn_admit = self._admit
                self.board_ip = peer_ip
                self.server_ip = local[0] if local else None
                _prepare_socket(writer)
                if previous is not None and previous is not writer:
                    _drop(previous)
                wrote = await self._write_locked()
        if reject:
            log.info("tcp %s refused", peer_ip)
            _drop(writer)
            return
        if not wrote:
            return
        log.info(
            "board %s connected to %s, color %s %s %s",
            self.board_ip,
            self.server_ip,
            self.color[0],
            self.color[1],
            self.color[2],
        )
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
                    if self._conn_admit == self._admit:
                        self.expected_ip = None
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


    def _board_rows(self) -> list[dict[str, object]]:
        now = time.monotonic()
        rows: list[dict[str, object]] = []
        stale: list[str] = []
        for board_id, item in self._boards.items():
            fresh = now - float(item["seen"]) <= self.board_ttl
            connected = self.writer is not None and self.board_ip == item["ip"]
            if not fresh and not connected and not self._pair_holds(board_id):
                stale.append(board_id)
                continue
            shown = item.get("claimed") or item["ip"]
            rows.append({"id": board_id, "ipv4": shown, "connected": bool(connected)})
        for board_id in stale:
            self._boards.pop(board_id, None)
        if (
            self.pending_id
            and self.pending_ip
            and self._pair_holds(self.pending_id)
            and all(row["id"] != self.pending_id for row in rows)
        ):
            rows.append({"id": self.pending_id, "ipv4": self.pending_ip, "connected": False})
        rows.sort(key=lambda row: str(row["id"]))
        return rows

    def _pair_holds(self, board_id: str) -> bool:
        if self.pending_id != board_id or self.pending_at is None:
            return False
        return time.monotonic() - self.pending_at <= self.pair_hold

    def _fresh_board(self, board_id: str) -> dict[str, float | str] | None:
        item = self._boards.get(board_id)
        fresh = item is not None and time.monotonic() - float(item["seen"]) <= self.board_ttl
        connected = item is not None and self.writer is not None and self.board_ip == item["ip"]
        if item is not None and (fresh or connected or self._pair_holds(board_id)):
            return item
        if self._pair_holds(board_id) and self.pending_ip:
            return {"ip": self.pending_ip, "seen": time.monotonic()}
        return None

    def _exchange_locals(self, dest: str, via: str | None) -> list[str]:
        ordered = local_ips_for_dest(dest, self.announced_ips, server_ip=self.server_ip)
        if via in ("", "0.0.0.0"):
            via = None
        if not via:
            return ordered
        if via in ordered:
            return [via, *[ip for ip in ordered if ip != via]]
        return [via, *ordered]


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


class _HelloProtocol(asyncio.DatagramProtocol):
    def __init__(self, hub: ColorHub) -> None:
        self.hub = hub
        self.transport: asyncio.DatagramTransport | None = None

    def connection_made(self, transport) -> None:
        self.transport = transport

    def datagram_received(self, data: bytes, addr) -> None:
        parsed = parse_hello(data)
        if parsed is None:
            return
        board_id, board_ip = parsed
        via_ip = None
        if self.transport is not None:
            local = self.transport.get_extra_info("sockname")
            if local is not None and local[0] not in ("0.0.0.0", ""):
                via_ip = local[0]
        self.hub.note_hello(
            board_id,
            board_ip or addr[0],
            source_ip=addr[0],
            via_ip=via_ip,
        )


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
