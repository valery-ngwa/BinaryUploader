"""Read-only import of existing firmware projects.

Project files are data. No build script runs, no tool is called and nothing is downloaded or written.
Every finding names the file and line it came from. A pin without a finding is not proven to be free.

    Confirmed   an explicit setting for the selected target
    Inferred    a recognised pattern, or a value that depends on a condition outside the project
    Unresolved  a known setting whose value is missing or only exists at run time
    Conflict    incompatible claims for one resource
"""

import hashlib
import json
import os
import posixpath
import re
from dataclasses import dataclass, field
from pathlib import Path

import mcu_csource
import mcu_model as model
import mcu_parts
import mcu_project
import mcu_pwm
from mcu_csource import Unresolved
from mcu_devices import BOARDS

CONFIRMED, INFERRED, UNRESOLVED, CONFLICT = "Confirmed", "Inferred", "Unresolved", "Conflict"
SKIP = {
    *(".git", ".pio", ".vscode", ".idea", ".vs", ".svn", ".hg", ".venv", "venv", "node_modules"),
    *("__pycache__", "build", "dist", "out", "Debug", "Release", "managed_components", ".cache"),
}
CODE = (".c", ".cc", ".cpp", ".cxx", ".ino")
READ = CODE + (".h", ".hh", ".hpp", ".ini", ".txt", ".cmake", ".csv", ".json", ".yaml", ".yml", ".ioc", ".defaults")
FILE_LIMIT = 1 << 20
TOTAL_LIMIT = 32 << 20
COUNT_LIMIT = 4000
FRAMEWORKS = {"arduino": "Arduino", "espidf": "ESP-IDF", "stm32cube": "STM32Cube"}
SECRET = re.compile(
    r"(?i)(\w*(?:passw|pwd|passphrase|secret|token|api_?key|psk|credential|private_?key)\w*)((?:\s*\[\w*\])?\s*[=:,(]?\s*)(\"(?:\\.|[^\"\\])*\"|[^\s;,)]+)"
)
FQBN = {
    "arduino:avr:uno": "uno",
    "arduino:avr:mega": "megaatmega2560",
    "arduino:avr:nano": "nanoatmega328",
    "arduino:avr:leonardo": "leonardo",
    "arduino:avr:micro": "micro",
    "arduino:renesas_uno:minima": "uno_r4_minima",
    "arduino:sam:arduino_due_x_dbg": "due",
    "esp32:esp32:esp32": "esp32dev",
    "esp8266:esp8266:nodemcuv2": "nodemcuv2",
}


class Cancelled(Exception):
    pass


class NoPin(Exception):
    """A negative number or a "not connected" name. There is nothing to import."""


@dataclass
class Finding:
    key: str  # Stable across scans: it uses the name in the source, not the line.
    area: str
    text: str
    status: str
    value: dict = field(default_factory=dict)
    where: list = field(default_factory=list)  # (path, line, source text)
    note: str = ""
    needs: list = field(default_factory=list)  # Keys of findings this one depends on.

    @property
    def place(self):
        return f"{self.where[0][0]}:{self.where[0][1]}" if self.where else ""

    def record(self):
        return dict(key=self.key, area=self.area, text=self.text, status=self.status, value=self.value,
                    where=[list(w[:2]) for w in self.where], needs=self.needs)


@dataclass
class Root:
    kind: str  # Bench Flasher, PlatformIO, Arduino sketch, ESP-IDF, Pico SDK, STM32Cube, CMake
    path: str  # Relative to the opened folder. "" is the folder itself.
    targets: list = field(default_factory=list)


@dataclass
class Scan:
    root: Root
    target: str
    board: str = ""
    framework: str = ""
    boards: list = field(default_factory=list)  # Profiles that fit when the project does not name one.
    findings: list = field(default_factory=list)
    read: list = field(default_factory=list)
    gaps: list = field(default_factory=list)  # What was not looked at, and why.
    digests: dict = field(default_factory=dict)
    config: dict = None  # Configuration of a Bench Flasher export.

    def get(self, key):
        return next((f for f in self.findings if f.key == key), None)


def redact(text):
    return SECRET.sub(lambda m: m.group(1) + m.group(2) + "***", text)


class Folder:
    """Bounded access to one project folder. Links that leave the folder are not followed."""

    def __init__(self, path, cancelled=lambda: False):
        self.path = Path(os.path.realpath(path))
        if not self.path.is_dir():
            raise ValueError("Choose a project folder.")
        self.cancelled = cancelled
        self.files = []
        self.gaps = []
        self.cache = {}
        self.digests = {}
        self.total = 0
        self._walk()

    def _walk(self):
        base = str(self.path)

        def failed(exc):
            self.gaps.append(f"{os.path.relpath(exc.filename or base, base)}: cannot be read")

        for folder, names, files in os.walk(base, onerror=failed):
            if self.cancelled():
                raise Cancelled
            keep = []
            for name in sorted(names):
                full = os.path.join(folder, name)
                relative = os.path.relpath(full, base).replace("\\", "/")
                if name in SKIP or name.startswith(("cmake-build", ".bench")):
                    continue
                if os.path.normcase(os.path.realpath(full)) != os.path.normcase(full):
                    self.gaps.append(f"{relative}: link, not followed")
                    continue
                keep.append(name)
            names[:] = keep
            for name in sorted(files):
                if not name.endswith(READ) and name not in ("sdkconfig", ".bench-generated.json"):
                    continue
                if len(self.files) >= COUNT_LIMIT:
                    self.gaps.append(f"More than {COUNT_LIMIT} files. The rest was not read.")
                    return
                self.files.append(os.path.relpath(os.path.join(folder, name), base).replace("\\", "/"))

    def read(self, name):
        if name in self.cache:
            return self.cache[name]
        if self.cancelled():
            raise Cancelled
        text = None
        path = self.path / name
        try:
            real = Path(os.path.realpath(path))
            if self.path not in real.parents:
                if path.exists():
                    self.gaps.append(f"{name}: outside the project folder")
            elif path.is_file():
                size = path.stat().st_size
                if size > FILE_LIMIT or self.total + size > TOTAL_LIMIT:
                    self.gaps.append(f"{name}: too large to read")
                else:
                    raw = path.read_bytes()
                    self.total += size
                    self.digests[name] = hashlib.sha256(raw).hexdigest()
                    text = raw.decode("utf-8-sig", "replace").replace("\r\n", "\n")
        except OSError as exc:
            self.gaps.append(f"{name}: {exc.strerror or 'cannot be read'}")
        self.cache[name] = text
        return text


class Files:
    """The same access to generated files that only exist in memory."""

    def __init__(self, content):
        self.content = {k: v for k, v in content.items() if isinstance(v, str)}
        self.files = list(content)
        self.gaps = []
        self.digests = {}
        self.cancelled = lambda: False

    def read(self, name):
        return self.content.get(name)


def _join(*parts):
    path = posixpath.normpath(posixpath.join(*[p for p in parts if p] or ["."]))
    return "" if path == "." else path


def discover(folder):
    """Find independent firmware projects. Overlapping formats in one folder count as one project."""
    found = {}
    for name in folder.files:
        base, leaf = posixpath.split(name)
        kind = ""
        if leaf == ".bench-generated.json" and _join(base, "config.json") in folder.files:
            kind = "Bench Flasher"
        elif leaf == "platformio.ini":
            kind = "PlatformIO"
        elif leaf.endswith(".ioc"):
            kind = "STM32Cube"
        elif leaf == "CMakeLists.txt":
            text = folder.read(name) or ""
            if "tools/cmake/project.cmake" in text:
                kind = "ESP-IDF"
            elif "pico_sdk_init" in text:
                kind = "Pico SDK"
            elif re.search(r"(?im)^\s*project\s*\(", text):
                kind = "CMake"
        elif leaf.endswith(".ino") and posixpath.basename(base or folder_name(folder)) == leaf[:-4]:
            kind = "Arduino sketch"
        if kind:
            found.setdefault(base, set()).add(kind)
    order = ["Bench Flasher", "PlatformIO", "ESP-IDF", "Pico SDK", "STM32Cube", "CMake", "Arduino sketch"]
    roots = []
    for base in sorted(found, key=lambda p: (p.count("/") + bool(p), p)):
        kind = min(found[base], key=order.index)
        inside = [r for r in roots if not r.path or base.startswith(r.path + "/")]
        if inside and kind in ("CMake", "Arduino sketch"):
            continue  # A part of the project around it.
        roots.append(Root(kind, base))
    if not roots:
        loose = sorted({posixpath.dirname(f) for f in folder.files if f.endswith(".ino")})
        roots = [Root("Arduino sketch", base) for base in loose]
    for root in roots:
        root.targets = [""]
        if root.kind == "PlatformIO":
            ini = Ini(folder, root.path)
            root.targets = ini.environments or [""]
    return roots


def folder_name(folder):
    return folder.path.name if isinstance(folder, Folder) else ""


class Ini:
    """platformio.ini with inheritance. Each value keeps the line that defined it."""

    def __init__(self, folder, base):
        self.sections = {}
        self.gaps = []
        self.folder, self.base = folder, base
        self.load(_join(base, "platformio.ini"))
        for name in self.words("platformio", "extra_configs"):
            if "*" in name:
                self.gaps.append(f"extra_configs {name}: patterns are not followed")
            else:
                self.load(_join(base, name))
        self.environments = [s[4:] for s in self.sections if s.startswith("env:")]

    def load(self, path):
        section = key = None
        text = self.folder.read(path)
        if text is None:
            self.gaps.append(f"{path}: missing")
            return
        for number, line in enumerate(text.split("\n"), 1):
            body = re.split(r"(?:^|\s)[;#]", line, maxsplit=1)[0].rstrip()
            if not body.strip():
                continue
            if body.startswith("["):
                section = self.sections.setdefault(body.strip("[] \t"), {})
                key = None
            elif section is not None and line[0] in " \t" and key:
                section[key].append((body.strip(), path, number))
            elif section is not None and "=" in body:
                key, _, value = body.partition("=")
                key = key.strip()
                section[key] = [(value.strip(), path, number)] if value.strip() else []

    def raw(self, section, key, seen=()):
        """Lines of an option as (text, path, line), following extends and the common [env]."""
        if section in seen:
            return None
        own = self.sections.get(section, {})
        if key in own:
            return own[key]
        parents = [p.strip() for text, _, _ in own.get("extends", []) for p in text.split(",") if p.strip()]
        for parent in reversed(parents):
            found = self.raw(parent, key, (*seen, section))
            if found is not None:
                return found
        if section.startswith("env:"):
            return self.sections.get("env", {}).get(key)
        return None

    def get(self, section, key, seen=()):
        out = []
        for text, path, line in self.raw(section, key) or []:

            def swap(match):
                where, _, name = match.group(1).rpartition(".")
                if where == "sysenv" or (where, name) in seen or not where:
                    self.gaps.append(f"{path}:{line}: {match.group()} is only known during a build")
                    return ""
                if where == "this":
                    where = section
                return "\n".join(t for t, _, _ in self.get(where, name, (*seen, (where, name))))

            for part in re.sub(r"\$\{([^}]+)\}", swap, text).split("\n"):
                if part.strip():
                    out.append((part.strip(), path, line))
        return out

    def words(self, section, key):
        return [w for text, _, _ in self.get(section, key) for w in re.split(r"[,\s]+", text) if w]

    def one(self, section, key):
        found = self.get(section, key)
        return found[0] if found else ("", "", 0)


def _flags(lines):
    """(name, value, path, line) of each -D in build flags."""
    out = []
    for text, path, line in lines:
        for match in re.finditer(r"""-D\s*(\w+)(?:=((?:\\?"[^"]*\\?"|'[^']*'|\S)+))?""", text):
            value = (match.group(2) or "1").strip("'").replace('\\"', '"')
            out.append((match.group(1), value, path, line))
    return out


def _wanted(patterns, files, base):
    """Apply a PlatformIO source filter to files below base."""
    chosen = set()
    for sign, pattern in patterns:
        pattern = pattern.strip("/")
        expression = re.escape(pattern).replace(r"\*\*/", "(?:.*/)?").replace(r"\*", ".*").replace(r"\?", ".")
        for name in files:
            relative = name[len(base) + 1 :] if base else name
            if pattern in ("*", "") or re.fullmatch(expression + "(?:/.*)?", relative):
                (chosen.add if sign == "+" else chosen.discard)(name)
    return chosen


NODEMCU = dict(D0=16, D1=5, D2=4, D3=0, D4=2, D5=14, D6=12, D7=13, D8=15, D9=3, D10=1)
LED = {"AVR": "D13", "AVR USB": "D13", "Renesas RA4M1": "D13", "SAM3X": "D13", "ESP8266": "IO2", "STM32": "PC13", "PIC32": "D13"}


def pin_name(b, value):
    """Translate a value from the source to a pin of this board. Raises Unresolved."""
    name = value
    if type(value) is int:
        if value < 0:
            raise NoPin
        name = {"ESP": "IO", "ESP8266": "IO", "Pico": "GP"}.get(b.family, "D") + str(value)
        first = {"AVR": 54 if b.model == "ATmega2560" else 14, "AVR USB": 18, "SAM3X": 54, "Renesas RA4M1": 14}
        start = first.get(b.family)
        if start is not None and name not in b.pins and value >= start:
            name = f"A{value - start}"
        if b.family == "STM32":
            raise Unresolved(f"Pin number {value} depends on the core variant")
    elif value in ("GPIO_NUM_NC", "UART_PIN_NO_CHANGE", "NC", "I2S_PIN_NO_CHANGE"):
        raise NoPin
    elif re.fullmatch(r"GPIO_NUM_\d+", value):
        name = "IO" + value[9:]
    elif re.fullmatch(r"P[A-K]_?\d+", value):
        name = value.replace("_", "")
    elif b.family == "ESP8266" and value in NODEMCU:
        name = f"IO{NODEMCU[value]}"
    elif value in ("LED_BUILTIN", "PICO_DEFAULT_LED_PIN"):
        name = "GP25" if b.family == "Pico" else LED.get(b.family, value)
    elif value in ("SDA", "SCL", "MOSI", "MISO", "SCK"):
        bus = "I2C" if value in ("SDA", "SCL") else "SPI"
        pins = b.routes.get(bus, "").split()
        name = dict(zip(model.roles(bus), pins)).get(value, value)
    elif value == "SS":
        name = {"AVR": "D53" if b.model == "ATmega2560" else "D10"}.get(b.family, value)
    if name not in b.pins:
        if re.fullmatch(r"[A-Z]{1,2}\d+", str(name)):
            raise Unresolved(f"{name} is not on the header of this board profile")
        raise Unresolved(f"{value} is not a pin with a known value")
    return name


@dataclass
class Claim:
    mode: str
    where: tuple
    when: tuple
    explicit: bool = True


class Pins:
    """Collects what the source says about each pin."""

    def __init__(self, unit_text):
        self.claims = {}
        self.facts = {}
        self.names = {}
        self.where = {}
        self.notes = {}
        self.text = unit_text

    def claim(self, pin, mode, event, chain=(), explicit=True):
        where = self.text(event.at)
        self.claims.setdefault(pin, []).append(Claim(mode, where, event.at.when, explicit))
        self.see(pin, event, chain)

    def see(self, pin, event, chain=()):
        where = self.where.setdefault(pin, [])
        for item in [self.text(event.at)] + [self.text(at) for _, at in chain]:
            if item not in where:
                where.append(item)
        if chain and pin not in self.names:
            self.names[pin] = chain[0][0]

    def fact(self, pin, key, value):
        self.facts.setdefault(pin, {}).setdefault(key, value)

    def note(self, pin, text):
        notes = self.notes.setdefault(pin, [])
        if text not in notes:
            notes.append(text)


# A general mode and the special one that replaces it.
REFINES = {("Input", "ADC"), ("Output", "PWM"), ("Input", "Touch"), ("Output", "DAC"), ("Input", "PWM")}
PULLS = {"INPUT": "Floating", "INPUT_PULLUP": "Up", "INPUT_PULLDOWN": "Down", "INPUT_PULLDOWN_16": "Down"}
EDGES = {
    **{name: name for name in ("RISING", "FALLING", "CHANGE")},
    **{"GPIO_INTR_POSEDGE": "RISING", "GPIO_INTR_NEGEDGE": "FALLING", "GPIO_INTR_ANYEDGE": "CHANGE"},
    **{"GPIO_IRQ_EDGE_RISE": "RISING", "GPIO_IRQ_EDGE_FALL": "FALLING"},
}
ADC1 = {
    "ESP32-WROOM-32": [36, 37, 38, 39, 32, 33, 34, 35],
    "ESP32-C3-MINI-1": range(5),
    "ESP32-C6-WROOM-1 N8": range(7),
}
DEVICES = {
    "Adafruit_SSD1306": "OLED display",
    "LiquidCrystal_I2C": "I2C LCD",
    "Adafruit_BME280": "BME280 sensor",
    "Adafruit_ILI9341": "SPI TFT display",
    "XPT2046_Touchscreen": "Touchscreen controller",
    "MFRC522": "RFID module",
    "DHT": "DHT22 sensor",
    "OneWire": "DS18B20 sensor",
    "Servo": "Servo motor",
}
HEADERS = {
    "Adafruit_SSD1306.h": "OLED display",
    "LiquidCrystal_I2C.h": "I2C LCD",
    "Adafruit_BME280.h": "BME280 sensor",
    "Adafruit_ILI9341.h": "SPI TFT display",
    "XPT2046_Touchscreen.h": "Touchscreen controller",
    "MFRC522.h": "RFID module",
    "DHT.h": "DHT sensor",
    "DallasTemperature.h": "DS18B20 sensor",
    "Servo.h": "Servo motor",
    "SD.h": "SD card module",
}


class Reader:
    """Turns the events of all translation units into findings for one board."""

    def __init__(self, b, folder, framework):
        self.b, self.folder, self.framework = b, folder, framework
        self.pins = Pins(self.source)
        self.buses = {}
        self.parts = []
        self.objects = {}
        self.findings = []
        self.included = {}
        self.channels = {}  # LEDC channel to frequency and resolution
        self.timers = {}
        self.wired = {}
        self.duties = {}
        self.unknown = {}
        self.settings = {}
        self.seen = set()

    def source(self, at):
        text = (self.folder.read(at.path) or "").split("\n")
        line = text[at.line - 1].strip() if 0 < at.line <= len(text) else ""
        return at.path, at.line, redact(line)[:160]

    def unit(self, unit):
        self.u = unit
        self.vars = {}
        unit.scan()
        for e in unit.arrange():
            mark = (e.kind, e.name, e.owner, e.at.path, e.at.line, unit.text([t for a in e.args for t in a]))
            if e.kind == "field":
                self.vars.setdefault(e.owner, {})[e.name] = e.args[0]
                continue
            if e.kind == "struct":
                self.vars[e.name] = {}
                continue
            if mark in self.seen and e.kind != "object":
                continue  # A header that several sources include.
            self.seen.add(mark)
            if e.kind == "include":
                self.included.setdefault(e.name, self.source(e.at))
            elif e.kind == "object":
                self.object(e)
            else:
                handler = getattr(self, "do_" + e.name, None)
                if e.owner:
                    self.method(e)
                elif handler:
                    self.guard(e, handler)

    # Helpers

    def guard(self, e, fn):
        try:
            fn(e)
        except Unresolved as exc:
            self.missing(e, str(exc))
        except (IndexError, NoPin):
            pass  # Another function with the same name, or no pin.

    def missing(self, e, reason):
        shown = f"{e.name}({', '.join(self.u.text(a) for a in e.args)})"
        what = self.u.text(e.args[0]) if e.args else ""
        key = f"call:{e.name}:{what}"
        if key not in self.unknown:
            self.unknown[key] = Finding(key, "Pin", redact(shown), UNRESOLVED, {}, [self.source(e.at)], reason + ".")

    def value(self, items):
        return self.u.value(items)[0]

    def number(self, items):
        v = self.value(items)
        if type(v) is not int:
            raise Unresolved(f"{v} is only known at run time" if v[0].islower() else f"{v} was not found in this project")
        return v

    def level(self, items):
        v = self.value(items)
        if v in ("HIGH", "GPIO_PIN_SET") or type(v) is int and v:
            return "HIGH"
        if v in ("LOW", "GPIO_PIN_RESET", 0):
            return "LOW"
        raise Unresolved(f"{v} is only known at run time")

    def pin(self, items):
        v, chain = self.u.value(items)
        return pin_name(self.b, v), chain

    def use(self, e, items, mode, explicit=True):
        pin, chain = self.pin(items)
        self.pins.claim(pin, mode, e, chain, explicit)
        return pin

    @staticmethod
    def starting(e):
        return e.function in ("setup", "main", "app_main", "") or re.search(
            r"(?i)init|setup|begin|config|start", e.function or ""
        )

    def fields(self, items):
        """Fields of the struct passed as &name."""
        names = [t.text for t in items if t.text != "&"]
        if len(names) != 1:
            raise Unresolved("The settings are passed through a pointer")
        return self.vars.get(names[0], {})

    # Arduino

    def do_pinMode(self, e):
        mode = self.value(e.args[1])
        if mode in PULLS:
            pin = self.use(e, e.args[0], "Input")
            self.pins.fact(pin, "pull", PULLS[mode])
        elif mode in ("OUTPUT", "OUTPUT_OPEN_DRAIN", "OUTPUT_OPENDRAIN"):
            self.use(e, e.args[0], "Output" if mode == "OUTPUT" else "Open drain")
        else:
            raise Unresolved(f"Mode {mode} is not known")

    def do_digitalWrite(self, e):
        pin, chain = self.pin(e.args[0])
        self.pins.see(pin, e, chain)
        if self.starting(e) and "written" not in self.pins.facts.get(pin, {}):
            try:
                self.pins.fact(pin, "initial", self.level(e.args[1]))
            except Unresolved:
                self.pins.note(pin, "The first output level is only known at run time.")
            self.pins.fact(pin, "written", True)

    def do_digitalRead(self, e):
        self.use(e, e.args[0], "Input", False)

    def do_analogRead(self, e):
        v, _ = self.u.value(e.args[0])
        if type(v) is int and v < 16 and f"A{v}" in self.b.pins:
            name = f"A{v}"  # analogRead(0) means A0.
            self.pins.claim(name, "ADC", e, self.u.value(e.args[0])[1], False)
        else:
            self.use(e, e.args[0], "ADC", False)

    def do_touchRead(self, e):
        self.use(e, e.args[0], "Touch", False)

    def do_dacWrite(self, e):
        self.duty(e, self.use(e, e.args[0], "DAC"), e.args[1], 255)

    def do_analogWrite(self, e):
        self.duty(e, self.use(e, e.args[0], "PWM"), e.args[1], 255)

    def do_analogSetPinAttenuation(self, e):
        pin, _ = self.pin(e.args[0])
        found = re.fullmatch(r"ADC_(0|2_5|6|11)db", str(self.value(e.args[1])))
        if found:
            self.pins.fact(pin, "attenuation", int(found.group(1).split("_")[0]))

    def do_attachInterrupt(self, e):
        items = e.args[0]
        direct = items and items[0].text != "digitalPinToInterrupt"
        v = self.value(items)
        numbers = {"ATmega328P": [2, 3], "ATmega2560": [2, 3, 21, 20, 19, 18], "ATmega32U4": [3, 2, 0, 1, 7]}
        if direct and self.b.model in numbers and type(v) is int:
            v = numbers[self.b.model][v]
        pin = pin_name(self.b, v)
        self.pins.claim(pin, "Input", e, self.u.value(items)[1], False)
        self.edge(pin, e, e.args[2], e.args[1])

    def edge(self, pin, e, items, handler=()):
        edge = EDGES.get(str(self.value(items)))
        if edge:
            self.pins.fact(pin, "irq", edge)
        if handler:
            self.pins.note(pin, f"Interrupt handler {self.u.text(handler)}(). Its code is not imported.")

    def duty(self, e, pin, items, full):
        """A duty is only a start value when it is a constant that is written during start-up."""
        entry = self.duties.setdefault(pin, dict(name=pin))
        try:
            v = self.number(items)
        except Unresolved as exc:
            entry.setdefault("dynamic", (str(exc), self.source(e.at)))
            return
        if self.starting(e) and 0 <= v <= full:
            entry.setdefault("start", (v, full, self.source(e.at)))
        else:
            entry.setdefault("dynamic", ("The duty is set while the program runs", self.source(e.at)))

    def do_ledcSetup(self, e):
        self.channels[self.number(e.args[0])] = (self.number(e.args[1]), self.number(e.args[2]))

    def do_ledcAttachPin(self, e):
        pin = self.use(e, e.args[0], "PWM")
        self.wired[self.number(e.args[1])] = pin

    def do_ledcAttach(self, e):
        pin = self.use(e, e.args[0], "PWM")
        self.channels[pin] = (self.number(e.args[1]), self.number(e.args[2]))
        self.wired[pin] = pin

    def do_ledcWrite(self, e):
        first = self.value(e.args[0])
        pin = self.wired.get(first)
        if not pin and type(first) is int:  # Core 3 passes the pin.
            pin = self.wired.get(f"IO{first}")
        if not pin:
            raise Unresolved("No pin is attached to this channel")
        _, bits = self.channels.get(first, self.channels.get(pin, (0, 8)))
        self.duty(e, pin, e.args[1], (1 << bits))

    # Objects

    def object(self, e):
        kind = DEVICES.get(e.owner)
        if e.owner in ("TwoWire", "SPIClass", "HardwareSerial"):
            self.unknown[f"bus:{e.name}"] = Finding(
                f"bus:{e.name}", "Bus", f"{e.owner} {e.name}", UNRESOLVED, {}, [self.source(e.at)],
                "An extra bus object. Set this bus up by hand.",
            )
        if not kind:
            return
        try:
            part = dict(kind=kind, event=e, options={}, pin="", address="", pins=[])
            args = e.args
            get = lambda i: self.pin(args[i])
            if kind == "OLED display":
                part["options"] = {
                    "width": str(self.number(args[0])),
                    "height": str(self.number(args[1])),
                    "rotation": "0",
                    "controller": "SSD1306",
                }
                if len(args) > 3 and self.number(args[3]) >= 0:
                    part["pins"].append(("RESET", *get(3), "Output"))
            elif kind == "I2C LCD":
                part["address"] = hex(self.number(args[0]))
                if (self.number(args[1]), self.number(args[2])) != (16, 2):
                    part["note"] = "The driver of Bench Flasher supports 16x2 only."
            elif kind == "DHT22 sensor":
                part["pin"] = get(0)
                model_name = str(self.value(args[1]))
                part["kind"] = "DHT11 sensor" if model_name in ("DHT11", "11") else "DHT22 sensor"
            elif kind == "DS18B20 sensor":
                part["pin"] = get(0)
            elif kind == "SPI TFT display":
                part["pin"] = get(0)
                part["options"] = dict(width="240", height="320", rotation="0", controller="ILI9341")
                part["pins"].append(("DC", *get(1), "Output"))
                if len(args) > 2 and self.number(args[2]) >= 0:
                    part["pins"].append(("RESET", *get(2), "Output"))
            elif kind in ("Touchscreen controller", "RFID module"):
                part["pin"] = get(0)
                if kind == "Touchscreen controller":
                    part["options"]["controller"] = "XPT2046"
                    if len(args) > 1 and self.number(args[1]) < 255:
                        part["pins"].append(("IRQ", *get(1), "Input"))
            self.objects[e.name] = part
            self.parts.append(part)
        except Unresolved as exc:
            key = f"part:{kind}:{e.name}"
            self.unknown[key] = Finding(
                key, "Part", f"{kind} {e.name}", UNRESOLVED, {}, [self.source(e.at)], f"{exc}."
            )
        except (IndexError, NoPin):
            pass

    def method(self, e):
        self.guard(e, self._method)

    def _method(self, e):
        name, owner = e.name, e.owner
        part = self.objects.get(owner)
        if part:
            if name == "begin" and part["kind"] == "OLED display" and len(e.args) > 1:
                part["address"] = hex(self.number(e.args[1]))
            elif name == "begin" and part["kind"] == "BME280 sensor":
                part["address"] = hex(self.number(e.args[0])) if e.args else "0x77"
            elif name == "attach" and part["kind"] == "Servo motor":
                part["pin"] = self.pin(e.args[0])
            elif name == "setRotation" and part["options"]:
                part["options"]["rotation"] = str(self.number(e.args[0]) % 4 * 90)
        elif owner == "SD" and name == "begin" and e.args:
            self.parts.append(
                dict(kind="SD card module", event=e, options={}, pin=self.pin(e.args[0]), address="", pins=[])
            )
        elif owner == "Wire" and name == "begin":
            if len(e.args) == 1:
                self.bus("I2C", e, target=self.number(e.args[0]))
            elif len(e.args) > 1 and self.b.family in ("ESP", "ESP8266"):
                self.bus("I2C", e, [self.pin(a) for a in e.args[:2]])
                if len(e.args) > 2:
                    self.bus("I2C", e, rate=self.number(e.args[2]))
            else:
                self.bus("I2C", e)
        elif owner == "Wire" and name == "setClock":
            self.bus("I2C", e, rate=self.number(e.args[0]))
        elif owner == "SPI" and name == "begin":
            pins = None
            if len(e.args) >= 3 and self.b.family == "ESP":
                sck, miso, mosi = (self.pin(a) for a in e.args[:3])
                pins = [mosi, miso, sck]
            self.bus("SPI", e, pins)
        elif re.fullmatch(r"Serial\d?", owner) and name == "begin":
            rate = self.number(e.args[0])
            bus = "UART" + owner[6:]
            if owner == "Serial":
                where = [self.source(e.at)]
                self.settings["serial"] = Finding("setting:serial", "Setting", f"Serial at {rate} baud", CONFIRMED, {}, where)
                return
            if bus not in model.routes(self.b):
                raise Unresolved(f"{bus} is not available in this board profile")
            values = dict(rate=rate)
            if len(e.args) > 1:
                found = re.fullmatch(r"SERIAL_(\d[NEO]\d)", str(self.value(e.args[1])))
                if found:
                    values["format"] = found.group(1)
            pins = [self.pin(e.args[3]), self.pin(e.args[2])] if len(e.args) > 3 else None
            self.bus(bus, e, pins, **values)

    def bus(self, name, e, pins=None, **values):
        if name not in model.routes(self.b):
            raise Unresolved(f"{name} is not available in this board profile")
        entry = self.buses.setdefault(name, dict(pins=None, values={}, where=[], used=[], when=()))
        where = self.source(e.at)
        if where not in entry["where"]:
            entry["where"].append(where)
        entry["when"] += e.at.when
        if pins:
            names = [p for p, _ in pins]
            if entry["pins"] and entry["pins"] != names:
                entry["conflict"] = (entry["pins"], names, where)
            entry["pins"] = entry["pins"] or names
            for p, chain in pins:
                self.pins.names.setdefault(p, chain[0][0] if chain else "")
                entry["where"] += [w for _, at in chain if (w := self.source(at)) not in entry["where"]]
        for key, v in values.items():
            entry["values"].setdefault(key, v)

    # ESP-IDF

    def mask(self, items):
        """Pins of a bit mask such as (1ULL << LED) | BIT64(4)."""
        names = [t.text for t in items if t.text in self.u.macros or t.text in self.u.constants]
        items = self.u.expand(items)
        out = []

        def walk(part):
            while part and part[0].text == "(" and self._wraps(part):
                part = part[1:-1]
            pieces = mcu_csource.split(part, "|")
            if len(pieces) > 1:
                for piece in pieces:
                    walk(piece)
                return
            shift = mcu_csource.split(part, "<<")
            if len(shift) == 2:
                out.append(self.pin(shift[1]))
            elif part and part[0].text in ("BIT64", "BIT"):
                out.append(self.pin(part[2:-1]))
            else:
                raise Unresolved("The pin mask is not a list of single pins")

        walk(items)
        if len(out) == 1 and names and not out[0][1]:
            at = self.u.macros.get(names[0]) or [self.u.constants[names[0]][1]]
            out = [(out[0][0], [(names[0], at[0])])] if at else out
        return out

    @staticmethod
    def _wraps(part):
        depth = 0
        for i, t in enumerate(part):
            depth += (t.text == "(") - (t.text == ")")
            if not depth:
                return i == len(part) - 1
        return False

    def do_gpio_config(self, e):
        f = self.fields(e.args[0])
        if "mode" not in f or "pin_bit_mask" not in f:
            raise Unresolved("The pin settings are filled in elsewhere")
        mode = str(self.value(f["mode"]))
        on = lambda key: key in f and self.value(f[key]) in (1, "GPIO_PULLUP_ENABLE", "GPIO_PULLDOWN_ENABLE")
        for pin, chain in self.mask(f["pin_bit_mask"]):
            self.direction(pin, e, chain, mode)
            self.pins.fact(pin, "pull", "Up" if on("pull_up_en") else "Down" if on("pull_down_en") else "Floating")
            if "intr_type" in f:
                self.edge(pin, e, f["intr_type"])

    def direction(self, pin, e, chain, mode):
        modes = {
            "GPIO_MODE_INPUT": "Input",
            "GPIO_MODE_OUTPUT": "Output",
            "GPIO_MODE_INPUT_OUTPUT": "Output",
            "GPIO_MODE_OUTPUT_OD": "Open drain",
            "GPIO_MODE_INPUT_OUTPUT_OD": "Open drain",
        }
        if mode not in modes:
            raise Unresolved(f"Mode {mode} is not known")
        self.pins.claim(pin, modes[mode], e, chain)

    def do_gpio_set_direction(self, e):
        self.direction(*self._pin_event(e), str(self.value(e.args[1])))

    def _pin_event(self, e):
        pin, chain = self.pin(e.args[0])
        return pin, e, chain

    def do_gpio_set_level(self, e):
        self.do_digitalWrite(e)

    def do_gpio_set_pull_mode(self, e):
        pull = {"GPIO_PULLUP_ONLY": "Up", "GPIO_PULLDOWN_ONLY": "Down", "GPIO_FLOATING": "Floating"}
        self.pins.fact(self.pin(e.args[0])[0], "pull", pull.get(self.value(e.args[1]), "Floating"))

    def do_gpio_set_intr_type(self, e):
        self.edge(self.pin(e.args[0])[0], e, e.args[1])

    def do_gpio_isr_handler_add(self, e):
        self.pins.note(self.pin(e.args[0])[0], f"Interrupt handler {self.u.text(e.args[1])}(). Its code is not imported.")

    def do_ledc_timer_config(self, e):
        f = self.fields(e.args[0])
        bits = re.fullmatch(r"LEDC_TIMER_(\d+)_BIT", str(self.value(f["duty_resolution"]))) if "duty_resolution" in f else None
        if bits and "freq_hz" in f:
            timer = self.value(f["timer_num"]) if "timer_num" in f else "LEDC_TIMER_0"
            self.timers[timer] = (self.number(f["freq_hz"]), int(bits.group(1)))

    def do_ledc_channel_config(self, e):
        f = self.fields(e.args[0])
        if "gpio_num" not in f:
            raise Unresolved("The pin is filled in elsewhere")
        pin = self.use(e, f["gpio_num"], "PWM")
        timer = self.value(f["timer_sel"]) if "timer_sel" in f else "LEDC_TIMER_0"
        if timer in self.timers:
            self.channels[pin] = self.timers[timer]
            self.wired[pin] = pin
        if "duty" in f:
            self.duty(e, pin, f["duty"], 1 << self.channels.get(pin, (0, 8))[1])

    def _i2c(self, e, items):
        f = self.fields(items)
        if "sda_io_num" in f and "scl_io_num" in f:
            rate = {"rate": self.number(f["master.clk_speed"])} if "master.clk_speed" in f else {}
            self.bus("I2C", e, [self.pin(f["sda_io_num"]), self.pin(f["scl_io_num"])], **rate)

    def do_i2c_param_config(self, e):
        self._i2c(e, e.args[1])

    def do_i2c_new_master_bus(self, e):
        self._i2c(e, e.args[0])

    def do_i2c_master_bus_add_device(self, e):
        f = self.fields(e.args[1])
        if "scl_speed_hz" in f:
            self.bus("I2C", e, rate=self.number(f["scl_speed_hz"]))

    def do_spi_bus_initialize(self, e):
        f = self.fields(e.args[1])
        names = ("mosi_io_num", "miso_io_num", "sclk_io_num")
        if all(n in f for n in names):
            self.bus("SPI", e, [self.pin(f[n]) for n in names])

    def do_spi_bus_add_device(self, e):
        f = self.fields(e.args[1])
        values = {}
        if "clock_speed_hz" in f:
            values["rate"] = self.number(f["clock_speed_hz"])
        if "mode" in f:
            values["mode"] = self.number(f["mode"])
        self.bus("SPI", e, **values)
        if "spics_io_num" in f and self.value(f["spics_io_num"]) != -1:
            self.buses["SPI"].setdefault("cs", []).append(self.pin(f["spics_io_num"])[0])

    def do_uart_set_pin(self, e):
        port = re.sub(r"\D", "", str(self.value(e.args[0])))
        self.bus("UART" + port, e, [self.pin(e.args[1]), self.pin(e.args[2])])

    def do_uart_param_config(self, e):
        port = re.sub(r"\D", "", str(self.value(e.args[0])))
        f = self.fields(e.args[1])
        if "UART" + port in model.routes(self.b) and "baud_rate" in f:
            self.bus("UART" + port, e, rate=self.number(f["baud_rate"]))

    def _adc(self, e, items):
        found = re.fullmatch(r"ADC1?_(?:CHANNEL|CHANNEL_|GPIO)_?(\d+)(?:_CHANNEL)?", str(self.value(items)))
        if not found:
            raise Unresolved("The ADC channel is only known at run time")
        pins = ADC1.get(self.b.model, range(1, 11))
        self.pins.claim(pin_name(self.b, pins[int(found.group(1))]), "ADC", e, self.u.value(items)[1])

    def do_adc1_config_channel_atten(self, e):
        self._adc(e, e.args[0])

    def do_adc_oneshot_config_channel(self, e):
        self._adc(e, e.args[1])

    # Pico SDK

    def do_gpio_set_dir(self, e):
        v = self.value(e.args[1])
        self.use(e, e.args[0], "Output" if v in ("GPIO_OUT", 1) else "Input")

    def do_gpio_put(self, e):
        self.do_digitalWrite(e)

    def do_gpio_pull_up(self, e):
        self.pins.fact(self.pin(e.args[0])[0], "pull", "Up")

    def do_gpio_pull_down(self, e):
        self.pins.fact(self.pin(e.args[0])[0], "pull", "Down")

    def do_adc_gpio_init(self, e):
        self.use(e, e.args[0], "ADC")

    def do_gpio_set_irq_enabled(self, e):
        self.edge(self.pin(e.args[0])[0], e, e.args[1])

    def do_gpio_set_irq_enabled_with_callback(self, e):
        self.edge(self.pin(e.args[0])[0], e, e.args[1], e.args[3])

    def do_gpio_set_function(self, e):
        kind = str(self.value(e.args[1])).removeprefix("GPIO_FUNC_")
        pin, chain = self.pin(e.args[0])
        if kind == "PWM":
            self.pins.claim(pin, "PWM", e, chain)
            self.duties.setdefault(pin, {})
        elif kind in ("I2C", "SPI", "UART"):
            for bus in (kind, kind + "1"):
                for i in range(len(model.roles(bus))):
                    if pin in model.candidates(self.b, bus, i):
                        self.bus(bus, e)
                        self.buses[bus].setdefault("roles", {})[i] = pin
                        self.buses[bus]["where"] += [self.source(at) for _, at in chain]

    def _instance(self, kind, e, i):
        v = str(self.value(e.args[0]))
        bus = kind + ("1" if v.endswith("1") else "")
        self.bus(bus, e, rate=self.number(e.args[i]))

    def do_i2c_init(self, e):
        self._instance("I2C", e, 1)

    def do_spi_init(self, e):
        self._instance("SPI", e, 1)

    def do_uart_init(self, e):
        self._instance("UART", e, 1)

    # STM32 HAL

    def _hal_pins(self, port, items):
        text = self.u.text(self.u.expand(port)) + " " + self.u.text(port)
        found = re.search(r"\bGPIO([A-K])\b", text)
        if not found:
            raise Unresolved("The GPIO port was not found")
        numbers = re.findall(r"GPIO_PIN_(\d+)", self.u.text(self.u.expand(items)))
        if not numbers:
            raise Unresolved("The pin number was not found")
        names = [t for t in items if t.text in self.u.macros]
        out = []
        for i, n in enumerate(numbers):
            chain = [(names[i].text.removesuffix("_Pin").removesuffix("_PIN"), self.u.macros[names[i].text][0])] if len(names) == len(numbers) else []
            out.append((pin_name(self.b, f"P{found.group(1)}{n}"), chain))
        return out

    def do_HAL_GPIO_Init(self, e):
        f = self.fields(e.args[1])
        if "Pin" not in f or "Mode" not in f:
            raise Unresolved("The pin settings are filled in elsewhere")
        mode = str(self.value(f["Mode"]))
        modes = {
            "GPIO_MODE_INPUT": "Input",
            "GPIO_MODE_OUTPUT_PP": "Output",
            "GPIO_MODE_OUTPUT_OD": "Open drain",
            "GPIO_MODE_ANALOG": "ADC",
            "GPIO_MODE_IT_RISING": "Input",
            "GPIO_MODE_IT_FALLING": "Input",
            "GPIO_MODE_IT_RISING_FALLING": "Input",
        }
        if mode not in modes:
            return  # Alternate functions belong to a peripheral.
        for pin, chain in self._hal_pins(e.args[0], f["Pin"]):
            self.pins.claim(pin, modes[mode], e, chain)
            if "Pull" in f:
                pull = {"GPIO_PULLUP": "Up", "GPIO_PULLDOWN": "Down"}
                self.pins.fact(pin, "pull", pull.get(self.value(f["Pull"]), "Floating"))
            if "_IT_" in mode:
                edge = mode.removeprefix("GPIO_MODE_IT_")
                self.pins.fact(pin, "irq", "CHANGE" if edge == "RISING_FALLING" else edge)

    def do_HAL_GPIO_WritePin(self, e):
        for pin, chain in self._hal_pins(e.args[0], e.args[1]):
            self.pins.see(pin, e, chain)
            if self.starting(e):
                self.pins.fact(pin, "initial", self.level(e.args[2]))

    # Results

    def finish(self):
        out = []
        taken = {}
        for name, entry in self.buses.items():
            out.append(self.bus_finding(name, entry))
            for p in entry["pins"] or model.routes(self.b)[name].split():
                taken[p] = name
        for i, part in enumerate(self.parts):
            out.append(self.part_finding(part))
        for pin in self.pins.where:
            found = self.pin_finding(pin, taken)
            if found:
                out.insert(0, found)
        out += self.settings.values()
        out += self.unknown.values()
        for header, where in self.included.items():
            kind = HEADERS.get(posixpath.basename(header))
            if kind and not any(p["kind"].startswith(kind.removesuffix(" sensor")) for p in self.parts):
                if not any(f.area == "Part" and kind in f.text for f in out):
                    out.append(
                        Finding(f"include:{header}", "Library", f"{header} is included", INFERRED, {}, [where],
                                f"No {kind} was found in the code that was read.")
                    )
        return out

    def label(self, pin):
        name = self.pins.names.get(pin, "") or ""
        name = name.removeprefix("BF_")
        return name if name and model.valid_label(name) and name != "PIN_" + pin else ""

    def pin_finding(self, pin, taken):
        claims = self.pins.claims.get(pin, [])
        modes = list(dict.fromkeys(c.mode for c in claims))
        for low, high in REFINES:
            if low in modes and high in modes:
                modes.remove(low)
        real = {c.mode for c in claims if c.explicit}
        if "Input" in modes and "Input" not in real and real & {"Output", "Open drain"}:
            modes.remove("Input")  # Reading an output back.
            claims = [c for c in claims if c.mode != "Input"]
        facts = self.pins.facts.get(pin, {})
        name = self.label(pin)
        where = self.pins.where[pin]
        if pin in taken and not (set(modes) & {"PWM", "ADC", "Touch", "DAC"}):
            return None  # Pin settings of a bus are part of the bus.
        key = "pin:" + (name or pin)
        title = f"{name} on {pin}" if name else pin
        if not modes:
            return Finding(key, "Pin", title, UNRESOLVED, dict(pin=pin, label=name), where, "Used without a pin mode.")
        notes = list(self.pins.notes.get(pin, []))
        value = dict(pin=pin, label=name, mode=modes[0])
        value.update({k: v for k, v in facts.items() if k in ("pull", "initial", "irq", "attenuation")})
        if value["mode"] != "Input":
            value.pop("pull", None)
            value.pop("irq", None)
        if value["mode"] not in ("Output", "Open drain"):
            value.pop("initial", None)
        status = CONFIRMED if any(c.explicit and not c.when for c in claims) else INFERRED
        always = [c for c in claims if not c.when]
        if status == INFERRED:
            conditions = sorted({w for c in claims for w in c.when})
            notes.append("Depends on: " + "; ".join(conditions) + "." if conditions and not always else "Derived from its use.")
        if len(modes) > 1:
            groups = {}
            for c in claims:
                if c.mode in modes:
                    groups.setdefault(c.when, set()).add(c.mode)
            common = groups.get((), set())
            if any(len(g | common) > 1 for g in groups.values()):
                where = [c.where for c in claims] + [w for w in where if w not in [c.where for c in claims]]
                return Finding(key, "Pin", title, CONFLICT, dict(value, modes=modes), where,
                               "The source uses it as " + " and as ".join(modes) + ". Choose one.")
            notes.append("Other modes apply under other conditions.")
        if pin in taken:
            return Finding(key, "Pin", title, CONFLICT, dict(value, modes=modes), where,
                           f"{taken[pin]} also uses this pin.")
        if value["mode"] in ("PWM", "DAC"):
            self.add_duty(pin, name or pin, value, notes)
        shown = ", ".join(str(v) for k, v in value.items() if k in ("mode", "pull", "initial", "irq") and v != "Floating")
        return Finding(key, "Pin", f"{title}: {shown}", status, value, where, " ".join(notes))

    def add_duty(self, pin, name, value, notes):
        entry = self.duties.get(pin, {})
        channel = next((c for c, p in self.wired.items() if p == pin and c in self.channels), None)
        hz, bits = self.channels.get(channel, (0, 8))
        start = entry.get("start")
        if self.b.family == "ESP" and channel is not None and value["mode"] == "PWM":
            permille = round(start[0] * 1000 / start[1]) if start else 0
            value["pwm"] = dict(mcu_pwm.DEFAULT, hz=hz, bits=bits, permille=permille)
        value["duty"] = min(255, round(start[0] * 255 / start[1])) if start else 0
        if "dynamic" in entry or not start:
            reason, where = entry.get("dynamic", ("The duty is set while the program runs", None))
            self.unknown["duty:" + name] = Finding(
                "duty:" + name, "Pin", f"Duty of {name}", UNRESOLVED, {}, [where] if where else [],
                f"{reason}. The draft starts at " + (f"{start[0]} of {start[1]}." if start else "0."),
                ["pin:" + name],
            )

    def bus_finding(self, name, entry):
        roles = model.roles(name)
        default = model.routes(self.b)[name].split()
        pins = entry["pins"]
        note = ""
        if not pins and entry.get("roles"):
            pins = [entry["roles"].get(i, default[i]) for i in range(len(roles))]
            missing = [roles[i] for i in range(len(roles)) if i not in entry["roles"]]
            note = f"No pin was found for {', '.join(missing)}. The usual pin is shown." if missing else ""
        status = CONFIRMED if pins and not note and not entry["when"] else INFERRED
        if not pins:
            pins, note = default, "The source uses the default pins of the board."
        if entry["when"]:
            note += " Depends on: " + "; ".join(sorted(set(entry["when"]))) + "."
        value = dict(bus=name, pins=pins, **{"rate": model.rate(name), **entry["values"]})
        if entry.get("cs"):
            value["cs"] = entry["cs"]
        text = f"{name}: " + ", ".join(f"{r} {p}" for r, p in zip(roles, pins)) + f", {value['rate']} Hz"
        if "conflict" in entry:
            a, b, where = entry["conflict"]
            return Finding("bus:" + name, "Bus", text, CONFLICT, value, [*entry["where"], where],
                           f"Started on {'/'.join(a)} and on {'/'.join(b)}. Choose one.")
        return Finding("bus:" + name, "Bus", text, status, value, entry["where"], note.strip())

    def part_finding(self, part):
        kind, e = part["kind"], part["event"]
        needs = {"I2C": ["bus:I2C"], "SPI": ["bus:SPI"]}.get(model.COMPONENTS[kind][0], [])
        where = [self.source(e.at)]
        options = dict(part["options"])
        pins = []
        note = part.get("note", "")
        if part["pin"]:
            pin, chain = part["pin"]
            required = model.COMPONENTS[kind][0]
            pins.append((pin, chain, "Output" if required == "SPI" else required, "HIGH" if required == "SPI" else ""))
        for role, pin, chain, mode in part["pins"]:
            options[role] = pin
            pins.append((pin, chain, mode, ""))
        for pin, chain, mode, initial in pins:
            if pin not in self.pins.claims:
                self.pins.claim(pin, mode, e, chain)
            if initial:
                self.pins.facts.setdefault(pin, {})["initial"] = initial
            where += [w for _, at in chain if (w := self.source(at)) not in where]
            needs.append("pin:" + (self.label(pin) or pin))
        if model.COMPONENTS[kind][0] == "I2C" and not part["address"] or not (part["pin"] or part["address"]):
            missing = "address" if model.COMPONENTS[kind][0] == "I2C" else "pin"
            return Finding(f"part:{kind}:{e.name}", "Part", f"{kind} {e.name}", UNRESOLVED,
                           dict(type=kind, pin="I2C" if missing == "address" else "", value="", options=options),
                           where, f"The {missing} was not found.", needs)
        driver = kind not in mcu_parts.SENSORS and mcu_parts.supported(kind, self.b) and not note
        if kind in mcu_parts.SENSORS:
            note = "Choose a variable for each reading on the Parts page, then turn the driver on."
        value = dict(type=kind, pin=part["pin"][0] if part["pin"] else "I2C", value=part["address"],
                     driver=bool(driver and self.framework == "Arduino"), options=options)
        place = value["value"] or value["pin"]
        return Finding(f"part:{kind}:{e.name}", "Part", f"{kind} at {place}", INFERRED, value, where, note, needs)


# Project readers


def _library(text, path, line):
    return Finding("lib:" + re.split(r"@|\s", text)[0].casefold(), "Library", text, CONFIRMED,
                   dict(library=text), [(path, line, redact(text))])


def scan(folder, root, target="", board="", framework=""):
    """Analyse one target. board is the profile the user chose when the project does not name one."""
    s = Scan(root, target)
    base = root.path
    defines, folders, sources = [], [], []
    extra = []
    every = [f for f in folder.files if not base or f.startswith(base + "/")]
    code = [f for f in every if f.endswith(CODE)]
    under = lambda *names: [f for f in code if any(f.startswith(_join(base, n) + "/") for n in names)]

    def setting(key, text, value, path, line, status=CONFIRMED, note=""):
        extra.append(Finding("setting:" + key, "Setting", text, status, value, [(path, line, redact(text))], note))

    named = ""
    if root.kind == "Bench Flasher":
        name = _join(base, "config.json")
        try:
            s.config = mcu_project.migrate(model.decode(folder.read(name) or ""))
            named, s.framework = s.config["board"], s.config["framework"]
        except (ValueError, KeyError, TypeError) as exc:
            s.gaps.append(f"{name}: {exc}")
        sources = under("src")
        folders = [_join(base, "src"), _join(base, "include"), _join(base, "src/generated")]
    elif root.kind == "PlatformIO":
        ini = Ini(folder, base)
        env = "env:" + target
        named, path, line = ini.one(env, "board")
        values = ini.words(env, "framework")
        known = [FRAMEWORKS[v] for v in values if v in FRAMEWORKS]
        s.framework = "Arduino" if "Arduino" in known else known[0] if known else ""
        if values and not known:
            s.gaps.append(f"Framework {', '.join(values)} is recognised but not supported")
        if not values and "atmelavr" in " ".join(ini.words(env, "platform")):
            s.framework = "AVR C"
        flags = ini.get(env, "build_flags") + ini.get(env, "build_src_flags")
        defines = _flags(flags)
        source = _join(base, (ini.words("platformio", "src_dir") or ["src"])[0])
        include = _join(base, (ini.words("platformio", "include_dir") or ["include"])[0])
        sources = [f for f in code if not source or f.startswith(source + "/")]
        filters = " ".join(t for k in ("build_src_filter", "src_filter") for t, _, _ in ini.get(env, k))
        rules = re.findall(r"([+-])<([^>]*)>", filters)
        if rules:
            sources = [f for f in sources if f in _wanted(rules, sources, source)]
        local = sorted({_join(*f.split("/")[: (base.count("/") + 1 if base else 0) + 2]) for f in every
                        if f.startswith(_join(base, "lib") + "/") and f.count("/") > (base.count("/") + 1 if base else 0) + 1})
        folders = [include, source] + [p for lib in local for p in (lib, lib + "/src")]
        folders += [_join(base, m) for t, _, _ in flags for m in re.findall(r"-I\s*(\S+)", t)]
        if local:
            s.gaps.append("Local libraries were only used for their headers: " + ", ".join(p.rsplit("/", 1)[-1] for p in local))
        if ini.get(env, "extra_scripts"):
            s.gaps.append("extra_scripts can change this build. They were not run.")
        for text, path_, line_ in ini.get(env, "lib_deps"):
            extra.append(_library(text, path_, line_))
        for key, label in (("board_build.f_cpu", "CPU clock"), ("monitor_speed", "Monitor speed"),
                           ("board_build.partitions", "Partition table"), ("board_upload.flash_size", "Flash size"),
                           ("board_build.arduino.memory_type", "Memory type")):
            text, path_, line_ = ini.one(env, key)
            if text:
                clock = re.fullmatch(r"(\d+)000000L?", text)
                setting(key, f"{label}: {text}", dict(clock=int(clock.group(1))) if clock and key.endswith("f_cpu") else {}, path_, line_)
        s.gaps += ini.gaps
        s.framework = framework or s.framework
        if named == "esp32-s3-devkitc-1":
            # The profiles of this board differ in memory, which the board name alone does not show.
            size = re.match(r"\d+", ini.one(env, "board_upload.flash_size")[0] or "8")
            fits = [k for k, b in BOARDS.items() if k.startswith("esp32-s3-devkitc-1") and b.flash.split()[0] == size.group()]
            memory = ini.one(env, "board_build.arduino.memory_type")[0]
            if memory or len(fits) != 1:
                named, s.boards = ("", fits) if len(fits) > 1 else (fits[0] if fits else named, [])
    elif root.kind == "Arduino sketch":
        s.framework = "Arduino"
        tabs = sorted(f for f in code if posixpath.dirname(f) == base)
        main = [f for f in tabs if f.endswith(".ino")]
        main.sort(key=lambda f: posixpath.basename(f)[:-4] != posixpath.basename(base or folder_name(folder)))
        sources = [tuple(main)] + [f for f in tabs if not f.endswith(".ino")] + under("src")
        folders = [base]
        text = folder.read(_join(base, "sketch.yaml")) or ""
        found = re.search(r"(?m)^\s*(?:default_)?fqbn:\s*(\S+)", text)
        if found:
            named = FQBN.get(":".join(found.group(1).split(":")[:3]), "")
            if not named:
                s.gaps.append(f"Board {found.group(1)} has no matching profile")
    elif root.kind == "ESP-IDF":
        s.framework = "ESP-IDF"
        parts = {f.split("/")[(base.count("/") + 1 if base else 0) + 1] for f in every if f.startswith(_join(base, "components") + "/") and f.count("/") > (base.count("/") + 1 if base else 0) + 1}
        sources = under("main", "src", "components")
        folders = [_join(base, p) for p in ("main", "main/include", "src", "src/include")]
        folders += [_join(base, "components", c, x) for c in sorted(parts) for x in ("", "include")]
        active, chip = {}, ""
        for name in ("sdkconfig", "sdkconfig.defaults"):
            for i, line in enumerate((folder.read(_join(base, name)) or "").split("\n"), 1):
                key, mark, text = line.partition("=")
                if mark and key.startswith("CONFIG_"):
                    active.setdefault(key, (text.strip().strip('"'), _join(base, name), i))
        for key, (text, path_, line_) in active.items():
            defines.append((key, "1" if text == "y" else text or "0", path_, line_))
        chip = active.get("CONFIG_IDF_TARGET", ("", "", 0))[0]
        prefix = {"esp32": "esp32dev", "esp32s3": "esp32-s3", "esp32s2": "esp32-s2", "esp32c3": "esp32-c3", "esp32c6": "esp32-c6"}
        s.boards = [k for k in BOARDS if chip in prefix and k.startswith(prefix[chip])]
        for key, (text, path_, line_) in active.items():
            found = re.fullmatch(r"CONFIG_ESP_DEFAULT_CPU_FREQ_MHZ(?:_(\d+))?", key)
            if found and (found.group(1) or text.isdecimal()) and text != "n":
                mhz = int(found.group(1) or text)
                if not any(f.key == "setting:clock" for f in extra):
                    origin = "" if path_.endswith("sdkconfig") else "From the defaults. No active sdkconfig was found."
                    setting("clock", f"CPU clock {mhz} MHz", dict(clock=mhz), path_, line_, CONFIRMED if not origin else INFERRED, origin)
        if not _join(base, "sdkconfig") in every:
            s.gaps.append("There is no sdkconfig, so only the defaults are known")
    elif root.kind in ("Pico SDK", "CMake"):
        s.framework = "Pico SDK" if root.kind == "Pico SDK" else ""
        path = _join(base, "CMakeLists.txt")
        text = re.sub(r"(?m)#.*$", "", folder.read(path) or "")
        found = re.search(r'(?i)set\s*\(\s*PICO_BOARD\s+"?([\w-]+)', text)
        named = found.group(1) if found else ""
        if s.framework and not named:
            s.boards = ["pico", "pico2"]
        wanted = set()
        for block in re.findall(r"(?is)(?:add_executable|target_sources)\s*\(([^)]*)\)", text):
            for word in block.split()[1:]:
                if "$" in word:
                    s.gaps.append(f"{path}: {word} is computed by CMake")
                elif _join(base, word) in code:
                    wanted.add(_join(base, word))
        sources = sorted(wanted) or code
        for block in re.findall(r"(?is)target_include_directories\s*\(([^)]*)\)", text):
            folders += [_join(base, w.replace("${CMAKE_CURRENT_LIST_DIR}", ".").replace("${CMAKE_CURRENT_SOURCE_DIR}", "."))
                        for w in block.split()[1:] if w not in ("PRIVATE", "PUBLIC", "INTERFACE")]
        for block in re.findall(r"(?is)target_compile_definitions\s*\(([^)]*)\)", text):
            defines += [(w.partition("=")[0], w.partition("=")[2] or "1", path, 1) for w in block.split()[1:] if re.match(r"[A-Za-z_]\w*(=|$)", w) and w not in ("PRIVATE", "PUBLIC", "INTERFACE")]
        folders.append(base)
    elif root.kind == "STM32Cube":
        s.framework = "STM32Cube"
        sources = under("Core/Src", "Src")
        folders = [_join(base, p) for p in ("Core/Inc", "Inc")]
        name = next(f for f in every if f.endswith(".ioc") and posixpath.dirname(f) == base)
        ioc = {}
        for i, line in enumerate((folder.read(name) or "").split("\n"), 1):
            key, mark, text = line.partition("=")
            if mark:
                ioc[key.strip()] = (text.strip().replace("\\#", "#"), name, i)
        chip = ioc.get("Mcu.CPN", ioc.get("Mcu.UserName", ("",)))[0]
        s.boards = [k for k, b in BOARDS.items() if b.family == "STM32" and chip and b.model[:11] == chip[:11]]
        if chip and not s.boards:
            s.gaps.append(f"{chip} has no board profile")
    if named in BOARDS:
        s.board = named
        where = [(path, line, redact(f"board = {named}"))] if root.kind == "PlatformIO" else []
        extra.insert(0, Finding("setting:board", "Board", f"{BOARDS[named].name} ({named})", CONFIRMED, {}, where))
    elif named:
        s.gaps.append(f"Board {named} has no profile in Bench Flasher")
    s.board = board or s.board
    s.framework = framework or s.framework
    if not s.board:
        note = "Choose the board first. A chip name alone does not identify the board." if s.boards else "Choose the board that you use."
        extra.insert(0, Finding("setting:board", "Board", "Board not known", UNRESOLVED, {}, [], note))
        s.findings, s.digests = extra, dict(folder.digests)
        s.gaps += folder.gaps + ["Pins were not analysed, because the board is not known"]
        return s
    b = BOARDS[s.board]
    reader = Reader(b, folder, s.framework)
    known = {"ESP": ("ESP32", "ARDUINO_ARCH_ESP32"), "ESP8266": ("ESP8266", "ARDUINO_ARCH_ESP8266"),
             "AVR": ("__AVR__", "ARDUINO_ARCH_AVR"), "AVR USB": ("__AVR__", "ARDUINO_ARCH_AVR"),
             "STM32": ("ARDUINO_ARCH_STM32",), "Nucleo": ("ARDUINO_ARCH_STM32",)}
    present = set(known.get(b.family, ()))
    if s.framework == "Arduino":
        present.add("ARDUINO")
    chips = {f"CONFIG_IDF_TARGET_{n}" for n in ("ESP32", "ESP32S2", "ESP32S3", "ESP32C3", "ESP32C6", "ESP32C2", "ESP32H2", "ESP32P4")}
    if b.family == "ESP":
        present.add("CONFIG_IDF_TARGET_" + "".join(b.model.split("-")[: 2 if b.model[6:7].isalpha() and b.model[7:8].isdigit() else 1]))
    absent = {n for names in known.values() for n in names} | {"ARDUINO"} | chips
    platform = [(n, "1" if n != "ARDUINO" else "10800", "", 0) for n in sorted(present)]
    if s.framework not in ("Arduino", ""):
        absent.discard("ESP32")  # Only a name of the Arduino core.
    count = len(sources)
    for i, item in enumerate(sources):
        if folder.cancelled():
            raise Cancelled
        unit = mcu_csource.Unit(folder.read, platform + defines, folders, absent - present)
        for name in item if isinstance(item, tuple) else (item,):
            unit.add(name)
        reader.unit(unit)
        s.read += [f for f in unit.files if f not in s.read]
        s.gaps += unit.limits + [f"{name}: header not found" for name in unit.missing]
    if not count:
        s.gaps.append("No source files were found for this target")
    s.findings = extra + _cube(reader, ioc, b) if root.kind == "STM32Cube" else extra + reader.finish()
    if count and not any(f.area in ("Pin", "Bus") for f in s.findings):
        s.gaps.append("No pin setup was recognised. Direct register access is not analysed")
    s.gaps = list(dict.fromkeys(s.gaps + folder.gaps))
    s.digests = dict(folder.digests)
    return s


def _cube(reader, ioc, b):
    """Merge the .ioc settings with what the source does. Both sides stay visible when they differ."""
    declared = {}
    buses = {}

    def event(key):
        text, path, line = ioc[key]
        return mcu_csource.Event("call", key, at=mcu_csource.Token("", path, line))

    for key, (text, path, line) in ioc.items():
        found = re.fullmatch(r"(P[A-K]\d+)\S*\.Signal", key)
        if not found:
            continue
        pin = found.group(1)
        root = key[: -len("Signal")]
        get = lambda name: ioc.get(root + name, ("",))[0]
        mode = {"GPIO_Output": "Output", "GPIO_Input": "Input", "GPIO_Analog": "ADC"}.get(text)
        if text.startswith("GPXTI"):
            mode = "Input"
        elif re.match(r"(S_)?ADC|ADCx_IN|ADC\d_IN", text):
            mode = "ADC"
        elif re.match(r"S_TIM\d+_CH\d", text):
            mode = "PWM"
        bus = re.fullmatch(r"(I2C1|SPI1|USART1)_(SDA|SCL|MOSI|MISO|SCK|TX|RX)", text)
        if bus:
            name = {"I2C1": "I2C", "SPI1": "SPI", "USART1": "UART"}[bus.group(1)]
            buses.setdefault(name, {})[bus.group(2)] = (pin, key)
            continue
        if not mode:
            continue
        try:
            pin_name(b, pin)
        except Unresolved as exc:
            reader.unknown["pin:" + pin] = Finding("pin:" + pin, "Pin", f"{pin}: {text}", UNRESOLVED, {}, [(path, line, text)], f"{exc}.")
            continue
        declared[pin] = mode
        label = re.sub(r"\W", "_", get("GPIO_Label").split(" ")[0])
        e = event(key)
        reader.pins.claim(pin, mode, e)
        if label:
            reader.pins.names.setdefault(pin, label)
        pull = {"GPIO_PULLUP": "Up", "GPIO_PULLDOWN": "Down"}.get(get("GPIO_PuPd"))
        if pull:
            reader.pins.fact(pin, "pull", pull)
        edge = re.fullmatch(r"GPIO_MODE_IT_(RISING_FALLING|RISING|FALLING)", get("GPIO_ModeDefaultEXTI"))
        if text.startswith("GPXTI"):
            reader.pins.fact(pin, "irq", {"RISING_FALLING": "CHANGE"}.get(edge.group(1), edge.group(1)) if edge else "RISING")
        if mode == "Output":
            reader.pins.fact(pin, "initial", "HIGH" if get("PinState") == "GPIO_PIN_SET" else "LOW")
    for name, pins in buses.items():
        roles = model.roles(name)
        if all(r in pins for r in roles):
            reader.bus(name, event(pins[roles[0]][1]), [(pins[r][0], []) for r in roles])
            speed = ioc.get("I2C1.ClockSpeed") if name == "I2C" else ioc.get("USART1.BaudRate") if name == "UART" else None
            if speed and speed[0].isdecimal():
                reader.buses[name]["values"]["rate"] = int(speed[0])
        else:
            first = next(iter(pins.values()))
            reader.unknown["bus:" + name] = Finding(
                "bus:" + name, "Bus", f"{name}: " + ", ".join(f"{r} {p}" for r, (p, _) in pins.items()),
                UNRESOLVED, {}, [reader.source(event(first[1]).at)], "Not every signal of this bus has a pin.")
    out = reader.finish()
    clock = ioc.get("RCC.SYSCLKFreq_VALUE") or ioc.get("RCC.HCLKFreq_Value")
    if clock and clock[0].isdecimal():
        mhz = int(clock[0]) // 1000000
        ok = mhz in b.clocks
        out.append(Finding("setting:clock", "Setting", f"CPU clock {mhz} MHz", CONFIRMED if ok else UNRESOLVED,
                           dict(clock=mhz) if ok else {}, [(clock[1], clock[2], clock[0])], "" if ok else "The board profile does not offer this clock."))
    return out


# From findings to a draft


def draft(s, keys, values=None, name="", start=None):
    """Build a configuration from the accepted findings. values holds corrections by key."""
    values = values or {}
    d = start or model.new(s.board, name or "Imported")
    if not start and s.framework in BOARDS[s.board].frameworks:
        d["framework"] = s.framework
    accepted = [f for f in s.findings if f.key in keys]
    for f in accepted:
        put(d, f, values.get(f.key, f.value))
    return mcu_project.fill_ids(d)


def put(d, f, value):
    if f.key.startswith("duty:") and "duty" in value:
        for c in d["pins"].values():
            if c["label"] == f.key[5:] or f.key[5:] in d["pins"] and c is d["pins"][f.key[5:]]:
                c["duty"] = round(value["duty"] * 255 / 100)
                if "pwm" in c:
                    c["pwm"] = dict(c["pwm"], permille=value["duty"] * 10)
    elif f.area == "Pin" and "mode" in value:
        fields = {k: v for k, v in value.items() if k in model.pin_config() or k == "pwm"}
        d["pins"][value["pin"]] = model.pin_config(**fields)
    elif f.area == "Bus" and "pins" in value:
        entry = {k: v for k, v in value.items() if k != "bus"}
        d["buses"][value["bus"]] = dict(entry, pins=list(value["pins"]))
    elif f.area == "Part" and "type" in value:
        d["components"].append(json.loads(json.dumps(value)))
    elif f.area == "Library" and "library" in value:
        d.setdefault("libraries", []).append(value["library"])
    elif "clock" in value and value["clock"] in BOARDS[d["board"]].clocks:
        d["clock"] = value["clock"]


def selectable(f):
    """True when a finding can go into a draft without a correction."""
    return f.status in (CONFIRMED, INFERRED) and bool(f.value)


def report(s):
    """Local text report. Paths are relative and known secret names are blanked out."""
    out = [f"{s.root.kind} project {s.root.path or '.'}" + (f", target {s.target}" if s.target else "")]
    out.append(f"Board {s.board or 'not known'}, framework {s.framework or 'not known'}")
    out.append(f"{len(s.read)} source files read. A pin without a finding is not proven to be free.")
    out += ["", "Not covered:"] + [f"- {g}" for g in s.gaps] if s.gaps else []
    for f in s.findings:
        out += ["", f"[{f.status}] {f.text}"] + ([f"  {f.note}"] if f.note else [])
        out += [f"  {path}:{line}  {text}" for path, line, text in f.where]
    return "\n".join(out)
