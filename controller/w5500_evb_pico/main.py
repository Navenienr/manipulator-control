"""Клиент цвета: DHCP, UDP-объявление компьютера, свой TCP, WS2812 и OLED.

Компьютер раз в секунду шлёт широковещательно «COLOR 1 <ipv4> <tcp-порт>».
Плата сама открывает к нему TCP и читает строки «R G B».
"""

import errno
import gc
import time

import config
import network
import rp2
from machine import I2C, Pin, SPI

try:
    import socket
except ImportError:
    import usocket as socket

try:
    from ssd1306 import SSD1306_I2C
except ImportError:
    SSD1306_I2C = None


ip_addr = "0.0.0.0"
server_ip = ""
rgb_r = 0
rgb_g = 0
rgb_b = 0
link_state = "boot"
nic = None
spi = None
sm = None
oled = None
ignored = 0
udp_waits = 0


@rp2.asm_pio(
    sideset_init=rp2.PIO.OUT_LOW,
    out_shiftdir=rp2.PIO.SHIFT_LEFT,
    autopull=True,
    pull_thresh=24,
)
def ws2812():
    t1 = 2
    t2 = 5
    t3 = 3
    wrap_target()
    label("bitloop")
    out(x, 1).side(0)[t3 - 1]
    jmp(not_x, "do_zero").side(1)[t1 - 1]
    jmp("bitloop").side(1)[t2 - 1]
    label("do_zero")
    nop().side(0)[t2 - 1]
    wrap()


def clamp_255(value):
    if value < 0:
        return 0
    if value > 255:
        return 255
    return value


def clip(text):
    text = str(text)
    if len(text) > 16:
        return text[:16]
    return text


def draw_oled():
    if oled is None:
        return
    try:
        shown_server = server_ip if server_ip else "----"
        oled.fill(0)
        oled.text(clip(ip_addr), 0, 0)
        oled.text(clip(shown_server), 0, 8)
        oled.text(clip("R%03d G%03d B%03d" % (rgb_r, rgb_g, rgb_b)), 0, 16)
        oled.text(clip(link_state), 0, 24)
        oled.show()
    except Exception as exc:
        print("oled", exc)


def set_rgb(r, g, b):
    global rgb_r, rgb_g, rgb_b
    r = clamp_255(r)
    g = clamp_255(g)
    b = clamp_255(b)
    rgb_r = r
    rgb_g = g
    rgb_b = b
    if sm is not None:
        # PIO забирает 24 бита слева: сначала G, потом R, потом B.
        sm.put((g << 24) | (r << 16) | (b << 8))
        time.sleep_us(80)
    print("rgb", r, g, b)
    draw_oled()


def start_led():
    global sm
    sm = None
    try:
        rp2.StateMachine(0).active(0)
    except Exception:
        pass
    try:
        sm = rp2.StateMachine(0, ws2812, freq=8_000_000, sideset_base=Pin(config.RGB_PIN))
        sm.active(1)
    except Exception as exc:
        print("pio", exc)
        sm = None


def start_oled():
    global oled
    oled = None
    if SSD1306_I2C is None:
        print("oled driver missing")
        return
    try:
        i2c = I2C(
            config.OLED_I2C_ID,
            sda=Pin(config.OLED_SDA),
            scl=Pin(config.OLED_SCL),
            freq=400000,
        )
        oled = SSD1306_I2C(
            config.OLED_WIDTH,
            config.OLED_HEIGHT,
            i2c,
            addr=config.OLED_ADDR,
        )
    except Exception as exc:
        print("oled init", exc)
        oled = None


def timed_out(exc):
    number = exc.args[0] if exc.args else None
    if number == getattr(errno, "ETIMEDOUT", None):
        return True
    if number in (110, 116):
        return True
    text = str(exc).lower()
    return "timed out" in text or "etimedout" in text


def valid_ipv4(ip):
    parts = ip.split(".")
    if len(parts) != 4:
        return False
    for part in parts:
        if not part.isdigit():
            return False
        if len(part) > 1 and part[0] == "0":
            return False
        number = int(part)
        if number < 0 or number > 255:
            return False
    return True


def server_ip_ok(ip):
    if not valid_ipv4(ip):
        return False
    if ip == ip_addr:
        return False
    first = int(ip.split(".", 1)[0])
    if first == 0 or first == 127 or first >= 224:
        return False
    return True


def parse_announce(data):
    try:
        text = data.decode("ascii").strip()
        parts = text.split()
        if len(parts) != 4:
            return None
        if parts[0] != config.ANNOUNCE_MAGIC or parts[1] != config.ANNOUNCE_VERSION:
            return None
        port = int(parts[3])
    except Exception:
        return None
    if port < 1 or port > 65535 or not server_ip_ok(parts[2]):
        return None
    return parts[2], port


def note_ignore(data):
    global ignored
    if ignored >= 3:
        return
    ignored += 1
    print("udp ignore", data[:48])


def network_up():
    if nic is None:
        return False
    try:
        if nic.status() == 0 or not nic.isconnected():
            return False
        addr = nic.ifconfig()[0]
    except Exception:
        return False
    return addr not in ("", "0.0.0.0")


def refresh_ip():
    global ip_addr
    if not network_up():
        return
    try:
        ip_addr = nic.ifconfig()[0]
    except Exception as exc:
        print("ip", exc)


def pulse_rst():
    rst = Pin(config.W5500_RST, Pin.OUT)
    rst.value(0)
    time.sleep_ms(100)
    rst.value(1)
    time.sleep_ms(200)


def request_dhcp():
    try:
        nic.ipconfig(dhcp4=True)
    except Exception as exc:
        print("dhcp4", exc)
        return False
    return True


def restart_eth():
    # active(True) дёргает RST и гасит PHY. Так можно делать, только пока линка нет.
    try:
        nic.active(False)
    except Exception as exc:
        print("eth off", exc)
    time.sleep_ms(200)
    try:
        nic.active(True)
    except Exception as exc:
        print("eth on", exc)
        return False
    return True


def eth_connect():
    global nic, spi, ip_addr, link_state, server_ip
    server_ip = ""
    if nic is None:
        link_state = "dhcp"
        ip_addr = "0.0.0.0"
        draw_oled()
        print("eth init")
        try:
            pulse_rst()
            if spi is None:
                spi = SPI(
                    config.SPI_ID,
                    baudrate=config.SPI_BAUDRATE,
                    sck=Pin(config.SPI_SCK),
                    mosi=Pin(config.SPI_MOSI),
                    miso=Pin(config.SPI_MISO),
                )
            nic = network.WIZNET5K(spi, Pin(config.W5500_CS), Pin(config.W5500_RST))
            nic.active(True)
        except Exception as exc:
            print("eth on", exc)
            nic = None
            link_state = "no eth"
            draw_oled()
            return

    # Пока PHY молчит, ждём. Сброс чипа в момент появления линка снова роняет его,
    # и плата навсегда остаётся на «link down».
    phase = ""
    quiet = 0
    dhcp_started = None
    restarted = time.ticks_ms()
    while not network_up():
        try:
            phy = nic.status()
        except Exception as exc:
            print("phy", exc)
            phy = 0
        now = time.ticks_ms()
        if phy == 0:
            if phase != "down":
                print("link down")
                phase = "down"
                quiet = 0
                ip_addr = "0.0.0.0"
                link_state = "link down"
                draw_oled()
            else:
                quiet += 1
                if quiet % 15 == 0:
                    print("link down")
            if time.ticks_diff(now, restarted) > 8000:
                print("eth restart")
                restart_eth()
                restarted = time.ticks_ms()
                dhcp_started = None
                phase = ""
            time.sleep_ms(300)
            continue
        if phy == 1:
            # Линк есть, а интерфейс погашен. Один сброс, потом снова ждём PHY.
            if time.ticks_diff(now, restarted) > 2000:
                print("eth restart", phy)
                restart_eth()
                restarted = time.ticks_ms()
                dhcp_started = None
                phase = ""
            time.sleep_ms(300)
            continue
        if phase != "dhcp":
            print("link up", phy)
            phase = "dhcp"
            link_state = "dhcp"
            draw_oled()
            dhcp_started = None
        if dhcp_started is None or time.ticks_diff(now, dhcp_started) > config.DHCP_TIMEOUT_MS:
            if dhcp_started is not None:
                print("dhcp timeout")
            print("dhcp start")
            request_dhcp()
            dhcp_started = time.ticks_ms()
        time.sleep_ms(200)
    refresh_ip()
    print("dhcp", ip_addr, nic.ifconfig())
    link_state = "udp wait"
    draw_oled()


def close_sock(sock):
    if sock is None:
        return
    try:
        sock.close()
    except Exception:
        pass


def open_udp():
    gc.collect()
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    except OSError:
        pass
    try:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
    except OSError as exc:
        print("broadcast opt", exc)
    # 0.0.0.0, иначе lwIP не отдаёт широковещательные кадры сокету на своём IP.
    try:
        sock.bind(("0.0.0.0", config.ANNOUNCE_PORT))
    except OSError as exc:
        print("bind", exc)
        sock.bind((ip_addr, config.ANNOUNCE_PORT))
    sock.settimeout(1)
    print("udp", ip_addr, config.ANNOUNCE_PORT)
    return sock


def poll_announce(udp):
    global udp_waits
    try:
        got = udp.recvfrom(256)
    except OSError as exc:
        if timed_out(exc):
            udp_waits += 1
            if udp_waits % 5 == 0:
                print("udp wait", ip_addr)
            return None
        raise
    if not got:
        return None
    data = got[0]
    if not data:
        return None
    udp_waits = 0
    found = parse_announce(data)
    if found:
        print("announce", found[0], found[1])
        return found
    note_ignore(data)
    return None


def apply_color_line(raw):
    try:
        text = raw.decode("ascii").strip()
    except Exception:
        return
    parts = text.split()
    if len(parts) != 3:
        return
    try:
        r = int(parts[0])
        g = int(parts[1])
        b = int(parts[2])
    except Exception:
        return
    set_rgb(r, g, b)


def tcp_session(ip, port):
    global link_state, server_ip
    gc.collect()
    sock = socket.socket()
    try:
        sock.settimeout(5)
        server_ip = ip
        link_state = "tcp..."
        draw_oled()
        print("tcp connect", ip, port)
        sock.connect((ip, port))
        print("tcp up", ip, port)
        link_state = "tcp ok"
        draw_oled()
        sock.settimeout(1)
        buf = b""
        while network_up():
            try:
                chunk = sock.recv(128)
            except OSError as exc:
                if timed_out(exc):
                    continue
                print("tcp down", exc)
                return
            if chunk is None:
                continue
            if not chunk:
                print("tcp down")
                return
            buf += chunk
            if len(buf) > 256 and b"\n" not in buf:
                buf = b""
                continue
            while b"\n" in buf:
                line, buf = buf.split(b"\n", 1)
                apply_color_line(line)
        print("tcp down link")
    finally:
        close_sock(sock)


def session():
    global server_ip, link_state
    refresh_ip()
    server_ip = ""
    link_state = "udp wait"
    draw_oled()
    udp = open_udp()
    try:
        while network_up():
            found = poll_announce(udp)
            if not found:
                continue
            ip, port = found
            try:
                tcp_session(ip, port)
            except OSError as exc:
                print("tcp down", exc)
            server_ip = ""
            link_state = "udp wait"
            draw_oled()
    finally:
        close_sock(udp)


def main():
    import machine

    try:
        uid = machine.unique_id().hex()
    except Exception:
        uid = ""
    print("w5500 color", uid)
    start_led()
    start_oled()
    set_rgb(0, 0, 0)
    while True:
        try:
            if not network_up():
                eth_connect()
                if not network_up():
                    time.sleep_ms(1000)
                    continue
            session()
        except Exception as exc:
            print("loop", exc)
            time.sleep_ms(1000)


main()
