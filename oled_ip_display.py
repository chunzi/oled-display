#!/usr/bin/env python3
"""Display the current Raspberry Pi IP address on an I2C OLED."""

import os
import fcntl
import socket
import subprocess
import time
from dataclasses import dataclass
from typing import List, Optional, Tuple

try:
    from PIL import Image, ImageDraw, ImageFont
except ImportError:  # pragma: no cover - reported clearly at runtime
    Image = ImageDraw = ImageFont = None

try:
    import smbus
except ImportError:  # pragma: no cover - reported clearly at runtime
    smbus = None


WIDTH = int(os.environ.get("OLED_WIDTH", "128"))
HEIGHT = int(os.environ.get("OLED_HEIGHT", "64"))
I2C_BUS = int(os.environ.get("OLED_I2C_BUS", "1"))
I2C_ADDR = int(os.environ.get("OLED_I2C_ADDR", "0x3c"), 0)
DRIVER = os.environ.get("OLED_DRIVER", "ssd1306").lower()
REFRESH_SECONDS = int(os.environ.get("OLED_REFRESH_SECONDS", "30"))
SHT30_I2C_BUS = int(os.environ.get("SHT30_I2C_BUS", "3"))
SHT30_I2C_ADDR = int(os.environ.get("SHT30_I2C_ADDR", "0x44"), 0)
PAGE_SECONDS = int(os.environ.get("OLED_PAGE_SECONDS", "5"))
OLED_I2C_CHUNK = max(1, min(16, int(os.environ.get("OLED_I2C_CHUNK", "1"))))


@dataclass(frozen=True)
class Address:
    interface: str
    ip: str


@dataclass(frozen=True)
class Environment:
    temperature_c: float
    humidity_pct: float


def run_ip_addr() -> str:
    return subprocess.check_output(
        ["ip", "-o", "-4", "addr", "show", "scope", "global"],
        text=True,
        stderr=subprocess.DEVNULL,
    )


def parse_ip_addr(output: str) -> List[Address]:
    addresses = []
    for line in output.splitlines():
        parts = line.split()
        if len(parts) < 4 or parts[2] != "inet":
            continue
        ip = parts[3].split("/", 1)[0]
        addresses.append(Address(interface=parts[1], ip=ip))
    return addresses


def choose_ip(addresses: List[Address]) -> Optional[Address]:
    if not addresses:
        return None

    preferred_prefixes = ("wlan", "eth", "usb", "en")
    for prefix in preferred_prefixes:
        for address in addresses:
            if address.interface.startswith(prefix):
                return address
    return addresses[0]


def get_ip_address() -> Address:
    try:
        selected = choose_ip(parse_ip_addr(run_ip_addr()))
        if selected:
            return selected
    except Exception:
        pass

    # Fallback for minimal systems where the `ip` command is unavailable.
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.connect(("8.8.8.8", 80))
        return Address(interface="net", ip=sock.getsockname()[0])
    except Exception:
        return Address(interface="offline", ip="No network")
    finally:
        sock.close()


class Oled:
    def __init__(self, bus_id: int, address: int, width: int, height: int, driver: str):
        if Image is None:
            raise RuntimeError("Missing dependency: install python3-pil")

        self.bus = make_i2c_bus(bus_id, address)
        self.address = address
        self.width = width
        self.height = height
        self.pages = height // 8
        self.driver = driver
        self.column_offset = 2 if driver == "sh1106" else 0
        self.init_display()

    def command(self, *values: int) -> None:
        for value in values:
            self.bus.write_byte_data(self.address, 0x00, value)

    def data(self, values: List[int]) -> None:
        for start in range(0, len(values), OLED_I2C_CHUNK):
            self.bus.write_i2c_block_data(self.address, 0x40, values[start : start + OLED_I2C_CHUNK])

    def init_display(self) -> None:
        multiplex = self.height - 1
        compins = 0x12 if self.height == 64 else 0x02
        self.command(
            0xAE,
            0xD5,
            0x80,
            0xA8,
            multiplex,
            0xD3,
            0x00,
            0x40,
            0x8D,
            0x14,
            0x20,
            0x00,
            0xA1,
            0xC8,
            0xDA,
            compins,
            0x81,
            0xCF,
            0xD9,
            0xF1,
            0xDB,
            0x40,
            0xA4,
            0xA6,
            0xAF,
        )
        self.clear()

    def clear(self) -> None:
        image = Image.new("1", (self.width, self.height), 0)
        self.show(image)

    def show(self, image) -> None:
        image = image.convert("1")
        pixels = image.load()
        for page in range(self.pages):
            if self.driver == "sh1106":
                column = self.column_offset
                self.command(0xB0 + page, 0x00 + (column & 0x0F), 0x10 + (column >> 4))
            else:
                self.command(0xB0 + page, 0x00, 0x10)

            row = []
            for x in range(self.width):
                value = 0
                for bit in range(8):
                    y = page * 8 + bit
                    if y < self.height and pixels[x, y]:
                        value |= 1 << bit
                row.append(value)
            self.data(row)


class LinuxI2CBus:
    I2C_SLAVE = 0x0703

    def __init__(self, bus_id: int, address: int):
        self.file = open(f"/dev/i2c-{bus_id}", "rb+", buffering=0)
        fcntl.ioctl(self.file, self.I2C_SLAVE, address)

    def write_byte_data(self, address: int, register: int, value: int) -> None:
        self.file.write(bytes((register, value)))

    def write_i2c_block_data(self, address: int, register: int, values: List[int]) -> None:
        self.file.write(bytes((register, *values)))

    def write_raw(self, values: List[int]) -> None:
        self.file.write(bytes(values))

    def read_raw(self, length: int) -> bytes:
        return self.file.read(length)


def make_i2c_bus(bus_id: int, address: int):
    if smbus is not None:
        return smbus.SMBus(bus_id)
    return LinuxI2CBus(bus_id, address)


def crc8_sht30(data: bytes) -> int:
    crc = 0xFF
    for value in data:
        crc ^= value
        for _ in range(8):
            if crc & 0x80:
                crc = ((crc << 1) ^ 0x31) & 0xFF
            else:
                crc = (crc << 1) & 0xFF
    return crc


def read_sht30() -> Optional[Environment]:
    try:
        bus = make_i2c_bus(SHT30_I2C_BUS, SHT30_I2C_ADDR)
        if hasattr(bus, "write_raw"):
            bus.write_raw([0x2C, 0x06])
            time.sleep(0.02)
            data = bus.read_raw(6)
        else:
            bus.write_i2c_block_data(SHT30_I2C_ADDR, 0x2C, [0x06])
            time.sleep(0.02)
            data = bytes(bus.read_i2c_block_data(SHT30_I2C_ADDR, 0x00, 6))

        if len(data) != 6:
            return None
        if crc8_sht30(data[0:2]) != data[2] or crc8_sht30(data[3:5]) != data[5]:
            return None

        raw_temperature = (data[0] << 8) | data[1]
        raw_humidity = (data[3] << 8) | data[4]
        temperature = -45 + (175 * raw_temperature / 65535.0)
        humidity = 100 * raw_humidity / 65535.0
        return Environment(temperature_c=temperature, humidity_pct=humidity)
    except Exception:
        return None


def font(size: int):
    for path in (
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    ):
        if os.path.exists(path):
            return ImageFont.truetype(path, size)
    return ImageFont.load_default()


def render_ip(address: Address):
    image = Image.new("1", (WIDTH, HEIGHT), 0)
    draw = ImageDraw.Draw(image)

    if HEIGHT <= 32:
        label_font = font(9)
        ip_font = font(16 if len(address.ip) <= 15 else 13)

        draw.text((0, 0), address.interface, font=label_font, fill=255)
        draw.line((0, 10, WIDTH - 1, 10), fill=255)
        draw.text((0, 13), address.ip, font=ip_font, fill=255)
        return image

    title_font = font(12)
    ip_font = font(19 if len(address.ip) <= 15 else 15)
    small_font = font(10)

    draw.text((0, 0), "Raspberry Pi", font=title_font, fill=255)
    draw.line((0, 15, WIDTH - 1, 15), fill=255)
    draw.text((0, 22), address.ip, font=ip_font, fill=255)
    draw.text((0, HEIGHT - 12), address.interface, font=small_font, fill=255)
    return image


def render_dashboard(address: Address, environment: Optional[Environment]):
    image = Image.new("1", (WIDTH, HEIGHT), 0)
    draw = ImageDraw.Draw(image)

    if HEIGHT <= 32:
        ip_font = font(10)
        value_font = font(18)
        label_font = font(8)
        temperature = "--.-"
        humidity = "--.-"
        if environment:
            temperature = f"{environment.temperature_c:.1f}"
            humidity = f"{environment.humidity_pct:.0f}"

        draw.text((0, 0), address.ip, font=ip_font, fill=255)

        draw.text((0, 13), f"{temperature}°C", font=value_font, fill=255)
        draw.text((80, 13), f"{humidity}%", font=value_font, fill=255)
        return image

    if environment:
        title_font = font(11)
        value_font = font(15)
        small_font = font(10)
        draw.text((0, 0), address.ip, font=title_font, fill=255)
        draw.line((0, 14, WIDTH - 1, 14), fill=255)
        draw.text((0, 18), f"T {environment.temperature_c:.1f} C", font=value_font, fill=255)
        draw.text((0, 38), f"H {environment.humidity_pct:.1f} %", font=value_font, fill=255)
        draw.text((92, 52), address.interface, font=small_font, fill=255)
        return image

    return render_ip(address)


def render_environment(environment: Environment):
    image = Image.new("1", (WIDTH, HEIGHT), 0)
    draw = ImageDraw.Draw(image)

    if HEIGHT <= 32:
        value_font = font(14)
        draw.text((0, 0), f"Temp {environment.temperature_c:4.1f} C", font=value_font, fill=255)
        draw.text((0, 16), f"Hum  {environment.humidity_pct:4.1f} %", font=value_font, fill=255)
        return image

    title_font = font(12)
    value_font = font(18)
    draw.text((0, 0), "Environment", font=title_font, fill=255)
    draw.line((0, 15, WIDTH - 1, 15), fill=255)
    draw.text((0, 22), f"{environment.temperature_c:.1f} C", font=value_font, fill=255)
    draw.text((0, 44), f"{environment.humidity_pct:.1f} %", font=value_font, fill=255)
    return image


def render(address: Address, environment: Optional[Environment]):
    return render_dashboard(address, environment)


def main() -> None:
    display = Oled(I2C_BUS, I2C_ADDR, WIDTH, HEIGHT, DRIVER)
    while True:
        environment = read_sht30()
        display.show(render(get_ip_address(), environment))
        time.sleep(min(REFRESH_SECONDS, PAGE_SECONDS))


if __name__ == "__main__":
    main()
