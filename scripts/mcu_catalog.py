"""Own part profiles and project libraries. A profile is data: it holds no code and nothing is downloaded."""

import json
import re
from copy import deepcopy

import mcu_store

CUSTOM = "Custom part"
GPIO = ("Input", "Output", "Open drain", "PWM", "ADC", "Touch")
BUS = ("SDA", "SCL", "MOSI", "MISO", "SCK", "MCU TX", "MCU RX")
SUPPLY = ("Supply", "Ground", "Not connected")
MODES = GPIO + BUS + SUPPLY
FORMAT = 1


def profile(name, terminals, supply=(3.3, 3.3), logic=(3.3, 3.3), addresses=(), current=0, library="", notes="", reference=""):
    return dict(
        format=FORMAT,
        name=name,
        version=1,
        supply=list(map(float, supply)),
        logic=list(map(float, logic)),
        current_ma=float(current),
        addresses=list(addresses),
        library=library,
        notes=notes,
        reference=reference,
        terminals=[dict(name=n, mode=m, optional=o) for n, m, o in terminals],
    )


POWER = [("VCC", "Supply", False), ("GND", "Ground", False)]
BUILT_IN = [
    profile("PIR motion module HC-SR501", [("OUT", "Input", False), *POWER], (5, 20), (3.3, 5),
            notes="The output stays high for the time set on the module."),
    profile("MPU6050 module GY-521", [("SDA", "SDA", False), ("SCL", "SCL", False), ("INT", "Input", True), *POWER], (3.3, 5), (3.3, 3.3),
            ["0x68", "0x69"], notes="AD0 high selects 0x69."),
    profile("HX711 load cell amplifier", [("DT", "Input", False), ("SCK", "Output", False), *POWER], (2.6, 5.5), (2.6, 5.5),
            notes="Logic follows the digital supply of the module."),
    profile("Rotary encoder module KY-040", [("CLK", "Input", False), ("DT", "Input", False), ("SW", "Input", True), *POWER], (3.3, 5), (3.3, 5),
            notes="Power it from the logic voltage of the board. Its pull-ups go to VCC."),
    profile("Stepper driver A4988", [("STEP", "Output", False), ("DIR", "Output", False), ("ENABLE", "Output", True), ("VMOT", "Supply", False), *POWER],
            (3, 5.5), (3, 5.5), notes="VMOT is a separate motor supply. Set the current limit before connecting a motor."),
    profile("MOSFET low-side switch", [("GATE", "PWM", False), ("SOURCE", "Ground", False)], (0, 60), (3.3, 5),
            notes="Use a logic-level MOSFET, a gate pull-down, and a flyback diode for inductive loads."),
    profile("GPS module NEO-6M", [("TX", "MCU RX", False), ("RX", "MCU TX", True), *POWER], (3.3, 5), (3.3, 3.3),
            notes="Usually 9600 baud. Check the regulator of the module before using 5 V."),
    profile("LoRa module SX1278", [("NSS", "Output", False), ("RESET", "Output", True), ("DIO0", "Input", True), ("MOSI", "MOSI", False),
                                   ("MISO", "MISO", False), ("SCK", "SCK", False), *POWER], (1.8, 3.7), (1.8, 3.7),
            notes="Never transmit without an antenna. Regional frequency and power limits apply."),
]

FIELDS = {k: type(v) for k, v in BUILT_IN[0].items()}


def check_profile(p):
    """Raise ValueError with the field that is wrong. Unknown fields are refused, so a file cannot hide anything."""
    if not isinstance(p, dict):
        raise ValueError("A part profile must be an object.")
    if p.get("format") != FORMAT:
        raise ValueError("format: this version reads part profiles of format 1.")
    for key in p:
        if key not in FIELDS:
            raise ValueError(f"{key}: unknown field.")
    for key, kind in FIELDS.items():
        if type(p.get(key)) is not kind:
            raise ValueError(f"{key}: missing or of the wrong type.")
    if not p["name"].strip() or len(p["name"]) > 80 or not p["name"].isprintable():
        raise ValueError("name: use 1 to 80 printable characters.")
    for key in ("supply", "logic"):
        v = p[key]
        if len(v) != 2 or any(type(x) not in (int, float) for x in v) or not 0 <= v[0] <= v[1] <= 1000:
            raise ValueError(f"{key}: use a lowest and a highest voltage.")
    if not 0 <= p["current_ma"] <= 100000:
        raise ValueError("current_ma: use 0 to 100000. 0 means unknown.")
    for a in p["addresses"]:
        if not isinstance(a, str) or not re.fullmatch("0x[0-9a-fA-F]{2}", a) or not 8 <= int(a, 16) <= 119:
            raise ValueError("addresses: use 7-bit addresses such as 0x3C.")
    if p["library"]:
        check_library(p["library"])
    if p["reference"] and not re.fullmatch(r"https?://\S+", p["reference"]):
        raise ValueError("reference: use a web address.")
    names = set()
    if not 1 <= len(p["terminals"]) <= 64:
        raise ValueError("terminals: use 1 to 64 terminals.")
    for t in p["terminals"]:
        if not isinstance(t, dict) or set(t) != {"name", "mode", "optional"} or type(t["optional"]) is not bool:
            raise ValueError("terminals: each needs a name, a mode and optional.")
        if not isinstance(t["name"], str) or not re.fullmatch(r"[\w+/.-]{1,16}", t["name"]) or t["name"] in names:
            raise ValueError(f"terminals: {t['name']} is not a unique short name.")
        if t["mode"] not in MODES:
            raise ValueError(f"terminals: {t['name']} has an unknown mode.")
        names.add(t["name"])
    return p


def _store():
    return mcu_store.root() / "parts.json"


def own():
    try:
        found = json.loads(_store().read_text(encoding="utf8"))
        return [check_profile(p) for p in found]
    except FileNotFoundError:
        return []
    except (OSError, ValueError, TypeError) as exc:
        raise ValueError(f"Your part profiles cannot be read: {exc}") from None


def keep(items):
    names = [p["name"].casefold() for p in items]
    if len(set(names)) != len(names):
        raise ValueError("Each profile needs its own name.")
    for p in items:
        check_profile(p)
    _store().parent.mkdir(parents=True, exist_ok=True)
    mcu_store.write_atomic(_store(), json.dumps(items, indent=2).encode("utf8"))


def bus_of(d, c, role):
    """The bus that carries a terminal such as SDA or MCU RX."""
    from mcu_model import roles

    want = role.removeprefix("MCU ")
    chosen = c.get("options", {}).get("bus")
    found = [k for k in d["buses"] if want in roles(k)]
    return chosen if chosen in found else found[0] if found else None


def wires(d, c):
    """(terminal, mode, pin or "", optional) of a custom part."""
    from mcu_model import roles

    for t in c["profile"]["terminals"]:
        pin = c.get("options", {}).get("wire." + t["name"], "")
        if t["mode"] in BUS:
            bus = bus_of(d, c, t["mode"])
            pin = dict(zip(roles(bus), d["buses"][bus]["pins"])).get(t["mode"].removeprefix("MCU "), "") if bus else ""
        yield t["name"], t["mode"], pin, t["optional"]


def connect(d, c):
    """Add a custom part and set up its free pins, as one edit."""
    from mcu_model import pin_config

    d = deepcopy(d)
    for name, mode, pin, _ in wires(d, c):
        if mode in GPIO and pin and pin not in d["pins"]:
            label = re.sub(r"\W", "_", name).upper()
            used = {x["label"].casefold() for x in d["pins"].values()}
            d["pins"][pin] = pin_config(mode, label=label if label.casefold() not in used and label[:1].isalpha() else "", duty=0)
    d["components"].append(c)
    return d


def validate(d, c, b, error, warn, used):
    try:
        check_profile(c.get("profile"))
    except ValueError as exc:
        return error("", f"Part profile: {exc}")
    p = c["profile"]
    for name, mode, pin, optional in wires(d, c):
        if mode in SUPPLY:
            continue
        if not pin:
            if not optional:
                missing = "Enable the bus for" if mode in BUS else "Choose a pin for"
                error("", f"{missing} {name} of {p['name']}.")
            continue
        if mode in GPIO:
            if d["pins"].get(pin, {}).get("mode") != mode:
                error(pin, f"{name} of {p['name']} needs {mode}.")
            if pin in used:
                error(pin, "Component pin already used.")
            used.add(pin)
    if p["addresses"]:
        if c["value"].lower() not in [a.lower() for a in p["addresses"]]:
            error("", f"{p['name']} uses address {' or '.join(p['addresses'])}.")
        elif int(c["value"], 16) in used:
            error("", f"{p['name']}: another part uses address {c['value']}.")
        else:
            used.add(int(c["value"], 16))
    try:
        volts = float(b.volts)
    except ValueError:
        return
    if not p["logic"][0] <= volts <= p["logic"][1]:
        warn("", f"{p['name']} works with {p['logic'][0]:g} to {p['logic'][1]:g} V logic. The board uses {volts:g} V. Add level conversion.")


# Libraries

LIBRARY = re.compile(r"(?:[\w.-]+/)?[\w][\w .+-]*(?:@\s*[~^<>=]*\s*[\w.+-]+(?:,\s*[<>=]+[\w.+-]+)*)?|https://[^\s\"'<>]+")


def check_library(text):
    if not isinstance(text, str) or not LIBRARY.fullmatch(text) or len(text) > 200:
        raise ValueError(f"library: write {text!r} as owner/name@version." if isinstance(text, str) else "library: use text.")
    return text


def package(text):
    """The name that identifies a library, without owner and version."""
    if text.startswith("https://"):
        return re.split(r"[#@]", text)[0].rstrip("/").rsplit("/", 1)[-1].removesuffix(".git").casefold()
    return text.split("@")[0].rsplit("/", 1)[-1].strip().casefold()


def version(text):
    return text.partition("@")[2].strip() if not text.startswith("https://") else text.partition("#")[2]


def requirements(d, b):
    """Libraries of a project as (library, needed by, other versions). A version the user chose wins."""
    import mcu_parts

    found = {}
    for text in d.get("libraries", []):
        found.setdefault(package(text), [text, [], []])[1].append("Project")
    for c in d["components"]:
        if c.get("driver") and c["type"] in mcu_parts.DRIVERS:
            if c["type"] == "SD card module" and b.family == "ESP":
                continue
            text, owner = mcu_parts.DRIVERS[c["type"]][1], c["type"]
        elif c["type"] == CUSTOM and c.get("profile", {}).get("library"):
            text, owner = c["profile"]["library"], c["profile"]["name"]
        else:
            continue
        entry = found.setdefault(package(text), [text, [], []])
        if owner not in entry[1]:
            entry[1].append(owner)
        if text != entry[0] and text not in entry[2]:
            entry[2].append(text)
    return [tuple(v) for v in found.values()]


def installed(folder, env):
    """Versions PlatformIO has put into an exported project, by package name."""
    out = {}
    if folder is None:
        return out
    base = folder / ".pio" / "libdeps" / env
    for path in sorted(base.glob("*/library.json")) + sorted(base.glob("*/library.properties")):
        try:
            text = path.read_text(encoding="utf8", errors="replace")
            if path.suffix == ".json":
                data = json.loads(text)
                name, number = str(data["name"]), str(data["version"])
            else:
                fields = dict(line.split("=", 1) for line in text.splitlines() if "=" in line)
                name, number = fields["name"].strip(), fields["version"].strip()
        except (OSError, ValueError, KeyError, TypeError):
            continue
        out.setdefault(name.casefold(), number)
    return out
