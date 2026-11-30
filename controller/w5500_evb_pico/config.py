"""Пины W5500-EVB-Pico. Адрес компьютера сюда не пишется: его приносит UDP-объявление."""

# W5500, SPI0
SPI_ID = 0
SPI_SCK = 2
SPI_MOSI = 3
SPI_MISO = 4
W5500_CS = 5
W5500_RST = 6
SPI_BAUDRATE = 5_000_000

DHCP_TIMEOUT_MS = 15000

# WS2812, один светодиод, порядок GRB
RGB_PIN = 16

# OLED SSD1306 128x32, I2C1
OLED_I2C_ID = 1
OLED_SDA = 26
OLED_SCL = 27
OLED_ADDR = 0x3C
OLED_WIDTH = 128
OLED_HEIGHT = 32

# Плата слушает этот UDP-порт. TCP-порт компьютера приходит в объявлении.
ANNOUNCE_PORT = 37220
ANNOUNCE_MAGIC = "COLOR"
ANNOUNCE_VERSION = "1"

# Ответ «я здесь» уходит на этот порт компьютера. Сам код с экрана туда не кладётся.
HELLO_PORT = 37222
ID_FILE = "board_id.txt"
CHALLENGE_MS = 60000

# Восемь знаков. Цифры и латиница обоих регистров, без похожих 0 O 1 I l.
CODE_ALPHABET = "23456789ABCDEFGHJKLMNPQRSTWXYZabcdefghijkmnopqrstwxyz"
