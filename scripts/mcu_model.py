"""Versioned project state. Only validated data can reach a generator."""

import json
import mcu_logic
import mcu_pico
import mcu_project
import mcu_ports
import mcu_clocks
import mcu_parts
import mcu_catalog
import mcu_export
import mcu_tim
import mcu_advanced
import re
from datetime import datetime, timezone
from pathlib import Path
from mcu_devices import BOARDS


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def new(board="uno", name="MyBoard"):
    b = BOARDS[board]
    return dict(
        schema=mcu_project.SCHEMA,
        project_id=mcu_project.fresh("project"),
        board=board,
        name=name,
        model=b.model,
        revision=b.name,
        family=b.family,
        framework=b.frameworks[0],
        clock=b.mhz,
        pins={},
        buses={},
        components=[],
        system={},
        dividers={},
        tim2=mcu_tim.DEFAULT.copy(),
        advanced=mcu_advanced.DEFAULT.copy(),
        adc_dma=False,
        reference="AVCC",
        ll_gpio=False,
        adc_bits=b.adc_bits,
        created=now(),
        modified=now(),
        diagnostic=False,
    )


def pin_config(mode="Input", **values):
    defaults = dict(
        mode=mode,
        label="",
        description="",
        pull="Floating",
        initial="LOW",
        active="HIGH",
        irq="None",
        duty=128,
        locked=False,
        speed="Low",
        debounce=0,
        samples=1,
        attenuation=11,
        sample_cycles=0,
        drive=-1,
        invert=False,
        calibrated=False,
        wave_hz=0,
        wave_db=0,
    )
    return {**defaults, **values}


def typed(c, defaults):
    """True when every known field has the type of its default. Unknown fields are allowed."""
    return all(type(v) is type(defaults[k]) for k, v in c.items() if k in defaults)


def decode(raw):
    """Read schema 1 or 2 and fill in defaults. Unknown fields are kept."""
    d = json.loads(raw)
    schema = d.get("schema") if isinstance(d, dict) else None
    if type(schema) is int and schema > mcu_project.SCHEMA:
        raise mcu_project.NewerSchema(
            f"This project uses format {schema}. This version edits formats up to {mcu_project.SCHEMA}."
        )
    if type(schema) is not int or schema < 1 or str(d.get("board")) not in BOARDS:
        raise ValueError("Unknown project schema or board.")
    if not isinstance(d.get("ports", {}), dict) or any(
        type(v) != int for v in d.get("ports", {}).values()
    ):
        raise ValueError("Invalid peripheral settings.")
    defaults = new(str(d["board"]))
    defaults["schema"] = schema
    if schema == 1:
        del defaults["project_id"]
    for key in ("pins", "board", "name", "framework") + (("project_id",) if schema > 1 else ()):
        if key not in d:
            raise ValueError(f"Missing {key}")
    for k, v in defaults.items():
        if type(d.get(k, v)) is not type(v):
            raise ValueError(f"Invalid {k}")
    d = {**defaults, **d}
    for key in ("model", "family", "revision"):
        if d[key] != defaults[key]:
            raise ValueError("Board metadata mismatch.")
    for p, c in d["pins"].items():
        if not isinstance(c, dict) or not typed(c, pin_config()):
            raise ValueError(f"Invalid pin settings for {p}")
        d["pins"][p] = pin_config(**c)
    if d["framework"] not in BOARDS[d["board"]].frameworks:
        raise ValueError("Unsupported framework")
    for bus, c in d["buses"].items():
        if (
            bus not in routes(BOARDS[d["board"]])
            or not isinstance(c, dict)
            or type(c.get("rate")) is not int
            or not isinstance(c.get("pins"), list)
            or not all(isinstance(p, str) for p in c["pins"])
        ):
            raise ValueError("Invalid peripheral settings")
        if not isinstance(c.get("cs", []), list) or not all(
            isinstance(p, str) for p in c.get("cs", [])
        ):
            raise ValueError("Invalid SPI chip selects.")
        if type(c.get("address_bits", 7)) is not int:
            raise ValueError("Invalid I2C address length.")
        if type(c.get("pullups", False)) is not bool:
            raise ValueError("Invalid pull-up setting.")
        if type(c.get("mode", 0)) is not int or type(c.get("dma", False)) is not bool:
            raise ValueError("Invalid SPI mode")
        if type(c.get("target", 0)) is not int or not all(
            isinstance(c.get(k, ""), str) for k in ("RTS", "CTS", "format", "order")
        ):
            raise ValueError("Invalid bus option")
    for c in d["components"]:
        if not isinstance(c, dict) or not all(
            isinstance(c.get(k), str) for k in ("type", "pin", "value")
        ):
            raise ValueError("Invalid component")
        if type(c.get("driver", False)) is not bool:
            raise ValueError("Invalid component driver flag.")
        if not isinstance(c.get("options", {}), dict) or not all(
            isinstance(v, str) for v in c.get("options", {}).values()
        ):
            raise ValueError("Invalid component options")
    if not all(type(v) is int for v in d["system"].values()):
        raise ValueError("Invalid system settings")
    if not 1 <= d["clock"] <= 10000:
        raise ValueError("Invalid CPU frequency.")
    if set(d["dividers"]) - {"AHB", "APB1", "APB2", "ADC"} or any(
        type(v) is not int or v <= 0 for v in d["dividers"].values()
    ):
        raise ValueError("Invalid clock dividers.")
    if set(mcu_tim.DEFAULT) - set(d["tim2"]) or not typed(d["tim2"], mcu_tim.DEFAULT):
        raise ValueError("Invalid timer settings.")
    if set(mcu_advanced.DEFAULT) - set(d["advanced"]) or not typed(d["advanced"], mcu_advanced.DEFAULT):
        raise ValueError("Invalid advanced settings.")
    if d.get("layout", "") not in ("", mcu_export.MODULES):
        raise ValueError("Unknown export layout.")
    if "board_profile" in d:
        import mcu_board

        mcu_board.check(d["board_profile"])
    if type(d.get("trace", False)) is not bool:
        raise ValueError("Invalid trace setting.")
    if not isinstance(d.get("libraries", []), list):
        raise ValueError("Invalid library list.")
    for text in d.get("libraries", []):
        mcu_catalog.check_library(text)
    if schema > 1:
        mcu_logic.check(d)
        mcu_project.check_ids(d)
        mcu_project.fill_ids(d, d["project_id"])
    return d


def sample_times(b):
    return (
        (0, 15, 75, 135, 285, 415, 555, 715, 2395)
        if b.mhz == 72
        else (0, 30, 150, 280, 560, 840, 1120, 1440, 4800)
    )


def resolutions(b, fw):
    if fw == "STM32Cube" and b.mhz == 84:
        return (6, 8, 10, 12)
    if fw == "Arduino" and b.family in ("ESP", "STM32", "Nucleo", "SAM3X", "Renesas RA4M1"):
        return (9, 10, 11, 12)
    return (b.adc_bits,)


def save(path, d, expected=None):
    """Write a project safely and return the digest of the file. See mcu_store.save for expected."""
    import mcu_store

    if d["schema"] == mcu_project.SCHEMA:
        mcu_project.fill_ids(d)
    updated = dict(d, modified=now())
    text = json.dumps(updated, indent=2)
    decode(text)
    digest = mcu_store.save(path, text, expected)
    d["modified"] = updated["modified"]
    return digest


def valid_label(s):
    return bool(re.fullmatch("[A-Za-z][A-Za-z0-9_]{0,47}", s))


def pulls(b, p):
    if b.family == "PIC32" or (b.family == "ESP8266" and p == "IO16"):
        return ["Floating"]
    return ["Floating"] + (
        []
        if p in b.input_only
        else ["Up"] + (["Down"] if b.family in ("ESP", "STM32", "Nucleo", "Pico") else [])
    )


def interrupts(fw):
    return ["None", "RISING", "FALLING", "CHANGE"] + (["HIGH", "LOW"] if fw == "ESP-IDF" else [])


def validate(d):
    b = BOARDS[d["board"]]
    result = []

    def error(p, msg):
        result.append(("Error", p, msg))

    if not valid_label(d["name"]) or d["name"].upper() in {
        "CON",
        "PRN",
        "AUX",
        "NUL",
        *[f"{prefix}{i}" for prefix in ("COM", "LPT") for i in range(1, 10)],
    }:
        error(
            "",
            "Use a non-reserved folder name starting with a letter. Only letters, digits and underscores are allowed.",
        )
    if d["framework"] == "STM32Cube":
        try:
            mcu_advanced.describe(d, b)
        except ValueError as exc:
            error("", str(exc))
    elif any(d["advanced"][k] != v for k, v in mcu_advanced.DEFAULT.items()):
        error("", "Advanced timer and PLL settings require STM32Cube.")
    if d["advanced"]["source"] == "Auto" and d["clock"] not in mcu_clocks.options(b, d["framework"]):
        error("", "Select a supported CPU clock.")
    mcu_clocks.check(b, d, error)
    if (d["ll_gpio"] or d["dividers"]) and d["framework"] != "STM32Cube":
        error("", "Clock dividers and LL GPIO require STM32Cube.")
    if d["reference"] not in ("AVCC", "Internal 1.1V", "External AREF") or (
        b.family != "AVR" and d["reference"] != "AVCC"
    ):
        error("", "Unsupported ADC reference.")
    if d["reference"] != "AVCC":
        result.append(("Warning", "", "Check AREF wiring and voltage before enabling the reference."))
    if d["adc_bits"] not in resolutions(b, d["framework"]):
        error("", "Unsupported ADC resolution.")
    count = sum(c["mode"] == "ADC" for c in d["pins"].values())
    if d["adc_dma"] and (not count or d["framework"] not in ("STM32Cube", "Pico SDK")):
        error("", "ADC DMA needs an ADC pin and STM32Cube or Pico SDK.")
    if d["framework"] == "STM32Cube" and count > 1 and not d["adc_dma"]:
        error("", "Enable ADC DMA for multi-channel scans.")
    wave_rates = {c["wave_hz"] for c in d["pins"].values() if c["wave_hz"]}
    if len(wave_rates) > 1:
        error("", "The two DAC channels share a cosine clock. Match the frequencies.")
    labels = {}
    irq_lines = set()
    for p, c in d["pins"].items():
        if c["mode"] not in b.modes(p, d["framework"]):
            error(p, "Unsupported function or reserved pin. Reset the pin.")
        if (
            c["samples"] not in (1, 2, 4, 8, 16, 32, 64)
            or c["attenuation"] not in (0, 2, 6, 11)
            or c["sample_cycles"] not in sample_times(b)
        ):
            error(p, "Invalid ADC settings.")
        if c["drive"] != -1 and (
            d["framework"] != "ESP-IDF" or c["mode"] not in ("Output", "Open drain")
        ):
            error(p, "Drive strength requires an ESP-IDF output.")
        if c["sample_cycles"] and (d["framework"] != "STM32Cube" or c["mode"] != "ADC"):
            error(p, "Sampling time requires STM32Cube ADC.")
        if c["samples"] != 1 and (c["mode"] != "ADC" or d["framework"] == "STM32Cube"):
            error(p, "Choose ADC averaging on a supported framework.")
        if c["attenuation"] != 11 and (b.family != "ESP" or c["mode"] != "ADC"):
            error(p, "Attenuation needs an ESP ADC pin.")
        if c["calibrated"] and (d["framework"] != "ESP-IDF" or c["mode"] != "ADC"):
            error(p, "Calibration requires ESP-IDF ADC.")
        if c["wave_hz"] and (
            d["framework"] != "ESP-IDF" or c["mode"] != "DAC" or not 200 <= c["wave_hz"] <= 200000
        ):
            error(p, "Cosine requires ESP-IDF DAC at 200-200000 Hz.")
        if c["wave_db"] not in (0, 6, 12, 18):
            error(p, "Invalid DAC attenuation.")
        if c["invert"] and c["mode"] != "PWM":
            error(p, "Inversion needs a PWM output.")
        if c["drive"] not in (-1, 0, 1, 2, 3):
            error(p, "Unsupported drive strength.")
        label = c["label"]
        if c["speed"] not in ("Low", "Medium", "High"):
            error(p, "Unsupported output speed.")
        if c["mode"] != "Input" and c["pull"] != "Floating":
            error(p, "Set input bias only on digital inputs.")
        if label:
            if not valid_label(label):
                error(
                    p,
                    "Invalid label. Start with a letter and use only letters, digits and underscores.",
                )
            if label.upper() in labels:
                error(p, "Label already assigned to " + labels[label.upper()])
            labels[label.upper()] = p
        if (
            c["pull"] not in pulls(b, p)
            or c["initial"] not in ("LOW", "HIGH")
            or c["active"] not in ("LOW", "HIGH")
        ):
            error(p, "Invalid pull or level.")
        if not 0 <= c["duty"] <= 255 or not 0 <= c["debounce"] <= 60000:
            error(p, "Value must be 0-255 and debounce 0-60000 ms.")
        if c["irq"] != "None":
            if (
                p not in b.irq.split()
                or c["mode"] != "Input"
                or c["irq"] not in interrupts(d["framework"])
                or d["framework"] not in ("Arduino", "ESP-IDF", "Pico SDK")
            ):
                error(p, "Unsupported interrupt.")
            if b.family == "STM32":
                if p[2:] in irq_lines:
                    error(p, "EXTI line already used. Choose a different pin number.")
                irq_lines.add(p[2:])
        if p in b.warning:
            result.append(("Warning", p, b.warning[p] + ". Check external connections."))
    validate_resources(d, b, error, result)
    if d["schema"] > 1:
        mcu_logic.validate(d, error, lambda p, msg: result.append(("Warning", p, msg)))
    if "board_profile" in d:
        import mcu_board

        mcu_board.validate(d, error, lambda p, msg: result.append(("Warning", p, msg)))
    import mcu_resources

    reported = {p for level, p, _ in result if level == "Error"}
    messages = " ".join(msg for level, _, msg in result if level == "Error")
    for claim, other in mcu_resources.conflicts(d):
        if {claim.pin, other.pin} & reported or claim.name in messages:
            continue
        error(claim.pin, f"{claim.name}: {claim.text} conflicts with {other.text}.")
    for path in mcu_project.unknown(d):
        result.append(("Warning", "", f"{path} is not used by this version. It is kept in the file."))
    return result


def routes(board):
    if board.family != "ESP":
        return board.routes
    audio = {
        "ESP32-WROOM-32": "IO27 IO32 IO34",
        "ESP32-C3-MINI-1": "IO4 IO5 IO6",
        "ESP32-C6-WROOM-1 N8": "IO0 IO1 IO2",
    }
    return {**board.routes, "I2S": audio.get(board.model, "IO4 IO5 IO15")}


PICO_FLOW = {
    "UART": {"RTS": ["GP3", "GP15", "GP19"], "CTS": ["GP2", "GP14", "GP18"]},
    "UART1": {"RTS": ["GP7", "GP11", "GP27"], "CTS": ["GP6", "GP10", "GP22", "GP26"]},
}


def roles(bus):
    bus = bus.removesuffix("1")
    return {"I2S": ["BCLK", "WS", "DIN"], "I2C": ["SDA", "SCL"], "SPI": ["MOSI", "MISO", "SCK"]}.get(
        bus, ["TX", "RX"]
    )


UART_FORMATS = [f"{bits}{parity}{stop}" for bits in (8, 7) for parity in "NEO" for stop in (1, 2)]


def uart_formats(b):
    if b.family in ("SAM3X", "Renesas RA4M1", "ESP8266", "PIC32", "Nordic"):
        return ["8N1"]
    return [f for f in UART_FORMATS if b.family != "STM32" or not f.startswith("7N")]


def rate(bus):
    bus = bus.removesuffix("1")
    return {"I2S": 16000, "I2C": 100000, "SPI": 1000000, "TWAI": 500000}.get(bus, 115200)


def signals(d):
    mapped = {p: f"{bus} {r}" for bus, c in d["buses"].items() for p, r in zip(c["pins"], roles(bus))}
    b = BOARDS[d["board"]]
    if b.family in ("PIC32", "SAM3X", "ESP8266"):
        for bus, c in d["buses"].items():
            label = {
                "PIC32": {"SPI": "SPI2", "UART": "UART1"},
                "SAM3X": mcu_ports.PDC,
                "ESP8266": {"UART": "UART0"},
            }[b.family].get(bus, bus)
            for pin, role in zip(c["pins"], roles(bus)):
                mapped[pin] = label + " " + role
    if b.family == "Nucleo":
        for bus, c in d["buses"].items():
            for pin, role in zip(c["pins"], roles(bus)):
                mapped[pin] = nucleo_label(b, bus, pin) + " " + role
    if d["framework"] == "STM32Cube":
        for bus, c in d["buses"].items():
            for p, r in zip(c["pins"], roles(bus)):
                mapped[p] = af_label(BOARDS[d["board"]], bus, p) + " " + r
    for bus, c in d["buses"].items():
        for n, p in enumerate(c.get("cs", [])):
            mapped[p] = f"SPI CS{n}"
        for direction in ("RTS", "CTS"):
            if c.get(direction):
                mapped[c[direction]] = bus + " " + direction
    if d["advanced"]["rate"]:
        mapped.update(mcu_advanced.PAIR)
    mapped.update(mcu_tim.pins(d["tim2"]["mode"]))
    mapped.update(mcu_ports.pins(d))
    return mapped


REMAP = {"UART": ["PB6", "PB7"], "I2C": ["PB9", "PB8"]}


def nucleo_label(b, bus, pin):
    if bus == "SPI":
        return "SPI1 AF5" if "L476" in b.model else "SPI1 AF0"
    if b.model.endswith("ZI") and pin in ("D2", "D4"):
        return "I2C4 AF4"
    return "I2C1 AF" + ("1" if "F072" in b.model else "6" if "G071" in b.model else "4")


def af_label(b, bus, pin):
    name = {"UART": "USART1", "SPI": "SPI1", "I2C": "I2C1"}[bus]
    if b.mhz == 72:
        return name + (" remap" if pin in REMAP.get(bus, []) else " default")
    return name + " AF" + str({"UART": 7, "I2C": 4, "SPI": 5}[bus])


def candidates(b, bus, i, fw=None):
    if b.family == "Nordic":
        return [p for p in b.pins if p.startswith("D") and p not in b.reserved]
    if b.family == "ESP8266" and bus == "UART":
        return [["IO1", "IO15"], ["IO3", "IO13"]][i]
    if b.family == "ESP8266" and bus == "I2C":
        return ["IO4", "IO5", "IO12", "IO13", "IO14"]
    if b.family == "Nucleo":
        primary = b.routes[bus].split()[i]
        if bus == "SPI":
            return [primary, ("D4", "D5", "D3")[i]]
        if b.model.endswith("ZI"):
            return [primary, ("D2", "D4")[i]]
        if "G071" in b.model:
            return [primary, ("D2", "D8")[i]]
        return [primary, "D10"] if i == 1 else [primary]
    if fw == "STM32Cube":
        result = [b.routes[bus].split()[i]]
        if bus in REMAP:
            result.append(REMAP[bus][i])
        if bus == "SPI" and i == 0 and b.mhz == 84:
            result.append("PB5")
        return result
    if b.family == "Pico":
        # Primary and alternate functions exposed on both non-W boards.
        options = {
            "UART": ((0, 12, 16), (1, 13, 17)),
            "UART1": ((4, 8, 20), (5, 9, 21)),
            "I2C": ((0, 4, 8, 12, 16, 20, 28), (1, 5, 9, 13, 17, 21)),
            "I2C1": ((2, 6, 10, 14, 18, 22, 26), (3, 7, 11, 15, 19, 27)),
            "SPI": ((3, 7, 19), (0, 4, 16, 20), (2, 6, 18, 22)),
            "SPI1": ((11, 15, 27), (8, 12, 28), (10, 14, 26)),
        }
        return ["GP" + str(n) for n in options[bus][i]]
    if b.family != "ESP":
        return [b.routes[bus].split()[i]]
    return [
        p
        for p in b.pins
        if p not in b.reserved and (p not in b.input_only or roles(bus)[i] in ("RX", "MISO", "DIN"))
    ]


def bus_names(d):
    return [
        name
        for name in routes(BOARDS[d["board"]])
        if name != "I2S" or d["framework"] == "ESP-IDF"
        if d["framework"] != "AVR C" or name.startswith("UART")
    ]


def assign(d, buses):
    from copy import deepcopy

    out = deepcopy(d)
    b = BOARDS[d["board"]]
    if not set(buses).issubset(bus_names(d)):
        raise ValueError("Unsupported bus for this generator.")
    # Find an augmenting path when an earlier choice takes the only
    # available route for another signal. Never move an existing assignment.
    busy = set(d["pins"]) | set(signals(d))
    choices = {}
    owner = {}

    if b.family == "Nucleo" and b.model.endswith("ZI") and "I2C" in buses and "I2C" not in out["buses"]:
        for pair in (["D14", "D15"], ["D2", "D4"]):
            if busy.isdisjoint(pair):
                out["buses"]["I2C"] = dict(pins=pair, rate=rate("I2C"), mode=0)
                break
        else:
            raise ValueError("Free both pins of I2C1 or I2C4.")

    if b.family == "ESP8266" and "UART" in buses and "UART" not in out["buses"]:
        if not busy.isdisjoint(("IO1", "IO3")):
            raise ValueError("Free IO1/IO3 or select the swapped UART pair manually.")
        out["buses"]["UART"] = dict(pins=["IO1", "IO3"], rate=rate("UART"), mode=0)
        busy.update(("IO1", "IO3"))

    def place(signal, visited):
        options = choices[signal]
        for pin in sorted(options, key=lambda p: p in owner):
            if pin in visited:
                continue
            visited.add(pin)
            if pin not in owner or place(owner[pin], visited):
                owner[pin] = signal
                return True
        return False

    if d["framework"] == "STM32Cube" and b.mhz == 72:
        # Route paired AFIO signals together, keeping existing buses fixed.
        for bus in sorted(buses, key=lambda k: k != "I2C"):
            if bus in out["buses"]:
                continue
            pairs = [b.routes[bus].split()]
            if bus in REMAP:
                pairs.append(REMAP[bus])
            if bus == "I2C" and "UART" in buses and busy.intersection(("PA9", "PA10")):
                pairs.reverse()
            pair = next((pair for pair in pairs if busy.isdisjoint(pair)), None)
            if not pair:
                raise ValueError(f"Free a complete {bus} route.")
            out["buses"][bus] = dict(pins=pair.copy(), rate=rate(bus), mode=0)
            busy.update(pair)
        return out
    for bus in buses:
        if bus in out["buses"]:
            continue
        preferred = routes(b)[bus].split()
        out["buses"][bus] = dict(pins=[""] * len(preferred), rate=rate(bus), mode=0)
        for i, p in enumerate(preferred):
            options = candidates(b, bus, i, d["framework"])
            choices[bus, i] = [
                x
                for x in dict.fromkeys([p] + options)
                if x in options and x not in busy and (x not in b.warning or b.family != "ESP")
            ]
            if not place((bus, i), set()):
                raise ValueError(f"Free {p} or choose a different {bus} route.")
    for pin, (bus, i) in owner.items():
        out["buses"][bus]["pins"][i] = pin
    return out


def timer(d):
    # ATmega Timer1, CTC, 16-bit compare A.
    hz = d["system"].get("timer_hz", 0)
    if not 1 <= hz <= 10000:
        return None
    for div, bits in (
        (1, "_BV(CS10)"),
        (8, "_BV(CS11)"),
        (64, "_BV(CS11)|_BV(CS10)"),
        (256, "_BV(CS12)"),
        (1024, "_BV(CS12)|_BV(CS10)"),
    ):
        count = round(16000000 / div / hz)
        if 1 <= count <= 65536:
            return div, bits, count - 1, 16000000 / div / count


def validate_resources(d, b, error, result):
    assigned = dict.fromkeys(d["pins"], "GPIO")
    mcu_ports.validate(d, error, result)
    for pin, role in mcu_ports.pins(d).items():
        if pin in assigned:
            error(pin, "GPIO conflicts with " + role)
        assigned[pin] = role
    if d["advanced"]["rate"]:
        for p, role in mcu_advanced.PAIR.items():
            if p in assigned:
                error(p, "GPIO conflicts with TIM1.")
            assigned[p] = role
        result.append(
            (
                "Warning",
                "PA8",
                "Complementary outputs start on boot. Check dead time with the power stage disconnected.",
            )
        )
    if d["advanced"]["watchdog"]:
        result.append(
            (
                "Warning",
                "",
                "Blocking code can reset the MCU. Watchdog timing varies with the LSI oscillator.",
            )
        )
    tim = d["tim2"]
    if tim["mode"] != "Off":
        if (
            d["framework"] != "STM32Cube"
            or tim["mode"] not in mcu_tim.MODES
            or not mcu_tim.settings(d)
            or not 0 <= tim["duty"] <= 100
        ):
            error("", "Choose a supported TIM2 mode, rate and duty (0-100%).")
        for p, role in mcu_tim.pins(tim["mode"]).items():
            if p in assigned:
                error(p, "TIM2 conflicts with GPIO.")
            if p in b.warning:
                result.append(("Warning", p, b.warning[p]))
            assigned[p] = role
    if d["framework"] != "Arduino" and (
        set(d["buses"]) - set(bus_names(d))
        or any(c["type"] != mcu_catalog.CUSTOM for c in d["components"])
        or (d["diagnostic"] and d["framework"] not in ("Pico SDK", "ESP-IDF"))
        or (d["system"] and d["framework"] not in ("AVR C", "ESP-IDF", "Pico SDK"))
    ):
        error("", "Clear Arduino-specific resources or switch back to Arduino.")
    for bus, c in d["buses"].items():
        if (
            b.family == "Nucleo"
            and b.model.endswith("ZI")
            and bus == "I2C"
            and c["pins"] not in (["D14", "D15"], ["D2", "D4"])
        ):
            error("", "Use D14/D15 for I2C1 or D2/D4 for I2C4.")
        if (
            b.family == "ESP8266"
            and bus == "UART"
            and c["pins"] not in (["IO1", "IO3"], ["IO15", "IO13"])
        ):
            error("", "UART requires IO1/IO3 or IO15/IO13.")
        if b.family == "PIC32" and bus == "SPI" and c.get("order", "MSBFIRST") != "MSBFIRST":
            error("", "Uno32 SPI requires MSB first.")
        if bus == "I2S":
            if d["framework"] != "ESP-IDF" or c["rate"] not in (8000, 16000, 32000, 44100, 48000):
                error("", "I2S requires ESP-IDF and a supported sample rate.")
            if d["system"].get("sleep"):
                error("", "Turn off timed sleep during continuous I2S reception.")
        if c.get("cs"):
            if bus != "SPI" or d["framework"] != "ESP-IDF" or len(c["cs"]) > 3:
                error("", "Select up to three ESP-IDF SPI chip selects.")
            else:
                for p in c["cs"]:
                    if p not in candidates(b, bus, 0) or p in assigned:
                        error(p, "Choose an unused SPI chip select output.")
                    if p in b.warning:
                        result.append(("Warning", p, b.warning[p]))
                    assigned[p] = "SPI CS"
        if c.get("pullups") and (
            not bus.startswith("I2C") or d["framework"] not in ("ESP-IDF", "Pico SDK")
        ):
            error("", "Bus pull-ups require Pico SDK or ESP-IDF I2C.")
        if c.get("address_bits", 7) != 7 and not (
            bus == "I2C"
            and d["framework"] == "ESP-IDF"
            and b.chip != "esp32s2"
            and c["address_bits"] == 10
        ):
            error("", "Unsupported I2C address length.")
        if c.get("target"):
            if not (
                bus == "I2C"
                and b.family == "AVR"
                and d["framework"] == "Arduino"
                and 8 <= c["target"] <= 119
            ):
                error("", "I2C target requires AVR Arduino and a decimal address 8-119.")
            if any(x["type"] in ("I2C LCD", "OLED display") for x in d["components"]):
                error("", "I2C parts require controller mode.")
        if c.get("RTS") or c.get("CTS"):
            if b.family == "Pico":
                for role in ("RTS", "CTS"):
                    pin = c.get(role, "")
                    if pin not in PICO_FLOW.get(bus, {}).get(role, []):
                        error(pin, "Choose valid RTS and CTS pins for " + bus)
                        continue
                    if pin in assigned:
                        error(pin, "UART flow control conflicts with another signal.")
                    assigned[pin] = "UART flow"
            elif not bus.startswith("UART") or d["framework"] != "ESP-IDF":
                error("", "Hardware flow control requires ESP-IDF UART.")
            else:
                for i, k in enumerate(("RTS", "CTS")):
                    flow = c.get(k, "")
                    if flow in assigned or flow not in candidates(b, bus, i):
                        error(flow, "Assign a free " + k + " pin. Both RTS and CTS are required.")
                    assigned[flow] = k
        if c.get("dma") and (d["framework"], bus) not in (("ESP-IDF", "SPI"), ("STM32Cube", "UART")):
            error("", "DMA requires ESP-IDF SPI or STM32Cube USART1 RX.")
        if len(c["pins"]) != len(roles(bus)):
            error("", bus + " needs " + ", ".join(roles(bus)))
            continue
        if (
            d["framework"] == "STM32Cube"
            and b.mhz == 72
            and bus in REMAP
            and c["pins"] not in (b.routes[bus].split(), REMAP[bus])
        ):
            error("", bus + " requires a complete default or remapped pair.")
        for i, p in enumerate(c["pins"]):
            if p not in candidates(b, bus, i, d["framework"]):
                error(p, "Invalid " + bus + " " + roles(bus)[i] + " mapping.")
            if p in assigned:
                error(p, f"{bus} conflicts with {assigned[p]}. Free the pin.")
            if p in b.warning:
                result.append(("Warning", p, b.warning[p]))
            assigned[p] = bus
        if bus.startswith("UART") and any(
            type(c.get(k, 512)) is not int or c.get(k, 512) not in (256, 512, 1024, 2048, 4096)
            for k in ("rx", "tx")
        ):
            error("", "Choose supported UART buffer sizes.")
        if bus.startswith("UART") and c.get("format", "8N1") not in uart_formats(b):
            error("", "Unsupported serial frame.")
        width = c.get("width", 8)
        if type(width) is not int or width not in (
            (8, 16) if bus.startswith("SPI") and d["framework"] in ("STM32Cube", "Pico SDK") else (8,)
        ):
            error("", "16-bit SPI requires STM32Cube or Pico SDK.")
        if bus.startswith("SPI") and c.get("order", "MSBFIRST") not in (
            ["MSBFIRST", "LSBFIRST"] if d["framework"] not in ("ESP-IDF", "Pico SDK") else ["MSBFIRST"]
        ):
            error("", "Unsupported bit order.")
        if bus.startswith("SPI") and (not 0 < c["rate"] <= 8000000 or c.get("mode", 0) not in range(4)):
            error("", "SPI requires 1-8000000 Hz and mode 0-3.")
        if bus == "TWAI" and c["rate"] not in (125000, 250000, 500000, 1000000):
            error("", "Use a supported TWAI rate.")
        if bus.startswith("I2C") and c["rate"] not in (100000, 400000):
            error("", "Choose 100000 or 400000 Hz.")
        if bus.startswith("UART") and c["rate"] not in (9600, 19200, 38400, 57600, 115200):
            error("", "Choose standard baud 9600, 19200, 38400, 57600 or 115200.")
        if b.family == "Pico" and bus.startswith("SPI") and c["rate"] < 2500:
            error("", "Use at least 2500 Hz for Pico SPI.")
    if b.family == "Pico":
        cfg = d["system"]
        if d["adc_dma"]:
            adc = [c for c in d["pins"].values() if c["mode"] == "ADC"]
            if len(adc) != 1 or adc[0]["samples"] != 1:
                error("", "Pico DMA requires one ADC input with averaging set to 1.")
            if cfg.get("adc_hz", 10000) not in (
                1000,
                5000,
                10000,
                20000,
                50000,
                100000,
                250000,
                500000,
            ) or cfg.get("adc_count", 128) not in (32, 64, 128, 256, 512, 1024):
                error("", "Unsupported DMA block length or ADC sample rate.")
            if (
                cfg.get("watchdog")
                and cfg.get("adc_hz", 0) > 0
                and cfg.get("adc_count", 128) * 1000 >= cfg.get("adc_hz", 0) * cfg["watchdog"]
            ):
                error("", "ADC block time reaches the watchdog timeout.")
        elif "adc_hz" in cfg or "adc_count" in cfg:
            error("", "Enable ADC DMA to use block settings.")
        if (
            set(cfg) - {"pwm_bits", "pwm_hz", "watchdog", "sleep", "adc_hz", "adc_count"}
            or cfg.get("watchdog", 0) not in (0, 500, 1000, 2000, 4000)
            or cfg.get("sleep", 0) not in (0, 1)
        ):
            error("", "Invalid Pico system settings.")
        try:
            mcu_pico.timing(d)
        except ValueError as exc:
            error("", str(exc))
        if cfg.get("sleep") and not any(c["irq"] != "None" for c in d["pins"].values()):
            error("", "Assign an input interrupt before enabling sleep.")
        if cfg.get("watchdog") and cfg.get("sleep"):
            error("", "Disable the watchdog before sleeping indefinitely.")
        elif cfg.get("watchdog"):
            result.append(("Warning", "", "Blocking setup or loop code can trigger the watchdog."))
    elif d["system"] and b.family == "ESP":
        cfg = d["system"]
        allowed = {"pwm_hz", "ota"}
        if d["framework"] == "ESP-IDF":
            allowed.update(("watchdog", "sleep", "wake_ms"))
        if (
            set(cfg) - allowed
            or cfg.get("watchdog", 0) not in (0, 1)
            or cfg.get("ota", 0) not in (0, 1)
        ):
            error("", "Unsupported ESP settings.")
        if cfg.get("watchdog"):
            result.append(
                (
                    "Warning",
                    "",
                    "The ESP-IDF watchdog monitors the main task. Its timeout and panic behavior follow sdkconfig.",
                )
            )
        if cfg.get("ota"):
            result.append(
                (
                    "Warning",
                    "",
                    "Dual OTA slots change the flash layout. Back up data and flash the full project first.",
                )
            )
        if cfg.get("sleep", 0) not in (0, 1, 2) or (
            cfg.get("sleep") and not 10 <= cfg.get("wake_ms", 0) <= 86400000
        ):
            error("", "Choose a sleep mode and wake interval from 10 to 86400000 ms.")
        if cfg.get("sleep"):
            result.append(
                (
                    "Warning",
                    "",
                    "Deep sleep reboots on wake. Sleep may interrupt USB, serial and peripheral activity.",
                )
            )
            if cfg.get("watchdog"):
                error("", "Disable the task watchdog before timed sleep.")
        if not 100 <= cfg.get("pwm_hz", 5000) <= 40000:
            error("", "Choose a PWM frequency from 100 to 40000 Hz.")
    elif d["system"]:
        if set(d["system"]) != {"timer_hz"} or b.family != "AVR" or not timer(d):
            error("", "Timer1 requires AVR and a rate of 1-10000 Hz.")
        for p in ("D11", "D12", "D13") if b.model == "ATmega2560" else ("D9", "D10"):
            if d["pins"].get(p, {}).get("mode") == "PWM":
                error(p, "Timer1 is reserved. Choose another PWM pin.")
    if b.chip in ("esp32c3", "esp32c6") and sum(c["mode"] == "PWM" for c in d["pins"].values()) > 6:
        error("", "This chip supports up to six LEDC channels.")
    if b.family == "Pico":
        channels = set()
        for pin, c in d["pins"].items():
            if c["mode"] == "PWM" and pin in b.pins:
                channel = int(pin[2:]) % 16
                if channel in channels:
                    error(pin, "PWM channel is already in use.")
                channels.add(channel)
    if b.family == "ESP" and sum(c["mode"] == "PWM" for c in d["pins"].values()) > 8:
        error("", "This generator supports up to eight PWM channels.")
    if d["diagnostic"] and b.family == "Pico":
        if d["system"].get("sleep"):
            error("", "Disable sleep for USB serial diagnostics.")
        if d["adc_dma"] and d["system"].get("adc_count", 128) * 10 > d["system"].get("adc_hz", 10000):
            error("", "Keep each DMA block at or below 100 ms for live diagnostics.")
    elif d["diagnostic"] and d["framework"] == "ESP-IDF":
        if d["system"].get("sleep"):
            error("", "Disable sleep for UART0 diagnostics.")
    elif d["diagnostic"]:
        if "UART" in d["buses"]:
            error("", "Disable UART before reserving Serial for diagnostics.")
        for p in b.routes.get("UART", "").split():
            if p in assigned:
                error(p, "Serial diagnostics need this pin.")
    if b.family == "PIC32" and "SPI" in d["buses"]:
        if "D10" in assigned and d["pins"].get("D10", {}).get("mode") != "Output":
            error("D10", "SPI requires SS as an output.")
        result.append(("Warning", "D11", "Verify SPI jumpers for D11 SDO2 and D12 SDI2."))
    if "SPI" in d["buses"] and b.family == "AVR":
        ss = "D53" if b.model == "ATmega2560" else "D10"
        if ss in assigned and d["pins"].get(ss, {}).get("mode") != "Output":
            error(ss, "SPI controller requires SS as output.")
    names = set()
    for p, c in d["pins"].items():
        name = (c["label"] or "PIN_" + p).upper()
        for key in ([name, name + "_ACTIVE"] if c["mode"] in ("Output", "Open drain") else [name]):
            if key in names or (d["framework"] == "ESP-IDF" and (key == "I2C_SPEED")):
                error(p, "Generated name conflict. Choose another label.")
            names.add(key)
    validate_components(d, error, lambda p, msg: result.append(("Warning", p, msg)))
    if d.get("libraries") and d["framework"] != "Arduino":
        result.append(("Warning", "", "Project libraries are only added to Arduino projects."))
    for text, owners, others in mcu_catalog.requirements(d, b):
        for other in others:
            result.append(("Warning", "", f"{', '.join(owners)}: {other} was requested, but {text} is used."))
    mcu_parts.validate(d, b, error, lambda p, msg: result.append(("Warning", p, msg)))


# Optional driver generation is explicit per component.
COMPONENTS = {
    "LED": ("Output", "Series resistor", ""),
    "Push button": ("Input", "Set pull and active level", ""),
    "Relay": ("Output", "Driver input only", ""),
    "Buzzer": ("Output", "Active buzzer via driver", ""),
    "DC motor driver": ("PWM", "Speed / enable input", ""),
    "Servo motor": ("Output", "Signal wiring only; supply externally", "Servo"),
    "Potentiometer": ("ADC", "Wiper within ADC limits", ""),
    "Analog sensor": ("ADC", "Analog signal", ""),
    "Digital sensor": ("Input", "Digital signal", ""),
    "I2C LCD": ("I2C", "7-bit address, e.g. 0x27", "LiquidCrystal_I2C"),
    "OLED display": ("I2C", "7-bit address, e.g. 0x3C", "Adafruit SSD1306"),
    "SPI TFT display": ("SPI", "CS output, initially HIGH", "Adafruit GFX + controller driver"),
    "Touchscreen controller": ("SPI", "CS output, initially HIGH", "XPT2046_Touchscreen"),
    "SD card module": ("SPI", "CS output, initially HIGH", "SD"),
    "RFID module": ("SPI", "CS output, initially HIGH", "MFRC522"),
    "BME280 sensor": ("I2C", "Address 0x76 or 0x77", "Adafruit BME280"),
    "DHT11 sensor": ("Input", "Data pin with pull-up", "DHT sensor library"),
    "DHT22 sensor": ("Input", "Data pin with pull-up", "DHT sensor library"),
    "DS18B20 sensor": ("Input", "Data pin with external 4.7 kohm pull-up", "DallasTemperature"),
    mcu_catalog.CUSTOM: ("Profile", "Wiring of a profile that you choose or define", ""),
}


DISPLAYS = ("SPI TFT display", "OLED display")
AUX = {
    "SPI TFT display": {"DC": "Output", "RESET": "Output", "Backlight": "Output"},
    "Touchscreen controller": {"IRQ": "Input"},
    "OLED display": {"RESET": "Output"},
}


def validate_components(d, error, warn):
    used = set()
    for c in d["components"]:
        p = c["pin"]
        if c["type"] not in COMPONENTS:
            error(p, "Unknown template.")
            continue
        if c["type"] == mcu_catalog.CUSTOM:
            mcu_catalog.validate(d, c, BOARDS[d["board"]], error, warn, used)
            continue
        required = COMPONENTS[c["type"]][0]
        if required in ("SPI", "I2C") and required not in d["buses"]:
            error(p, "Enable " + required + " first.")
        key = p
        if required == "I2C":
            try:
                addr = int(c["value"], 0)
            except ValueError:
                addr = 0
            if not 8 <= addr <= 119:
                error("", "Use a non-reserved 7-bit I2C address.")
            key = addr
        else:
            pin = d["pins"].get(p, {})
            if required == "SPI":
                required = "Output"
                if pin.get("initial") != "HIGH":
                    error(p, "Set CS to HIGH before use.")
            if pin.get("mode") != required:
                error(p, "Configure " + p + " as " + required + " first.")
        if key in used:
            error(p, "Duplicate component connection or I2C address.")
        used.add(key)
        options = c.get("options", {})
        if c["type"] in DISPLAYS:
            if options.get("rotation", "0") not in ("0", "90", "180", "270"):
                error(p, "Invalid display rotation.")
            for dimension in ("width", "height"):
                if not re.fullmatch("[1-9][0-9]{0,3}", options.get(dimension, "")):
                    error(p, "Enter a display " + dimension + " in pixels.")
            if c["type"] == "SPI TFT display" and not options.get("DC"):
                error(p, "Choose a DC output for the SPI display.")
        for role, mode in AUX.get(c["type"], {}).items():
            pin = options.get(role)
            if not pin:
                continue
            if pin in used:
                error(pin, "Component pin already used.")
            if d["pins"].get(pin, {}).get("mode") != mode:
                error(pin, role + " needs " + mode + ".")
            used.add(pin)
