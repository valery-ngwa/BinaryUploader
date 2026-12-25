"""CSV, Markdown, JSON and printable configuration reports."""

import csv
import mcu_clocks
import mcu_tim
import mcu_advanced
import mcu_logic
import mcu_catalog
import mcu_parts
import mcu_resources
import json
from collections import Counter
from pathlib import Path
from mcu_devices import BOARDS
from mcu_model import validate, signals, roles, AUX, COMPONENTS
from mcu_view import layout, category, COLORS


def rows(d):
    b = BOARDS[d["board"]]
    buses = signals(d)
    yield [
        "Physical pin",
        "Signal",
        "Label",
        "Function",
        "Mode",
        "Pull",
        "Initial",
        "Peripheral",
        "Description",
    ]
    for _, _, number, p in layout(b, False):
        c = d["pins"].get(p, {})
        mode = c.get("mode", "")
        if p in buses:
            function = buses[p]
            mode = mode or "Peripheral"
        elif mode:
            function = "GPIO" if mode in ("Input", "Output", "Open drain") else mode
        else:
            function = category(b, p, d, set(), buses)
        yield [
            number,
            p,
            c.get("label", ""),
            function,
            mode,
            c.get("pull", ""),
            c.get("initial", "") if c.get("mode") in ("Output", "Open drain") else "",
            buses.get(p, "").split(" ", 1)[0],
            c.get("description", ""),
        ]


def wiring(d):
    """One row per terminal of each part. Supply and ground are listed, but they are not GPIO."""
    b = BOARDS[d["board"]]
    yield ["Part", "Terminal", "Board pin", "Position", "Signal", "Connection", "Notes"]
    for n, c in enumerate(d["components"], 1):
        kind = COMPONENTS.get(c["type"], ("", "", ""))[0]
        options = c.get("options", {})
        custom = c["type"] == mcu_catalog.CUSTOM
        name = f"{n}. " + (c["profile"]["name"] if custom else c["type"])
        note = c["profile"]["notes"] if custom else COMPONENTS.get(c["type"], ("", "", ""))[1]
        ends = []
        if custom:
            ends = [(t, mode, pin) for t, mode, pin, _ in mcu_catalog.wires(d, c)]
        else:
            if kind in ("I2C", "SPI") and kind in d["buses"]:
                ends = [(r, r, p) for r, p in zip(roles(kind), d["buses"][kind]["pins"])]
            if kind != "I2C":
                ends.append(("CS" if kind == "SPI" else "Signal", kind, c["pin"]))
            ends += [(r, mode, options.get(r, "")) for r, mode in AUX.get(c["type"], {}).items()]
            ends += [("Supply", "Supply", ""), ("Ground", "Ground", "")]
        for terminal, mode, pin in ends:
            state = "Connected" if pin else "External" if mode in mcu_catalog.SUPPLY else "Not assigned"
            if mode == "Ground":
                state = "Common ground with the board"
            label = d["pins"].get(pin, {}).get("label", "")
            yield [name, terminal, pin, b.position(pin) if pin else "", label or mode, state, note]
            note = ""


def inventory(d):
    """Bill of materials with quantities."""
    yield ["Quantity", "Part", "Address or note", "Library"]
    found = {}
    for c in d["components"]:
        custom = c["type"] == mcu_catalog.CUSTOM
        name = c["profile"]["name"] if custom else c["type"]
        library = c["profile"]["library"] if custom else mcu_parts.DRIVERS.get(c["type"], ("", ""))[1] if c.get("driver") else ""
        entry = found.setdefault((name, library), [0, []])
        entry[0] += 1
        if c["value"]:
            entry[1].append(c["value"])
    for (name, library), (count, values) in found.items():
        yield [count, name, ", ".join(values), library]


def notes(d):
    b = BOARDS[d["board"]]
    yield d["name"] + " / " + d["framework"] + " / " + str(d["clock"]) + " MHz"
    yield from b.summary().splitlines()
    yield b.sources
    yield b.docs
    import mcu_ports
    from mcu_model import timer

    for bus, unit in mcu_ports.PDC.items():
        if d.get("ports", {}).get(bus.lower() + "_pdc"):
            yield bus + " / " + unit + " dedicated PDC"
    if d.get("ports", {}).get("compare") and timer(d):
        yield f"Timer1 output {timer(d)[3]/2:g} Hz"
    for signal, (stream, channel) in mcu_ports.dma_routes(d).items():
        yield signal + " / " + stream + (f" channel {channel}" if channel is not None else "")
    for k, items in mcu_ports.options(d).items():
        idx = d.get("ports", {}).get(k, 0)
        if k in mcu_ports.PICO_TRANSFERS and idx in range(1, len(items)):
            yield k.replace("_", " ").upper() + " / DMA channel " + items[idx]
            continue
        if idx and idx in range(len(items)):
            yield k.replace("_", " ").upper() + " / " + items[idx]
    if d.get("ports", {}).get("rtc"):
        yield "RTC UTC seed " + str(d.get("rtc_utc", str(d.get("created", ""))[:19]))
    for pin, role in mcu_ports.pins(d).items():
        yield pin + " " + role
    yield from mcu_clocks.tree(b, d).splitlines()
    if b.family == "ESP":
        import mcu_idf

        if d["system"].get("ota"):
            yield f"Two OTA slots of {mcu_idf.slot_size(b)//1024} KiB each"
        if d["board"].startswith("esp32-s3-devkitc-1-n") and d["board"] != mcu_idf.N8R8:
            yield b.sources
        if d["board"] == mcu_idf.N8R8:
            yield "8 MB octal PSRAM, 80 MHz"
        if d["system"].get("sleep") in (1, 2):
            yield f"{mcu_idf.SLEEP[d['system']['sleep']]} sleep, wake after {d['system'].get('wake_ms',0)} ms"
        if d["system"].get("watchdog"):
            yield "Main task registered with ESP-IDF task watchdog"
    if b.family == "Pico":
        import mcu_pico

        try:
            yield mcu_pico.timing(d)
        except ValueError as exc:
            yield str(exc)
        yield f"Watchdog {d['system'].get('watchdog',0)} ms, sleep {bool(d['system'].get('sleep'))}"
        if d["buses"].get("I2C", {}).get("pullups"):
            yield "I2C weak internal pull-ups enabled"
    if d["framework"] == "STM32Cube":
        yield from mcu_tim.describe(d).splitlines()
        yield "Advanced settings " + json.dumps(d["advanced"])
    if b.family == "Pico" and d["adc_dma"]:
        yield f"ADC DMA {d['system'].get('adc_hz',10000)} samples/s, {d['system'].get('adc_count',128)} samples per block"
    else:
        yield f"ADC {d['adc_bits']} bits, circular DMA {d['adc_dma']}"
    if b.family == "AVR":
        yield "ADC reference " + d["reference"]
    for p, c in d["pins"].items():
        if c["mode"] == "ADC":
            yield f"{p} ADC samples {c['samples']}, sample cycles x10 {c['sample_cycles'] or 'default'}, attenuation code {c['attenuation']}"
        if c["calibrated"]:
            yield p + " calibrated millivolt reader"
        if c["wave_hz"]:
            yield f"{p} DAC cosine {c['wave_hz']} Hz, loss {c['wave_db']} dB"
        if c["mode"] == "PWM":
            yield f"{p} PWM {c['duty']}/255, inverted {c['invert']}"
        if c["irq"] != "None":
            yield f"{p} {c['irq']}, debounce {c['debounce']} ms"
    for k, v in d["buses"].items():
        yield k + " " + json.dumps(v)
    for k, v in d["system"].items():
        yield k + " " + str(v)
    for c in d["components"]:
        yield ("Initialize driver: " if c.get("driver") else "Component: ") + " / ".join(
            (c["type"], c["pin"], c["value"], COMPONENTS.get(c["type"], ("", "", ""))[2])
        )
    for c in d["components"]:
        if c.get("options"):
            yield c["type"] + " " + json.dumps(c["options"])
    for c in d["components"]:
        for name, unit, _, value in mcu_parts.bound(c):
            yield f"{c['type']} {name} in {unit} x {c['options'].get('scale', '1')} goes to {mcu_logic.label(d, value)}"
    counts = Counter(c["type"] for c in d["components"])
    yield from (f"Bill of materials: {n} x {name}" for name, n in counts.items())
    yield from mcu_logic.notes(d)
    for claim in mcu_resources.allocations(d):
        if claim.kind != "pin":
            yield f"Resource {claim.kind}: {claim.name} / {claim.text}"
    for item in validate(d):
        yield " ".join(item)


def write(d, path):
    path = Path(path)
    ext = path.suffix.lower()
    if ext == ".pdf":
        return pdf(d, path)
    if ext == ".json":
        path.write_text(
            json.dumps(dict(d, report=list(notes(d)), connections=list(rows(d))), indent=2),
            encoding="utf8",
        )
    elif ext == ".csv":
        with path.open("w", encoding="utf-8-sig", newline="") as f:
            writer = csv.writer(f)
            for row in [*rows(d), [], *[[line] for line in notes(d)]]:
                writer.writerow(
                    ["'" + s if s.lstrip().startswith(("=", "+", "-", "@")) else s for s in row]
                )
    elif ext == ".md":

        def line(row):
            return "| " + " | ".join(s.replace("|", "&#124;").replace("\n", " ") for s in row) + " |"

        head, *body = rows(d)
        tables = [(head, body)]
        if d["components"]:
            first, *rest = wiring(d)
            tables.append((first, rest))
        path.write_text(
            "# "
            + d["name"]
            + "\n\n"
            + "\n".join("- " + s for s in notes(d))
            + "\n\n"
            + "\n\n".join(
                "\n".join([line(a), line(["---"] * len(a)), *map(line, z)]) for a, z in tables
            ),
            encoding="utf8",
        )
    else:
        raise ValueError("Choose .pdf, .csv, .json or .md")


def pdf(d, path):
    import textwrap
    from reportlab.pdfgen.canvas import Canvas
    from reportlab.lib.colors import HexColor

    c = Canvas(str(path), pagesize=(842, 595), invariant=1)
    b = BOARDS[d["board"]]

    def title(text):
        c.setFillColor(HexColor("#16324f"))
        c.rect(0, 540, 842, 55, stroke=0, fill=1)
        c.setFillColorRGB(1, 1, 1)
        c.setFont("Helvetica-Bold", 15)
        c.drawString(24, 561, text)
        c.setFillColorRGB(0, 0, 0)

    title("Bench Flasher   /   " + b.name + "   /   Header map")
    points = list(layout(b, False))
    signals_by_pin = signals(d)
    errors = {p for level, p, _ in validate(d) if level == "Error"}
    cols = sorted({x for x, y, i, p in points})
    step = min(22, 458 / (1 + max(y for x, y, i, p in points)))
    for x, y, i, p in points:
        left = 23 + cols.index(x) * 796 / len(cols)
        top = 510 - y * step
        key = category(b, p, d, errors, signals_by_pin)
        c.setFillColor(HexColor(COLORS[key]))
        c.rect(left, top - 3, 9, 10, stroke=0, fill=1)
        c.setFillColorRGB(0.08, 0.16, 0.25)
        c.setFont("Helvetica", 8)
        c.drawString(left + 14, top, (f"{i}   {p}   " + signals_by_pin.get(p, key))[:30])
    c.drawString(
        24, 20, "Connector order only. Confirm the physical board revision and voltage before wiring."
    )
    c.showPage()
    if b.pads:
        title("Bench Flasher   /   " + b.name + "   /   " + b.model + " package, top view")
        pads = list(layout(b, True))
        xmax = max(x for x, y, i, p in pads)
        ymax = max(y for x, y, i, p in pads)
        spacing = 310 / max(xmax, ymax)
        small = spacing < 16
        c.setFillColor(HexColor("#eef3f8"))
        c.roundRect(266, 116, 310, 310, 8, stroke=0, fill=1)
        c.setFillColor(HexColor("#16324f"))
        c.circle(277, 415, 3, stroke=0, fill=1)
        c.setFont("Helvetica-Bold", 17)
        c.drawCentredString(421, 285, b.model)
        c.setFont("Helvetica", 10)
        c.drawCentredString(
            421, 263, "Exposed pad / GND" if b.family in ("Pico", "ESP8266") else b.package
        )
        c.drawCentredString(421, 241, "Teal labels indicate board GPIO")
        if b.ball_ids:
            for j, (x, y, num, pin) in enumerate(pads):
                c.setFillColor(HexColor("#08766e" if pin in b.pins else "#46596c"))
                X, Y = 266 + x * 310 / xmax, 426 - y * 310 / ymax
                c.circle(X, Y, 6, stroke=0, fill=1)
                c.setFont("Helvetica-Bold", 4.4)
                c.setFillColorRGB(1, 1, 1)
                c.drawCentredString(X, Y - 1.5, num)
                c.setFillColor(HexColor("#16324f"))
                c.setFont("Helvetica", 9)
                c.drawString(130 if j < 37 else 650, 490 - 12 * (j % 37), num + "   " + pin)
        for x, y, num, pin in ([] if b.ball_ids else pads):
            c.saveState()
            c.translate(266 + x * 310 / xmax, 426 - y * 310 / ymax)
            c.rotate(180 if x == 0 else 0 if x == xmax else 90 if y == 0 else -90)
            c.setFillColor(HexColor("#08766e" if pin in b.pins else "#46596c"))
            h = min(7, spacing * 0.43)
            c.roundRect(
                -min(15, spacing * 0.46), -h, 15 + min(15, spacing * 0.46), 2 * h, 1.5, stroke=0, fill=1
            )
            c.saveState()
            c.translate((15 - min(15, spacing * 0.46)) / 2, 0)
            if x == 0:
                c.rotate(180)
            c.setFillColorRGB(1, 1, 1)
            c.setFont("Helvetica-Bold", 6 if small else 9)
            c.drawCentredString(0, -2 if small else -3, num)
            c.restoreState()
            c.setFont("Helvetica-Bold", 6 if small else 9)
            if x == 0 or y == ymax:
                c.rotate(180)
                c.drawRightString(-20, -2 if small else -3, pin)
            else:
                c.drawString(20, -2 if small else -3, pin)
            c.restoreState()
        c.setFillColor(HexColor("#16324f"))
        c.setFont("Helvetica", 9)
        c.drawString(24, 16, b.sources + "   /   Use the header map for board wiring.")
        c.showPage()
    title("Configuration   /   " + d["name"])
    y = 512
    for text in notes(d):
        for line in textwrap.wrap(text, 120):
            if y < 30:
                c.showPage()
                title("Configuration continued")
                y = 512
            c.setFont("Helvetica", 10)
            c.drawString(24, y, line)
            y -= 16
    head, *table = rows(d)
    y = 0
    for index, row in enumerate(table):
        cells = [textwrap.wrap(s, n) or [""] for s, n in zip(row, [13, 10, 16, 17, 12, 9, 8, 17, 34])]
        for j in range(max(map(len, cells))):
            if y < 30:
                c.showPage()
                title("Connections   /   " + d["name"])
                positions = [24, 98, 156, 245, 338, 405, 461, 509, 605]
                c.setFillColor(HexColor("#dcebf9"))
                c.rect(18, 505, 806, 24, stroke=0, fill=1)
                c.setFillColor(HexColor("#16324f"))
                c.setFont("Helvetica-Bold", 9)
                for x, s in zip(positions, head):
                    c.drawString(x, 513, s)
                y = 493
            if index % 2 == 0:
                c.setFillColor(HexColor("#f0f5fa"))
                c.rect(18, y - 4, 806, 13, stroke=0, fill=1)
            c.setFillColor(HexColor("#16324f"))
            c.setFont("Courier", 8)
            for x, cell in zip(positions, cells):
                if j < len(cell):
                    c.drawString(x, y, cell[j])
            y -= 13
    c.save()
