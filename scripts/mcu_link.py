"""Protocols: binary frames, Modbus RTU, CAN and network messages. Settings, checks, C runtime and the same logic in Python.

Ports follows C step by step. test_mcu_link.py feeds both the same bytes and compares every result.
"""

import re

import mcu_logic as logic
import mcu_project
from mcu_devices import BOARDS

KINDS = ("Start bytes", "SLIP", "Modbus server", "Modbus client", "CAN", "MQTT", "HTTP server", "ESP-NOW", "BLE")
PACKETS = KINDS[4:]  # Arrive as a whole, from a driver or a network task.
TEXT = ("MQTT", "HTTP server")  # Numbers as text, separated by commas.
NETWORK = KINDS[5:]
CHECKS = ("None", "Sum8", "CRC8", "CRC16")
TYPES = ("u8", "i8", "u16", "i16", "u32", "i32")
SIZE = dict(zip(TYPES, (1, 1, 2, 2, 4, 4)))
TABLES = ("Coil", "Discrete input", "Input register", "Holding register")
LINK = dict(
    name="link", bus="", kind=KINDS[0], direction="", address=1, addressed=False, start="AA 55", check="CRC16",
    order="Little", sequence=False, window=0, gap=50, period=1000, timeout=200, retries=2,
    peer="", port=4000, extended=False, listen=False, retain=False, stale=False, channel=1, secure=True,
)
MESSAGE = dict(name="message", code=1, send=False, topic="")
FIELD = dict(name="value", type="u16", var="", value=0)
REGISTER = dict(name="register", table=TABLES[3], address=0, type="u16", swap=False, var="", write=False)
PAYLOAD, ITEMS, FIELDS = 64, 32, 16
MATRIX = [
    ("Framed serial and SLIP, UART or RS485", "Arduino, ESP-IDF, Pico SDK, STM32Cube with receive DMA", "Compiled and compared with the preview. Not tried on a board."),
    ("Modbus RTU server and client", "Arduino, ESP-IDF, Pico SDK, STM32Cube with receive DMA", "Compiled and compared with the preview. Not tried on a board."),
    ("Any of these with AVR C", "Not available", "The generated AVR C project has no serial receiver."),
    ("CAN messages", "ESP32 boards with a TWAI bus, Uno R4 with the CAN port", "Compiled and compared with the preview. Not tried on a bus."),
    ("Frames and Modbus RTU over TCP", "ESP32 boards, Arduino and ESP-IDF", "Compiled. Not tried on a network."),
    ("Frames and Modbus RTU over the USB serial port", "Arduino boards with a USB serial port and Pico SDK, without live diagnostics", "Compiled. Not tried on a board."),
    ("MQTT, HTTP server, ESP-NOW", "ESP32 boards, Arduino and ESP-IDF", "Compiled and compared with the preview. Not tried on a network."),
    ("BLE", "ESP32 boards except ESP32-S2, Arduino and ESP-IDF", "Compiled and compared with the preview. Not tried with a phone."),
    ("CAN FD, bit positions and scaling of CAN signals", "Not available", "Fields are whole bytes in their order."),
    ("Modbus TCP, HTTP client, network on ESP8266, Uno R4 and Pico", "Not available", ""),
    ("USB keyboard, mouse, storage and host", "Not available", "Only the serial port is used."),
]


def full(k):
    return {**LINK, **k}


def modbus(k):
    return k["kind"].startswith("Modbus")


def packets(k):
    return k["kind"] in PACKETS


def networked(k):
    return k["kind"] in NETWORK or k["bus"] == "TCP"


def carriers(d, kind):
    """Buses that a kind of protocol can use in this project."""
    b, fw = BOARDS[d["board"]], d["framework"]
    if kind == "CAN":
        return [x for x in d["buses"] if x == "TWAI"] + ["CAN"] * bool(d.get("ports", {}).get("can"))
    if kind in NETWORK:
        return [kind] if b.family == "ESP" and not (kind == "BLE" and d["board"].startswith("esp32-s2")) else []
    out = [x for x in d["buses"] if x.startswith("UART")] if fw != "AVR C" else []
    usb = fw == "Arduino" and b.family != "STM32" and "UART" not in d["buses"] or fw == "Pico SDK"
    return out + ["TCP"] * (b.family == "ESP") + ["USB"] * bool(usb and not d["diagnostic"])


def states(k):
    """True when the board can tell whether the other side is there."""
    return k["bus"] == "TCP" or packets(k) and k["kind"] != "ESP-NOW"


def topic(m):
    return m["topic"] or m["name"]


def items(k):
    """Messages or registers of a link."""
    if modbus(k):
        return [{**REGISTER, **x} for x in k.get("registers", [])]
    return [{**MESSAGE, **x, "fields": [{**FIELD, **f} for f in x.get("fields", [])]} for x in k.get("messages", [])]


def links(d):
    return [full(k) for k in d.get("links", [])]


def fresh(d, name="link"):
    buses = [b for b in d["buses"] if b.startswith("UART")]
    taken = {k["bus"] for k in links(d)}
    return dict(
        LINK, id=mcu_project.fresh("link"), name=logic.unused(name, [k["name"] for k in links(d)]),
        bus=next((b for b in buses if b not in taken), ""), messages=[], registers=[],
    )


def check(d):
    found = d.get("links", [])
    good = isinstance(found, list)
    shaped = lambda x, defaults: isinstance(x, dict) and all(type(x.get(k, v)) is type(v) for k, v in defaults.items())
    for k in found if good else ():
        good = good and shaped(k, LINK) and all(isinstance(k.get(n, []), list) for n in ("messages", "registers"))
        good = good and all(shaped(x, REGISTER) for x in k.get("registers", []))
        for x in k.get("messages", []) if good else ():
            good = good and shaped(x, MESSAGE) and isinstance(x.get("fields", []), list) and all(shaped(f, FIELD) for f in x.get("fields", []))
    if not good:
        raise ValueError("Invalid protocol settings.")


def starts(k):
    try:
        return bytes.fromhex(k["start"]) if k["kind"] == KINDS[0] else b""
    except ValueError:
        return b""


def layout(k, m):
    """(name, size) of each part of a frame, before SLIP adds its marks."""
    if packets(k):
        return [("number", 1)] * k["sequence"] + [(f["name"], SIZE.get(f["type"], 1)) for f in m["fields"]]
    parts = [("start", len(starts(k)))] if starts(k) else []
    parts += [("address", 1)] * k["addressed"] + [("code", 1)] + [("number", 1)] * k["sequence"]
    parts += [(f["name"], SIZE.get(f["type"], 1)) for f in m["fields"]]
    return parts + ([("check", 2 if k["check"] == "CRC16" else 1)] if k["check"] != "None" else [])


def length(k, m):
    return sum(size for _, size in layout(k, m))


def numeric(d, value):
    kind, key = mcu_project.ids(d).get(value, ("", ""))
    return logic.variables(d)[key] if kind == "variable" else None


def fits(type_, value):
    low, high = {"u8": (0, 255), "i8": (-128, 127), "u16": (0, 65535), "i16": (-32768, 32767), "u32": (0, 2**31 - 1)}.get(type_, (-(2**31), 2**31 - 1))
    return low <= value <= high


def validate(d, error, warn):
    from mcu_model import valid_label

    found, names, buses = links(d), set(), set()
    if not found:
        return
    fw = d["framework"]
    if fw == "AVR C":
        error("", "Protocols need Arduino, ESP-IDF, Pico SDK or STM32Cube. The AVR C project has no serial receiver.")
    listened = {r["trigger"].get("source") for r in logic.rules(d) if r["trigger"]["type"] == "Frame"}
    switched = {s["target"] for r in logic.rules(d) for *_, s in logic.steps(r) if s["do"] in ("Output", "Pulse", "PWM")}
    for k in found:
        text = f"Protocol {k['name']}"
        if not valid_label(k["name"]) or k["name"].upper() in names:
            error("", text + " needs a unique name with only letters, digits and underscores.")
        names.add(k["name"].upper())
        bus = d["buses"].get(k["bus"])
        if k["kind"] not in KINDS:
            error("", text + " has an unknown setting.")
            continue
        if k["bus"] not in carriers(d, k["kind"]):
            what = "CAN bus" if k["kind"] == "CAN" else "UART bus" if k["bus"] not in ("TCP", "USB", *NETWORK) else ""
            error("", f"{text} needs a configured {what}." if what else f"{text}: {k['bus']} is not available with this board and these settings.")
            continue
        if k["bus"] in buses:
            error("", f"{text}: {k['bus']} is already used by another protocol.")
        buses.add(k["bus"])
        if packets(k):
            _packets(d, k, text, listened, error, warn)
            continue
        if k["bus"] == "TCP":
            if k["peer"] and not address(k["peer"]):
                error("", text + " needs an address such as 192.168.1.20, or none to wait for a connection.")
            if not 1 <= k["port"] <= 65535:
                error("", text + " needs a port from 1 to 65535.")
            warn("", text + " is neither encrypted nor protected by a password. Use it only in a network that you trust.")
        if k["bus"] == "USB" and (logic.uses(d, "Send") or logic.uses(d, "Message")):
            error("", text + " needs the USB serial port alone. Rules use it for text messages.")
        if k["bus"] in ("TCP", "USB") and k["direction"]:
            error("", text + " has a direction pin, which only a UART needs.")
        number = k["bus"][4:] or "0"
        if fw == "STM32Cube" and bus and not bus.get("dma"):
            error("", f"{text} needs receive DMA for {k['bus']}.")
        if any(d.get("ports", {}).get(x) for x in (f"uart{number}_rx", f"uart{number}_tx", f"uart{number}_pdc", "uart_tx")):
            error("", f"{text}: turn off the DMA example of {k['bus']} on the Ports page.")
        if d["diagnostic"]:
            warn("", f"{text}: do not run the loopback test of {k['bus']} while other devices are connected.")
        if k["kind"] not in KINDS or k["check"] not in CHECKS or k["order"] not in ("Little", "Big"):
            error("", text + " has an unknown setting.")
            continue
        if k["direction"]:
            kind, pin = mcu_project.ids(d).get(k["direction"], ("", ""))
            c = d["pins"].get(pin, {})
            if kind != "signal" or c.get("mode") != "Output":
                error("", text + " needs a digital output as direction pin.")
            elif c["initial"] == c["active"]:
                error(pin, f"{text}: the direction pin must start inactive, so that the board listens.")
            elif k["direction"] in switched:
                error(pin, f"{text}: a rule switches the direction pin.")
        if not 1 <= k["gap"] <= 10000 or not 0 <= k["window"] <= 3600000:
            error("", text + " has an invalid pause or repeat time.")
        if k["kind"] == KINDS[3] and not (10 <= k["period"] <= 3600000 and 10 <= k["timeout"] <= 10000 and 0 <= k["retries"] <= 10):
            error("", text + " needs a period of at least 10 ms, a timeout of 10-10000 ms and at most 10 retries.")
        if not 1 <= k["address"] <= (247 if modbus(k) else 255):
            error("", text + " has an invalid address.")
        own = items(k)
        if not 1 <= len(own) <= ITEMS:
            error("", f"{text} needs 1 to {ITEMS} {'registers' if modbus(k) else 'messages'}.")
        labels = [x["name"].upper() for x in own]
        if len(labels) != len(set(labels)) or not all(map(valid_label, labels)):
            error("", text + " needs unique message or register names with only letters, digits and underscores.")
        if modbus(k):
            _registers(d, k, own, text, error)
            if k["kind"] == KINDS[2] and k["gap"] > 20:
                warn("", f"{text} answers only after a pause of {k['gap']} ms. Most masters expect an answer sooner.")
            continue
        if k["kind"] == KINDS[0] and not 1 <= len(starts(k)) <= 2:
            error("", text + " needs one or two start bytes, such as AA 55.")
        receive = [x for x in own if not x["send"]]
        if k["check"] == "None" and receive:
            warn("", text + " has no checksum, so a damaged frame can change variables.")
        if not k["sequence"] and any(x.get("id") in listened for x in receive):
            warn("", text + " has no frame number, so a frame that arrives twice runs its rules twice.")
        codes = [x["code"] for x in receive]
        if len(codes) != len(set(codes)):
            error("", text + " has two received messages with the same code.")
        for x in own:
            _message(d, x, f"{text}, message {x['name']}", error)


def address(text):
    """Four bytes of an IPv4 address, or None."""
    parts = text.split(".")
    good = len(parts) == 4 and all(x.isascii() and x.isdigit() and len(x) < 4 and int(x) < 256 for x in parts)
    return bytes(map(int, parts)) if good else None


def hardware(text):
    """Six bytes of a hardware address, or None. Nothing means everyone."""
    if not text:
        return b"\xff" * 6
    return bytes.fromhex(text.replace(":", "")) if re.fullmatch(r"([0-9A-Fa-f]{2}:){5}[0-9A-Fa-f]{2}", text) else None


def _packets(d, k, text, listened, error, warn):
    from mcu_model import valid_label

    kind, own = k["kind"], items(k)
    most = 16 if kind == "BLE" else ITEMS
    if not 1 <= len(own) <= most:
        error("", f"{text} needs 1 to {most} messages.")
    labels = [x["name"].upper() for x in own]
    if len(labels) != len(set(labels)) or not all(map(valid_label, labels)):
        error("", text + " needs unique message or register names with only letters, digits and underscores.")
    if k["order"] not in ("Little", "Big") or not 0 <= k["window"] <= 3600000:
        error("", text + " has an unknown setting.")
    if kind in TEXT and k["sequence"]:
        error("", text + " sends numbers as text, so it cannot have a frame number.")
    receive = [x for x in own if not x["send"]]
    limit = (0x1FFFFFFF if k["extended"] else 0x7FF) if kind == "CAN" else 255
    for group in (own,) if kind == "BLE" else (receive, [x for x in own if x["send"]] if kind == "HTTP server" else []):
        for values, what in (([x["code"] for x in group], "code"), ([topic(x) for x in group] if kind in TEXT else [], "topic or path")):
            if len(values) != len(set(values)):
                error("", f"{text} has two {'' if kind == 'BLE' else 'received '}messages with the same {what}.")
    for x in own:
        _message(d, x, f"{text}, message {x['name']}", error, limit)
        if kind == "CAN" and length(k, x) > 8:
            error("", f"{text}, message {x['name']} has more than the 8 bytes of a CAN message.")
        if kind == "BLE" and length(k, x) > 60:
            error("", f"{text}, message {x['name']} has more than 60 bytes.")
        if kind in TEXT and not re.fullmatch(r"[A-Za-z0-9_\-/.]{1,80}", topic(x)):
            error("", f"{text}, message {x['name']} needs a topic or path of letters, digits and _ - / . only.")
    if not k["sequence"] and kind in ("ESP-NOW", "CAN") and any(x.get("id") in listened for x in receive):
        warn("", text + " has no frame number, so a message that arrives twice runs its rules twice.")
    if kind == "CAN":
        if k["listen"] and any(x["send"] for x in own):
            error("", text + " only listens, so it cannot send.")
        if k["listen"] and k["bus"] == "CAN":
            error("", text + ": this board cannot only listen.")
        warn("", text + " needs a CAN transceiver, and 120 ohm at both ends of the bus.")
        return
    if d["framework"] == "Arduino" and any(x["kind"] == "BLE" for x in links(d)) and any(x["kind"] in NETWORK[:3] for x in links(d)):
        warn("", text + ": BLE and Wi-Fi together may not fit into the program memory. Build the project to find out.")
    if kind == "ESP-NOW":
        if hardware(k["peer"]) is None:
            error("", text + " needs a hardware address such as 24:6F:28:01:02:03, or none for every board nearby.")
        if not 1 <= k["channel"] <= 13:
            error("", text + " needs a channel from 1 to 13.")
        warn("", text + " is not encrypted. Any board nearby can imitate it.")
    if kind == "BLE" and not k["secure"] and receive:
        warn("", text + " can be changed by any phone nearby. Turn on pairing.")
    if kind == "MQTT" and receive:
        warn("", text + ": everyone who may write to these topics can change the variables. Limit this at the broker.")


def restrictions(d, error):
    """Settings of the project that do not work together with a network."""
    found = [k for k in links(d) if networked(k)]
    if not found:
        return
    if any(s["mode"] == "Light" for s in logic.sleeps(d)):
        error("", f"Protocol {found[0]['name']} would lose its connection in light sleep. Use deep sleep or remove the sleep step.")
    from mcu_sleep import chip

    if any(k["kind"] != "BLE" for k in found):
        second = {"esp32": {0, 2, 4, 12, 13, 14, 15, 25, 26, 27}, "esp32-c3": {5}, "esp32-c6": set()}.get(chip(d["board"]), set(range(11, 21)))
        for p, c in d["pins"].items():
            if c["mode"] == "ADC" and int("".join(filter(str.isdigit, p)) or -1) in second:
                error(p, "The radio needs this ADC for itself. Choose a pin of ADC1.")


def _variable(d, value, write, text, error):
    v = numeric(d, value)
    if v is None:
        error("", text + " refers to a missing variable.")
    elif write and logic.derived(v):
        error("", f"{text} would change {v['name']}, which is calculated or measured.")


def _message(d, m, text, error, most=255):
    from mcu_model import valid_label

    if not 0 <= m["code"] <= most:
        error("", f"{text} needs a code from 0 to {most}.")
    if len(m["fields"]) > FIELDS or sum(SIZE.get(f["type"], 99) for f in m["fields"]) > PAYLOAD:
        return error("", f"{text} needs at most {FIELDS} known fields and {PAYLOAD} bytes.")
    names = [f["name"].upper() for f in m["fields"]]
    if len(names) != len(set(names)) or not all(map(valid_label, names)):
        error("", text + " needs unique field names with only letters, digits and underscores.")
    used = [f["var"] for f in m["fields"] if f["var"]]
    if not m["send"] and len(used) != len(set(used)):
        error("", text + " stores two fields in the same variable.")
    for f in m["fields"]:
        if f["var"]:
            _variable(d, f["var"], not m["send"], text, error)
        elif not fits(f["type"], f["value"]):
            error("", f"{text}: {f['value']} does not fit in {f['name']}.")


def words(x):
    """Addresses that a register takes."""
    return 2 if x["table"] in TABLES[2:] and x["type"] in ("u32", "i32") else 1


def _registers(d, k, own, text, error):
    cells = set()
    for x in own:
        name = f"{text}, register {x['name']}"
        if x["table"] not in TABLES or x["type"] not in TYPES[2:]:
            error("", name + " has an unknown table or type.")
            continue
        here = {(x["table"], x["address"] + i) for i in range(words(x))}
        if not 0 <= x["address"] <= 65536 - words(x):
            error("", name + " needs an address from 0 to 65535.")
        if k["kind"] == KINDS[2] and here & cells:
            error("", name + " overlaps another register.")
        cells |= here
        if x["write"] and x["table"] in TABLES[1:3]:
            error("", f"{name}: a {x['table'].lower()} is read-only in Modbus.")
        # The server stores what a master writes. The client stores what it reads.
        _variable(d, x["var"], x["write"] if k["kind"] == KINDS[2] else not x["write"], name, error)


# ---- the same logic in Python ----------------------------------------------------------------------


def checksum(kind, data):
    if kind == "Sum8":
        return bytes([sum(data) & 255])
    if kind == "CRC8":
        x = 0
        for b in data:
            x ^= b
            for _ in range(8):
                x = (x << 1 ^ (7 if x & 128 else 0)) & 255
        return bytes([x])
    if kind == "CRC16":
        x = 0xFFFF
        for b in data:
            x ^= b
            for _ in range(8):
                x = x >> 1 ^ (0xA001 if x & 1 else 0)
        return x.to_bytes(2, "little")
    return b""


def unpack(type_, data, big):
    x = int.from_bytes(data, "big" if big else "little", signed=type_[0] == "i")
    return x if fits(type_, x) else None


def pack(type_, value, big):
    if value is None or not fits(type_, value):
        return None
    return value.to_bytes(SIZE[type_], "big" if big else "little", signed=type_[0] == "i")


def slip(data):
    return b"\xc0" + b"".join({0xC0: b"\xdb\xdc", 0xDB: b"\xdb\xdd"}.get(b, bytes([b])) for b in data) + b"\xc0"


COUNTERS = ("good", "bad", "repeated", "rejected", "unsent", "silent")


def capacity(d):
    """Bytes of one receive buffer. A longer Modbus request is refused."""
    small = BOARDS[d["board"]].family.startswith("AVR")
    out = 16
    for k in links(d):
        if packets(k):
            continue
        out = max([out, (64 if small else 256) if modbus(k) else 0] + ([] if modbus(k) else [length(k, m) for m in items(k)]))
    return out


class Port:
    """One link. engine offers clock, set, read, invalidate, arrived, transmit and record."""

    def __init__(self, engine, d, k):
        self.engine, self.k, self.items = engine, k, items(k)
        self.limits = {v["id"]: logic.bounds(v) for v in logic.variables(d)}
        self.names = {v["id"]: v["name"] for v in logic.variables(d)}
        self.capacity = capacity(d)
        self.start, self.big = starts(k), k["order"] == "Big"
        self.data, self.waiting = b"", b""
        self.arriving = []  # Whole packets as (code, data, kept by the broker).
        self.up, self.was = True, False
        self.bad = self.escaped = False
        self.last = self.sent = self.number_at = self.asked = self.freed = self.tries = 0
        self.number = self.busy = None
        self.pending = set()
        self.count = dict.fromkeys(COUNTERS, 0)
        self.cursor = len(self.items)
        self.cycle = None

    def note(self, what, text):
        self.count[what] = (self.count[what] + 1) & 0xFFFF
        self.engine.record("link", self.k["id"], what, text=f"{self.k['name']}: {text}")

    def since(self, at):
        return (self.engine.clock - at) % (1 << 32)

    def in_range(self, key, value):
        return value is not None and self.limits[key][0] <= value <= self.limits[key][1]

    def poll(self):
        if self.cycle is None:
            self.cycle = (self.engine.clock - self.k["period"]) % (1 << 32)
        if not self.up and not states(self.k):
            self.waiting, self.arriving = b"", []  # The cable is out.
        if packets(self.k):
            got, self.arriving = self.arriving[:32], self.arriving[32:]
            for x in got:
                self.packet(*x)
            return
        got, self.waiting = self.waiting[:256], self.waiting[256:]
        for b in got:
            self.last = self.engine.clock
            self.take(b)
        quiet = bool(self.data or self.bad) and self.since(self.last) > self.k["gap"]
        if modbus(self.k):
            whole = b""
            if quiet:
                if self.bad or len(self.data) < 4 or checksum("CRC16", self.data[:-2]) != self.data[-2:]:
                    self.note("bad", "damaged frame")
                else:
                    whole = self.data[:-2]
                self.clear()
            if self.k["kind"] == KINDS[2]:
                if whole:
                    self.serve(whole)
            else:
                self.master(whole)
        elif quiet:
            self.note("bad", "incomplete frame")
            self.clear()

    def change(self):
        """Tell the rules about a new or lost connection."""
        if self.up != self.was:
            self.was = self.up
            self.engine.linked(self.k["id"], self.up)

    def packet(self, code, data, stale):
        k = self.k
        if stale and not k["stale"]:
            return self.note("repeated", "value kept by the broker ignored")
        m = next((m for m in self.items if not m["send"] and m["code"] == code), None)
        if m is None:
            return None if k["kind"] == "CAN" else self.note("bad", "unknown code")
        number = None
        if k["kind"] in TEXT:
            parts = data.split(b",") if m["fields"] else []
            good = len(parts) == len(m["fields"]) and all(re.fullmatch(rb" *-?[0-9]{1,10} *", x) for x in parts)
            values = [int(x) for x in parts] if good else [1 << 40]
            if not all(-(1 << 31) <= x < 1 << 31 for x in values):
                return self.note("bad", "text without the expected numbers")
        else:
            if len(data) != length(k, m):
                return self.note("bad", "wrong length")
            if k["sequence"]:
                number, data = data[0], data[1:]
                if number == self.number and (not k["window"] or self.since(self.number_at) < k["window"]):
                    return self.note("repeated", f"{m['name']} repeated, ignored")
            values = []
            for f in m["fields"]:
                values.append(unpack(f["type"], data[: SIZE[f["type"]]], self.big))
                data = data[SIZE[f["type"]] :]
        for f, v in zip(m["fields"], values):
            if v is None or f["var"] and not self.in_range(f["var"], v):
                return self.note("rejected", f"{m['name']} rejected, {f['name']} is out of range")
        if k["sequence"]:
            self.number, self.number_at = number, self.engine.clock
        self.note("good", f"{m['name']} " + ", ".join(f"{f['name']}={v}" for f, v in zip(m["fields"], values)))
        for f, v in zip(m["fields"], values):
            if f["var"]:
                self.engine.set(f["var"], v)
        self.engine.arrived(m["id"])

    def body(self, m):
        """What a packet message carries now, or None when a value is unknown or too large."""
        values = [self.value(f["var"]) if f["var"] else f["value"] for f in m["fields"]]
        if self.k["kind"] in TEXT:
            return None if None in values else ",".join(map(str, values)).encode()
        parts = [pack(f["type"], v, self.big) for f, v in zip(m["fields"], values)]
        return None if None in parts else bytes([self.sent] * self.k["sequence"]) + b"".join(parts)

    def clear(self):
        self.data, self.bad, self.escaped = b"", False, False

    def take(self, b):
        if self.k["kind"] == KINDS[1]:
            if b == 0xC0:
                if self.data or self.bad:
                    self.framed()
                return self.clear()
            if b == 0xDB:
                if self.escaped:
                    self.bad = True
                self.escaped = True
                return
            if self.escaped:
                if b not in (0xDC, 0xDD):
                    self.bad = True
                b = {0xDC: 0xC0, 0xDD: 0xDB}.get(b, b)
                self.escaped = False
        if len(self.data) < self.capacity:
            self.data += bytes([b])
        else:
            self.bad = True
        if self.k["kind"] == KINDS[0]:
            self.scan()

    def split(self, data):
        """(message, body) when data starts with a whole frame, None when more bytes are needed, else a reason."""
        k = self.k
        at = len(self.start)
        if data[:at] != self.start[: len(data)]:
            return "noise"
        head = at + k["addressed"] + 1
        if len(data) < head:
            return None
        m = next((m for m in self.items if not m["send"] and m["code"] == data[head - 1]), None)
        if m is None:
            return "unknown code"
        size = length(k, m)
        if len(data) < size:
            return None
        n = size - len(checksum(k["check"], b""))
        if checksum(k["check"], data[at:n]) != data[n:size]:
            return "wrong checksum"
        return m, data[at:n], size

    def scan(self):
        while self.data:
            found = self.split(self.data)
            if found is None:
                return
            if isinstance(found, str):
                if found != "noise":
                    self.note("bad", found)
                self.data = self.data[1:]
                continue
            self.data = self.data[found[2] :]
            self.accept(found[0], found[1])

    def framed(self):
        found = "damaged frame" if self.bad or self.escaped else self.split(self.data) or "incomplete frame"
        if isinstance(found, str) or found[2] != len(self.data):
            return self.note("bad", found if isinstance(found, str) else "wrong length")
        self.accept(found[0], found[1])

    def accept(self, m, body):
        k = self.k
        if k["addressed"]:
            if body[0] != k["address"]:
                return
            body = body[1:]
        body = body[1:]
        if k["sequence"]:
            number, body = body[0], body[1:]
            if number == self.number and (not k["window"] or self.since(self.number_at) < k["window"]):
                return self.note("repeated", f"{m['name']} repeated, ignored")
        values = []
        for f in m["fields"]:
            n = SIZE[f["type"]]
            values.append(unpack(f["type"], body[:n], self.big))
            body = body[n:]
            if values[-1] is None or (f["var"] and not self.in_range(f["var"], values[-1])):
                return self.note("rejected", f"{m['name']} rejected, {f['name']} is out of range")
        if k["sequence"]:
            self.number, self.number_at = number, self.engine.clock
        self.note("good", f"{m['name']} " + ", ".join(f"{f['name']}={v}" for f, v in zip(m["fields"], values)))
        for f, v in zip(m["fields"], values):
            if f["var"]:
                self.engine.set(f["var"], v)
        self.engine.arrived(m["id"])

    def value(self, key):
        known, value = self.engine.read(key)
        return value if known else None

    def transmit(self, index):
        k, m = self.k, self.items[index]
        if modbus(k):
            self.pending.add(index)
            return
        if packets(k):
            body = self.body(m)
            if body is None or not self.up:
                return self.note("unsent", f"{m['name']} not sent, " + ("a value is unknown or too large" if body is None else "there is no connection"))
            self.sent = (self.sent + 1) & 255
            return self.engine.transmit(k, body, m)
        body = bytes([k["address"]] * k["addressed"] + [m["code"]] + [self.sent] * k["sequence"])
        for f in m["fields"]:
            part = pack(f["type"], self.value(f["var"]) if f["var"] else f["value"], self.big)
            if part is None:
                return self.note("unsent", f"{m['name']} not sent, {f['name']} is unknown or too large")
            body += part
        self.sent = (self.sent + 1) & 255
        body += checksum(k["check"], body)
        self.engine.transmit(k, slip(body) if k["kind"] == KINDS[1] else self.start + body)

    # ---- Modbus

    def find(self, table, address):
        for i, x in enumerate(self.items):
            if x["table"] == table and 0 <= address - x["address"] < words(x):
                return i, address - x["address"]
        return None, 0

    def register(self, x, value):
        """Two or four bytes in the order of the register map, or None."""
        data = pack(x["type"], value, True)
        return data and (data[2:] + data[:2] if words(x) == 2 and x["swap"] else data)

    def number_of(self, x, data):
        return unpack(x["type"], data[2:] + data[:2] if words(x) == 2 and x["swap"] else data, True)

    def serve(self, q):
        k = self.k
        if q[0] not in (0, k["address"]):
            return
        answer = self.answer(q)
        if isinstance(answer, int):
            self.note("rejected", f"function {q[1]} refused with exception {answer}")
            answer = bytes([q[1] | 128, answer])
        else:
            self.note("good", f"function {q[1]} answered")
        if q[0]:
            answer = q[:1] + answer
            self.engine.transmit(k, answer + checksum("CRC16", answer))

    def answer(self, q):
        fc = q[1]
        if fc not in (1, 2, 3, 4, 5, 6, 15, 16):
            return 1
        if len(q) < 6:
            return 3
        at, count = int.from_bytes(q[2:4], "big"), int.from_bytes(q[4:6], "big")
        bits = fc in (1, 2, 5, 15)
        if fc <= 4:
            size = (count + 7) // 8 if bits else count * 2
            if len(q) != 6 or not 1 <= count or count > (2000 if bits else 125) or size + 5 > self.capacity:
                return 3
            out = bytearray(size)
            for i in range(count):
                n, w = self.find(TABLES[(0, 1, 3, 2)[fc - 1]], at + i)
                if n is None:
                    return 2
                value = self.value(self.items[n]["var"])
                if bits:
                    if value is None:
                        return 4
                    out[i // 8] |= bool(value) << i % 8
                    continue
                data = self.register(self.items[n], value)
                if data is None:
                    return 4
                out[2 * i : 2 * i + 2] = data[2 * w : 2 * w + 2]
            return bytes([fc, size]) + out
        if fc in (5, 6):
            data, count = q[4:6], 1
            if len(q) != 6 or (fc == 5 and data not in (b"\xff\x00", b"\0\0")):
                return 3
            if fc == 5:
                data = bytes([data[0] & 1])
        else:
            data = q[7:]
            if len(q) < 7 or not count or count > 1968 or q[6] != len(data) or len(data) != ((count + 7) // 8 if bits else count * 2):
                return 3
        for apply in (False, True):
            i = 0
            while i < count:
                n, w = self.find(TABLES[0 if bits else 3], at + i)
                if n is None or w or not self.items[n]["write"] or i + words(self.items[n]) > count:
                    return 2
                x = self.items[n]
                if bits:
                    value = data[i // 8] >> i % 8 & 1
                else:
                    value = self.number_of(x, data[2 * i : 2 * i + 2 * words(x)])
                if not apply and not self.in_range(x["var"], value):
                    return 3
                if apply:
                    self.engine.set(x["var"], value)
                    self.engine.arrived(x["id"])
                i += words(x)
        return q[1:6]

    def request(self, index):
        """The request without address and checksum, or None when the value is unknown."""
        x = self.items[index]
        at, bit = x["address"].to_bytes(2, "big"), x["table"] in TABLES[:2]
        if not x["write"]:
            return bytes([(1, 2, 4, 3)[TABLES.index(x["table"])]]) + at + bytes([0, words(x)])
        value = self.value(x["var"])
        if bit:
            return None if value is None else b"\x05" + at + (b"\xff\0" if value else b"\0\0")
        data = self.register(x, value)
        if data is None:
            return None
        return b"\x06" + at + data if words(x) == 1 else b"\x10" + at + b"\0\x02\x04" + data

    def ask(self, index):
        q = self.request(index)
        if q is None:
            self.note("unsent", f"{self.items[index]['name']} not sent, its value is unknown or too large")
            self.busy = None
            return
        self.busy, self.asked = index, self.engine.clock
        q = bytes([self.k["address"]]) + q
        self.engine.transmit(self.k, q + checksum("CRC16", q))

    def finish(self, x, lost):
        if lost and not x["write"]:
            self.engine.invalidate(x["var"])
        self.busy, self.freed = None, self.engine.clock

    def master(self, r):
        k, n = self.k, len(self.items)
        if r and self.busy is None:
            self.note("bad", "unexpected answer")
        elif r:
            x = self.items[self.busy]
            fc = (self.request(self.busy) or b"\0")[0] if not x["write"] else 5 if x["table"] == TABLES[0] else 6 if words(x) == 1 else 16
            size = 1 if x["table"] in TABLES[:2] else 2 * words(x)
            if r[0] != k["address"] or r[1] & 127 != fc:
                self.note("bad", "unexpected answer")
            elif r[1] & 128:
                self.note("rejected", f"{x['name']} refused with exception {r[2] if len(r) > 2 else 0}")
                self.finish(x, True)
            elif x["write"]:
                if len(r) == 6 and r[2:4] == x["address"].to_bytes(2, "big"):
                    self.note("good", f"{x['name']} written")
                    self.finish(x, False)
                    self.engine.arrived(x["id"])
                else:
                    self.note("bad", "unexpected answer")
            elif len(r) != 3 + size or r[2] != size:
                self.note("bad", "unexpected answer")
            else:
                value = r[3] & 1 if size == 1 else self.number_of(x, r[3:])
                good = self.in_range(x["var"], value)
                if good:
                    self.note("good", f"{x['name']} = {value}")
                else:
                    self.note("rejected", f"{x['name']} is out of range")
                self.finish(x, not good)
                if good:
                    self.engine.set(x["var"], value)
                    self.engine.arrived(x["id"])
        if self.busy is not None:
            if self.since(self.asked) < k["timeout"]:
                return
            if self.tries < k["retries"]:
                self.tries += 1
                self.ask(self.busy)
                return
            self.note("silent", f"no answer for {self.items[self.busy]['name']}")
            self.finish(self.items[self.busy], True)
        if self.since(self.freed) < k["gap"]:
            return
        if self.cursor >= n and self.since(self.cycle) >= k["period"]:
            self.cycle = (self.cycle + self.since(self.cycle) // k["period"] * k["period"]) % (1 << 32)
            self.cursor = 0
        self.tries = 0
        if self.pending:
            index = min(self.pending)
            self.pending.discard(index)
            return self.ask(index)
        while self.cursor < n:
            self.cursor += 1
            if not self.items[self.cursor - 1]["write"]:
                return self.ask(self.cursor - 1)


# ---- C ---------------------------------------------------------------------------------------------

C = r"""
/* kind: 0 start bytes, 1 SLIP, 2 Modbus server, 3 Modbus client. flags: 1 big endian, 2 frame number, 4 address */
typedef struct { uint8_t kind, address, check, flags, start[2], starts, first, count, retries; uint32_t gap, window, period, timeout; } bf_link;
typedef struct {
  uint8_t data[BF_BUFFER], bad, escaped, number, known, sent, busy, tries, cursor;
  uint16_t n;
  uint32_t last, number_at, asked, freed, cycle, pending;
} bf_port;
/* Counters of each protocol since the start. */
typedef struct { uint16_t good, bad, repeated, rejected, unsent, silent; } bench_link_state;
static bf_port bf_ports[BF_LINKS];
static bench_link_state bench_links[BF_LINKS];
static const uint8_t bf_sizes[6] = {1, 1, 2, 2, 4, 4}; /* u8 i8 u16 i16 u32 i32 */
static uint8_t bf_checksum(uint8_t kind, const uint8_t *p, uint16_t n, uint8_t *out) {
  uint16_t x = kind == 3 ? 0xffff : 0;
  uint8_t k;
  while (n--) {
    if (kind == 1) { x = (uint8_t)(x + *p++); continue; }
    x ^= *p++;
    for (k = 0; k < 8; ++k)
      if (kind == 2) x = (uint8_t)((x << 1) ^ (x & 128 ? 7 : 0));
      else x = (uint16_t)((x >> 1) ^ (x & 1 ? 0xa001 : 0));
  }
  out[0] = (uint8_t)x; out[1] = (uint8_t)(x >> 8);
  return kind == 3 ? 2 : kind ? 1 : 0;
}
static uint8_t bf_checked(uint8_t kind, const uint8_t *p, uint16_t n) {
  uint8_t c[2], size = bf_checksum(kind, p, n, c), k;
  for (k = 0; k < size; ++k) if (p[n + k] != c[k]) return 0;
  return 1;
}
static uint8_t bf_unpack(uint8_t type, uint8_t big, const uint8_t *p, int32_t *v) {
  uint8_t size = bf_sizes[type], k;
  uint32_t x = 0;
  for (k = 0; k < size; ++k) x |= (uint32_t)p[big ? size - 1 - k : k] << (8 * k);
  if (type == 4 && x >> 31) return 0;
  *v = type == 1 ? (int8_t)x : type == 3 ? (int16_t)x : (int32_t)x;
  return 1;
}
static uint8_t bf_pack(uint8_t type, uint8_t big, int32_t v, uint8_t *p) {
  uint8_t size = bf_sizes[type], k;
  if ((type == 0 && (v < 0 || v > 255)) || (type == 1 && (v < -128 || v > 127)) || (type == 2 && (v < 0 || v > 65535L)) ||
      (type == 3 && (v < -32768L || v > 32767)) || (type == 4 && v < 0)) return 0;
  for (k = 0; k < size; ++k) p[big ? size - 1 - k : k] = (uint8_t)((uint32_t)v >> (8 * k));
  return 1;
}
static uint8_t bf_within(uint8_t i, int32_t v) { return v >= bf_low[i] && v <= bf_high[i]; }
"""
FRAMES = r"""
typedef struct { uint8_t type, variable; int32_t value; } bf_field;
typedef struct { uint8_t code, send, first, count, size, rule; } bf_message_type;
static void bf_accept(uint8_t i, const bf_message_type *m, const uint8_t *p) {
  const bf_link *l = &bf_links[i];
  bf_port *s = &bf_ports[i];
  int32_t v[BF_MOST];
  uint8_t k, number = 0;
  if ((l->flags & 4) && *p++ != l->address) return;
  ++p;
  if (l->flags & 2) {
    number = *p++;
    if (s->known && number == s->number && (!l->window || bf_clock - s->number_at < l->window)) { ++bench_links[i].repeated; return; }
  }
  for (k = 0; k < m->count; ++k) { /* Nothing changes unless every field is valid. */
    const bf_field *f = &bf_fields[m->first + k];
    if (!bf_unpack(f->type, l->flags & 1, p, &v[k]) || (f->variable != 255 && !bf_within(f->variable, v[k]))) { ++bench_links[i].rejected; return; }
    p += bf_sizes[f->type];
  }
  s->number = number; s->known = 1; s->number_at = bf_clock;
  ++bench_links[i].good;
  for (k = 0; k < m->count; ++k) if (bf_fields[m->first + k].variable != 255) bf_set(bf_fields[m->first + k].variable, v[k]);
  if (m->rule != 255) bf_emit(0xff, m->rule, 0, 0);
}
/* 0 more bytes needed, 1 noise, 2 bad, 3 whole frame. */
static uint8_t bf_split(uint8_t i, const bf_message_type **m, uint16_t *size) {
  const bf_link *l = &bf_links[i];
  bf_port *s = &bf_ports[i];
  uint8_t k, head = (uint8_t)(l->starts + ((l->flags & 4) ? 2 : 1));
  for (k = 0; k < l->starts && k < s->n; ++k) if (s->data[k] != l->start[k]) return 1;
  if (s->n < head) return 0;
  for (k = 0; k < l->count; ++k) {
    *m = &bf_messages[l->first + k];
    if (!(*m)->send && (*m)->code == s->data[head - 1]) break;
  }
  if (k == l->count) return 2;
  *size = (uint16_t)(head + ((l->flags & 2) ? 1 : 0) + (*m)->size);
  k = l->check == 3 ? 2 : l->check ? 1 : 0;
  if (s->n < *size + k) return 0;
  if (!bf_checked(l->check, s->data + l->starts, (uint16_t)(*size - l->starts))) return 2;
  *size = (uint16_t)(*size + k);
  return 3;
}
static void bf_drop(bf_port *s, uint16_t n) { s->n = (uint16_t)(s->n - n); memmove(s->data, s->data + n, s->n); }
static void bf_scan(uint8_t i) {
  bf_port *s = &bf_ports[i];
  while (s->n) {
    const bf_message_type *m;
    uint16_t size;
    uint8_t r = bf_split(i, &m, &size);
    if (!r) return;
    if (r == 3) { bf_accept(i, m, s->data + bf_links[i].starts); bf_drop(s, size); continue; }
    if (r == 2) ++bench_links[i].bad;
    bf_drop(s, 1);
  }
}
static void bf_framed(uint8_t i) {
  bf_port *s = &bf_ports[i];
  const bf_message_type *m;
  uint16_t size;
  if (s->bad || s->escaped || bf_split(i, &m, &size) != 3 || size != s->n) ++bench_links[i].bad;
  else bf_accept(i, m, s->data);
}
static void bf_transmit(uint8_t i, uint8_t index) {
  const bf_link *l = &bf_links[i];
  const bf_message_type *m = &bf_messages[l->first + index];
  uint8_t body[BF_BUFFER + 2], out[2 * BF_BUFFER + 2], k;
  uint16_t n = 0, at = 0, x;
  if (l->flags & 4) body[n++] = l->address;
  body[n++] = m->code;
  if (l->flags & 2) body[n++] = bf_ports[i].sent;
  for (k = 0; k < m->count; ++k) {
    const bf_field *f = &bf_fields[m->first + k];
    if ((f->variable != 255 && !bf_variables[f->variable].known) ||
        !bf_pack(f->type, l->flags & 1, f->variable != 255 ? bf_variables[f->variable].value : f->value, body + n)) { ++bench_links[i].unsent; return; }
    n = (uint16_t)(n + bf_sizes[f->type]);
  }
  ++bf_ports[i].sent;
  n = (uint16_t)(n + bf_checksum(l->check, body, n, body + n));
  for (k = 0; k < l->starts; ++k) out[at++] = l->start[k];
  if (l->kind) out[at++] = 0xc0;
  for (x = 0; x < n; ++x) {
    if (l->kind && (body[x] == 0xc0 || body[x] == 0xdb)) { out[at++] = 0xdb; out[at++] = body[x] == 0xc0 ? 0xdc : 0xdd; }
    else out[at++] = body[x];
  }
  if (l->kind) out[at++] = 0xc0;
  bf_link_write(i, out, at);
}
"""
MODBUS = r"""
/* table: 0 coil, 1 discrete input, 2 input register, 3 holding register */
typedef struct { uint8_t table, type, swap, write, variable, rule; uint16_t address; } bf_register;
static uint8_t bf_words(const bf_register *x) { return x->table > 1 && x->type > 3 ? 2 : 1; }
static void bf_swap(const bf_register *x, uint8_t *p) {
  uint8_t k, t;
  if (x->swap && bf_words(x) == 2) for (k = 0; k < 2; ++k) { t = p[k]; p[k] = p[k + 2]; p[k + 2] = t; }
}
static uint8_t bf_register_put(const bf_register *x, uint8_t *p) {
  const bf_variable *v = &bf_variables[x->variable];
  if (!v->known || !bf_pack(x->type, 1, v->value, p)) return 0;
  bf_swap(x, p);
  return 1;
}
static uint8_t bf_register_get(const bf_register *x, const uint8_t *p, int32_t *v) {
  uint8_t b[4], k;
  for (k = 0; k < 2 * bf_words(x); ++k) b[k] = p[k];
  bf_swap(x, b);
  return bf_unpack(x->type, 1, b, v);
}
static void bf_link_send(uint8_t i, uint8_t *p, uint16_t n) {
  n = (uint16_t)(n + bf_checksum(3, p, n, p + n));
  bf_link_write(i, p, n);
}
"""
SERVER = r"""
static const bf_register *bf_find(const bf_link *l, uint8_t table, uint32_t address, uint8_t *word) {
  uint8_t k;
  for (k = 0; k < l->count; ++k) {
    const bf_register *x = &bf_registers[l->first + k];
    if (x->table == table && address >= x->address && address - x->address < bf_words(x)) { *word = (uint8_t)(address - x->address); return x; }
  }
  return 0;
}
/* Writes the answer over the request. Returns its length after the address, or 0 with an exception code. */
static uint16_t bf_answer(const bf_link *l, uint8_t *q, uint16_t n, uint8_t *code) {
  static uint8_t out[BF_BUFFER];
  uint8_t fc = q[1], bits = fc == 1 || fc == 2 || fc == 5 || fc == 15, pass, w = 0, b[4];
  uint16_t at, count, k, size;
  const uint8_t *data;
  const bf_register *x;
  *code = 1;
  if (!fc || (fc > 6 && fc != 15 && fc != 16)) return 0;
  *code = 3;
  if (n < 6) return 0;
  at = (uint16_t)(q[2] << 8 | q[3]); count = (uint16_t)(q[4] << 8 | q[5]);
  if (fc <= 4) {
    static const uint8_t tables[4] = {0, 1, 3, 2};
    if (n != 6 || !count || count > (bits ? 2000 : 125)) return 0;
    size = (uint16_t)(bits ? (count + 7) / 8 : count * 2);
    if (size + 5 > BF_BUFFER) return 0;
    memset(out, 0, size);
    for (k = 0; k < count; ++k) {
      x = bf_find(l, tables[fc - 1], (uint32_t)at + k, &w);
      if (!x) { *code = 2; return 0; }
      *code = 4;
      if (bits) {
        if (!bf_variables[x->variable].known) return 0;
        if (bf_variables[x->variable].value) out[k / 8] = (uint8_t)(out[k / 8] | 1u << (k % 8));
      } else {
        if (!bf_register_put(x, b)) return 0;
        out[2 * k] = b[2 * w]; out[2 * k + 1] = b[2 * w + 1];
      }
    }
    q[2] = (uint8_t)size;
    memcpy(q + 3, out, size);
    return (uint16_t)(size + 2);
  }
  if (fc < 7) {
    if (n != 6 || (fc == 5 && (q[5] || (q[4] && q[4] != 0xff)))) return 0;
    b[0] = fc == 5 ? q[4] & 1 : q[4]; b[1] = q[5];
    out[0] = b[0]; out[1] = b[1];
    data = out; count = 1;
  } else {
    if (n < 7 || !count || count > 1968 || q[6] != n - 7 || n - 7 != (bits ? (count + 7) / 8 : count * 2)) return 0;
    data = q + 7;
  }
  for (pass = 0; pass < 2; ++pass)
    for (k = 0; k < count; k = (uint16_t)(k + bf_words(x))) {
      int32_t v;
      x = bf_find(l, bits ? 0 : 3, (uint32_t)at + k, &w);
      if (!x || w || !x->write || k + bf_words(x) > count) { *code = 2; return 0; }
      if (bits) v = data[k / 8] >> (k % 8) & 1;
      else if (!bf_register_get(x, data + 2 * k, &v)) return 0;
      if (!pass) { if (!bf_within(x->variable, v)) return 0; continue; }
      bf_set(x->variable, v);
      if (x->rule != 255) bf_emit(0xff, x->rule, 0, 0);
    }
  return 5;
}
static void bf_serve(uint8_t i, uint16_t n) {
  uint8_t *q = bf_ports[i].data, code, reply = q[0];
  uint16_t size;
  if (reply && reply != bf_links[i].address) return;
  size = bf_answer(&bf_links[i], q, n, &code);
  if (size) ++bench_links[i].good;
  else { ++bench_links[i].rejected; q[1] |= 128; q[2] = code; size = 2; }
  if (reply) bf_link_send(i, q, (uint16_t)(size + 1));
}
"""
CLIENT = r"""
static void bf_transmit_register(uint8_t i, uint8_t index) { bf_ports[i].pending |= 1UL << index; }
static uint8_t bf_function(const bf_register *x) {
  static const uint8_t reads[4] = {1, 2, 4, 3};
  return !x->write ? reads[x->table] : !x->table ? 5 : bf_words(x) == 1 ? 6 : 16;
}
static void bf_ask(uint8_t i, uint8_t index) {
  bf_port *s = &bf_ports[i];
  const bf_register *x = &bf_registers[bf_links[i].first + index];
  const bf_variable *v = &bf_variables[x->variable];
  uint8_t q[13], n = 6;
  q[0] = bf_links[i].address; q[1] = bf_function(x);
  q[2] = (uint8_t)(x->address >> 8); q[3] = (uint8_t)x->address; q[4] = 0; q[5] = bf_words(x);
  if (x->write && ((!x->table && !v->known) || (x->table && !bf_register_put(x, q + (bf_words(x) == 1 ? 4 : 7))))) {
    ++bench_links[i].unsent; s->busy = 0; return;
  }
  if (x->write && !x->table) { q[4] = v->value ? 0xff : 0; q[5] = 0; }
  if (q[1] == 16) { q[6] = 4; n = 11; }
  s->busy = (uint8_t)(index + 1); s->asked = bf_clock;
  bf_link_send(i, q, n);
}
static void bf_finish(uint8_t i, const bf_register *x, uint8_t lost) {
  if (lost && !x->write) bf_variables[x->variable].known = 0;
  bf_ports[i].busy = 0; bf_ports[i].freed = bf_clock;
}
static void bf_master(uint8_t i, uint16_t n) {
  const bf_link *l = &bf_links[i];
  bf_port *s = &bf_ports[i];
  const uint8_t *r = s->data;
  const bf_register *x = s->busy ? &bf_registers[l->first + s->busy - 1] : 0;
  if (n) {
    uint8_t size = !x ? 0 : x->table < 2 ? 1 : (uint8_t)(2 * bf_words(x));
    if (!x || r[0] != l->address || (r[1] & 127) != bf_function(x)) ++bench_links[i].bad;
    else if (r[1] & 128) { ++bench_links[i].rejected; bf_finish(i, x, 1); }
    else if (x->write) {
      if (n == 6 && r[2] == (uint8_t)(x->address >> 8) && r[3] == (uint8_t)x->address) {
        ++bench_links[i].good;
        bf_finish(i, x, 0);
        if (x->rule != 255) bf_emit(0xff, x->rule, 0, 0);
      } else ++bench_links[i].bad;
    } else if (n != 3 + size || r[2] != size) ++bench_links[i].bad;
    else {
      int32_t v = r[3] & 1;
      uint8_t good = size == 1 || bf_register_get(x, r + 3, &v);
      good = good && bf_within(x->variable, v);
      if (good) ++bench_links[i].good; else ++bench_links[i].rejected;
      bf_finish(i, x, !good);
      if (good) {
        bf_set(x->variable, v);
        if (x->rule != 255) bf_emit(0xff, x->rule, 0, 0);
      }
    }
  }
  if (s->busy) {
    if (bf_clock - s->asked < l->timeout) return;
    if (s->tries < l->retries) { ++s->tries; bf_ask(i, (uint8_t)(s->busy - 1)); return; }
    ++bench_links[i].silent;
    bf_finish(i, x, 1);
  }
  if (bf_clock - s->freed < l->gap) return;
  if (s->cursor >= l->count && bf_clock - s->cycle >= l->period) {
    s->cycle += (bf_clock - s->cycle) / l->period * l->period;
    s->cursor = 0;
  }
  s->tries = 0;
  if (s->pending) {
    uint8_t k = 0;
    while (!(s->pending >> k & 1)) ++k;
    s->pending &= ~(1UL << k);
    bf_ask(i, k);
    return;
  }
  while (s->cursor < l->count) {
    ++s->cursor;
    if (!bf_registers[l->first + s->cursor - 1].write) { bf_ask(i, (uint8_t)(s->cursor - 1)); return; }
  }
}
"""


PACKET_TYPE = "typedef struct { uint32_t code; uint16_t n; uint8_t stale, data[BF_PACKET]; } bf_packet_data;"
PACKET = r"""
/* Whole messages from CAN, a network or BLE. kind: 4 CAN, 5 MQTT, 6 HTTP, 7 ESP-NOW, 8 BLE */
static uint8_t bf_digits(const uint8_t *p, uint16_t n, uint16_t *at, int32_t *v) {
  int64_t x = 0;
  uint8_t minus = 0, digits = 0;
  while (*at < n && p[*at] == ' ') ++*at;
  if (*at < n && p[*at] == '-') { minus = 1; ++*at; }
  while (*at < n && p[*at] >= '0' && p[*at] <= '9') { if (++digits > 10) return 0; x = x * 10 + (p[(*at)++] - '0'); }
  while (*at < n && p[*at] == ' ') ++*at;
  if (minus) x = -x;
  if (!digits || x > 2147483647LL || x < -2147483647LL - 1) return 0;
  *v = (int32_t)x;
  return 1;
}
static void bf_packet(uint8_t i, uint32_t code, const uint8_t *p, uint16_t n, uint8_t stale) {
  const bf_link *l = &bf_links[i];
  bf_port *s = &bf_ports[i];
  const bf_message_type *m = &bf_messages[l->first];
  int32_t v[BF_MOST];
  uint16_t at = 0;
  uint8_t k, number = 0;
  if (stale && !(l->flags & 8)) { ++bench_links[i].repeated; return; }
  for (k = 0; k < l->count && (m->send || m->code != code); ++k) ++m;
  if (k == l->count) { if (l->kind != 4) ++bench_links[i].bad; return; } /* Other CAN messages are normal. */
  if (l->kind == 5 || l->kind == 6) {
    for (k = 0; k < m->count; ++k)
      if (!bf_digits(p, n, &at, &v[k]) || (k + 1 < m->count ? at >= n || p[at++] != ',' : at != n)) { ++bench_links[i].bad; return; }
  } else {
    if (n != m->size + ((l->flags & 2) ? 1 : 0)) { ++bench_links[i].bad; return; }
    if (l->flags & 2) {
      number = *p++;
      if (s->known && number == s->number && (!l->window || bf_clock - s->number_at < l->window)) { ++bench_links[i].repeated; return; }
    }
    for (k = 0; k < m->count; ++k) {
      if (!bf_unpack(bf_fields[m->first + k].type, l->flags & 1, p, &v[k])) { ++bench_links[i].rejected; return; }
      p += bf_sizes[bf_fields[m->first + k].type];
    }
  }
  for (k = 0; k < m->count; ++k) /* Nothing changes unless every field is valid. */
    if (bf_fields[m->first + k].variable != 255 && !bf_within(bf_fields[m->first + k].variable, v[k])) { ++bench_links[i].rejected; return; }
  s->number = number; s->known = 1; s->number_at = bf_clock;
  ++bench_links[i].good;
  for (k = 0; k < m->count; ++k) if (bf_fields[m->first + k].variable != 255) bf_set(bf_fields[m->first + k].variable, v[k]);
  if (m->rule != 255) bf_emit(0xff, m->rule, 0, 0);
}
/* Writes what a message carries now. 0xffff when a value is unknown or does not fit. */
static uint16_t bf_body(uint8_t i, uint8_t index, uint8_t *out) {
  const bf_link *l = &bf_links[i];
  const bf_message_type *m = &bf_messages[l->first + index];
  uint8_t text = l->kind == 5 || l->kind == 6, k;
  uint16_t n = 0;
  if (l->flags & 2) out[n++] = bf_ports[i].sent;
  for (k = 0; k < m->count; ++k) {
    const bf_field *f = &bf_fields[m->first + k];
    int32_t v = f->value;
    if (f->variable != 255) {
      if (!bf_variables[f->variable].known) return 0xffff;
      v = bf_variables[f->variable].value;
    }
    if (text) {
      char digits[10];
      uint8_t size = 0;
      uint32_t x = v < 0 ? 0U - (uint32_t)v : (uint32_t)v;
      if (k) out[n++] = ',';
      if (v < 0) out[n++] = '-';
      do digits[size++] = (char)('0' + x % 10); while (x /= 10);
      while (size) out[n++] = (uint8_t)digits[--size];
    } else {
      if (!bf_pack(f->type, l->flags & 1, v, out + n)) return 0xffff;
      n = (uint16_t)(n + bf_sizes[f->type]);
    }
  }
  return n;
}
static void bf_transmit_packet(uint8_t i, uint8_t index) {
  uint8_t body[BF_PACKET];
  uint16_t n = bf_body(i, index, body);
  if (n == 0xffff || !bf_packet_send(i, index, bf_messages[bf_links[i].first + index].code, body, n)) { ++bench_links[i].unsent; return; }
  ++bf_ports[i].sent;
}
"""
ARRIVE = r"""
  if (bf_links[i].kind > 3) {
    static bf_packet_data p;
    uint8_t k;
    for (k = 0; k < 32 && bf_packet_read(i, &p); ++k) bf_packet(i, p.code, p.data, p.n, p.stale);
    return;
  }"""


def packet_size(d):
    """Room for the largest whole message."""
    kinds = {k["kind"] for k in links(d)}
    return 200 if kinds & set(TEXT) else 68 if kinds & {"ESP-NOW", "BLE"} else 8


def connections(d, rules):
    """Rules that wait for a connection. rules maps (link ID, up) to the rule to start."""
    if not rules:
        return
    table = ", ".join(f"{{{rules.get((k['id'], False), 255)}, {rules.get((k['id'], True), 255)}}}" for k in d["links"])
    yield f"static const uint8_t bf_link_rules[BF_LINKS][2] = {{{table}}}; /* lost, connected */"
    yield """static uint8_t bf_link_was[BF_LINKS];
static void bf_link_change(uint8_t i) {
  uint8_t up = bf_link_up(i) != 0;
  if (up == bf_link_was[i]) return;
  bf_link_was[i] = up;
  if (bf_link_rules[i][up] != 255) bf_emit(0xff, bf_link_rules[i][up], 0, 0);
}"""


def poll(kinds):
    """bf_link_poll with only the parts that the project uses."""
    whole_messages = ARRIVE if max(kinds) > 3 else ""
    if min(kinds) > 3:
        return "\nstatic void bf_link_poll(uint8_t i) {" + whole_messages + "\n}"
    slip_ = r"""
    if (l->kind == 1) {
      if (b == 0xc0) { if (s->n || s->bad) bf_framed(i); s->n = 0; s->bad = s->escaped = 0; continue; }
      if (b == 0xdb) { if (s->escaped) s->bad = 1; s->escaped = 1; continue; }
      if (s->escaped) {
        if (b == 0xdc) b = 0xc0; else if (b == 0xdd) b = 0xdb; else s->bad = 1;
        s->escaped = 0;
      }
    }""" if 1 in kinds else ""
    scan = "\n    if (l->kind == 0) bf_scan(i);" if 0 in kinds else ""
    whole = ""
    if kinds & {2, 3}:
        whole = r"""
  if (l->kind > 1) {
    uint16_t n = 0;
    if (quiet) {
      if (s->bad || s->n < 4 || !bf_checked(3, s->data, (uint16_t)(s->n - 2))) ++bench_links[i].bad;
      else n = (uint16_t)(s->n - 2);
      s->n = 0; s->bad = 0;
    }"""
        whole += "\n    if (l->kind == 2 && n) bf_serve(i, n);" if 2 in kinds else ""
        whole += "\n    if (l->kind == 3) bf_master(i, n);" if 3 in kinds else ""
        whole += "\n    return;\n  }"
    return (
        r"""
static void bf_link_poll(uint8_t i) {
  const bf_link *l = &bf_links[i];
  bf_port *s = &bf_ports[i];
  uint16_t most;
  uint8_t quiet;""" + whole_messages + r"""
  for (most = 0; most < 256; ++most) {
    int16_t b = bf_link_read(i);
    if (b < 0) break;
    s->last = bf_clock;""" + slip_ + r"""
    if (s->n < BF_BUFFER) s->data[s->n++] = (uint8_t)b; else s->bad = 1;""" + scan + r"""
  }
  quiet = (s->n || s->bad) && bf_clock - s->last > l->gap;""" + whole + r"""
  if (quiet) { ++bench_links[i].bad; s->n = 0; s->bad = s->escaped = 0; }
}"""
    )


def target(d, value):
    """(link index, item index) of a message or register ID."""
    kind, key = mcu_project.ids(d).get(value, ("", ""))
    return key if kind == "message" else None


def generate(d, variable, rules, changes=None):
    """C of all links. variable maps variable IDs to indexes, rules maps item IDs to the rule to start, changes see connections."""
    found = links(d)
    kinds = {KINDS.index(k["kind"]) for k in found}
    number = lambda key: variable[key] if key else 255
    rows, messages, fields, registers = [], [], [], []
    for k in found:
        s = (*starts(k), 0, 0)[:2]
        flags = (k["order"] == "Big") + 2 * k["sequence"] + 4 * k["addressed"] + 8 * k["stale"]
        first = len(registers if modbus(k) else messages)
        own = items(k)
        rows.append(
            f"{{{KINDS.index(k['kind'])}, {k['address']}, {CHECKS.index(k['check'])}, {flags}, {{{s[0]}, {s[1]}}}, {len(starts(k))}, "
            f"{first}, {len(own)}, {k['retries']}, {k['gap']}UL, {k['window']}UL, {k['period']}UL, {k['timeout']}UL}}"
        )
        for x in own:
            rule = rules.get(x["id"], 255)
            if modbus(k):
                registers.append(
                    f"{{{TABLES.index(x['table'])}, {TYPES.index(x['type'])}, {int(x['swap'])}, {int(x['write'])}, {number(x['var'])}, {rule}, {x['address']}u}}"
                )
                continue
            size = sum(SIZE[f["type"]] for f in x["fields"])
            messages.append(f"{{{x['code']}, {int(x['send'])}, {len(fields)}, {len(x['fields'])}, {size}, {rule}}}")
            fields += [f"{{{TYPES.index(f['type'])}, {number(f['var'])}, {f['value']}L}}" for f in x["fields"]]
    most = max([len(m["fields"]) for k in found if not modbus(k) for m in items(k)] + [1])
    yield f"#include <string.h>\n#define BF_LINKS {len(found)}\n#define BF_BUFFER {capacity(d)}\n#define BF_MOST {most}"
    common = C
    if min(kinds) > 3:  # Whole messages have the checksum of their driver.
        a, b = common.index("static uint8_t bf_checksum"), common.index("static uint8_t bf_unpack")
        common = common[:a] + common[b:]
    head, tail = common.split("static bf_port", 1)
    yield head
    yield f"static const bf_link bf_links[BF_LINKS] = {{{', '.join(rows)}}};"
    yield "static bf_port" + tail

    def table(text, type_, name, values):
        head, tail = text.split(f"}} {type_};", 1)
        return head + f"}} {type_};\nstatic const {type_} {name}[{len(values)}] = {{{', '.join(values)}}};" + tail

    if messages:
        frames = FRAMES
        if max(kinds) > 3:
            frames = frames.replace("typedef struct { uint8_t code, send,", "typedef struct { uint32_t code; uint8_t send,")
        if not kinds & {0, 1}:
            frames = frames[: frames.index("static void bf_accept")]
        text = table(frames, "bf_field", "bf_fields", fields or ["{0, 255, 0L}"])
        text = table(text, "bf_message_type", "bf_messages", messages)
        parts = [("static void bf_drop", "static void bf_framed", 0), ("static void bf_framed", "static void bf_transmit(", 1)]
        for start, end, kind in parts:
            if kind not in kinds and kinds & {0, 1}:
                a, b = text.index(start), text.index(end)
                text = text[:a] + text[b:]
        yield text
        if max(kinds) > 3:
            yield PACKET
    if registers:
        yield table(MODBUS, "bf_register", "bf_registers", registers)
        yield from (text for kind, text in ((2, SERVER), (3, CLIENT)) if kind in kinds)
    yield from connections(d, changes)
    yield poll(kinds)


def adapters(d, name, switch):
    """bf_link_read and bf_link_write for each framework."""
    fw = d["framework"]
    reads, writes = [], []
    for k in links(d):
        bus = k["bus"]
        if packets(k):
            reads.append("return -1;")
            writes.append("break;")
            continue
        n = bus[4:] or "0"
        pin = mcu_project.ids(d)[k["direction"]][1] if k["direction"] else ""
        if bus == "TCP":
            read, write, wait = "return bf_tcp_read();", "bf_tcp_write(data, n);", ""
        elif bus == "USB" and fw == "Pico SDK":
            read = "{ int c = getchar_timeout_us(0); return c < 0 ? -1 : (int16_t)c; }"
            write, wait = "while (n--) putchar_raw(*data++);", "stdio_flush();"
            write, wait = f"{write} {wait}", ""
        elif fw == "Arduino":
            port = "Serial" + ("" if bus == "USB" else bus[4:])
            read, write, wait = f"return {port}.available() ? (int16_t){port}.read() : -1;", f"{port}.write(data, n);", f"{port}.flush();"
        elif fw == "ESP-IDF":
            port = "UART_NUM_" + n
            read = f"{{ uint8_t b; return uart_read_bytes({port}, &b, 1, 0) == 1 ? b : -1; }}"
            write, wait = f"uart_write_bytes({port}, (const char *)data, n);", f"uart_wait_tx_done({port}, pdMS_TO_TICKS(1000));"
        elif fw == "Pico SDK":
            port = "uart" + n
            read, write = f"return uart_is_readable({port}) ? (int16_t)uart_getc({port}) : -1;", f"uart_write_blocking({port}, data, n);"
            wait = f"uart_tx_wait_blocking({port});"
        else:
            read = (
                "{ static uint16_t at; uint16_t head = (uint16_t)((sizeof bf_rx - __HAL_DMA_GET_COUNTER(&bf_uart_dma)) % sizeof bf_rx); "
                "int16_t b; if (at == head) return -1; b = bf_rx[at]; at = (uint16_t)((at + 1) % sizeof bf_rx); return b; }"
            )
            write, wait = "HAL_UART_Transmit(&bf_uart, (uint8_t *)data, n, 2000);", ""
        if pin:
            on, off = switch(pin)
            write = f"{on} {write} {wait} {off}"
        reads.append(read)
        writes.append(write + " break;")
    return reads, writes
