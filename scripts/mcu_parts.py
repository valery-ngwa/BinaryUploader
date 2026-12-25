"""Opt-in Arduino drivers. Only known dependencies and checked values enter source files."""

import mcu_catalog
import mcu_driver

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
    "BME280 sensor": ("Adafruit BME280", "adafruit/Adafruit BME280 Library@2.2.4"),
    "DHT11 sensor": ("DHT", "adafruit/DHT sensor library@1.4.6"),
    "DHT22 sensor": ("DHT", "adafruit/DHT sensor library@1.4.6"),
    "DS18B20 sensor": ("DallasTemperature", "milesburton/DallasTemperature@3.9.1"),
}
# Readings of each sensor as (option, unit, driver call), and its shortest sampling interval in ms.
SENSORS = {
    "BME280 sensor": (
        [
            ("temperature", "C", "readTemperature()"),
            ("humidity", "%", "readHumidity()"),
            ("pressure", "hPa", "readPressure() / 100.0f"),
        ],
        100,
    ),
    "DHT11 sensor": ([("temperature", "C", "readTemperature()"), ("humidity", "%", "readHumidity()")], 1000),
    "DHT22 sensor": ([("temperature", "C", "readTemperature()"), ("humidity", "%", "readHumidity()")], 2000),
    "DS18B20 sensor": ([("temperature", "C", "getTempCByIndex(0)")], 1000),
}
SCALES = ("1", "10", "100")
SCREENS = {"OLED display": 4, "I2C LCD": 2}  # Lines that can show a variable.


def bound(c):
    """(option, unit, call, variable ID) of each reading that goes to a variable."""
    if mcu_driver.KEY in c:
        return mcu_driver.bound(c)
    o = c.get("options", {})
    return [(*r, o[r[0]]) for r in SENSORS.get(c["type"], ([], 0))[0] if o.get(r[0])]


def lines(c):
    """Variable IDs shown on a display."""
    o = c.get("options", {})
    return [o[f"line{n}"] for n in range(1, SCREENS.get(c["type"], 0) + 1) if o.get(f"line{n}")]


def _check_links(d, c, error):
    p, o = c["pin"], c.get("options", {})
    known = {v["id"]: v for v in d.get("variables", [])}
    for value in [b[3] for b in bound(c)] + lines(c):
        if value not in known:
            error(p, f"{c['type']} uses a variable that no longer exists.")
    if c["type"] not in SENSORS:
        return
    targets = [b[3] for b in bound(c)]
    if any(known.get(t, {}).get("type", "Whole number") != "Whole number" for t in targets):
        error(p, "Store sensor readings in Whole number variables.")
    if len(set(targets)) != len(targets):
        error(p, "Use a separate variable for each reading.")
    if c.get("driver") and not targets:
        error(p, f"Choose a variable for a reading of the {c['type']}.")
    shortest = SENSORS[c["type"]][1]
    every = o.get("interval", str(max(2000, shortest)))
    if not every.isdecimal() or not shortest <= int(every) <= 86400000:
        error(p, f"Use a sampling interval from {shortest} ms to one day.")
    if o.get("scale", "1") not in SCALES:
        error(p, "Multiply readings by 1, 10 or 100.")
    if "button" in d["pins"].get(p, {}):
        error(p, "Remove the button behaviour from the sensor pin.")
    if c["type"] == "BME280 sensor" and c["value"].lower() not in ("0x76", "0x77"):
        error(p, "A BME280 uses address 0x76 or 0x77.")


def supported(kind, b):
    if kind in SENSORS:
        return b.family in ("AVR", "AVR USB", "ESP")
    if b.targets and b.family != "AVR":
        return False
    if kind == "Servo motor":
        return b.family == "AVR"
    if kind == "SD card module":
        return b.family in ("AVR", "ESP")
    return kind in DRIVERS


def validate(d, b, error, warn=lambda pin, text: None):
    seen = set()
    owners = {}
    for c in d["components"]:
        if mcu_driver.KEY in c:
            mcu_driver.validate(d, c, b, error, warn)
        else:
            _check_links(d, c, error)
        for *_, value in bound(c) if c.get("driver") else ():
            if value in owners:
                error(c["pin"], "Two sensors write the same variable.")
            owners[value] = c
    for c in d["components"]:
        if not c.get("driver") or mcu_driver.KEY in c:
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
    deps = [text for text, _, _ in mcu_catalog.requirements(d, b)]
    return "lib_deps =\n" + "".join(f"    {dep}\n" for dep in deps) if deps else ""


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
    elif kind == "BME280 sensor":
        head.extend(["#include <Adafruit_BME280.h>", f"Adafruit_BME280 {obj};"])
    elif kind in ("DHT11 sensor", "DHT22 sensor"):
        head.extend(["#include <DHT.h>", f"DHT {obj}({_number(c['pin'])}, {kind[:5]});"])
        init.append(f"{obj}.begin();")
    elif kind == "DS18B20 sensor":
        head.extend(
            [
                "#include <OneWire.h>\n#include <DallasTemperature.h>",
                f"OneWire bf_wire_{i}({_number(c['pin'])});\nDallasTemperature {obj}(&bf_wire_{i});",
            ]
        )
        # A conversion runs in the background and is read at the next interval.
        init.append(f"{obj}.begin(); {obj}.setWaitForConversion(false); {obj}.requestTemperatures();")
    elif kind == "Servo motor":
        head.extend(["#include <Servo.h>", f"Servo {obj};"])
        init.append(f"{obj}.attach({_number(c['pin'])});")


def _number(pin):
    return pin[1:] if pin.startswith("D") else pin.removeprefix("IO")


def services(d):
    """Sampling and display code that needs the variables. Returns the functions and the loop calls."""
    import mcu_logic_c

    code, calls = [], ""
    parts = [(i, c) for i, c in enumerate(d["components"]) if c.get("driver")]
    if any(c["type"] in SENSORS for _, c in parts):
        code.append(
            "/* A failed or impossible reading makes the variable unknown. */\n"
            "static void bf_report(uint32_t id, float value) {\n"
            "  if (isnan(value) || fabs(value) > 1e8f || !bench_set(id, lround(value))) bench_invalidate(id);\n}"
        )
    for i, c in parts:
        if mcu_driver.KEY in c:
            text, call = mcu_driver.generate(i, c)
            code.append(text)
            calls += call
            continue
        obj = f"bf_part_{i}"
        if c["type"] in SENSORS:
            o = c.get("options", {})
            every = o.get("interval", str(max(2000, SENSORS[c["type"]][1])))
            bme, dallas = c["type"] == "BME280 sensor", c["type"] == "DS18B20 sensor"
            code.append(f"static void bf_sense_{i}() {{")
            code.append("  static uint32_t at;")
            code.append(f"  if (millis() - at < {every}UL) return;\n  at = millis();")
            if bme:  # The library returns numbers for a missing chip, so ask the bus first.
                address = f"bf_address_{i}"
                code.append("  static bool ready;")
                code.append(f"  Wire.beginTransmission({address});\n  if (Wire.endTransmission()) ready = false;")
                code.append(f"  else if (!ready) ready = {obj}.begin({address}, &Wire);")
            for _, _, call, value in bound(c):
                read = f"{obj}.{call}"
                if dallas:
                    code.append(f"  float t = {read};")
                    read = "t == DEVICE_DISCONNECTED_C ? NAN : t"
                if bme:
                    read = f"ready ? {read} : NAN"
                code.append(f"  bf_report({mcu_logic_c.number(value)}, ({read}) * {o.get('scale', '1')});")
            if dallas:
                code.append(f"  {obj}.requestTemperatures();")
            code.append("}")
            calls += f"bf_sense_{i}(); "
        shown = lines(c)
        if shown:
            oled = c["type"] == "OLED display"
            named = {v["id"]: v for v in d["variables"]}
            count = len(shown)
            ready = f" || !{obj}_ready" if oled else ""
            code.append(f"static void bf_show_{i}() {{")
            code.append(f"  static uint32_t at;\n  static int32_t old[{count}];\n  static uint8_t seen[{count}];")
            code.append(f"  if (millis() - at < 500{ready}) return;\n  at = millis();")
            code.append("  bool changed = false;\n  int32_t v;\n  uint8_t known;")
            for n, value in enumerate(shown):
                code.append(f"  v = 0; known = 1 + bench_get({mcu_logic_c.number(value)}, &v);")
                code.append(f"  if (known != seen[{n}] || v != old[{n}]) changed = true;")
                code.append(f"  old[{n}] = v; seen[{n}] = known;")
            code.append("  if (!changed) return;")
            if oled:
                code.append(f"  {obj}.clearDisplay(); {obj}.setTextSize(1); {obj}.setTextColor(SSD1306_WHITE);")
            else:
                code.append(f"  {obj}.clear();")
            for n, value in enumerate(shown):
                v = named[value]
                unit = "".join(x for x in v.get("unit", "") if " " <= x <= "~")
                x = f"{obj}.setCursor(0, {n * 8 if oled else n});"
                x += f' {obj}.print({mcu_logic_c.quote(v["name"] + " ")});'
                x += f' if (seen[{n}] == 2) {obj}.print((long)old[{n}]); else {obj}.print("?");'
                code.append("  " + x + (f" {obj}.print({mcu_logic_c.quote(' ' + unit)});" if unit else ""))
            code.append((f"  {obj}.display();\n" if oled else "") + "}")
            calls += f"bf_show_{i}(); "
    return code, calls
