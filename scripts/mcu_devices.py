"""Board connector maps and conservative, generator-backed capabilities.
Rows are physical connector order, not a device package number or a GPIO ID.
"""

from dataclasses import dataclass, field


@dataclass
class Board:
    name: str
    model: str
    family: str
    maker: str
    package: str
    cpu: str
    mhz: int
    flash: str
    ram: str
    volts: str
    adc_bits: int
    rows: dict
    pads: str
    routes: dict
    analog: str
    pwm: str
    irq: str
    warning: dict
    reserved: dict
    docs: str
    sources: str
    input_only: tuple = ()
    clocks: tuple = ()
    targets: tuple = ()
    platform_id: str = ""
    project_upload: bool = False
    chip: str = ""
    analog_only: tuple = ()
    ball_ids: str = ""
    places: tuple = ()  # Contacts of an own board: (x, y, contact, signal)
    pins: list = field(init=False)

    def __post_init__(self):
        self.rows = {k: v.split() for k, v in self.rows.items()}
        self.pins = list(
            dict.fromkeys(
                p
                for row in self.rows.values()
                for p in row
                if (p.startswith(("D", "A", "IO", "PA", "PB", "PC", "GP")) and p[-1].isdigit())
            )
        )
        self.clocks = self.clocks or (self.mhz,)

    @property
    def frameworks(self):
        return self.targets or {"ESP": ("Arduino", "ESP-IDF"), "STM32": ("Arduino", "STM32Cube")}.get(
            self.family, ("Arduino", "AVR C")
        )

    @property
    def platform(self):
        return (
            self.platform_id
            or {"ESP": "espressif32@6.12.0", "AVR": "atmelavr", "STM32": "ststm32"}[self.family]
        )

    def position(self, pin):
        if self.family == "Pico" and not self.places:
            return ", ".join(
                str(i if k == "Left" else 41 - i)
                for k, row in self.rows.items()
                for i, p in enumerate(row, 1)
                if p == pin
            )
        return ", ".join(
            f"{k}.{i}" for k, row in self.rows.items() for i, p in enumerate(row, 1) if p == pin
        )

    def summary(self):
        pwm = " / PWM" if self.pwm else ""
        return (
            f"{self.maker}  /  {self.family}\n{self.name}\n{self.model}  ·  {self.package}\n"
            f"{self.cpu}  ·  {self.mhz} MHz\nFlash {self.flash}  ·  RAM {self.ram}\n"
            f"{self.volts} V logic  ·  ADC {self.adc_bits} bit\n"
            f"{sum(len(v) for v in self.rows.values())} header contacts  ·  {len(self.pins)} signal names\n"
            f"{', '.join(self.routes)}{pwm}\n{', '.join(self.frameworks)}"
        )

    def modes(self, p, framework):
        if p not in self.pins or p in self.reserved:
            return []
        if p in self.analog_only:
            return ["ADC"]
        modes = ["Input"]
        if p not in self.input_only:
            modes.append("Output")
            if self.family in ("ESP", "STM32", "Nucleo"):
                modes.append("Open drain")
        if p in self.analog.split():
            modes.append("ADC")
        if self.family == "ESP" and not self.chip and framework == "Arduino":
            touch = (
                "IO0 IO2 IO4 IO12 IO13 IO14 IO15 IO27 IO32 IO33"
                if self.model == "ESP32-WROOM-32"
                else seq("IO", 1, 15)
            )
            if p in touch.split():
                modes.append("Touch")
        if framework in ("Arduino", "ESP-IDF", "Pico SDK"):
            if p in self.pwm.split():
                modes.append("PWM")
            if self.model == "ESP32-WROOM-32" and p in ("IO25", "IO26"):
                modes.append("DAC")
        if self.family == "AVR" and p in ("A6", "A7") and "Nano" in self.name:
            return ["ADC"]
        return modes


def restricted(pins, reason):
    return dict.fromkeys(pins.split(), reason)


def seq(prefix, start, stop):
    return " ".join(f"{prefix}{i}" for i in range(start, stop))


def avr(mega=False, nano=False):
    sku = "A000067" if mega else "A000005" if nano else "A000066"
    name = "Arduino Mega 2560 R3" if mega else "Arduino Nano Classic" if nano else "Arduino Uno R3"
    rows = {
        "Power": "NC IOREF RST 3V3 5V GND GND VIN",
        "Analog": seq("A", 0, 16 if mega else 6),
        "Digital": "SCL SDA AREF GND " + " ".join(f"D{i}" for i in reversed(range(14))),
    }
    pads = "RST D0 D1 D2 D3 D4 VCC GND XTAL1 XTAL2 D5 D6 D7 D8 D9 D10 D11 D12 D13 AVCC AREF GND A0 A1 A2 A3 A4 A5"
    if nano:
        rows = {
            "L": "D13 3V3 AREF A0 A1 A2 A3 A4 A5 A6 A7 5V RST GND VIN",
            "R": "D12 D11 D10 D9 D8 D7 D6 D5 D4 D3 D2 GND RST D0 D1",
        }
        pads = "D3 D4 GND VCC GND VCC XTAL1 XTAL2 D5 D6 D7 D8 D9 D10 D11 D12 D13 AVCC A6 AREF GND A7 A0 A1 A2 A3 A4 A5 RST D0 D1 D2"
    routes = {"I2C": "A4 A5", "SPI": "D11 D12 D13", "UART": "D1 D0"}
    if mega:
        rows.update(
            {
                "Serial": seq("D", 14, 22),
                "Even": "5V " + " ".join(f"D{i}" for i in range(22, 54, 2)) + " GND",
                "Odd": "5V " + " ".join(f"D{i}" for i in range(23, 54, 2)) + " GND",
            }
        )
        routes = {
            "I2C": "D20 D21",
            "SPI": "D51 D50 D52",
            "UART": "D1 D0",
            "UART1": "D18 D19",
            "UART2": "D16 D17",
            "UART3": "D14 D15",
        }
        pads = (
            "D4 D0 D1 PE2 D5 D2 D3 PE6 PE7 VCC GND D17 D16 PH2 D6 D7 D8 D9 PH7 D53 D52 D51 D50 D10 D11 "
            "D12 D13 PG3 PG4 RST VCC GND XTAL2 XTAL1 D49 D48 D47 D46 D45 D44 D43 D42 D21 D20 D19 D18 PD4 PD5 PD6 D38 "
            "D41 D40 D37 D36 D35 D34 D33 D32 D31 D30 VCC GND D15 D14 PJ2 PJ3 PJ4 PJ5 PJ6 D39 D29 D28 D27 D26 D25 "
            "D24 D23 D22 PJ7 VCC GND A15 A14 A13 A12 A11 A10 A9 A8 A7 A6 A5 A4 A3 A2 A1 A0 AREF GND AVCC"
        )
    return Board(
        name + " / " + sku,
        "ATmega2560" if mega else "ATmega328P",
        "AVR",
        "Arduino",
        "TQFP100" if mega else "TQFP32" if nano else "PDIP28",
        "8-bit AVR",
        16,
        "256 KB" if mega else "32 KB",
        "8 KB" if mega else "2 KB",
        "5",
        10,
        rows,
        pads,
        routes,
        seq("A", 0, 16 if mega else 8 if nano else 6),
        seq("D", 2, 14) + " D44 D45 D46" if mega else "D3 D5 D6 D9 D10 D11",
        "D2 D3 D18 D19 D20 D21" if mega else "D2 D3",
        {"D13": "Onboard LED", **restricted("D0 D1", "USB serial / bootloader")},
        {},
        f"https://docs.arduino.cc/resources/pinouts/{sku}-full-pinout.pdf",
        "Arduino full pinout " + sku + "; Microchip ATmega datasheet; standard Arduino AVR core",
    )


def s3_variant(suffix):
    octal = suffix in ("N16R8", "N32R8V")
    board = esp(True, octal)
    board.name = "ESP32-S3-DevKitC-1 v1.1 " + suffix
    board.targets = ("ESP-IDF", "Arduino")
    board.model = "ESP32-S3-WROOM-1-" + suffix
    board.flash = "16 MB"
    board.sources = "WROOM-1 " + suffix + " / 16 MB quad flash"
    if suffix == "N16R2":
        board.ram = "512 KB + 2 MB PSRAM"
        board.sources += ", 2 MB quad PSRAM at 80 MHz"
    elif suffix == "N16R8":
        board.sources += ", 8 MB octal PSRAM at 80 MHz. GPIO35-37 reserved."
    elif suffix == "N32R8V":
        board.flash = "32 MB"
        board.model = "ESP32-S3-WROOM-2-N32R8V"
        board.sources = (
            "WROOM-2 N32R8V / 32 MB octal flash and 8 MB octal PSRAM. GPIO47/48 reserved (1.8 V)."
        )
        board.docs = "https://www.espressif.com/sites/default/files/documentation/esp32-s3-wroom-2_datasheet_en_0.pdf"
        board.pads = board.pads.replace("IO35 IO36 IO37", "NC NC NC")
        for row in board.rows.values():
            row[:] = ["NC" if x in ("IO35", "IO36", "IO37") else x for x in row]
        board.pins = [p for p in board.pins if p not in ("IO35", "IO36", "IO37")]
        board.reserved.update(restricted("IO47 IO48", "1.8 V only - reserved"))
    else:
        board.sources += ", no PSRAM"
    return board


def esp(s3=False, psram=False):
    if s3:
        rows = {
            "J1": "3V3 3V3 RST IO4 IO5 IO6 IO7 IO15 IO16 IO17 IO18 IO8 IO3 IO46 IO9 IO10 IO11 IO12 IO13 IO14 5V GND",
            "J3": "GND IO43 IO44 IO1 IO2 IO42 IO41 IO40 IO39 IO38 IO37 IO36 IO35 IO0 IO45 IO48 IO47 IO21 IO20 IO19 GND GND",
        }
        pads = (
            "GND 3V3 EN IO4 IO5 IO6 IO7 IO15 IO16 IO17 IO18 IO8 IO19 IO20 IO3 IO46 IO9 IO10 IO11 IO12 IO13 IO14 IO21 "
            "IO47 IO48 IO45 IO0 IO35 IO36 IO37 IO38 IO39 IO40 IO41 IO42 IO44 IO43 IO2 IO1 GND"
        )
        routes = {"I2C": "IO8 IO9", "SPI": "IO11 IO13 IO12", "UART1": "IO17 IO18", "TWAI": "IO6 IO7"}
        warnings = {
            **restricted("IO0 IO3 IO45 IO46", "Boot strap"),
            **restricted("IO39 IO40 IO41 IO42", "JTAG"),
            "IO38": "Onboard RGB LED",
        }
        reserved = restricted("IO19 IO20 IO43 IO44", "USB / programming console")
        if psram:
            reserved.update(restricted("IO35 IO36 IO37", "Octal PSRAM"))
        analog = seq("IO", 1, 11)
        url = "esp32s3/esp32-s3-devkitc-1/user_guide_v1.1.html"
    else:
        rows = {
            "J2": "3V3 EN IO36 IO39 IO34 IO35 IO32 IO33 IO25 IO26 IO27 IO14 IO12 GND IO13 IO9 IO10 IO11 5V",
            "J3": "GND IO23 IO22 IO1 IO3 IO21 GND IO19 IO18 IO5 IO17 IO16 IO4 IO0 IO2 IO15 IO8 IO7 IO6",
        }
        pads = (
            "GND 3V3 EN IO36 IO39 IO34 IO35 IO32 IO33 IO25 IO26 IO27 IO14 IO12 GND IO13 IO9 IO10 IO11 "
            "IO6 IO7 IO8 IO15 IO2 IO0 IO4 IO16 IO17 IO5 IO18 IO19 NC IO21 IO3 IO1 IO22 IO23 GND"
        )
        routes = {
            "I2C": "IO21 IO22",
            "SPI": "IO23 IO19 IO18",
            "UART2": "IO17 IO16",
            "TWAI": "IO25 IO26",
        }
        warnings = {
            **restricted("IO0 IO2 IO5 IO12 IO15", "Boot strap"),
            **restricted("IO14 IO13", "JTAG"),
        }
        reserved = {
            **restricted(seq("IO", 6, 12), "Connected to flash"),
            **restricted("IO1 IO3", "USB serial"),
        }
        analog = "IO32 IO33 IO34 IO35 IO36 IO39"
        url = "esp32/esp32-devkitc/user_guide.html"
    inputs = ("IO46",) if s3 else ("IO34", "IO35", "IO36", "IO39")
    pins = " ".join(
        p for row in rows.values() for p in row.split() if p.startswith("IO") and p not in reserved
    )
    return Board(
        (
            "ESP32-S3-DevKitC-1 v1.1 N8R8"
            if psram
            else "ESP32-S3-DevKitC-1 v1.1 N8" if s3 else "ESP32 DevKitC V4"
        ),
        "ESP32-S3-WROOM-1-N8R8" if psram else "ESP32-S3-WROOM-1-N8" if s3 else "ESP32-WROOM-32",
        "ESP",
        "Espressif",
        "Module 40" if s3 else "Module 38",
        "Xtensa LX7" if s3 else "Xtensa LX6",
        240,
        "8 MB" if s3 else "4 MB",
        "512 KB + 8 MB PSRAM" if psram else "512 KB" if s3 else "520 KB",
        "3.3",
        12,
        rows,
        pads,
        routes,
        analog,
        " ".join(p for p in pins.split() if p not in inputs),
        pins,
        warnings,
        reserved,
        "https://docs.espressif.com/projects/esp-dev-kits/en/latest/" + url,
        (
            "N8R8 with 8 MB flash and 8 MB octal PSRAM. GPIO35-37 reserved."
            if psram
            else "Espressif DevKit guide and WROOM module datasheet; ADC1 only, no PSRAM"
        ),
        inputs,
        (80, 160, 240),
        targets=("ESP-IDF", "Arduino") if psram else (),
    )


def stm(black=False):
    first = "VBAT PC13 PC14 PC15 NRST PA0 PA1 PA2 PA3 PA4 PA5 PA6 PA7 PB0 PB1 PB2 PB10 3V3 GND 5V"
    second = "PB12 PB13 PB14 PB15 PA8 PA9 PA10 PA11 PA12 PA15 PB3 PB4 PB5 PB6 PB7 PB8 PB9 5V GND 3V3"
    rows = (
        {"H1": " ".join(reversed(first.split())), "H2": second}
        if black
        else {
            "H1": "VBAT PC13 PC14 PC15 PA0 PA1 PA2 PA3 PA4 PA5 PA6 PA7 PB0 PB1 PB10 PB11 NRST 3V3 GND GND",
            "H2": " ".join(reversed(second.split())),
        }
    )
    pads = (
        "VBAT PC13 PC14 PC15 XTAL1 XTAL2 NRST VSSA VDDA PA0 PA1 PA2 PA3 PA4 PA5 PA6 PA7 PB0 PB1 PB2 PB10 "
        + ("VCAP VSS" if black else "PB11 VSS")
        + " VDD PB12 PB13 PB14 PB15 PA8 PA9 PA10 PA11 PA12 PA13 VSS VDD PA14 PA15 PB3 PB4 PB5 PB6 PB7 BOOT0 PB8 PB9 VSS VDD"
    )
    return Board(
        "WeAct Black Pill V1.2" if black else "Blue Pill / reference headers",
        "STM32F401CCU6" if black else "STM32F103C8T6",
        "STM32",
        "STMicroelectronics",
        "UFQFPN48" if black else "LQFP48",
        "Cortex-M4F" if black else "Cortex-M3",
        84 if black else 72,
        "256 KB" if black else "64 KB",
        "64 KB" if black else "20 KB",
        "3.3",
        12,
        rows,
        pads,
        {"I2C": "PB7 PB6", "SPI": "PA7 PA6 PA5", "UART": "PA9 PA10"},
        seq("PA", 0, 8) + " PB0 PB1",
        "PA0 PA1 PA2 PA3 PA6 PA7 PA8 PA9 PA10 PB0 PB1 PB6 PB7 PB8 PB9",
        " ".join(rows.values()),
        {
            "PC13": "Active-low LED",
            "PB2": "BOOT1",
            "PA0": "Check user button",
            **restricted("PA4 PA5 PA6 PA7", "Check optional SPI flash" if black else "SPI1 pins"),
        },
        {
            **restricted("PA11 PA12", "USB"),
            **restricted("PC14 PC15", "Crystal"),
            **restricted("PA15 PB3 PB4", "Debug / JTAG"),
        },
        "https://www.st.com/resource/en/datasheet/"
        + ("stm32f401cc" if black else "stm32f103c8")
        + ".pdf",
        "ST datasheet; STM32-base "
        + ("WeAct Black Pill V1.2" if black else "Blue Pill")
        + " headers. Verify clone and oscillator.",
    )


BOARDS = {
    "esp32dev": esp(),
    "esp32-s3-devkitc-1": esp(True),
    "esp32-s3-devkitc-1-n8r8": esp(True, True),
    **{"esp32-s3-devkitc-1-" + v.lower(): s3_variant(v) for v in ("N16", "N16R2", "N16R8", "N32R8V")},
    "uno": avr(),
    "megaatmega2560": avr(mega=True),
    "nanoatmega328": avr(nano=True),
    "bluepill_f103c8": stm(),
    "blackpill_f401cc": stm(True),
}

from mcu_extra import profiles

BOARDS.update(profiles(Board))
