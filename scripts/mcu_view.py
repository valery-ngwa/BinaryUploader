"""Native Tk board and package drawings. Coordinates are shared with report export."""

import tkinter as tk
from tkinter import ttk
import mcu_model as model

COLORS = {
    "Free": "#64748b",
    "Output": "#15803d",
    "Open drain": "#15803d",
    "Input": "#2563eb",
    "ADC": "#c2410c",
    "PWM": "#7e22ce",
    "DAC": "#9d174d",
    "Touch": "#0369a1",
    "Bus": "#0e7490",
    "Warning": "#facc15",
    "Conflict": "#b91c1c",
    "Reserved": "#374151",
    "Power": "#be185d",
    "Ground": "#18181b",
}


def layout(b, package):
    if package:
        pins = b.pads.split()
        if b.ball_ids:
            rows = "A B C D E F G H J K L M N P R T U V W Y AA AB AC AD".split()
            for num, p in zip(b.ball_ids.split(), pins, strict=True):
                row = num.rstrip("0123456789")
                yield int(num[len(row) :]) - 1, rows.index(row), num, p
            return
        n = len(pins)
        side = 16 if n == 42 else 14 if n in (28, 38, 40) else n // 4
        bottom = 0 if n == 28 else n - 2 * side if n in (38, 40, 42) else side
        if b.model == "ESP32-C3-MINI-1":
            side, bottom = 11, 13
        w = max(bottom + 1, 7)
        for i, p in enumerate(pins):
            if i < side:
                x, y = 0, i + 1
            elif i < side + bottom:
                x, y = i - side + 1, side + 1
            elif i < 2 * side + bottom:
                x, y = w, 2 * side + bottom - i
            else:
                x, y = n - i, 0
            yield x, y, str(i + 1), p
        return
    if b.places:
        yield from b.places
        return
    for col, (key, row) in enumerate(b.rows.items()):
        for i, p in enumerate(row):
            x, y = col * 7, i
            if "Digital" in b.rows:
                x, y = {
                    "Digital": (0, i),
                    "ICSP": (13, i + 4),
                    "Serial": (0, 18 + i),
                    "Power": (7, 2 + i),
                    "Analog": (7, 10 + i),
                    "Even": (13, i + 4),
                    "Odd": (18, i + 4),
                }[key]
            elif key == "H2":
                y = len(row) - 1 - i
            label = str(i + 1 if key == "Left" else 40 - i) if b.family == "Pico" else f"{key}.{i+1}"
            yield x, y, label, p


def category(b, p, d, errors, signals):
    if p in errors:
        return "Conflict"
    if p in signals:
        return "Bus"
    if p in d["pins"]:
        return d["pins"][p]["mode"]
    if p in ("GND", "VSS", "VSSA", "AGND"):
        return "Ground"
    if p in ("VIN", "VBAT", "VBUS", "VSYS", "RAW", "5V", "3V3", "VDD", "VCC", "AVCC", "VDDA", "IOREF"):
        return "Power"
    if b.places and p not in b.pins and p != "NC":
        return "Power"
    if p in b.reserved or p not in b.pins:
        return "Reserved"
    return "Warning" if p in b.warning else "Free"


class Pinout:
    def __init__(self, ui, parent):
        self.ui = ui
        self.zoom = 1
        self.angle = 0
        self.search = tk.StringVar()
        self.view = tk.StringVar(value="Headers")
        top = ttk.Frame(parent)
        top.pack(fill="x")
        self.selector = ttk.Combobox(
            top, state="readonly", textvariable=self.view, values=["Headers", "Package"], width=9
        )
        self.selector.pack(side="left", expand=True, fill="x", padx=(0, 5))
        for title, fn in [
            ("-", lambda: self.scale(0.8)),
            ("+", lambda: self.scale(1.25)),
            ("Fit", self.fit),
            ("Rotate", self.rotate),
        ]:
            ttk.Button(top, text=title, width=max(2, len(title)), command=fn).pack(side="left", padx=1)
        tools = ttk.Frame(parent)
        tools.pack(fill="x", pady=3)
        self.function = tk.StringVar(value="All pins")
        self.filter = ttk.Combobox(tools, state="readonly", textvariable=self.function, width=12)
        self.filter.pack(side="left", fill="x", expand=True)
        ttk.Label(tools, text="Find").pack(side="left", padx=5)
        self.search_entry = ttk.Entry(tools, textvariable=self.search, width=8)
        self.search_entry.pack(side="left", expand=True, fill="x")
        self.function.trace_add("write", lambda *_: self.draw())
        self.tip = ttk.Label(
            parent,
            style="Hint.TLabel",
            text="Drag to pan. Scroll to zoom. Click a signal to configure.",
        )
        self.tip.pack(side="bottom", fill="x", pady=3)
        legend = ttk.Frame(parent)
        legend.pack(side="bottom")
        for i, (k, c) in enumerate(COLORS.items()):
            tk.Label(
                legend, text=k, bg=c, fg="black" if k == "Warning" else "white", font=("Segoe UI", 8)
            ).grid(row=i // 6, column=i % 6, sticky="ew", padx=1, pady=1)
        self.c = tk.Canvas(parent, highlightthickness=0)
        self.c.pack(fill="both", expand=True, pady=5)
        self.c.bind("<Configure>", lambda e: self.draw())
        self.c.bind("<MouseWheel>", lambda e: self.scale(1.2 if e.delta > 0 else 1 / 1.2))
        self.targets = {}
        self.c.bind("<Motion>", self.hover)
        self.c.bind("<ButtonPress-1>", self.press)
        self.c.bind("<ButtonRelease-1>", self.release)
        self.c.bind("<B1-Motion>", lambda e: self.c.scan_dragto(e.x, e.y, gain=1))
        self.view.trace_add("write", lambda *_: self.fit())
        self.search.trace_add("write", lambda *_: self.draw())

    def fit(self):
        self.zoom = 1
        self.c.xview_moveto(0)
        self.c.yview_moveto(0)
        self.draw()

    def rotate(self):
        self.angle = (self.angle + 1) % 4
        self.fit()

    def scale(self, k):
        self.zoom = max(0.5, min(6, self.zoom * k))
        self.draw()

    def hover(self, event):
        item = self.targets.get(self.c.find_withtag("current"))
        if item:
            self.tip.configure(text=item[1])

    def press(self, event):
        self.origin = event.x, event.y
        self.c.scan_mark(event.x, event.y)

    def release(self, event):
        x, y = self.origin
        item = self.targets.get(self.c.find_withtag("current"))
        if item and abs(event.x - x) + abs(event.y - y) < 5:
            self.ui.select(item[0])

    def draw(self):
        ui = self.ui
        b = ui.board
        self.selector.configure(
            values=["Headers", "Package"] if b.pads else ["Headers"],
            state="readonly" if b.pads else "disabled",
        )
        if not b.pads and self.view.get() == "Package":
            self.view.set("Headers")
            return
        c = self.c
        c.delete("all")
        self.targets.clear()
        c.configure(bg=ui.app.palette["canvas"])
        w, h = c.winfo_width(), c.winfo_height()
        if min(w, h) < 10:
            return
        points = list(layout(b, self.view.get() == "Package"))
        for _ in range(self.angle):
            ymax = max(y for x, y, i, p in points)
            points = [(ymax - y, x, i, p) for x, y, i, p in points]
        xmax = max(x for x, y, i, p in points)
        ymax = max(y for x, y, i, p in points)
        wide = len({x for x, y, i, p in points}) <= 4
        step = min((w - 16) / (xmax + 4 if wide else xmax + 2), (h - 10) / (ymax + 1.5)) * self.zoom
        edge_labels = self.view.get() == "Package" and not wide and min(w, h) > 280
        if edge_labels:
            step = max(1, min((w - 146) / xmax, (h - 146) / ymax)) * self.zoom
        dx = step
        if wide:
            dx = max(step, (w - 155) / max(1, xmax) * self.zoom)

        def xy(x, y):
            return w / 2 + (x - xmax / 2) * dx, h / 2 + (y - ymax / 2) * step

        c.create_rectangle(*xy(0, 0), *xy(xmax, ymax), fill="#123e47", outline="#409787", width=2)
        fw = ui.data["framework"]
        routes = model.bus_names(ui.data)
        filters = [
            "All pins",
            "Free pins",
            *sorted({mode for p in b.pins for mode in b.modes(p, fw)}),
            *routes,
        ]
        self.filter.configure(values=filters)
        if self.function.get() not in filters:
            self.function.set("All pins")
            return
        signals = ui.signals()
        available = {p: [] for p in b.pins}
        for bus in routes:
            for j, role in enumerate(model.roles(bus)):
                for candidate in model.candidates(b, bus, j, fw):
                    available[candidate].append(
                        bus
                        + " "
                        + role
                        + (
                            " / " + model.af_label(b, bus, candidate)
                            if fw == "STM32Cube"
                            else (
                                " / " + model.nucleo_label(b, bus, candidate)
                                if b.family == "Nucleo"
                                else ""
                            )
                        )
                    )
        if b.family == "Pico":
            for uart, signals_by_role in model.PICO_FLOW.items():
                for role, pins in signals_by_role.items():
                    for pin in pins:
                        available[pin].append(uart + " " + role)
        errors = {p for level, p, msg in ui.issues if level == "Error"}
        for x, y, i, p in points:
            X, Y = xy(x, y)
            key = category(b, p, ui.data, errors, signals)
            label = ui.data["pins"].get(p, {}).get("label", "")
            text = f"{i}  {p}" if wide else i if i.isdigit() else i.split(".")[-1]
            if b.ball_ids and self.view.get() == "Package":
                text = i
            if wide and label:
                text += " " + label[:10]
            tip = f"{i}  {p}  {signals.get(p,key)}  {label}  {b.reserved.get(p,b.warning.get(p,''))}"
            options = available.get(p, [])
            functions = b.modes(p, fw)
            tip += "  " + " / ".join(functions + options)
            f = self.function.get()
            match = (
                f in functions
                or any(item.startswith(f + " ") for item in options)
                or (f == "Free pins" and key == "Free")
            )
            if self.search.get() and self.search.get().lower() in tip.lower():
                edge = "#facc15"
            else:
                edge = "#ffffff" if p == ui.pin else "#66ffda" if match else "#123e47"
            tag = "p" + i
            width = min(92, max(45, dx * 2.2)) if wide else dx * 0.48
            height = max(3, step * 0.45)
            c.create_rectangle(
                X - width,
                Y - height,
                X + width,
                Y + height,
                fill=COLORS[key] if f == "All pins" or match or key == "Conflict" else "#29394b",
                outline=edge,
                width=2 if edge != "#123e47" else 1,
                tags=tag,
            )
            c.create_text(
                X,
                Y,
                text=text,
                fill="black" if key == "Warning" else "white",
                font=("Segoe UI", -max(6, min(14, int(step * (0.46 if len(i) >= 3 else 0.60))))),
                tags=tag,
            )
            if edge_labels and not b.ball_ids and step >= 7:
                left = x == 0
                right = x == xmax
                top = y == 0
                offset = step * 0.49 + 4
                c.create_text(
                    X + (-offset if left else offset if right else 0),
                    Y + (0 if left or right else -offset if top else offset),
                    text=p,
                    anchor="e" if left or (not right and not top) else "w",
                    angle=0 if left or right else 90,
                    fill=ui.app.palette["text"] if "text" in ui.app.palette else "#8196a9",
                    font=("Segoe UI", -min(11, int(step * 0.85))),
                    tags=tag,
                )
            if i == "1" or b.places and i.endswith(".1"):
                c.create_oval(X - width - 5, Y - 2, X - width - 1, Y + 2, fill="#ffca28", outline="")
            for item in c.find_withtag(tag):
                self.targets[(item,)] = (p, tip)

        # Measure the center label against the actual pin rectangles after rotation.
        if len(b.rows) <= 2 and not b.places or self.view.get() == "Package":
            caption = b.package if self.view.get() == "Package" else "Header map"
            lines = b.model.rsplit("-", 2)
            short = lines[0] + "\n" + "-".join(lines[1:]) if len(lines) == 3 else b.model
            for label, size in [(b.model + "\n" + caption, 10), (short, 9), (caption, 9)]:
                item = c.create_text(w / 2, h / 2, text=label, font=("Segoe UI", size, "bold"),
                                     fill="white", justify="center", tags="caption")
                left, top, right, bottom = c.bbox(item)
                nearby = c.find_overlapping(left-4, top-4, right+4, bottom+4)
                if not any((other,) in self.targets for other in nearby):
                    break
                c.delete(item)
