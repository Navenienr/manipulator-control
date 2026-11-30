import socket
import struct

from robot_pc.link.blink import BLINK, MAGIC, PORT, VERSION, encode_blink, send_blink


def test_blink_packet_matches_the_firmware_header():
    assert encode_blink() == struct.pack(">4sBB", MAGIC, VERSION, BLINK)
    assert PORT == 37021


def test_blink_datagram_reaches_the_given_address():
    receiver = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    receiver.bind(("127.0.0.1", 0))
    receiver.settimeout(1)
    port = receiver.getsockname()[1]
    try:
        send_blink("127.0.0.1", port)
        payload, address = receiver.recvfrom(32)
    finally:
        receiver.close()
    assert payload == encode_blink()
    assert address[0] == "127.0.0.1"
