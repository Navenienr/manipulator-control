"""Короткий кадр «помигать». Плата принимает его по UDP, это не команда движения."""

import socket
import struct

MAGIC = b"ARMC"
VERSION = 1
BLINK = 1
PORT = 37021


def encode_blink() -> bytes:
    return struct.pack(">4sBB", MAGIC, VERSION, BLINK)


def send_blink(ipv4: str, port: int = PORT) -> None:
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.sendto(encode_blink(), (ipv4, port))
    finally:
        sock.close()
