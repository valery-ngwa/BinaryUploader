"""Additional board profiles with connector aliases and physical package positions."""


def profiles(Board):
    boards = {}

    def add(
        key,
        name,
        model,
        family,
        platform,
        maker,
        package,
        cpu,
        mhz,
        flash,
        ram,
        volts,
        bits,
        rows,
        docs,
        routes=None,
        analog="",
        pwm="",
        irq="",
        reserved=None,
        warning=None,
        fw=("Arduino",),
        scope="Main headers",
        single_input=(),
        probe=False,
        chip="",
        analog_only=(),
    ):
        boards[key] = Board(
            name,
            model,
            family,
            maker,
            package,
            cpu,
            mhz,
            flash,
            ram,
            volts,
            bits,
            rows,
            "",
            routes or {},
            analog,
            pwm,
            irq,
            warning or {},
            reserved or {},
            docs,
            f"{scope}. No package map. Verify board revision and jumpers.",
            input_only=single_input,
            targets=fw,
            platform_id=platform,
            project_upload=probe,
            chip=chip,
            analog_only=analog_only,
        )

    esp = "https://docs.espressif.com/projects/esp-dev-kits/en/latest/"

    def warn(pins):
        return dict.fromkeys(pins.split(), "Boot, debug or onboard circuit")

    def reserve(pins):
        return dict.fromkeys(pins.split(), "USB, console or memory")

    add(
        "esp32-s2-saola-1",
        "ESP32-S2 Saola-1 v1.2",
        "ESP32-S2-WROOM",
        "ESP",
        "espressif32@6.12.0",
        "Espressif",
        "Module",
        "Xtensa LX7",
        240,
        "4 MB",
        "320 KB",
        "3.3",
        13,
        {
            "Left": "3V3 IO0 IO1 IO2 IO3 IO4 IO5 IO6 IO7 IO8 IO9 IO10 IO11 IO12 IO13 IO14 IO15 IO16 IO17 5V GND",
            "Right": "GND RST IO46 IO45 IO44 IO43 IO42 IO41 IO40 IO39 IO38 IO37 IO36 IO35 IO34 IO33 IO26 IO21 IO20 IO19 IO18",
        },
        esp + "esp32s2/esp32-s2-saola-1/user_guide_v1.2.html",
        {"SPI": "IO11 IO13 IO12", "I2C": "IO8 IO9", "UART1": "IO17 IO18"},
        "IO1 IO2 IO3 IO4 IO5 IO6 IO7 IO8 IO9 IO10",
        "IO1 IO2 IO4 IO5 IO6 IO7 IO8 IO9 IO10 IO11 IO12 IO13 IO14 IO15 IO16 IO17 IO18",
        "IO1 IO2 IO4 IO5 IO6 IO7",
        reserve("IO19 IO20 IO26 IO43 IO44"),
        warn("IO0 IO18 IO39 IO40 IO41 IO42 IO45 IO46"),
        ("ESP-IDF",),
        single_input=("IO46",),
        chip="esp32s2",
    )
    add(
        "esp32-c3-devkitm-1",
        "ESP32-C3 DevKitM-1",
        "ESP32-C3-MINI-1",
        "ESP",
        "espressif32@6.12.0",
        "Espressif",
        "Module",
        "RISC-V",
        160,
        "4 MB",
        "400 KB",
        "3.3",
        12,
        {
            "J1": "GND 3V3 3V3 IO2 IO3 GND RST GND IO0 IO1 IO10 GND 5V 5V GND",
            "J3": "GND IO21 IO20 GND IO9 IO8 GND IO7 IO6 IO5 IO4 GND IO18 IO19 GND",
        },
        esp + "esp32c3/esp32-c3-devkitm-1/user_guide.html",
        {"SPI": "IO7 IO5 IO6", "I2C": "IO0 IO1", "UART1": "IO10 IO3"},
        "IO0 IO1 IO2 IO3 IO4",
        "IO0 IO1 IO2 IO3 IO4 IO5 IO6 IO7 IO8 IO9 IO10",
        "IO0 IO1 IO2 IO3 IO4 IO5 IO6 IO7 IO8 IO9 IO10",
        reserve("IO18 IO19 IO20 IO21"),
        warn("IO2 IO8 IO9"),
        ("Arduino", "ESP-IDF"),
        chip="esp32c3",
    )
    add(
        "esp32-c6-devkitc-1",
        "ESP32-C6 DevKitC-1 v1.2",
        "ESP32-C6-WROOM-1 N8",
        "ESP",
        "espressif32@6.12.0",
        "Espressif",
        "Module",
        "RISC-V",
        160,
        "8 MB",
        "512 KB",
        "3.3",
        12,
        {
            "J1": "3V3 RST IO4 IO5 IO6 IO7 IO0 IO1 IO8 IO10 IO11 IO2 IO3 5V GND NC",
            "J3": "GND IO16 IO17 IO15 IO23 IO22 IO21 IO20 IO19 IO18 IO9 GND IO13 IO12 GND NC",
        },
        esp + "esp32c6/esp32-c6-devkitc-1/user_guide.html",
        {"SPI": "IO21 IO20 IO19", "I2C": "IO6 IO7", "UART1": "IO22 IO23"},
        "IO0 IO1 IO2 IO3 IO4 IO5 IO6",
        "IO0 IO1 IO2 IO3 IO6 IO7 IO10 IO11 IO18 IO19 IO20 IO21 IO22 IO23",
        "IO0 IO1 IO2 IO3 IO6 IO7 IO10 IO11",
        reserve("IO12 IO13 IO16 IO17"),
        warn("IO4 IO5 IO8 IO9 IO15"),
        ("ESP-IDF",),
        chip="esp32c6",
    )
    add(
        "nodemcuv2",
        "NodeMCU 1.0 / ESP-12E",
        "ESP8266EX",
        "ESP8266",
        "espressif8266",
        "NodeMCU",
        "QFN32",
        "Xtensa LX106",
        80,
        "4 MB",
        "80 KB",
        "3.3",
        10,
        {
            "Left": "A0 RSV RSV SD3 SD2 SD1 CMD SD0 CLK GND 3V3 EN RST GND VIN",
            "Right": "IO16 IO5 IO4 IO0 IO2 3V3 GND IO14 IO12 IO13 IO15 IO3 IO1 GND 3V3",
        },
        "https://github.com/nodemcu/nodemcu-devkit-v1.0",
        {"SPI": "IO13 IO12 IO14", "I2C": "IO4 IO5", "UART": "IO1 IO3"},
        "A0",
        "IO4 IO5 IO12 IO13 IO14",
        "IO4 IO5 IO12 IO13 IO14",
        warning=warn("IO0 IO2 IO15 IO1 IO3 IO16"),
        chip="esp8266",
        analog_only=("A0",),
    )
    analog = "A0 A1 A2 A3 A4 A5"
    digital = "D13 D12 D11 D10 D9 D8 D7 D6 D5 D4 D3 D2 D1 D0"

    def headers(top="SCL SDA", extra=""):
        return {
            "Digital": top + " AREF GND " + digital,
            "Power": "NC IOREF RST 3V3 5V GND GND VIN",
            "Analog": analog + extra,
        }

    doc = "https://docs.arduino.cc/resources/"
    for key, sku in (("leonardo", "A000057"), ("micro", "A000053")):
        rows = (
            headers()
            if key == "leonardo"
            else {
                "L": "D13 3V3 AREF A0 A1 A2 A3 A4 A5 NC NC 5V RST GND VIN D14 D15",
                "R": "D12 D11 D10 D9 D8 D7 D6 D5 D4 D3 D2 GND RST D0 D1 D17 D16",
            }
        )
        if key == "leonardo":
            rows["ICSP"] = "D14 5V D15 D16 RST GND"
        add(
            key,
            "Arduino " + key.title(),
            "ATmega32U4",
            "AVR USB",
            "atmelavr",
            "Arduino",
            "TQFP44",
            "8-bit AVR",
            16,
            "32 KB",
            "2.5 KB",
            "5",
            10,
            rows,
            doc + "pinouts/" + sku + "-full-pinout.pdf",
            {"I2C": "D2 D3", "SPI": "D16 D14 D15", "UART1": "D1 D0"},
            analog,
            "D3 D5 D6 D9 D10 D11 D13",
            "D0 D1 D2 D3 D7",
            warning=warn("D13 D17"),
        )
    add(
        "pro16MHzatmega328",
        "Arduino Pro Mini 5V 16 MHz",
        "ATmega328P",
        "AVR",
        "atmelavr",
        "Arduino",
        "TQFP32",
        "8-bit AVR",
        16,
        "32 KB",
        "2 KB",
        "5",
        10,
        {
            "L": "D0 D1 RST GND D2 D3 D4 D5 D6 D7 D8 D9",
            "R": "RAW GND RST VCC A3 A2 A1 A0 D13 D12 D11 D10",
            "Aux": "A4 A5",
        },
        "https://docs.arduino.cc/retired/boards/arduino-pro-mini/",
        {"UART": "D1 D0", "I2C": "A4 A5", "SPI": "D11 D12 D13"},
        analog,
        "D3 D5 D6 D9 D10 D11",
        "D2 D3",
        warning=warn("D0 D1 D13"),
        fw=("Arduino", "AVR C"),
        scope="5V 16MHz only, A4/A5 auxiliary pads",
    )
    add(
        "uno_r4_minima",
        "Arduino Uno R4 Minima",
        "R7FA4M1AB3CFM",
        "Renesas RA4M1",
        "renesas-ra",
        "Arduino",
        "LQFP64",
        "Cortex-M4",
        48,
        "256 KB",
        "32 KB",
        "5",
        12,
        headers(),
        doc + "pinouts/ABX00080-full-pinout.pdf",
        {"I2C": "A4 A5", "SPI": "D11 D12 D13", "UART1": "D1 D0"},
        analog,
        "D3 D5 D6 D9 D10 D11",
        "D2 D3",
        warning=warn("D13"),
        probe=True,
    )
    add(
        "due",
        "Arduino Due / Programming USB",
        "ATSAM3X8E",
        "SAM3X",
        "atmelsam",
        "Arduino",
        "LQFP144",
        "Cortex-M3",
        84,
        "512 KB",
        "96 KB",
        "3.3",
        12,
        {**headers("SCL1 SDA1", " A6 A7 A8 A9 A10 A11"), "Serial": "D14 D15 D16 D17 D18 D19 D20 D21"},
        doc + "datasheets/A000062-datasheet.pdf",
        {"I2C": "D20 D21", "UART": "D1 D0", "UART1": "D18 D19", "UART2": "D16 D17", "UART3": "D14 D15"},
        analog + " A6 A7 A8 A9 A10 A11",
        "D2 D3 D4 D5 D6 D7 D8 D9 D10 D11 D12 D13",
        "D2 D3 D4 D5",
        warning=warn("D0 D1 D13"),
        scope="D0-D21 and A0-A11 only",
    )
    for chip, speed, flash, ram, cpu in (
        ("F072RB", 48, 128, 16, "M0"),
        ("F767ZI", 216, 2048, 512, "M7"),
        ("G071RB", 64, 128, 36, "M0+"),
        ("H743ZI", 400, 2048, 512, "M7"),
        ("L476RG", 80, 1024, 96, "M4"),
    ):
        routes = {"I2C": "D14 D15"}
        if not chip.endswith("ZI"):
            routes["SPI"] = "D11 D12 D13"
        add(
            "nucleo_" + chip.lower(),
            "NUCLEO-" + chip,
            "STM32" + chip,
            "Nucleo",
            "ststm32",
            "ST",
            "LQFP144" if chip.endswith("ZI") else "LQFP64",
            "Cortex-" + cpu,
            speed,
            f"{flash} KB",
            f"{ram} KB build",
            "3.3",
            12,
            headers("D15 D14"),
            "https://www.st.com/en/evaluation-tools/nucleo-" + chip.lower() + ".html",
            routes,
            analog,
            reserved=reserve("D0 D1"),
            warning=warn("D11 D12 D13"),
            scope="Arduino D0-D15 and A0-A5 header subset",
            probe=True,
        )
    for key, model, clock, flash, ram, cpu in (
        ("pico", "RP2040", 125, 2, 264, "M0+"),
        ("pico2", "RP2350A", 150, 4, 520, "M33"),
    ):
        add(
            key,
            "Raspberry Pi Pico" + (" 2" if key == "pico2" else ""),
            model,
            "Pico",
            "pico-sdk",
            "Raspberry Pi",
            "QFN56" if key == "pico" else "QFN60",
            "Dual Cortex-" + cpu,
            clock,
            f"{flash} MB",
            f"{ram} KB",
            "3.3",
            12,
            {
                "Left": "GP0 GP1 GND GP2 GP3 GP4 GP5 GND GP6 GP7 GP8 GP9 GND GP10 GP11 GP12 GP13 GND GP14 GP15",
                "Right": "VBUS VSYS GND 3V3_EN 3V3 ADC_VREF GP28 AGND GP27 GP26 RUN GP22 GND GP21 GP20 GP19 GP18 GND GP17 GP16",
            },
            "https://www.raspberrypi.com/documentation/microcontrollers/pico-series.html",
            {
                "UART": "GP0 GP1",
                "I2C": "GP4 GP5",
                "SPI": "GP19 GP16 GP18",
                "UART1": "GP8 GP9",
                "I2C1": "GP6 GP7",
                "SPI1": "GP15 GP12 GP14",
            },
            "GP26 GP27 GP28",
            " ".join(f"GP{i}" for i in [*range(23), 26, 27, 28]),
            irq=" ".join(f"GP{i}" for i in [*range(23), 26, 27, 28]),
            fw=("Pico SDK",),
            scope="Non-W 40-pin board",
            probe=True,
        )
        b = boards[key]
        b.pads = (
            "IOVDD GP0 GP1 GP2 GP3 GP4 GP5 GP6 GP7 IOVDD GP8 GP9 GP10 GP11 "
            "GP12 GP13 GP14 GP15 TESTEN XIN XOUT IOVDD DVDD SWCLK SWDIO RUN GP16 GP17 "
            "GP18 GP19 GP20 GP21 IOVDD GP22 GP23 GP24 GP25 GP26 GP27 GP28 GP29 IOVDD "
            "ADC_AVDD VREG_VIN VREG_VOUT USB_DM USB_DP USB_VDD IOVDD DVDD QSPI_SD3 QSPI_SCLK QSPI_SD0 QSPI_SD2 QSPI_SD1 QSPI_SS_N"
            if key == "pico"
            else "IOVDD GP0 GP1 GP2 GP3 DVDD GP4 GP5 GP6 GP7 IOVDD GP8 GP9 GP10 GP11 "
            "GP12 GP13 GP14 GP15 IOVDD XIN XOUT DVDD SWCLK SWDIO RUN GP16 GP17 GP18 IOVDD "
            "GP19 GP20 GP21 GP22 GP23 GP24 GP25 IOVDD DVDD GP26 GP27 GP28 GP29 ADC_AVDD IOVDD "
            "VREG_AVDD VREG_PGND VREG_LX VREG_VIN VREG_FB USB_DM USB_DP USB_OTP_VDD QSPI_IOVDD QSPI_SD3 QSPI_SCLK QSPI_SD0 QSPI_SD2 QSPI_SD1 QSPI_SS"
        )
        b.sources = (
            "RP2040 datasheet Fig. 3" if key == "pico" else "RP2350 datasheet Fig. 2"
        ) + " / exposed center pad GND / non-W board"
    add(
        "uno_pic32",
        "chipKIT Uno32",
        "PIC32MX320F128H",
        "PIC32",
        "microchippic32",
        "Digilent",
        "TQFP64",
        "MIPS32",
        80,
        "128 KB",
        "16 KB",
        "3.3",
        10,
        {
            "D0-7": "D0 D1 D2 D3 D4 D5 D6 D7",
            "D8-13": "D8 D9 D10 D11 D12 D13 GND AREF",
            "Analog": analog,
        },
        "https://digilent.com/reference/_media/chipkit_uno32/chipkit_uno32_rm.pdf",
        {"UART": "D1 D0", "SPI": "D11 D12 D13"},
        analog,
        warning=warn("D0 D1 D13"),
        scope="Arduino-compatible D0-D13 and A0-A5 only",
        analog_only=tuple(analog.split()),
    )
    add(
        "adafruit_feather_nrf52840",
        "Feather nRF52840 Express",
        "nRF52840",
        "Nordic",
        "nordicnrf52",
        "Adafruit",
        "aQFN73",
        "Cortex-M4F",
        64,
        "1 MB",
        "256 KB",
        "3.3",
        12,
        {
            "L": "RST 3V3 AREF GND A0 A1 A2 A3 A4 A5 D26 D25 D24 D1 D0",
            "R": "VBAT EN USB D13 D12 D11 D10 D9 D6 D5 D23 D22",
        },
        "https://learn.adafruit.com/introducing-the-adafruit-nrf52840-feather/pinouts",
        {"SPI": "D25 D24 D26", "I2C": "D22 D23", "UART1": "D0 D1"},
        analog,
        "D5 D6 D9 D10 D11 D12 D13",
        scope="Feather headers, Arduino core IDs, TX D0 and RX D1",
    )

    # Physical pads, counterclockwise from pin 1. Header aliases only where routed.
    def package(key, pads, source):
        board = boards[key]
        board.pads = pads
        board.sources = board.sources.replace("No package map.", source + ".")

    for key in ("leonardo", "micro"):
        package(
            key,
            "D7 UVCC D- D+ UGND UCAP VBUS "
            + ("D17" if key == "micro" else "PB0")
            + " D15 D16 D14 D11 RST VCC GND XTAL2 XTAL1 D3 D2 D0 D1 PD5 "
            "GND AVCC D4 D12 D6 D8 D9 D10 D5 D13 HWB VCC GND A0 A1 A2 A3 A4 A5 AREF GND AVCC",
            "ATmega32U4 figure 1-1",
        )
    package(
        "pro16MHzatmega328",
        "D3 D4 GND VCC GND VCC XTAL1 XTAL2 D5 D6 D7 D8 D9 D10 D11 D12 D13 AVCC ADC6 AREF GND ADC7 A0 A1 A2 A3 A4 A5 RST D0 D1 D2",
        "ATmega328P TQFP32",
    )
    package(
        "nodemcuv2",
        "VDDA LNA VDD3P3 VDD3P3 VDD_RTC A0 EN IO16 IO14 IO12 VDDPST IO13 IO15 IO2 IO0 IO4 "
        "VDDPST SD2 SD3 CMD CLK SD0 SD1 IO5 IO3 IO1 XTAL_OUT XTAL_IN VDD VDDA RES12K RST",
        "ESP8266EX QFN32, exposed pad 33 GND",
    )
    package(
        "uno_r4_minima",
        "P400 P401 P402 VBATT VCL XCIN XCOUT VSS XTAL EXTAL VCC P411 P410 P409 P408 P407 "
        "VSS_USB USB_DM USB_DP VCC_USB USB_LDO P206 P205 P204 RES MD P200 D8 D9 D1 D0 SWCLK "
        "SWDIO D11 D12 D13 D10 P113 VCC VSS D7 D6 D2 D3 D4 D5 A4 A5 "
        "P500 P501 P502 P015 A0 P013 P012 AVCC0 AVSS0 P011 P010 P004 P003 A3 A2 A1",
        "RA4M1 hardware manual figure 1.5",
    )
    # STM32 package positions from stm32-data-generated, aliases from STM32duino variants.
    for key, pads in {
        "nucleo_f072rb": "VBAT PC13 PC14 PC15 PF0 PF1 NRST A5 A4 PC2 PC3 VSSA VDDA A0 A1 D1 D0 VSS VDD A2 D13 D12 D11 PC4 PC5 A3 PB1 PB2 D6 PB11 VSS VDD PB12 PB13 PB14 PB15 PC6 D9 PC8 PC9 D7 D8 D2 PA11 PA12 PA13 VSS VDDIO2 PA14 PA15 PC10 PC11 PC12 PD2 D3 D5 D4 D10 PB7 BOOT0 D15 D14 VSS VDD",
        "nucleo_g071rb": "PC11 PC12 PC13 PC14 PC15 VBAT VREF+ VDD VSS PF0 PF1 PF2 PC0 PC1 PC2 PC3 A0 A1 PA2 PA3 A2 D13 D12 D11 D1 D0 D10 A3 PB2 PB10 A4 A5 PB13 D6 PB15 D7 D8 PC6 D9 PD8 PD9 D2 D8 D2 PA13 PA14 PA15 PC8 PC9 PD0 PD1 PD2 PD3 PD4 PD5 PD6 D3 D5 D4 PB6 PB7 D15 D14 PC10",
        "nucleo_l476rg": "VBAT PC13 PC14 PC15 PH0 PH1 NRST A5 A4 PC2 PC3 VSSA/VREF- VDDA/VREF+ A0 A1 D1 D0 VSS VDD A2 D13 D12 D11 PC4 PC5 A3 PB1 PB2 D6 PB11 VSS VDD PB12 PB13 PB14 PB15 PC6 D9 PC8 PC9 D7 D8 D2 PA11 PA12 PA13 VSS VDDUSB PA14 PA15 PC10 PC11 PC12 PD2 D3 D5 D4 D10 PB7 BOOT0 D15 D14 VSS VDD",
        "nucleo_h743zi": "PE2 PE3 PE4 PE5 PE6 VBAT PC13 PC14 PC15 PF0 PF1 PF2 A3 PF4 A4 VSS VDD PF6 PF7 PF8 PF9 A5 PH0 PH1 NRST A1 PC1 PC2_C A2 VDD VSSA VREF+ VDDA PA0 PA1 PA2 A0 VSS VDD PA4 D13 D12 D11 PC4 PC5 PB0 PB1 PB2 PF11 D8 VSS VDD D7 D4 D2 PG0 PG1 PE7 PE8 D6 VSS VDD PE10 D5 PE12 D3 PE14 PE15 PB10 PB11 VCAP VDD PB12 PB13 PB14 PB15 PD8 PD9 PD10 PD11 PD12 PD13 VSS VDD D10 D9 PG2 PG3 PG4 PG5 PG6 PG7 PG8 VSS VDD33_USB PC6 PC7 PC8 PC9 PA8 PA9 PA10 PA11 PA12 PA13 VCAP VSS VDD PA14 PA15 PC10 PC11 PC12 PD0 PD1 PD2 PD3 PD4 PD5 VSS VDD PD6 PD7 D0 PG10 PG11 PG12 PG13 D1 VSS VDD PG15 PB3 PB4 PB5 PB6 PB7 BOOT0 D15 D14 PE0 PE1 PDR_ON VDD",
        "nucleo_f767zi": "PE2 PE3 PE4 PE5 PE6 VBAT PC13 PC14 PC15 PF0 PF1 PF2 A3 PF4 A4 VSS VDD PF6 PF7 PF8 PF9 A5 PH0 PH1 NRST A1 PC1 PC2 A2 VDD VSSA VREF+ VDDA PA0 PA1 PA2 A0 VSS VDD PA4 D13 D12 D11 PC4 PC5 PB0 PB1 PB2 PF11 D8 VSS VDD D7 D4 D2 PG0 PG1 PE7 PE8 D6 VSS VDD PE10 D5 PE12 D3 PE14 PE15 PB10 PB11 VCAP_1 VDD PB12 PB13 PB14 PB15 PD8 PD9 PD10 PD11 PD12 PD13 VSS VDD D10 D9 PG2 PG3 PG4 PG5 PG6 PG7 PG8 VSS VDDUSB PC6 PC7 PC8 PC9 PA8 PA9 PA10 PA11 PA12 PA13 VCAP_2 VSS VDD PA14 PA15 PC10 PC11 PC12 PD0 PD1 PD2 PD3 PD4 PD5 VSS VDDSDMMC PD6 PD7 D0 PG10 PG11 PG12 PG13 D1 VSS VDD PG15 PB3 PB4 PB5 PB6 PB7 BOOT0 D15 D14 PE0 PE1 PDR_ON VDD",
    }.items():
        package(key, pads, "STM32 LQFP and STM32duino variant")
    package(
        "uno_pic32",
        "RE5 RE6 RE7 D13 D12 D11 MCLR RG9 VSS VDD RB5 A1 RB3 A0 RB1 RB0 "
        "RB6 RB7 AVDD AVSS A2 RB9 A3 RB11 VSS VDD A4 RB13 A5 RB15 RF4 RF5 "
        "D1 D0 RF6 RG3 RG2 VDD RC12 RC15 VSS D2 D7 D8 RD11 D3 RC13 RC14 "
        "D5 D6 D9 D10 RD5 RD6 RD7 VCORE ENVREG RF0 D4 RE0 RE1 RE2 RE3 RE4",
        "PIC32MX DFP 1.7.380, standard SPI jumper positions",
    )
    package(
        "esp32-s2-saola-1",
        "GND 3V3 IO0 IO1 IO2 IO3 IO4 IO5 IO6 IO7 IO8 IO9 IO10 IO11 IO12 IO13 "
        "IO14 IO15 IO16 IO17 IO18 IO19 IO20 IO21 IO26 GND "
        "IO33 IO34 IO35 IO36 IO37 IO38 IO39 IO40 IO41 IO42 IO43 IO44 IO45 IO46 EN GND",
        "ESP32-S2-WROOM figure 3, center pad 43 GND",
    )
    package(
        "esp32-c6-devkitc-1",
        "GND 3V3 EN IO4 IO5 IO6 IO7 IO0 IO1 IO8 IO10 IO11 IO12 IO13 "
        "IO9 IO18 IO19 IO20 IO21 IO22 IO23 NC IO15 IO17 IO16 IO3 IO2 GND",
        "ESP32-C6-WROOM-1 figure 3-1, center pad 29 GND",
    )
    package(
        "due",
        "PB26 D1 D19 D18 D17 D16 PA14 PA15 PA17 VDDCORE VDDIO GND PD0 PD1 PD2 PD3 D14 D15 PD6 D11 D12 PD9 PA0 PA1 PA5 PA7 D0 PB28 PB29 PB30 PB31 PD10 GNDPLL VDDPLL XOUT XIN DHSDP DHSDM VBUS VBG VDDUTMI DFSDP DFSDM GNDUTMI VDDCORE JTAGSEL NRSTB XIN32 XOUT32 SHDN TST VDDBU FWUP GNDBU PC1 VDDOUT VDDIN GND PC2 PC3 VDDCORE VDDIO PC5 PC6 PC7 PC8 PC9 D13 NRST PA18 PA19 PA20 VDDANA GNDANA ADVREF PB15 PB16 A0 A1 A2 A3 A4 A5 A6 A7 D20 D21 A8 A9 A10 A11 PB21 PC11 PC12 PC13 PC14 PC15 PC16 PC17 PC18 PC19 D10 PC30 VDDCORE VDDIO GND PA21 PA25 PA26 PA27 D10 D4 PB0 PB1 PB2 PC4 PC10 PB3 PB4 PB5 PB6 PB7 PB8 VDDCORE VDDIO GND PB9 PB10 PB11 PC0 PC20 D9 D8 D7 D6 D5 D4 PC27 D3 PB14 PB22 PB23 PB24 D2",
        "SAM3X datasheet table 4-3, D4 and D10 each connect to two pads",
    )
    package(
        "adafruit_feather_nrf52840",
        "P0.31 P0.29 A4 P1.15 P1.13 DEC2 P1.10 VDD XC2 VDD DCC DEC4 VSS A2 A3 A5 P1.14 P1.12 P1.11 XC1 DEC1 P0.00 DEC3 DEC6 P0.01 VSS_PA D9 D10 ANT A0 P0.10 A1 D11 P0.09 D6 D12 DEC5 D5 P1.07 D13 P1.06 D23 P1.05 D22 P1.04 P1.03 VDD P1.02 VDDH P1.01 SWDCLK DCCH DECUSB D26 P0.16 P0.18 P0.19 P0.21 P0.23 D0 SWDIO VBUS D- D+ D25 D24 P0.17 VDD P0.20 P0.22 D1 P1.00 VDD",
        "Nordic aQFN73 table 1, die pad VSS",
    )
    boards["adafruit_feather_nrf52840"].ball_ids = (
        "A8 A10 A12 A14 A16 A18 A20 A22 A23 B1 B3 B5 B7 B9 B11 B13 B15 B17 B19 B24 C1 D2 D23 E24 F2 F23 G1 H2 H23 J1 J24 K2 L1 L24 M2 N1 N24 P2 P23 R1 R24 T2 T23 U1 U24 V23 W1 W24 Y2 Y23 AA24 AB2 AC5 AC9 AC11 AC13 AC15 AC17 AC19 AC21 AC24 AD2 AD4 AD6 AD8 AD10 AD12 AD14 AD16 AD18 AD20 AD22 AD23"
    )
    package(
        "esp32-c3-devkitm-1",
        "GND GND 3V3 NC IO2 IO3 NC EN NC NC GND IO0 IO1 GND NC IO10 NC IO4 IO5 IO6 IO7 IO8 IO9 NC "
        "NC IO18 IO19 NC NC IO20 IO21 NC NC NC NC " + " ".join(["GND"] * 13),
        "ESP32-C3-MINI-1 figure 3-1, center and corner pads 49-53 GND",
    )
    return boards
