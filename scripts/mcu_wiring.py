"""Wires between the board and its parts: list, checks, drawing and printable documents.

Everything is derived from the configuration. d["wiring"] only adds what the firmware does not need:
{places: {id: [x, y]}, supply: {"id/terminal": rail or "External 12 V"}, cables: {wire: {colour, length, note}}, revision}
"""

import csv
import io
import re
from collections import Counter
from dataclasses import dataclass, field
from xml.sax.saxutils import escape, quoteattr

import mcu_board
import mcu_catalog
import mcu_model as model
import mcu_ports

DEFAULT = dict(places={}, supply={}, cables={}, revision="")
CABLE = dict(colour="", length="", note="")
GROUND, SUPPLY, SIGNAL, BUS = "Ground", "Supply", "Signal", "Bus"
GROUNDS = ("GND", "AGND")
RAILS = {"3V3": 3.3, "5V": 5.0, "VBUS": 5.0, "USB": 5.0, "VIN": None, "RAW": None, "VSYS": None, "VBAT": None, "VDD": None, "VCC": None, "1V8": 1.8, "12V": 12.0, "24V": 24.0}
OPEN, FREE = "Not chosen", "free"
WARN, NOTE = "Warning", "Note"
# kind: (print colour, dash, width)
STYLES = {GROUND: ("#333333", (6, 3), 1.6), SUPPLY: ("#b3261e", (), 2.4), SIGNAL: ("#1565a7", (), 1.3), BUS: ("#08766e", (10, 3, 2, 3), 1.6)}


@dataclass
class Wire:
    key: str
    number: int
    kind: str
    net: str
    contact: str  # Position on the board, or an outside supply.
    pin: str
    owner: str  # ID of the part. FREE for a pin without a described part.
    part: str
    terminal: str
    ident: str = ""  # ID of the pin, bus or part in the configuration
    state: str = ""  # Empty when both ends are known
    colour: str = ""
    length: str = ""
    note: str = ""


@dataclass
class Shape:
    kind: str  # line, box, dot or text
    at: tuple
    style: str = SIGNAL
    text: str = ""
    anchor: str = "start"
    bold: bool = False
    tag: str = ""
    size: int = 10


@dataclass
class Drawing:
    width: int
    height: int
    shapes: list = field(default_factory=list)
    boxes: dict = field(default_factory=dict)


def full(d):
    return {**DEFAULT, **d.get("wiring", {})}


def check(w):
    """Structure check for decode."""
    if not isinstance(w, dict) or any(not isinstance(w.get(k, {}), dict) or len(w.get(k, {})) > 5000 for k in ("places", "supply", "cables")):
        raise ValueError("Invalid wiring data.")
    if not isinstance(w.get("revision", ""), str) or len(w.get("revision", "")) > 80:
        raise ValueError("Invalid revision of the wiring.")
    for v in w.get("places", {}).values():
        if not isinstance(v, list) or len(v) != 2 or any(type(x) is not int or not 0 <= x <= 20000 for x in v):
            raise ValueError("Invalid place in the wiring drawing.")
    for v in w.get("supply", {}).values():
        if not isinstance(v, str) or len(v) > 60:
            raise ValueError("Invalid supply in the wiring.")
    for v in w.get("cables", {}).values():
        if not isinstance(v, dict) or any(not isinstance(x, str) or len(x) > 200 for x in v.values()):
            raise ValueError("Invalid cable data in the wiring.")


# Supplies


def rails(d):
    """Supply contacts of the board as {name: volts or None}."""
    b, out = mcu_board.of(d), {}
    own = {}
    for line in d.get("board_profile", {}).get("supply", "").splitlines():
        found = re.match(r"\s*(\S+)\s+([0-9.]+)\s*V\b", line)
        if found:
            own[found[1].upper()] = float(found[2])
    for row in b.rows.values():
        for name in row:
            if name in b.pins or name in GROUNDS:
                continue
            if name.upper() in own:
                out[name] = own[name.upper()]
            elif name in RAILS:
                out[name] = RAILS[name]
    return out


def contact(d, name):
    """First contact with this name, such as J2.1."""
    return mcu_board.of(d).position(name).split(", ")[0]


def volts_of(d, supply):
    found = re.search(r"([0-9]+(?:\.[0-9]+)?)\s*V\b", supply)
    return rails(d).get(supply) if supply in rails(d) else float(found[1]) if found else None


# Wires


def parts(d):
    """(ID, name, terminals) with terminal = (name, mode, pin, optional)."""
    out = []
    for n, c in enumerate(d["components"], 1):
        if c["type"] == mcu_catalog.CUSTOM:
            out.append((c["id"], f"{n}. {c['profile']['name']}", list(mcu_catalog.wires(d, c)), c))
            continue
        kind, ends = model.COMPONENTS.get(c["type"], ("", "", ""))[0], []
        if kind in ("I2C", "SPI") and kind in d["buses"]:
            ends = [(r, r, p, False) for r, p in zip(model.roles(kind), d["buses"][kind]["pins"])]
        if kind != "I2C":
            ends.append(("CS" if kind == "SPI" else "Signal", kind, c["pin"], False))
        ends += [(r, mode, c.get("options", {}).get(r, ""), True) for r, mode in model.AUX.get(c["type"], {}).items()]
        ends += [("Supply", "Supply", "", False), ("Ground", "Ground", "", False)]
        out.append((c["id"], f"{n}. {c['type']}", ends, c))
    return out


def wires(d):
    """Every wire in a stable order. Pins without a described part end at an open terminal."""
    b, w = mcu_board.of(d), full(d)
    bus_of = {}
    for bus, c in d["buses"].items():
        wired = [*zip(model.roles(bus), c["pins"]), *((f"CS{n}", p) for n, p in enumerate(c.get("cs", []))), *((k, c[k]) for k in ("RTS", "CTS") if c.get(k))]
        for role, p in wired:
            bus_of[p] = (f"{bus} {role}", c["id"])
    out, reached = [], set()

    def add(key, kind, net, place, pin, owner, part, terminal, ident, state=""):
        cable = {**CABLE, **w["cables"].get(key, {})}
        out.append(Wire(key, len(out) + 1, kind, net, place, pin, owner, part, terminal, ident, state, **cable))

    def signal(key, pin, owner, part, terminal, ident=""):
        bus, bus_id = bus_of.get(pin, ("", ""))
        c = d["pins"].get(pin, {})
        place = b.position(pin)
        add(key, BUS if bus else SIGNAL, bus or c.get("label") or pin, place, pin, owner, part, terminal, bus_id or c.get("id", ident), "" if place else "This pin has no header contact.")
        reached.add(pin)

    for ident, name, ends, _ in parts(d):
        for terminal, mode, pin, optional in ends:
            key = f"{ident}/{terminal}"
            if mode == "Not connected":
                continue
            if mode == "Ground":
                add(key, GROUND, "GND", contact(d, "GND"), "GND", ident, name, terminal, ident)
            elif mode == "Supply":
                chosen = w["supply"].get(key, "")
                inside = chosen in rails(d)
                state = "" if chosen else "Choose where this supply comes from."
                if chosen in RAILS and not inside:
                    state = f"This board has no {chosen} contact."
                add(key, SUPPLY, chosen or OPEN, contact(d, chosen) if inside else chosen, chosen if inside else "", ident, name, terminal, ident, state)
            elif pin:
                signal(key, pin, ident, name, terminal, ident)
            elif not optional:
                add(key, SIGNAL, OPEN, "", "", ident, name, terminal, ident, "This terminal has no pin.")
    others = [p for p in [*d["pins"], *(p for p in bus_of if p not in d["pins"]), *mcu_ports.pins(d)] if p not in reached]
    for pin in dict.fromkeys(others):
        c = d["pins"].get(pin, {})
        signal(f"{FREE}/{c.get('id') or pin}", pin, FREE, "Circuit not described", c.get("label") or bus_of.get(pin, ("",))[0] or pin)
    return out


def problems(d):
    """(level, wire number or 0, text). These are hints for the builder and never stop an export."""
    from mcu_power import DEFAULT as EMPTY, budget

    items, out, b = wires(d), [], mcu_board.of(d)
    logic = float(b.volts) if re.fullmatch(r"[0-9.]+", str(b.volts)) else None
    loads = Counter()
    for w in items:
        if w.state:
            out.append((WARN, w.number, f"{w.part}, {w.terminal}: {w.state}"))
    for ident, name, ends, c in parts(d):
        mine = [w for w in items if w.owner == ident]
        supplies = [w for w in mine if w.kind == SUPPLY]
        if not any(w.kind == GROUND for w in mine):
            out.append((WARN, 0, f"{name} has no ground terminal. Signals need a common reference."))
        p = c.get("profile")
        for w in supplies:
            volts = volts_of(d, w.net) if not w.state else None
            if w.state:
                continue
            if not w.pin:
                out.append((NOTE, w.number, f"{name}: connect the ground of {w.net} to the board as well."))
            if volts is None:
                out.append((NOTE, w.number, f"{name}: the voltage of {w.net} is not known. Measure it before you connect the part."))
            elif p and w is supplies[-1] and not p["supply"][0] <= volts <= p["supply"][1]:
                out.append((WARN, w.number, f"{name} needs {p['supply'][0]:g} to {p['supply'][1]:g} V, but {w.net} gives {volts:g} V."))
            if w.pin:
                loads[w.net] += p["current_ma"] if p else 0
        if not p:
            out.append((NOTE, 0, f"{name}: supply range and current are not recorded. Check them on your module."))
        elif logic is not None and not p["logic"][0] <= logic <= p["logic"][1] and any(w.kind in (SIGNAL, BUS) for w in mine):
            out.append((WARN, 0, f"{name} uses {p['logic'][0]:g} to {p['logic'][1]:g} V signals, the board {logic:g} V. A level shifter may be needed."))
        elif p and not p["current_ma"]:
            out.append((NOTE, 0, f"{name}: its current is not recorded."))
    drivers = {}
    for ident, name, ends, _ in parts(d):
        for terminal, mode, pin, _ in ends:
            if pin and mode in ("Input", "ADC", "MCU RX"):
                drivers.setdefault(pin, []).append(f"{name} {terminal}")
    for pin, names in drivers.items():
        if len(names) > 1:
            out.append((WARN, 0, f"{pin} is driven by {', '.join(names)}. Two outputs on one wire can damage each other."))
    for net, ma in loads.items():
        if ma:
            out.append((NOTE, 0, f"Parts with a recorded current take {ma:g} mA from {net}. Compare this with what the board can supply."))
    if any(w.owner == FREE for w in items):
        out.append((NOTE, 0, "Some pins have no described part. Their outside circuit is not checked."))
    if budget(d.get("power", EMPTY))["missing"]:
        out.append((NOTE, 0, "The power budget is not complete."))
    for bus, c in d["buses"].items():
        if bus.startswith("I2C") and not c.get("pullups"):
            out.append((NOTE, 0, f"{bus} needs one pair of pull-up resistors to the logic voltage. Many modules already have them."))
    return sorted(out, key=lambda x: x[0] != WARN)


# Tables


def table(d):
    yield ["Wire", "Net", "Kind", "Board contact", "Pin", "Part", "Terminal", "Colour", "Length", "Note"]
    for w in wires(d):
        yield [str(w.number), w.net, w.kind, w.contact, w.pin, w.part, w.terminal, w.colour, w.length, w.note or w.state]


def schedule(d):
    """Every contact of each connector in its order, also the free ones."""
    b = mcu_board.of(d)
    yield ["Connector", "Contact", "Name", "Wires", "Goes to"]
    items = wires(d)
    for name, row in b.rows.items():
        for i, pin in enumerate(row, 1):
            places = f"{name}.{i}"
            if pin in b.pins:
                mine = [w for w in items if w.pin == pin]
            else:  # Wires on a rail are listed at its first contact.
                mine = [w for w in items if w.pin == pin and w.contact == places]
            yield [name, str(i), pin, ", ".join(str(w.number) for w in mine), ", ".join(dict.fromkeys(f"{w.part} {w.terminal}" for w in mine)) or "free"]


def materials(d):
    """Parts with quantities, then the wires by kind."""
    import mcu_reports

    b = mcu_board.of(d)
    references = {c["profile"]["name"]: c["profile"]["reference"] for c in d["components"] if c["type"] == mcu_catalog.CUSTOM}
    head, *rows = mcu_reports.inventory(d)
    yield ["Quantity", "Item", "Address or note", "Library", "Datasheet"]
    yield ["1", b.name, d["framework"], "", b.docs]
    for count, name, note, library in rows:
        yield [str(count), name, note, library, references.get(name, "")]
    counted = Counter((w.kind, w.colour, w.length) for w in wires(d) if w.owner != FREE)
    for (kind, colour, length), n in counted.items():
        yield [str(n), " ".join(x for x in ("Wire", kind.lower(), colour, length) if x), "", "", ""]


def steps(d):
    """Assembly instructions."""
    items = [w for w in wires(d) if w.owner != FREE]
    out = ["Disconnect USB and every other supply."]
    for kinds, what in (((GROUND,), "ground"), ((SIGNAL, BUS), "signal"), ((SUPPLY,), "supply")):
        for w in items:
            if w.kind in kinds:
                if w.state:
                    out.append(f"Open point, wire {w.number}: {w.part}, {w.terminal}. {w.state}")
                else:
                    end = f"{w.contact} ({w.pin})" if w.pin else w.contact
                    extra = f", {' '.join(x for x in (w.colour, w.length) if x)}" if w.colour or w.length else ""
                    out.append(f"Connect {what} wire {w.number} from {end} to {w.part}, {w.terminal}{extra}.")
    out += [
        "Compare every wire with the table. Check the first contact of each connector on the real board.",
        "Measure that no supply is shorted to ground, then connect the supply.",
    ]
    return out


def compare(old, new):
    """Rows (change, part, terminal, before, after) between two configurations."""
    a, b = ({w.key: w for w in wires(d)} for d in (old, new))

    def text(w):
        return " ".join(x for x in (w.net, w.contact, f"({w.pin})" if w.pin else "") if x)

    rows = []
    for key in [*a, *(k for k in b if k not in a)]:
        x, y = a.get(key), b.get(key)
        if not y:
            rows.append(("Removed", x.part, x.terminal, text(x), ""))
        elif not x:
            rows.append(("Added", y.part, y.terminal, "", text(y)))
        elif (x.net, x.contact, x.pin) != (y.net, y.contact, y.pin):
            rows.append(("Changed", y.part, y.terminal, text(x), text(y)))
    return rows


# Drawing

ROW, WIDE, LANE, TOP = 22, 200, 13, 70


def draw(d):
    """One drawing for the window, SVG and PDF. Moving a part only changes d["wiring"]."""
    items, places = wires(d), full(d)["places"]
    b = mcu_board.of(d)
    ends = {}  # board side: one contact for each net
    for w in items:
        ends.setdefault((w.net, w.contact, w.pin) if not w.state or w.pin else (w.key,), []).append(w)
    known = {k: v for k, v in ends.items() if len(k) == 3}
    known = dict(sorted(known.items(), key=lambda kv: not kv[0][2]))  # Outside supplies get their own box below the board.
    inside = sum(bool(k[2]) for k in known)
    lanes = {k: i for i, k in enumerate(known)}
    top, left = TOP, 20
    right = left + WIDE
    first = right + 30 + LANE * len(lanes) + 50
    out = Drawing(first + WIDE + 30, 0)
    shapes = out.shapes
    owners = {}
    for w in items:
        owners.setdefault((w.owner, w.part), []).append(w)
    y, spots = top, {}
    for (owner, name), mine in owners.items():
        high = 26 + ROW * len(mine)
        px, py = places.get(owner, (first, y))
        px, py = max(px, first), top + max(0, round((py - top) / ROW)) * ROW  # Board contacts sit half a row lower, so wires never cover each other.
        out.boxes[owner] = (px, py, px + WIDE, py + high)
        shapes.append(Shape("box", out.boxes[owner], tag=owner))
        shapes.append(Shape("text", (px + 8, py + 16), text=name, bold=True, tag=owner))
        for i, w in enumerate(mine):
            spots[w.key] = (px, py + 34 + ROW * i)
            shapes.append(Shape("text", (px + 10, py + 38 + ROW * i), text=w.terminal, tag=owner))
        if owner not in places:
            y = py + high + 18
        out.width = max(out.width, px + WIDE + 30)
        out.height = max(out.height, py + high + 30)
    bottom = top + 45 + ROW * max(1, inside)
    shapes.append(Shape("box", (left, top, right, bottom), tag="board"))
    if len(known) > inside:
        begin, bottom = bottom + 21, bottom + 55 + ROW * (len(known) - inside)
        shapes.append(Shape("box", (left, begin, right, bottom), tag="outside"))
        shapes.append(Shape("text", (left + 8, begin + 16), text="Outside supplies", bold=True, tag="outside"))
    shapes.append(Shape("text", (left + 8, top + 16), text=b.name[:34], bold=True, tag="board"))
    for i, (k, mine) in enumerate(known.items()):
        net, place, pin = k
        cy, lane = top + 45 + ROW * (i if pin else i + 3), right + 30 + LANE * lanes[k]
        shapes.append(Shape("text", (right - 8, cy + 4), text=" ".join(x for x in (place, f"({pin})" if pin else "") if x)[:36], anchor="end", tag="board"))
        ys = [spots[w.key][1] for w in mine]
        kind = mine[0].kind
        everything = " ".join(w.key for w in mine)
        shapes.append(Shape("line", (right, cy, lane, cy), kind, tag=everything))
        shapes.append(Shape("line", (lane, min([cy, *ys]), lane, max([cy, *ys])), kind, tag=everything))
        for w in mine:
            x, wy = spots[w.key]
            shapes.append(Shape("line", (lane, wy, x, wy), kind, tag=w.key))
            if len(mine) > 1:
                shapes.append(Shape("dot", (lane, wy), kind, tag=w.key))
    for w in items:
        x, wy = spots[w.key]
        shapes.append(Shape("text", (x - 5, wy - 4), w.kind, f"{w.number} {'open' if w.net == OPEN else w.net}"[:24], "end", tag=w.key, size=8))
        if w.state and not w.pin:
            shapes.append(Shape("line", (x - 36, wy, x, wy), w.kind, tag=w.key))
    out.height = max(out.height, bottom + 30)
    revision = full(d)["revision"]
    shapes.append(Shape("text", (left, 24), text=f"{d['name']}, wiring" + (f", revision {revision}" if revision else ""), bold=True, size=14))
    x = left
    for kind in STYLES:
        shapes.append(Shape("line", (x, 46, x + 34, 46), kind))
        shapes.append(Shape("text", (x + 40, 50), text=kind))
        x += 105
    shapes.append(Shape("text", (x, 50), text="Dots join wires. Crossings without a dot do not. Contact J2.1 is the first contact of J2.", size=8))
    out.width = max(out.width, x + 400)
    return out


def svg(d):
    g = draw(d)
    out = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {g.width} {g.height}" width="{g.width}" height="{g.height}" font-family="Segoe UI, Arial, sans-serif">',
        f"<title>{escape(d['name'])} wiring</title>", f'<rect width="{g.width}" height="{g.height}" fill="#ffffff"/>',
    ]
    for s in g.shapes:
        colour, dash, width = STYLES[s.style]
        a = s.at
        if s.kind == "line":
            pattern = f' stroke-dasharray="{" ".join(map(str, dash))}"' if dash else ""
            out.append(f'<line x1="{a[0]}" y1="{a[1]}" x2="{a[2]}" y2="{a[3]}" stroke="{colour}" stroke-width="{width}"{pattern}/>')
        elif s.kind == "box":
            out.append(f'<rect x="{a[0]}" y="{a[1]}" width="{a[2]-a[0]}" height="{a[3]-a[1]}" rx="4" fill="#f5f8fb" stroke="#46596c"/>')
        elif s.kind == "dot":
            out.append(f'<circle cx="{a[0]}" cy="{a[1]}" r="3.5" fill="{colour}"/>')
        else:
            weight = ' font-weight="bold"' if s.bold else ""
            out.append(f'<text x="{a[0]}" y="{a[1]}" font-size="{s.size}" text-anchor={quoteattr(s.anchor)} fill="#16324f"{weight}>{escape(s.text)}</text>')
    return "\n".join([*out, "</svg>\n"])


def text_csv(rows):
    f = io.StringIO()
    csv.writer(f, lineterminator="\n").writerows([["'" + s if s.lstrip().startswith(("=", "+", "-", "@")) else s for s in row] for row in rows])
    return f.getvalue()


def pdf(d, path, previous=None):
    """Drawing, instructions and tables. The first page grows when the drawing needs it."""
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A2, A3, A4, landscape
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.platypus import BaseDocTemplate, Flowable, Frame, NextPageTemplate, PageBreak, PageTemplate, Paragraph, Table, TableStyle

    g, ink = draw(d), colors.HexColor("#16324f")
    size = next((s for s in map(landscape, (A4, A3, A2)) if min((s[0] - 50) / g.width, (s[1] - 60) / g.height) >= 0.7), landscape(A2))
    scale = min(1.2, (size[0] - 50) / g.width, (size[1] - 60) / g.height)

    class Picture(Flowable):
        def wrap(self, *_):
            return g.width * scale, g.height * scale

        def draw(self):
            c = self.canv
            c.scale(scale, scale)
            for s in g.shapes:
                colour, dash, width = STYLES[s.style]
                a = [v if i % 2 == 0 else g.height - v for i, v in enumerate(s.at)]
                c.setStrokeColor(colors.HexColor(colour if s.kind == "line" else "#46596c"))
                c.setFillColor(colors.HexColor(colour) if s.kind == "dot" else colors.HexColor("#f5f8fb") if s.kind == "box" else ink)
                c.setLineWidth(width if s.kind == "line" else 1)
                c.setDash(*(list(dash), 0) if s.kind == "line" and dash else ())
                if s.kind == "line":
                    c.line(*a)
                elif s.kind == "box":
                    c.roundRect(a[0], a[3], a[2] - a[0], a[1] - a[3], 4, fill=1)
                elif s.kind == "dot":
                    c.circle(*a, 3.5, stroke=0, fill=1)
                else:
                    c.setFont("Helvetica-Bold" if s.bold else "Helvetica", s.size)
                    (c.drawRightString if s.anchor == "end" else c.drawString)(*a, s.text)

    page = landscape(A4)

    def foot(c, doc):
        c.setFont("Helvetica", 8)
        c.setFillColor(ink)
        revision = full(d)["revision"]
        c.drawString(25, 14, f"{d['name']}   /   revision {revision or 'not named'}   /   {mcu_board.of(d).name}   /   page {doc.page}")

    small = ParagraphStyle("cell", fontName="Helvetica", fontSize=8, leading=10, textColor=ink, wordWrap="CJK")
    head = ParagraphStyle("head", parent=small, fontName="Helvetica-Bold")
    title = ParagraphStyle("title", parent=head, fontSize=13, leading=18, spaceBefore=12, spaceAfter=6)
    story = [NextPageTemplate("text"), Picture(), PageBreak()]

    def add(name, rows, widths):
        rows = [[str(x) for x in r] for r in rows]
        if len(rows) < 2:
            return
        total = page[0] - 60
        cells = [[Paragraph(escape(x), head if i == 0 else small) for x in r] for i, r in enumerate(rows)]
        t = Table(cells, [total * x / sum(widths) for x in widths], repeatRows=1)
        t.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#b8c6d3")), ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#e6eef5")), ("VALIGN", (0, 0), (-1, -1), "TOP")]))
        story.extend([Paragraph(name, title), t])

    add("Checks", [["Level", "Wire", "Text"], *([level, n or "", t] for level, n, t in problems(d))], (10, 6, 100))
    add("Assembly", [["Step", "What to do"], *([i, t] for i, t in enumerate(steps(d), 1))], (6, 100))
    add("Wires", table(d), (5, 14, 8, 14, 9, 22, 12, 9, 8, 20))
    add("Connectors", schedule(d), (12, 9, 12, 14, 50))
    add("Materials", materials(d), (9, 30, 20, 30, 40))
    if previous:
        add("Changes since the chosen version", [["Change", "Part", "Terminal", "Before", "After"], *compare(previous, d)], (10, 25, 15, 25, 25))
    doc = BaseDocTemplate(str(path), pagesize=page, title=d["name"] + " wiring", author="Bench Flasher")
    doc.addPageTemplates(
        [
            PageTemplate("drawing", [Frame(20, 24, size[0] - 40, size[1] - 40, 0, 0, 0, 0)], onPage=foot, pagesize=size),
            PageTemplate("text", [Frame(30, 28, page[0] - 60, page[1] - 50, 0, 0, 0, 0)], onPage=foot, pagesize=page),
        ]
    )
    doc.build(story)
