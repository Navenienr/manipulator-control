"""Клиент цвета: DHCP, объявление компьютера, код с экрана, свой TCP, WS2812 и OLED.

Компьютер шлёт «COLOR 1 <ipv4> <tcp-порт>». Плата отвечает своим номером.
TCP открывается после второго кода, который виден только на экране.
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
server_port = 0
board_id = ""
challenge = ""
challenge_at = 0
rgb_r = 0
rgb_g = 0
rgb_b = 0
link_state = "boot"
nic = None
spi = None
sm = None
oled = None
ignored = 0
_button_down = False
_button_check = 0
_bootsel_broken = False


def bootsel_down():
    # Кнопка сидит на CS флеша. Свой вызов rp2 на это время гасит прерывания.
    # Ручное чтение регистра без этого подвешивает плату, и она перестаёт отвечать на код.
    global _bootsel_broken
    if _bootsel_broken:
        return 0
    try:
        return 1 if rp2.bootsel_button() else 0
    except Exception as exc:
        _bootsel_broken = True
        print("bootsel", exc)
        return 0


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
        oled.fill(0)
        if challenge:
            oled.text(clip(board_id), 0, 0)
            oled.text(clip(challenge), 0, 8)
            oled.text(clip("enter code"), 0, 16)
            oled.text(clip(ip_addr), 0, 24)
        else:
            oled.text(clip(ip_addr), 0, 0)
            oled.text(clip(board_id if board_id else "--------"), 0, 8)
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


def same_subnet(a, b):
    if not valid_ipv4(a) or not valid_ipv4(b):
        return False
    return a.rsplit(".", 1)[0] == b.rsplit(".", 1)[0]


def take_announce(ip):
    # Чужое объявление с Wi‑Fi не должно затирать сервер в той же подсети, что и плата.
    if not server_ip:
        return True
    if same_subnet(server_ip, ip_addr) and not same_subnet(ip, ip_addr):
        return False
    return True


def code_ok(code):
    if len(code) != 8:
        return False
    for char in code:
        if char not in config.CODE_ALPHABET:
            return False
    return True


def make_code():
    import os

    alphabet = config.CODE_ALPHABET
    limit = len(alphabet)
    span = (256 // limit) * limit
    chars = []
    while len(chars) < 8:
        value = os.urandom(1)[0]
        if value >= span:
            continue
        chars.append(alphabet[value % limit])
    return "".join(chars)


def save_board_id(code):
    with open(config.ID_FILE, "w") as handle:
        handle.write(code)


def load_board_id():
    try:
        with open(config.ID_FILE) as handle:
            code = handle.read().strip()
    except Exception:
        code = ""
    if code_ok(code):
        return code
    code = make_code()
    save_board_id(code)
    return code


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
            poll_id_button()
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
        poll_id_button()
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


def poll_packet(udp):
    try:
        got = udp.recvfrom(256)
    except OSError as exc:
        if timed_out(exc):
            return None
        raise
    if not got or not got[0]:
        return None
    return got


def send_text(udp, dest, text):
    try:
        udp.sendto(text.encode("ascii"), dest)
    except Exception as exc:
        print("udp send", exc)
        return False
    return True


def send_hello(udp):
    if not server_ip or not board_id:
        return
    send_text(udp, (server_ip, config.HELLO_PORT), "HELLO 1 %s %s" % (board_id, ip_addr))


def fresh_challenge():
    global challenge, challenge_at, link_state
    challenge = make_code()
    challenge_at = time.ticks_ms()
    link_state = "enter code"


def show_challenge():
    print("challenge", challenge)
    draw_oled()


def clear_challenge():
    global challenge, link_state
    challenge = ""
    if link_state == "enter code":
        link_state = "udp wait"
    draw_oled()


def poll_id_button(udp=None):
    global _button_down, board_id, _button_check
    now = time.ticks_ms()
    if time.ticks_diff(now, _button_check) < 300:
        return False
    _button_check = now
    pressed = bootsel_down() == 1
    if pressed:
        time.sleep_ms(20)
        pressed = bootsel_down() == 1
    if not pressed:
        _button_down = False
        return False
    if _button_down:
        return False
    _button_down = True
    new_id = make_code()
    try:
        save_board_id(new_id)
    except Exception as exc:
        print("id save", exc)
        return False
    board_id = new_id
    clear_challenge()
    print("board id", board_id)
    print("id button")
    draw_oled()
    if udp is not None:
        send_hello(udp)
    return True


def challenge_alive():
    if not challenge:
        return False
    if time.ticks_diff(time.ticks_ms(), challenge_at) > config.CHALLENGE_MS:
        clear_challenge()
        return False
    return True


def remember_server(ip, port):
    global server_ip, server_port
    if ip != server_ip or port != server_port:
        print("announce", ip, port)
    server_ip = ip
    server_port = port


def handle_packet(udp, data, addr):
    found = parse_announce(data)
    if found:
        ip, port = found
        if take_announce(ip):
            remember_server(ip, port)
        send_hello(udp)
        challenge_alive()
        return None
    try:
        parts = data.decode("ascii").strip().split()
    except Exception:
        note_ignore(data)
        return None
    if len(parts) < 3 or parts[1] != config.ANNOUNCE_VERSION or parts[2] != board_id:
        if parts and parts[0] in ("WANT", "CODE", "RESET"):
            return None
        note_ignore(data)
        return None
    verb = parts[0]
    if verb == "WANT" and len(parts) == 3:
        fresh_challenge()
        send_text(udp, addr, "READY 1 " + board_id)
        show_challenge()
        return None
    if verb == "CODE" and len(parts) == 4:
        if challenge_alive() and parts[3] == challenge and server_ip and server_port:
            send_text(udp, addr, "OK 1 " + board_id)
            print("pair ok", board_id)
            clear_challenge()
            return server_ip, server_port
        fresh_challenge()
        send_text(udp, addr, "DENY 1 " + board_id)
        print("pair deny")
        show_challenge()
        return None
    if verb == "RESET" and len(parts) == 4:
        if challenge_alive() and parts[3] == challenge:
            return "reset", addr
        fresh_challenge()
        send_text(udp, addr, "DENY 1 " + board_id)
        print("pair deny")
        show_challenge()
        return None
    note_ignore(data)
    return None


def apply_reset(udp, addr):
    global board_id
    new_id = make_code()
    try:
        save_board_id(new_id)
    except Exception as exc:
        print("id save", exc)
        fresh_challenge()
        send_text(udp, addr, "DENY 1 " + board_id)
        return
    board_id = new_id
    clear_challenge()
    print("board id", board_id)
    send_text(udp, addr, "NEW 1 " + board_id)
    send_hello(udp)
    draw_oled()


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
            if poll_id_button():
                return True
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
    global server_ip, server_port, link_state
    refresh_ip()
    server_ip = ""
    server_port = 0
    link_state = "udp wait"
    draw_oled()
    udp = open_udp()
    try:
        while network_up():
            got = poll_packet(udp)
            action = None
            if got:
                action = handle_packet(udp, got[0], got[1])
            else:
                challenge_alive()
            if action:
                if action[0] == "reset":
                    apply_reset(udp, action[1])
                else:
                    ip, port = action
                    try:
                        if tcp_session(ip, port):
                            send_hello(udp)
                    except OSError as exc:
                        print("tcp down", exc)
                    link_state = "udp wait"
                    draw_oled()
            poll_id_button(udp)
    finally:
        close_sock(udp)


def main():
    import machine

    try:
        uid = machine.unique_id().hex()
    except Exception:
        uid = ""
    global board_id
    print("w5500 color", uid)
    board_id = load_board_id()
    print("board id", board_id)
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
