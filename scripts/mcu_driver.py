"""Driver packages for I2C sensors. A package is data: lists of bytes, waits and number formats.

Bench Flasher writes the C code from this data. It never runs, imports or downloads anything from a package.
A project keeps a full copy of the package it uses, so it stays complete when the package is missing here.
"""

import json
import re
from copy import deepcopy

import mcu_catalog
import mcu_store
from mcu_devices import BOARDS

FORMAT, INTERFACE = 1, 1
KEY = "package"
IDENT = re.compile(r"[a-z0-9]{1,30}\.[a-z0-9_-]{1,40}")
VERSION = re.compile(r"\d{1,4}\.\d{1,4}\.\d{1,4}")
NAME = re.compile(r"[A-Za-z][A-Za-z0-9_]{0,23}")
CRC = ("None", "CRC-8 after each two bytes")  # Polynomial 0x31, start 0xFF, as used by Sensirion.
FIELDS = dict(
    format=int, interface=int, id=str, version=str, manufacturer=str, licence=str, documentation=str, needs=dict, depends=list, part=dict,
    parameters=list, every=int, init=list, read=list, crc=str, values=list, example=dict,
)
VALUE = dict(name=str, unit=str, at=int, size=int, signed=bool, little=bool, mul=int, div=int, add=int, low=int, high=int, digits=int)
PARAMETER = dict(name=str, low=int, high=int, default=int, note=str)
STEPS = 32
TEXT = 4000


def new(ident="own.sensor", name="My sensor"):
    part = mcu_catalog.profile(name, [("SDA", "SDA", False), ("SCL", "SCL", False), *mcu_catalog.POWER], addresses=["0x40"])
    return dict(
        format=FORMAT, interface=INTERFACE, id=ident, version="1.0.0", manufacturer="", licence="", documentation="",
        needs=dict(frameworks=["Arduino"], families=[], ram=60, flash=3000), depends=[], part=part, parameters=[], every=1000,
        init=[], read=[["write", [0]], ["read", 2]], crc=CRC[0],
        values=[dict(name="value", unit="", at=0, size=2, signed=False, little=False, mul=1, div=1, add=0, low=0, high=65535, digits=0)],
        example={},
    )


def _built_in():
    a = new("sensirion.sht31", "SHT31 temperature and humidity")
    a.update(
        manufacturer="Sensirion", licence="Data only. Written for Bench Flasher", every=1000, read=[["write", [0x24, 0x00]], ["wait", 20], ["read", 6]], crc=CRC[1],
        documentation="Single measurement with high repeatability. Values are stored in tenths, so 235 means 23.5.",
        values=[
            dict(name="temperature", unit="C", at=0, size=2, signed=False, little=False, mul=1750, div=65535, add=-450, low=-400, high=1250, digits=1),
            dict(name="humidity", unit="%", at=2, size=2, signed=False, little=False, mul=1000, div=65535, add=0, low=0, high=1000, digits=1),
        ],
        example=dict(reads=[[0x66, 0x66, 0x93, 0x80, 0x00, 0xA2]], values=dict(temperature=250, humidity=500)),
    )
    a["part"].update(supply=[2.4, 5.5], logic=[2.4, 5.5], addresses=["0x44", "0x45"], current_ma=1.5, reference="https://sensirion.com/products/catalog/SHT31-DIS-B", notes="ADDR high selects 0x45.")
    b = new("nxp.lm75b", "LM75B temperature")
    b.update(
        manufacturer="NXP", licence="Data only. Written for Bench Flasher", every=500, read=[["write", [0x00]], ["read", 2]],
        documentation="Values are stored in tenths, so 235 means 23.5.",
        values=[dict(name="temperature", unit="C", at=0, size=2, signed=True, little=False, mul=10, div=256, add=0, low=-550, high=1250, digits=1)],
        example=dict(reads=[[0x19, 0x00]], values=dict(temperature=250)),
    )
    b["part"].update(supply=[2.8, 5.5], logic=[2.8, 5.5], addresses=[hex(x) for x in range(0x48, 0x50)], current_ma=0.3, reference="https://www.nxp.com/docs/en/data-sheet/LM75B.pdf", notes="A0 to A2 select the address.")
    return [a, b]


# Checks


def _exact(item, fields, where):
    if not isinstance(item, dict):
        raise ValueError(f"{where}: this must be an object.")
    for key in item:
        if key not in fields:
            raise ValueError(f"{where}, {key}: unknown field.")
    for key, kind in fields.items():
        if type(item.get(key)) is not kind:
            raise ValueError(f"{where}, {key}: missing or of the wrong type.")


def _whole(x, low, high):
    return type(x) is int and low <= x <= high


def _steps(p, key, names):
    if len(p[key]) > STEPS:
        raise ValueError(f"{key}: use at most {STEPS} steps.")
    for n, step in enumerate(p[key], 1):
        where = f"{key}, step {n}"
        if not isinstance(step, list) or len(step) != 2 or step[0] not in ("write", "wait", "read"):
            raise ValueError(f"{where}: use write, wait or read.")
        kind, x = step
        if kind == "wait" and not _whole(x, 1, 10000):
            raise ValueError(f"{where}: wait 1 to 10000 ms.")
        if kind == "read" and (key == "init" or not _whole(x, 1, 32)):
            raise ValueError(f"{where}: read 1 to 32 bytes, and only while measuring.")
        if kind == "write":
            if not isinstance(x, list) or not 1 <= len(x) <= 32:
                raise ValueError(f"{where}: write 1 to 32 bytes.")
            for b in x:
                if isinstance(b, str) and b not in names:
                    raise ValueError(f"{where}: there is no parameter {b}.")
                if not isinstance(b, str) and not _whole(b, 0, 255):
                    raise ValueError(f"{where}: a byte is 0 to 255.")


def payload(p):
    """Bytes of one measurement without checksums."""
    n = sum(x for kind, x in p["read"] if kind == "read")
    return n // 3 * 2 if p["crc"] == CRC[1] else n


def check(p):
    """Raise ValueError with the field that is wrong. Nothing in the package is executed."""
    if not isinstance(p, dict):
        raise ValueError("A driver package must be an object.")
    if p.get("format") != FORMAT:
        raise ValueError("format: this version reads driver packages of format 1.")
    if p.get("interface") != INTERFACE:
        raise ValueError(f"interface: this package needs driver interface {p.get('interface')}. This version offers {INTERFACE}.")
    _exact(p, FIELDS, "package")
    if not IDENT.fullmatch(p["id"]):
        raise ValueError("id: use a name such as maker.sensor in small letters.")
    if not VERSION.fullmatch(p["version"]):
        raise ValueError("version: use three numbers, such as 1.0.0.")
    if any(len(p[k]) > TEXT for k in ("manufacturer", "licence", "documentation")):
        raise ValueError(f"Use at most {TEXT} characters for each text.")
    needs = p["needs"]
    _exact(needs, dict(frameworks=list, families=list, ram=int, flash=int), "needs")
    if needs["frameworks"] != ["Arduino"]:
        raise ValueError("needs, frameworks: interface 1 is only for Arduino.")
    if any(f not in {b.family for b in BOARDS.values()} for f in needs["families"]):
        raise ValueError("needs, families: unknown board family.")
    if not _whole(needs["ram"], 0, 1 << 24) or not _whole(needs["flash"], 0, 1 << 28):
        raise ValueError("needs: use whole numbers of bytes.")
    for x in p["depends"]:
        _exact(x, dict(id=str, version=str), "depends")
        if not IDENT.fullmatch(x["id"]) or not VERSION.fullmatch(x["version"]) or x["id"] == p["id"]:
            raise ValueError("depends: name another package and its oldest usable version.")
    mcu_catalog.check_profile(p["part"])
    modes = [t["mode"] for t in p["part"]["terminals"]]
    if modes.count("SDA") != 1 or modes.count("SCL") != 1 or not p["part"]["addresses"]:
        raise ValueError("part: interface 1 needs SDA, SCL and at least one address.")
    if p["part"]["library"]:
        raise ValueError("part, library: a package cannot name a library to install.")
    names = set()
    for x in p["parameters"]:
        _exact(x, PARAMETER, "parameters")
        if not NAME.fullmatch(x["name"]) or x["name"] in names or not 0 <= x["low"] <= x["default"] <= x["high"] <= 255:
            raise ValueError(f"parameters, {x['name']}: use its own name and a default inside 0 to 255.")
        names.add(x["name"])
    if not _whole(p["every"], 10, 86400000):
        raise ValueError("every: use 10 ms to one day.")
    _steps(p, "init", names)
    _steps(p, "read", names)
    if p["crc"] not in CRC:
        raise ValueError("crc: unknown checksum.")
    reads = [x for kind, x in p["read"] if kind == "read"]
    if not reads or sum(reads) > 64:
        raise ValueError("read: a measurement reads 1 to 64 bytes.")
    if p["crc"] == CRC[1] and any(x % 3 for x in reads):
        raise ValueError("read: with this checksum, read three bytes for each two bytes of data.")
    if not 1 <= len(p["values"]) <= 12:
        raise ValueError("values: describe 1 to 12 values.")
    seen, limit = set(), (1 << 31) - 1
    for v in p["values"]:
        _exact(v, VALUE, "values")
        where = f"values, {v['name']}"
        if not NAME.fullmatch(v["name"]) or v["name"] in seen:
            raise ValueError(f"{where}: use letters and digits, and each name once.")
        seen.add(v["name"])
        if not 1 <= v["size"] <= 4 or not 0 <= v["at"] <= payload(p) - v["size"]:
            raise ValueError(f"{where}: its bytes are outside the measurement.")
        if not v["mul"] or not -limit <= v["mul"] <= limit or not 1 <= v["div"] <= limit or not -limit <= v["add"] <= limit:
            raise ValueError(f"{where}: use a factor other than 0 and a divider from 1.")
        if not 0 <= v["digits"] <= 6:
            raise ValueError(f"{where}: use 0 to 6 decimal places.")
        if not -(1 << 30) < v["low"] < v["high"] < 1 << 30 or len(v["unit"]) > 20:
            raise ValueError(f"{where}: use a lowest value below the highest one, both within about a thousand million, or the unit is too long.")
    if p["example"]:
        _exact(p["example"], dict(reads=list, values=dict), "example")
        got, why = decode(p, p["example"]["reads"])
        if got != p["example"]["values"]:
            raise ValueError(f"example: the bytes give {got or why}, not {p['example']['values']}.")
    return p


# Reading, the same as in the C code


def crc8(data):
    crc = 0xFF
    for b in data:
        crc ^= b
        for _ in range(8):
            crc = (crc << 1 ^ 0x31 if crc & 0x80 else crc << 1) & 0xFF
    return crc


def decode(p, reads):
    """({name: value or None}, reason) for the bytes of one measurement. A failed read makes every value unknown."""
    from mcu_measure import divide

    none = {v["name"]: None for v in p["values"]}
    want = [x for kind, x in p["read"] if kind == "read"]
    if not isinstance(reads, list) or [len(r) if isinstance(r, list) else -1 for r in reads] != want:
        return none, f"The device must answer with {' and '.join(map(str, want))} bytes."
    if not all(_whole(b, 0, 255) for r in reads for b in r):
        return none, "A byte is 0 to 255."
    data = []
    for r in reads:
        if p["crc"] == CRC[1]:
            for i in range(0, len(r), 3):
                if crc8(r[i : i + 2]) != r[i + 2]:
                    return none, f"The checksum in byte {i + 2} is wrong."
                data += r[i : i + 2]
        else:
            data += r
    out = {}
    for v in p["values"]:
        raw = int.from_bytes(bytes(data[v["at"] : v["at"] + v["size"]]), "little" if v["little"] else "big", signed=v["signed"])
        y = divide(raw * v["mul"], v["div"]) + v["add"]
        out[v["name"]] = y if v["low"] <= y <= v["high"] else None
    return out, ""


def settings(p, chosen):
    """Parameter values of a part, with defaults."""
    out = {}
    for x in p["parameters"]:
        text = chosen.get("param." + x["name"], str(x["default"]))
        if not text.isdecimal() or not x["low"] <= int(text) <= x["high"]:
            raise ValueError(f"{x['name']}: use {x['low']} to {x['high']}.")
        out[x["name"]] = int(text)
    return out


# C code


def bound(c):
    """(name, unit, "", variable) for each value that goes to a variable."""
    p, o = c.get(KEY), c.get("options", {})
    if not isinstance(p, dict) or not isinstance(p.get("values"), list):
        return []
    values = [v for v in p["values"] if isinstance(v, dict) and isinstance(v.get("name"), str)]
    return [(v["name"], str(v.get("unit", "")), "", o["value." + v["name"]]) for v in values if o.get("value." + v["name"])]


def generate(i, c):
    """One non-blocking function for a part. Each call runs at most one bus transfer."""
    import mcu_logic_c

    p, o = check(c[KEY]), c.get("options", {})
    given, every = settings(p, o), int(o.get("interval", p["every"]))
    address, size = int(c["value"], 16), sum(x for kind, x in p["read"] if kind == "read")
    out = [
        "/* " + re.sub(r"[*/\\\\?]", " ", p["part"]["name"]) + f", driver package {p['id']} {p['version']}. */",
        f"static uint16_t bf_errors_{i};  /* failed measurements since the start */",
    ]
    if p["crc"] == CRC[1]:
        out.append(
            f"static uint8_t bf_crc_{i}(const uint8_t *b) {{\n  uint8_t crc = 0xFF, n, k;\n  for (n = 0; n < 2; n++) {{\n    crc ^= b[n];\n"
            "    for (k = 0; k < 8; k++) crc = (uint8_t)(crc & 0x80 ? crc << 1 ^ 0x31 : crc << 1);\n  }\n  return crc;\n}"
        )
    out.append(f"static void bf_sense_{i}() {{\n  static uint32_t at, pause;\n  static uint8_t step, data[{size}];\n  uint8_t ok = 1;")
    out.append("  if (millis() - at < pause) return;\n  at = millis();\n  pause = 0;\n  switch (step++) {")
    first = len(p["init"])
    steps, place = [*p["init"], *p["read"]], 0
    for n, (kind, x) in enumerate(steps):
        if kind == "wait":
            out.append(f"    case {n}: pause = {x}; return;")
        elif kind == "write":
            data = ", ".join(str(given[b] if isinstance(b, str) else b) for b in x)
            out.append(f"    case {n}: {{\n      static const uint8_t bytes[] = {{{data}}};\n      Wire.beginTransmission({address});")
            out.append("      ok = Wire.write(bytes, sizeof bytes) == sizeof bytes;\n      ok = Wire.endTransmission() == 0 && ok;\n      break;\n    }")
        else:
            out.append(f"    case {n}: {{\n      uint8_t n;\n      ok = Wire.requestFrom((uint8_t){address}, (uint8_t){x}) == {x};")
            out.append(f"      for (n = 0; ok && n < {x}; n++) data[{place} + n] = (uint8_t)Wire.read();\n      break;\n    }}")
            place += x
    out.append(f"  }}\n  if (ok && step < {len(steps)}) return;")
    if p["crc"] == CRC[1]:
        out.append(f"  for (uint8_t n = 0; ok && n < {size}; n += 3) ok = bf_crc_{i}(data + n) == data[n + 2];")
    # A device that failed is set up again before the next measurement.
    out.append(f"  step = ok ? {first} : 0;\n  pause = {every};\n  if (!ok && bf_errors_{i} < 65535) bf_errors_{i}++;")
    names = {v["name"]: v for v in p["values"]}
    for name, _, _, variable in bound(c):
        v, ident = names[name], mcu_logic_c.number(variable)
        spots = [k // 2 * 3 + k % 2 if p["crc"] == CRC[1] else k for k in range(v["at"], v["at"] + v["size"])]
        if v["little"]:
            spots.reverse()
        kind = "int" if v["signed"] else "uint"
        bits = 8 if v["size"] == 1 else 16 if v["size"] == 2 else 32
        raw = " | ".join(f"(uint32_t)data[{k}] << {8 * (v['size'] - 1 - n)}" for n, k in enumerate(spots))
        if v["size"] == 3 and v["signed"]:
            raw = f"((int32_t)(({raw}) << 8)) / 256"
        half = v["div"] // 2
        out.append(f"  {{\n    int64_t y = (int64_t)({kind}{bits}_t)({raw}) * ({v['mul']}L);")
        # Nearest whole number, half away from zero.
        out.append(f"    y = (y < 0 ? y - {half}L : y + {half}L) / {v['div']}L + ({v['add']}L);")
        out.append(f"    if (!ok || y < {v['low']}L || y > {v['high']}L || !bench_set({ident}, (int32_t)y)) bench_invalidate({ident});\n  }}")
    out.append("}")
    return "\n".join(out), f"bf_sense_{i}(); "


# Projects


def validate(d, c, b, error, warn):
    """Called for a part that carries a package."""
    if not c.get("driver"):
        return
    name = c.get("profile", {}).get("name", "This part")
    try:
        p = check(c[KEY])
    except ValueError as exc:
        return error("", f"{name}: its driver package cannot be used. {exc}")
    if p["part"] != c.get("profile"):
        error("", f"{name}: the wiring profile differs from its driver package. Choose the part again.")
    if off(p["id"]):
        error("", f"{name}: the driver {p['id']} is switched off on this computer. Switch it on under Drivers, or clear Use driver for this part.")
    for text in misfits(p, d["board"], d["framework"]):
        error("", f"{name}: {text}")
    if "I2C" not in d["buses"] or mcu_catalog.bus_of(d, c, "SDA") != "I2C":
        error("", f"{name}: enable I2C for its driver.")
    elif d["buses"]["I2C"].get("target"):
        error("", f"{name}: its driver needs I2C as controller.")
    o = c.get("options", {})
    try:
        settings(p, o)
    except ValueError as exc:
        error("", f"{name}, {exc}")
    every = o.get("interval", str(p["every"]))
    if not every.isdecimal() or not p["every"] <= int(every) <= 86400000:
        error("", f"{name}: use a sampling interval from {p['every']} ms to one day.")
    known = {v["id"]: v for v in d.get("variables", [])}
    targets = [x[3] for x in bound(c)]
    if not targets:
        error("", f"{name}: choose a variable for at least one value.")
    if len(set(targets)) != len(targets):
        error("", f"{name}: use a separate variable for each value.")
    for t in targets:
        if t not in known:
            error("", f"{name} uses a variable that no longer exists.")
        elif known[t].get("type", "Whole number") != "Whole number" or known[t].get("calc") is not None or known[t].get("measure") is not None:
            error("", f"{name}: store values in normal Whole number variables.")
    here = {x["id"]: x["version"] for x in known_packages()}
    for x in p["depends"]:
        if key(here.get(x["id"], "0.0.0")) < key(x["version"]):
            warn("", f"{name}: the package {x['id']} {x['version']} is not installed.")


def misfits(p, board, framework="Arduino", levels=False):
    """Reasons why a board cannot use the package. Other signal levels only matter in the board list, a project gets a warning."""
    b, out = BOARDS[board], []
    if framework not in p["needs"]["frameworks"] or framework not in b.frameworks:
        out.append("its driver needs Arduino.")
    if p["needs"]["families"] and b.family not in p["needs"]["families"]:
        out.append(f"its driver is not declared for {b.family} boards.")
    try:
        volts = float(b.volts)
    except ValueError:
        volts = None
    if levels and volts and not p["part"]["logic"][0] <= volts <= p["part"]["logic"][1]:
        out.append(f"it works with {p['part']['logic'][0]:g} to {p['part']['logic'][1]:g} V logic, the board with {volts:g} V. Level conversion is needed.")
    return out


def matrix(p):
    """(board, "Yes" or reasons)."""
    return [(b.name, " ".join(misfits(p, k, levels=True)).capitalize() or "Yes, by its declaration. Not tried on a board.") for k, b in BOARDS.items()]


def component(d, p, address=None, driver=True):
    """A part for the project with new variables for all values. Returns the changed copy."""
    import mcu_logic
    import mcu_model
    import mcu_project

    d, p = deepcopy(d), deepcopy(check(p))
    if "I2C" not in d["buses"]:
        d = mcu_model.assign(d, ["I2C"])
    options = {}
    for v in p["values"] if driver else []:
        used = {x["name"].casefold() for x in d.get("variables", [])}
        name = next(n for i in range(1, 1000) if (n := v["name"] + (str(i) if i > 1 else "")).casefold() not in used)
        x = {**mcu_logic.fresh_variable(d, name), "low": v["low"], "high": v["high"], "unit": v["unit"], "known": False, "age": min(p["every"] * 5, 86400000)}
        x["initial"] = max(v["low"], min(v["high"], 0))
        if v["digits"]:
            x["digits"] = v["digits"]
        d.setdefault("variables", []).append(x)
        options["value." + v["name"]] = x["id"]
    d["components"].append(dict(type=mcu_catalog.CUSTOM, pin="", value=address or p["part"]["addresses"][0], driver=driver, options=options, profile=deepcopy(p["part"]), **{KEY: p}))
    return mcu_project.fill_ids(d)


def example(p, board, name="driver_example"):
    """A small new project with this driver."""
    import mcu_model

    d = mcu_model.new(board, name)
    d["framework"], d["diagnostic"] = "Arduino", True
    return component(d, p)


# Packages on this computer


def _home():
    return mcu_store.root() / "drivers"


def key(version):
    return tuple(map(int, version.split(".")))


def _state():
    try:
        found = json.loads((_home() / "state.json").read_text(encoding="utf8"))
        return found if isinstance(found, dict) else {}
    except (OSError, ValueError):
        return {}


def off(ident):
    return bool(_state().get(ident, {}).get("off"))


def _keep_state(ident, **changes):
    state = _state()
    state[ident] = {**state.get(ident, {}), **changes}
    _home().mkdir(parents=True, exist_ok=True)
    mcu_store.write_atomic(_home() / "state.json", json.dumps(state, indent=1).encode())


def switch(ident, on):
    _keep_state(ident, off=not on)


def versions(ident):
    """Stored versions of one package, newest first."""
    out = [p for p in stored() if p["id"] == ident]
    return sorted(out, key=lambda p: key(p["version"]), reverse=True)


def stored():
    """Every stored version. Files that cannot be read are left out and listed by broken()."""
    return _read()[0]


def broken():
    return _read()[1]


def _read():
    good, bad = [], []
    for path in sorted(_home().glob("*@*.json")):
        try:
            good.append(load(path.read_bytes()))
        except (OSError, ValueError) as exc:
            bad.append((path, str(exc)))
    return good, bad


def known_packages():
    """The version in use of each package: the chosen one, else the newest. Built-in packages come last."""
    found, state = {}, _state()
    for p in stored():
        old = found.get(p["id"])
        if old is None or key(p["version"]) > key(old["version"]):
            found[p["id"]] = p
    for ident in found:
        want = state.get(ident, {}).get("version")
        found[ident] = next((p for p in stored() if p["id"] == ident and p["version"] == want), found[ident])
    for p in _built_in():
        found.setdefault(p["id"], p)
    return sorted(found.values(), key=lambda p: p["part"]["name"].casefold())


def install(p):
    """Store one version. A stored version never changes its content."""
    check(p)
    if p["id"] in {b["id"] for b in _built_in()}:
        raise ValueError("This ID belongs to a built-in package. Use another ID.")
    for old in versions(p["id"]):
        if old["version"] == p["version"] and old != p:
            raise ValueError(f"Version {p['version']} of {p['id']} is already installed with other content. Give the new package a higher version.")
    _home().mkdir(parents=True, exist_ok=True)
    mcu_store.write_atomic(_home() / f"{p['id']}@{p['version']}.json", dump(p))
    _keep_state(p["id"], version=p["version"])


def use(ident, version):
    """Go back or forward to a stored version. Projects keep their own copy until the part is updated."""
    if not any(p["version"] == version for p in versions(ident)):
        raise ValueError(f"Version {version} is not stored.")
    _keep_state(ident, version=version)


def remove(ident):
    """Take a package out. The files move to a folder beside the store, so nothing is lost."""
    aside = _home() / "removed"
    aside.mkdir(parents=True, exist_ok=True)
    for path in _home().glob(f"{ident}@*.json"):
        path.replace(aside / f"{mcu_store.stamp().replace(':', '')}-{path.name}")
    state = _state()
    state.pop(ident, None)
    mcu_store.write_atomic(_home() / "state.json", json.dumps(state, indent=1).encode())


def _digest(p):
    return mcu_store.digest(json.dumps(p, sort_keys=True).encode())


def dump(p):
    return (json.dumps(dict(bench_driver=p, sha256=_digest(p)), indent=2) + "\n").encode("utf8")


def load(raw):
    """A checked package from a file. This only reads data."""
    if len(raw) > 1 << 20:
        raise ValueError("The file is too large for a driver package.")
    try:
        found = json.loads(raw.decode("utf-8-sig"))
        p, digest = found["bench_driver"], found["sha256"]
    except (ValueError, KeyError, TypeError):
        raise ValueError("This is not a driver package.") from None
    if digest != _digest(p):
        raise ValueError("The package does not match its checksum. It is damaged or was edited.")
    return check(p)


def users(d, ident):
    """Parts of a project that use the package, with their version."""
    return [(c["profile"]["name"], c[KEY].get("version", "?")) for c in d["components"] if isinstance(c.get(KEY), dict) and c[KEY].get("id") == ident]


def update(d, ident):
    """Replace the copy in the project with the version in use here, keeping variables and settings."""
    p = next((p for p in known_packages() if p["id"] == ident), None)
    if p is None:
        raise ValueError("This package is not installed.")
    d = deepcopy(d)
    for c in d["components"]:
        if isinstance(c.get(KEY), dict) and c[KEY].get("id") == ident:
            c[KEY], c["profile"] = deepcopy(p), deepcopy(p["part"])
            names = {"value." + v["name"] for v in p["values"]} | {"param." + x["name"] for x in p["parameters"]}
            c["options"] = {k: v for k, v in c["options"].items() if not k.startswith(("value.", "param.")) or k in names}
    return d


# Text form for the editor


def steps_text(steps):
    out = []
    for kind, x in steps:
        data = " ".join(f"{b:02X}" if isinstance(b, int) else "{" + b + "}" for b in x) if kind == "write" else str(x)
        out.append(f"{kind} {data}\n")
    return "".join(out)


def parse_steps(text, what):
    out = []
    for n, line in enumerate(text.splitlines(), 1):
        words = line.split("#")[0].split()
        if not words:
            continue
        kind, rest = words[0].lower(), words[1:]
        try:
            if kind == "write":
                out.append([kind, [b[1:-1] if re.fullmatch(r"\{\w+\}", b) else int(b, 16) for b in rest]])
            elif kind in ("wait", "read") and len(rest) == 1:
                out.append([kind, int(rest[0])])
            else:
                raise ValueError
        except ValueError:
            raise ValueError(f"{what}, line {n}: use write 24 00, wait 20 or read 6.") from None
    return out


COLUMNS = ("name", "at", "size", "format", "mul", "div", "add", "low", "high", "digits", "unit")


def values_text(values):
    rows = []
    for v in values:
        form = ("signed" if v["signed"] else "plain") + ("-little" if v["little"] else "")
        rows.append(" ".join(str(x) for x in (v["name"], v["at"], v["size"], form, v["mul"], v["div"], v["add"], v["low"], v["high"], v["digits"], v["unit"])).rstrip() + "\n")
    return "".join(rows)


def parse_values(text):
    out = []
    for n, line in enumerate(text.splitlines(), 1):
        words = line.split("#")[0].split(None, 10)
        if not words:
            continue
        try:
            name, at, size, form, *numbers = words
            mul, div, add, low, high, digits = map(int, numbers[:6])
            sign, _, order = form.partition("-")
            if sign not in ("signed", "plain") or order not in ("", "little"):
                raise ValueError
            unit = numbers[6].strip() if len(numbers) > 6 else ""
            out.append(dict(name=name, unit=unit, at=int(at), size=int(size), signed=sign == "signed", little=bool(order), mul=mul, div=div, add=add, low=low, high=high, digits=digits))
        except ValueError:
            raise ValueError(f"Values, line {n}: use {' '.join(COLUMNS)}. The format is plain or signed, with -little for the low byte first.") from None
    return out


def parse_parameters(text):
    out = []
    for n, line in enumerate(text.splitlines(), 1):
        words = line.split("#")[0].split(None, 4)
        if words:
            try:
                name, low, high, default, *note = words
                out.append(dict(name=name, low=int(low), high=int(high), default=int(default), note=" ".join(note)))
            except ValueError:
                raise ValueError(f"Parameters, line {n}: use a name, the lowest, highest and default byte, and a note.") from None
    return out
