"""Opt-in Arduino drivers. Only known dependencies and checked values enter source files."""

DRIVERS = {
    "OLED display": ("SSD1306", "adafruit/Adafruit SSD1306@2.5.13"),
    "I2C LCD": ("PCF8574 16x2", "marcoschwartz/LiquidCrystal_I2C@1.1.4"),
    "SPI TFT display": ("ILI9341", "adafruit/Adafruit ILI9341@1.6.2"),
    "Touchscreen controller": (
        "XPT2046",
        "paulstoffregen/XPT2046_Touchscreen@0.0.0-alpha+sha.26b691b2c8",
    ),
    "SD card module": ("SD", "arduino-libraries/SD@1.3.0"),
    "RFID module": ("MFRC522", "miguelbalboa/MFRC522@1.4.12"),
    "Servo motor": ("Servo", "arduino-libraries/Servo@1.2.2"),
}


def supported(kind, b):
    if b.targets and b.family != "AVR":
        return False
    if kind == "Servo motor":
        return b.family == "AVR"
    if kind == "SD card module":
        return b.family in ("AVR", "ESP")
    return kind in DRIVERS


def validate(d, b, error):
    seen = set()
    for c in d["components"]:
        if not c.get("driver"):
            continue
        kind = c["type"]
        p = c["pin"]
        o = c.get("options", {})
        if not supported(kind, b):
            error(p, "No automatic driver for this board and part.")
            continue
        if kind in ("OLED display", "SPI TFT display", "Touchscreen controller"):
            if o.get("controller", "").upper() != DRIVERS[kind][0]:
                error(p, "Driver needs " + DRIVERS[kind][0] + ".")
        size = (o.get("width"), o.get("height"))
        if kind == "OLED display" and size not in (("128", "64"), ("128", "32"), ("96", "16")):
            error(p, "Choose an SSD1306 panel size.")
        if kind == "SPI TFT display" and size != ("240", "320"):
            error(p, "ILI9341 requires native 240 x 320 and separate rotation.")
        if kind == "SD card module" and kind in seen:
            error(p, "Only one SD instance is supported.")
        if kind == "Servo motor":
            if d["system"].get("timer_hz"):
                error(p, "Servo and Timer1 cannot be combined in this generator.")
            for pin in ("D44", "D45", "D46") if b.model == "ATmega2560" else ("D9", "D10"):
                if d["pins"].get(pin, {}).get("mode") == "PWM":
                    error(pin, "Servo reserves this PWM timer.")
        seen.add(kind)


def libraries(d, b):
    deps = []
    for c in d["components"]:
        if not c.get("driver"):
            continue
        kind = c["type"]
        if kind == "SD card module" and b.family == "ESP":
            continue
        deps.append(DRIVERS[kind][1])
    return "lib_deps =\n" + "".join(f"    {dep}\n" for dep in dict.fromkeys(deps)) if deps else ""


def generate(i, c, head, init, d):
    if not c.get("driver"):
        return
    kind = c["type"]
    obj = f"bf_part_{i}"
    cs = f"bf_cs_{i}"
    opts = c.get("options", {})
    rst = f"bf_reset_{i}" if opts.get("RESET") else "-1"
    if kind == "OLED display":
        head.extend(
            [
                "#include <Adafruit_SSD1306.h>",
                f"Adafruit_SSD1306 {obj}(bf_width_{i},bf_height_{i},&Wire,{rst});",
                f"bool {obj}_ready;",
            ]
        )
        init.append(f"{obj}_ready={obj}.begin(SSD1306_SWITCHCAPVCC,bf_address_{i},true,false);")
        init.append(f"if ({obj}_ready) {obj}.setRotation(bf_rotation_{i}/90);")
    elif kind == "I2C LCD":
        head.extend(
            ["#include <LiquidCrystal_I2C.h>", f"LiquidCrystal_I2C {obj}(bf_address_{i},16,2);"]
        )
        init.append(f"{obj}.init(); {obj}.backlight();")
    elif kind == "SPI TFT display":
        head.extend(["#include <Adafruit_ILI9341.h>", f"Adafruit_ILI9341 {obj}({cs},bf_dc_{i},{rst});"])
        init.append(f"{obj}.begin({d['buses']['SPI']['rate']}); {obj}.setRotation(bf_rotation_{i}/90);")
    elif kind == "Touchscreen controller":
        irq = f",bf_irq_{i}" if opts.get("IRQ") else ""
        head.extend(["#include <XPT2046_Touchscreen.h>", f"XPT2046_Touchscreen {obj}({cs}{irq});"])
        init.append(f"{obj}.begin();")
    elif kind == "SD card module":
        head.extend(["#include <SD.h>", f"bool {obj}_ready;"])
        init.append(f"{obj}_ready=SD.begin({cs});")
    elif kind == "RFID module":
        head.extend(["#include <MFRC522.h>", f"MFRC522 {obj}({cs},0xff);"])
        init.append(f"{obj}.PCD_Init();")
    elif kind == "Servo motor":
        head.extend(["#include <Servo.h>", f"Servo {obj};"])
        pin = c["pin"][1:] if c["pin"].startswith("D") else c["pin"]
        init.append(f"{obj}.attach({pin});")
