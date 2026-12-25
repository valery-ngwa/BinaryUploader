"""Own boards: connectors, fixed parts and reservations around a chip that Bench Flasher already knows.

A profile never changes the generator. The base board still decides chip, memory and framework, so every
own board builds exactly like its base. A project contains a full copy of the profile revision it uses.
"""

import json
import re
import uuid
from copy import deepcopy
from dataclasses import replace

import mcu_store
from mcu_devices import BOARDS

FORMAT = 1
KEY = "board_profile"
SIDES = ("Top", "Bottom")
RESERVED, SHARED = "Reserved", "Shared"
KINDS = ("LED", "Button", "Display", "Sensor", "Bus", "Boot", "Programming", "Memory", "Crystal", "Supply", "Other")
ORDERS = {"One row": 1, "Two rows, 1 beside 2": 2, "Two rows, around like a chip": 3}
POWER = ("GND", "AGND", "3V3", "5V", "VIN", "VBAT", "VBUS", "VSYS", "VDD", "VCC", "1V8", "12V", "24V", "EN", "RESET", "NC")
TEXTS = ("name", "notes", "sources", "open", "clock", "supply")


class Unusable(ValueError):
    pass


def new(base, name="My board"):
    """Start with the headers of the base board."""
    b = BOARDS[base]
    connectors = [dict(name=k, side="Top", order=1, contacts=list(row)) for k, row in b.rows.items()]
    return dict(
        format=FORMAT, id="brd_" + uuid.uuid4().hex[:16], revision=1, base=base, name=name, notes="",
        sources=b.sources + "\n" + b.docs, open="", clock="", supply="", connectors=connectors, fixed=[],
    )


def nets(p):
    """Names in the supply text, such as 3V3_SENSOR 3.3 V 200 mA, one per line."""
    return {line.split()[0].upper() for line in p["supply"].splitlines() if line.split()}


def check(p):
    """Structure only. Raises ValueError for data that no window can show."""
    if not isinstance(p, dict) or p.get("format") != FORMAT:
        raise ValueError("This is not a board profile of this version.")
    if not isinstance(p.get("id"), str) or not re.fullmatch(r"brd_[0-9a-f]{16}", p["id"]):
        raise ValueError("The board profile has no valid ID.")
    if type(p.get("revision")) is not int or not 1 <= p["revision"] <= 9999:
        raise ValueError("The board profile has no valid revision.")
    if not isinstance(p.get("base"), str) or p["base"] not in BOARDS:
        raise ValueError(f"This version does not know the base board {p.get('base')}.")
    if not all(isinstance(p.get(k), str) and len(p[k]) <= 4000 for k in TEXTS):
        raise ValueError("The board profile has an invalid text.")
    if not isinstance(p.get("connectors"), list) or len(p["connectors"]) > 40:
        raise ValueError("The board profile has an invalid connector list.")
    for c in p["connectors"]:
        if (
            not isinstance(c, dict) or not isinstance(c.get("name"), str) or c.get("side") not in SIDES
            or c.get("order") not in ORDERS.values() or type(c["order"]) is not int
            or not isinstance(c.get("contacts"), list) or not 1 <= len(c["contacts"]) <= 200
            or not all(isinstance(x, str) and re.fullmatch(r"[A-Za-z0-9_+\-./]{1,20}", x) for x in c["contacts"])
        ):
            raise ValueError("The board profile has an invalid connector.")
    if not isinstance(p.get("fixed"), list) or len(p["fixed"]) > 200:
        raise ValueError("The board profile has an invalid list of fixed connections.")
    for f in p["fixed"]:
        if not isinstance(f, dict) or not all(isinstance(f.get(k), str) and len(f[k]) <= 200 for k in ("pin", "use", "kind", "state")):
            raise ValueError("The board profile has an invalid fixed connection.")
        if f["kind"] not in KINDS or f["state"] not in (RESERVED, SHARED):
            raise ValueError("The board profile has an unknown kind of fixed connection.")
    return p


def problems(p):
    """(level, text) for everything to solve. Errors prevent saving a revision."""
    b, out = BOARDS[p["base"]], []
    error = lambda text: out.append(("Error", text))
    warn = lambda text: out.append(("Warning", text))
    if not p["name"].strip():
        error("Give the board a name.")
    seen, exposed = set(), {}
    allowed = {*POWER, *nets(p), *(x for row in b.rows.values() for x in row)}
    pads = set(b.pads.split())
    for c in p["connectors"]:
        name = c["name"].strip()
        if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]{0,11}", name):
            error(f"Connector {name or 'without a name'}: use a letter, then letters, digits, - or _, 12 characters at most.")
        elif name.upper() in seen:
            error(f"Connector {name} exists twice.")
        seen.add(name.upper())
        for i, x in enumerate(c["contacts"], 1):
            if x in b.pins:
                exposed.setdefault(x, []).append(f"{name}.{i}")
                if x in b.reserved:
                    warn(f"{name}.{i}: {x} is not free on this chip or module. {b.reserved[x]}")
            elif x not in allowed and x.upper() not in allowed:
                if x in pads:
                    error(f"{name}.{i}: {x} is a pad of {b.model}, but this base board has no verified settings for it.")
                else:
                    error(f"{name}.{i}: {b.model} has no signal {x}. Use a signal, a supply such as 3V3, GND or NC.")
        if c["order"] > 1 and len(c["contacts"]) % 2:
            error(f"Connector {name} has two rows but an odd number of contacts.")
    if p["connectors"] and not any(x.upper() in ("GND", "AGND", "VSS") for c in p["connectors"] for x in c["contacts"]):
        warn("No connector has a ground contact.")
    taken = {}
    for f in p["fixed"]:
        x = f["pin"]
        if x not in b.pins:
            error(f"Fixed connection {f['use'] or f['kind']}: {b.model} has no usable signal {x or '(empty)'}.")
        elif x in taken:
            error(f"{x} is used for {taken[x]} and for {f['use'] or f['kind']}.")
        taken[x] = f["use"] or f["kind"]
        if f["state"] == RESERVED and x in exposed:
            warn(f"{x} is reserved for {taken[x]} and also on {', '.join(exposed[x])}. Do not connect anything there.")
    if not p["sources"].strip():
        warn("No source is recorded. Name the schematic or datasheet.")
    if p["open"].strip():
        warn("Open questions: " + " / ".join(p["open"].split("\n")))
    return out


def of(d):
    """The board of a project, with the connectors and reservations of its profile."""
    b, p = BOARDS[d["board"]], d.get(KEY)
    if not p:
        return b
    rows = {c["name"]: " ".join(c["contacts"]) for c in p["connectors"]}
    fixed = {f["pin"]: f["use"] or f["kind"] for f in p["fixed"] if f["state"] == RESERVED}
    shared = {f["pin"]: f["use"] or f["kind"] for f in p["fixed"] if f["state"] == SHARED}
    out = replace(
        b, name=f"{p['name']} (revision {p['revision']}, based on {b.name})", rows=rows, places=tuple(places(p, True)),
        reserved={**b.reserved, **fixed}, warning={**b.warning, **shared},
        sources=p["sources"], ball_ids=b.ball_ids,
    )
    out.pins = b.pins
    return out


def places(p, stack=False):
    """(x, y, contact name, signal) as seen from the top. Connectors on the bottom are mirrored.

    stack puts two connectors beside each other and the next ones below them.
    """
    column = top = depth = 0
    for number, c in enumerate(p["connectors"]):
        n = len(c["contacts"])
        if stack:
            column = number % 2 * 12
            if number and not column:
                top, depth = top + depth + 1, 0
            depth = max(depth, n if c["order"] == 1 else n // 2)
        for i, x in enumerate(c["contacts"]):
            if c["order"] == 1:
                side, y = 0, i
            elif c["order"] == 2:
                side, y = i % 2, i // 2
            else:
                side, y = (0, i) if i < n // 2 else (1, n - 1 - i)
            if c["side"] == "Bottom" and c["order"] > 1:
                side = 1 - side
            yield column + side * 5, top + y, f"{c['name']}.{i + 1}", x
        column += 7 if c["order"] == 1 else 12


def validate(d, error, warn):
    """Conflicts between a project and its board profile."""
    from mcu_model import AUX, signals

    p = d.get(KEY)
    if not p:
        return
    if p["base"] != d["board"]:
        return error("", f"The board profile {p['name']} belongs to {BOARDS[p['base']].name}. Remove it or choose that device.")
    used = {**dict.fromkeys(d["pins"], "a signal"), **signals(d)}
    for c in d["components"]:
        for x in [c["pin"], *(c.get("options", {}).get(r, "") for r in AUX.get(c["type"], {}))]:
            if x:
                used.setdefault(x, c["type"])
    exposed = {x for c in p["connectors"] for x in c["contacts"]}
    fixed = {f["pin"]: f for f in p["fixed"]}
    for x, use in used.items():
        f = fixed.get(x)
        if f and f["state"] == RESERVED:
            error(x, f"{p['name']} reserves this pin for {f['use'] or f['kind']}, but {use} uses it.")
        elif f:
            warn(x, f"{p['name']} connects this pin to {f['use'] or f['kind']}.")
        elif x not in exposed:
            warn(x, f"This pin is not on a connector of {p['name']}.")


def differences(a, b):
    """Changes between two revisions as text."""
    out = [f"{k.title()}: {a[k] or 'empty'} becomes {b[k] or 'empty'}" for k in ("base", *TEXTS) if a[k] != b[k]]
    contacts = lambda p: {f"{c['name']}.{i}": x for c in p["connectors"] for i, x in enumerate(c["contacts"], 1)}
    x, y = contacts(a), contacts(b)
    for k in [*x, *(k for k in y if k not in x)]:
        if x.get(k) != y.get(k):
            out.append(f"Contact {k}: {x.get(k, 'missing')} becomes {y.get(k, 'missing')}")
    for name, old, cur in ((c["name"], c, next((e for e in b["connectors"] if e["name"] == c["name"]), None)) for c in a["connectors"]):
        if cur and (old["side"], old["order"]) != (cur["side"], cur["order"]):
            out.append(f"Connector {name}: the side or the numbering changes")
    x, y = ({f["pin"]: f"{f['use'] or f['kind']} ({f['state'].lower()})" for f in p["fixed"]} for p in (a, b))
    for k in [*x, *(k for k in y if k not in x)]:
        if x.get(k) != y.get(k):
            out.append(f"{k}: {x.get(k, 'free')} becomes {y.get(k, 'free')}")
    return out


def table(p):
    """The pinout and the reservations as Markdown."""
    b = BOARDS[p["base"]]
    fixed = {f["pin"]: f for f in p["fixed"]}
    out = [f"# {p['name']}, revision {p['revision']}", "", f"Based on {b.name}, {b.model}, flash {b.flash}, RAM {b.ram}.", ""]
    for title, key in (("Clock", "clock"), ("Supplies", "supply"), ("Sources", "sources"), ("Open questions", "open"), ("Notes", "notes")):
        if p[key].strip():
            out += [f"## {title}", "", *(line + "  " for line in p[key].strip().splitlines()), ""]
    for c in p["connectors"]:
        out += [f"## Connector {c['name']}, {c['side'].lower()} side", "", "| Contact | Signal | Note |", "|---|---|---|"]
        for i, x in enumerate(c["contacts"], 1):
            f = fixed.get(x)
            note = f"{f['state']}: {f['use'] or f['kind']}" if f else b.reserved.get(x, b.warning.get(x, ""))
            out.append(f"| {i} | {x} | {note} |")
        out.append("")
    if p["fixed"]:
        out += ["## Fixed connections", "", "| Signal | Use | Kind | State |", "|---|---|---|---|"]
        out += [f"| {f['pin']} | {f['use']} | {f['kind']} | {f['state']} |" for f in p["fixed"]]
    return "\n".join(out) + "\n"


# Stored revisions. A saved revision is never changed.


def folder():
    return mcu_store.root() / "boards"


def stored():
    """All readable revisions, newest first per board, and the names of unreadable files."""
    found, bad = [], []
    for path in sorted(folder().glob("*/*.json")):
        try:
            p = check(json.loads(path.read_text(encoding="utf8")))
            if path.parent.name != p["id"] or path.stem != str(p["revision"]):
                raise ValueError
            found.append(p)
        except (OSError, ValueError):
            bad.append(f"{path.parent.name}/{path.name}")
    return sorted(found, key=lambda p: (p["name"].lower(), p["id"], -p["revision"])), bad


def latest(ident):
    return max((p["revision"] for p in stored()[0] if p["id"] == ident), default=0)


def keep(p):
    """Save as the next revision and return it."""
    p = check(deepcopy(p))
    errors = [text for level, text in problems(p) if level == "Error"]
    if errors:
        raise Unusable("\n".join(errors))
    files = [int(f.stem) for f in (folder() / p["id"]).glob("*.json") if f.stem.isdecimal()]
    p["revision"] = max(files, default=0) + 1
    write(p)
    return p


def write(p):
    path = folder() / p["id"] / f"{p['revision']}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    mcu_store.write_atomic(path, dump(p))


def dump(p):
    return (json.dumps(p, indent=1, ensure_ascii=False) + "\n").encode("utf8")


def load(raw):
    """Read an exported profile. Its revision number stays, so projects on other computers match."""
    p = check(json.loads(raw))
    p = {k: p[k] for k in ("format", "id", "revision", "base", *TEXTS, "connectors", "fixed")}
    errors = [text for level, text in problems(p) if level == "Error"]
    if errors:
        raise Unusable("\n".join(errors))
    return p


def bring(p):
    """Store an imported revision. Returns (profile, text)."""
    same = next((x for x in stored()[0] if (x["id"], x["revision"]) == (p["id"], p["revision"])), None)
    if same == p:
        return p, "This revision was already here."
    if same or (folder() / p["id"] / f"{p['revision']}.json").exists():
        new_one = dict(deepcopy(p), id="brd_" + uuid.uuid4().hex[:16], revision=1, name=p["name"] + " (imported)")
        write(new_one)
        return new_one, "A different revision with this number exists here, so the import is a separate board."
    write(p)
    return p, "Imported."


def apply(d, p):
    """A copy of the project that uses this revision."""
    if p["base"] != d["board"]:
        raise ValueError(f"This profile needs {BOARDS[p['base']].name}. Create a new project for it, or move this project to that device first.")
    return {**deepcopy(d), KEY: deepcopy(p)}
