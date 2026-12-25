"""Measurement editor: from a raw reading through filter and calibration to the published value."""

import re
import tkinter as tk
from copy import deepcopy
from datetime import date
from statistics import mean
from tkinter import ttk

import mcu_logic as logic
import mcu_measure as measure
import mcu_project
from bench_mcu_dialogs import text_box, tree, window
from bench_mcu_logic import Form, buttons_row, first, footer, names, new_errors


def pairs(text, what):
    """Lines of two numbers, such as "512 = 250"."""
    out = []
    for n, line in enumerate(text.splitlines(), 1):
        line = line.split("#")[0].strip()
        if line:
            found = re.fullmatch(r"(-?[0-9]{1,9})\s*(?:=|,|;|\s)\s*(-?[0-9]{1,9})", line)
            if not found:
                raise ValueError(f"{what}, line {n}: use two whole numbers, such as 512 = 250.")
            out.append([int(found[1]), int(found[2])])
    return out


def shown(items):
    return "".join(f"{x} = {y}\n" for x, y in items)


class MeasureDialog:
    def __init__(self, ui, ident):
        self.ui, self.ident = ui, ident
        d = ui.data
        self.table = {k: v for k, v in names(d, "adc", "number").items() if v != ident}
        if not self.table:
            ui.error("Configure an ADC input or add another variable first. A measurement needs a source.")
            return
        v = next(x for x in d["variables"] if x["id"] == ident)
        self.records = deepcopy([{**measure.RECORD, **r} for r in d.get("calibrations", []) if r.get("variable") == ident])
        now = measure.full(v.get("measure") or dict(source=first(self.table)))
        self.job = None
        self.win = win = window(ui, f"Measurement of {v['name']}", (1080, 720))
        body = ttk.Frame(win, padding=12)
        body.pack(fill="both", expand=True)
        row = footer(body, win, "Apply", self.accept)
        if v.get("measure") is not None:
            ttk.Button(row, text="Make it a normal variable", command=self.remove).pack(side="left")
        left = ttk.Frame(body)
        left.pack(side="left", fill="y", padx=(0, 14))
        self.form = f = Form(left)
        f.frame.pack(fill="x")
        f.add("source", "Raw reading from", now["source"], self.table)
        f.add("every", "Sample every", now["every"], note="ms")
        f.add("low", "Lowest plausible", now["low"], note="raw")
        f.add("high", "Highest plausible", now["high"], note="raw")
        f.add("jump", "Largest change", now["jump"], note="raw, 0 any")
        f.add("filter", "Filter", now["filter"], measure.FILTERS)
        f.add("size", "Filter size", now["size"], note="samples")
        f.add("order", "Order", now["order"], measure.ORDERS)
        f.add("outside", "Outside the curve", now["outside"], measure.OUTSIDE)
        self.note = ttk.Label(left, wraplength=370, justify="left")
        self.note.pack(anchor="w", pady=(10, 0))
        ttk.Label(
            left, wraplength=370, justify="left",
            text="A reading at 0 or at the end of the range often means a broken wire or a short circuit. Keep both outside the plausible "
            "range. The value is then unknown, and so is everything calculated from it.",
        ).pack(anchor="w", pady=(10, 0))
        tabs = self.tabs = ttk.Notebook(body)
        tabs.pack(side="left", fill="both", expand=True)
        self.make_curve(now)
        self.make_try()
        self.make_records()
        f.watch(self.redraw)
        win.bind("<Destroy>", self.closed)
        self.redraw()

    # ---- pages

    def make_curve(self, now):
        page = ttk.Frame(self.tabs, padding=10)
        self.tabs.add(page, text="Calibration")
        pal = self.ui.app.palette
        self.graph = tk.Canvas(page, height=240, background=pal["field"], highlightthickness=1, highlightbackground=pal["border"])
        self.graph.pack(fill="x")
        self.graph.bind("<Configure>", lambda e: self.redraw())
        columns = ttk.Frame(page)
        columns.pack(fill="both", expand=True, pady=(8, 0))
        self.boxes = {}
        for key, title, items in (("samples", "Reference samples, raw = true value", self.records[-1]["samples"] if self.records else []), ("points", "Curve in the firmware, raw = value", now["points"])):
            side = ttk.Frame(columns)
            side.pack(side="left", fill="both", expand=True, padx=(0, 8))
            ttk.Label(side, text=title).pack(anchor="w")
            actions = (
                (("Read from board", self.read), ("Clear", lambda: self.write("samples", []))) if key == "samples"
                else (("Straight line", lambda: self.fit(2)), ("Through samples", lambda: self.fit(3)), ("Thermistor...", self.thermistor))
            )
            buttons_row(side, *actions).pack(side="bottom", anchor="w", pady=(6, 0))
            self.boxes[key] = box = text_box(self.ui, side, height=8, width=28)
            box.pack(fill="both", expand=True)
            box.configure(state="normal")
            box.insert("1.0", shown(items))
            box.bind("<KeyRelease>", lambda e: self.redraw())
        self.fitted = ttk.Label(page, wraplength=640, justify="left")
        self.fitted.pack(anchor="w", pady=(8, 0))

    def make_try(self):
        page = ttk.Frame(self.tabs, padding=10)
        self.tabs.add(page, text="Try")
        ttk.Label(page, text="Raw readings, one for each sample, separated by spaces. A dash is a missing reading.").pack(anchor="w")
        self.readings = tk.StringVar(value="500 502 499 900 501 503 - 505 506 507 508 509")
        ttk.Entry(page, textvariable=self.readings).pack(fill="x", pady=8)
        ttk.Button(page, text="Calculate", command=self.calculate).pack(anchor="w", pady=(0, 8))
        columns = {"ms": ("Time", 80), "raw": ("Raw", 80), "one": ("First stage", 110), "two": ("Second stage", 110), "value": ("Published", 110), "quality": ("Quality", 260)}
        self.stages = tree(page, columns, 14)
        self.stages.panel.pack(fill="both", expand=True)

    def make_records(self):
        page = ttk.Frame(self.tabs, padding=10)
        self.tabs.add(page, text="Records")
        ttk.Label(
            page, wraplength=640, justify="left",
            text="A record keeps the curve of one sensor with the equipment and date. Mark a record as invalid when the sensor was replaced. "
            "Records are saved with the configuration and do not change the firmware.",
        ).pack(anchor="w", pady=(0, 8))
        self.details = f = Form(page)
        f.frame.pack(fill="x")
        f.add("instance", "Sensor, such as a serial number", "")
        f.add("equipment", "Reference equipment", "")
        f.add("board", "Board revision", "")
        f.add("unit", "Reference unit", "")
        f.add("uncertainty", "Uncertainty, if known", "")
        f.add("date", "Date", date.today().isoformat())
        f.add("notes", "Notes", "")
        buttons_row(
            page, ("Keep the present curve", self.keep), ("Use its curve", self.restore), ("Compare", self.compare), ("Valid / invalid", self.toggle)
        ).pack(anchor="w", pady=8)
        self.list = tree(page, {"date": ("Date", 90), "instance": ("Sensor", 150), "equipment": ("Equipment", 150), "points": ("Points", 60), "state": ("State", 130)}, 6)
        self.list.panel.pack(fill="both", expand=True)
        self.compared = ttk.Label(page, wraplength=640, justify="left")
        self.compared.pack(anchor="w", pady=(6, 0))
        self.show_records()

    # ---- settings and curve

    def read_box(self, key):
        return pairs(self.boxes[key].get("1.0", "end"), "Samples" if key == "samples" else "Curve")

    def settings(self):
        return {**self.form.get(), "points": self.read_box("points")}

    def write(self, key, items):
        self.boxes[key].delete("1.0", "end")
        self.boxes[key].insert("1.0", shown(items))
        self.redraw()

    def fit(self, count):
        try:
            self.write("points", measure.fit(self.read_box("samples"), count))
        except ValueError as exc:
            self.ui.error(exc)

    def thermistor(self):
        ThermistorDialog(self)

    def redraw(self):
        if not hasattr(self, "fitted"):
            return
        try:
            m, samples = self.settings(), self.read_box("samples")
        except ValueError as exc:
            return self.note.configure(text=str(exc))
        found = [*measure.problems(m), *measure.cautions(m)]
        late, size = measure.delay(m)
        text = f"The filter follows a change after about {logic.duration(late)}. Needs about {size} bytes of RAM. Both are calculated, not measured."
        self.note.configure(text="\n".join([f"This measurement {x}." for x in found] + [text]))
        self.draw(m, samples)

    def draw(self, m, samples):
        c, pal = self.graph, self.ui.app.palette
        c.delete("all")
        points = m["points"]
        if list(measure.problems(m)) or not (points or samples):
            self.fitted.configure(text="")
            return c.create_text(12, 16, anchor="w", fill=pal["text"], text="No curve. The raw number is published." if not points else "Correct the settings to see the curve.")
        wide, high = max(100, c.winfo_width()), max(100, c.winfo_height())
        xs = [m["low"], m["high"], *(x for x, _ in samples)]
        line = [(x, measure.curve(points, m["outside"], x)) for x in sorted({m["low"] + (m["high"] - m["low"]) * i // 200 for i in range(201)} | {p[0] for p in points})]
        ys = [y for _, y in samples] + [y for _, y in line if y is not None]
        if not ys:
            return
        x0, x1, y0, y1 = min(xs), max(xs), min(ys), max(ys)
        y1 += y0 == y1
        at = lambda x, y: (60 + (wide - 75) * (x - x0) / (x1 - x0), high - 24 - (high - 40) * (y - y0) / (y1 - y0))
        for y in (y0, y1):
            c.create_text(54, at(x0, y)[1], anchor="e", text=str(y), fill=pal["text"])
            c.create_line(60, at(x0, y)[1], wide - 15, at(x0, y)[1], fill=pal["border"])
        for x, side in ((x0, "w"), (x1, "e")):
            c.create_text(at(x, y0)[0], high - 10, anchor=side, text=str(x), fill=pal["text"])
        part = []
        for x, y in [*line, (0, None)]:
            if y is not None:
                part += at(x, y)
            else:
                if len(part) > 2:
                    c.create_line(*part, fill=pal["accent"], width=2)
                part = []
        for x, y in points:
            a, b = at(x, y)
            c.create_rectangle(a - 3, b - 3, a + 3, b + 3, fill=pal["accent"], outline="")
        for x, y in samples:
            a, b = at(x, y)
            c.create_oval(a - 4, b - 4, a + 4, b + 4, outline=pal["text"], width=2)
        text = f"Checked range {points[0][0]} to {points[-1][0]} raw." if points else ""
        rest = [r for r in measure.residuals(samples, points, m["outside"]) if r[3] is not None] if points else []
        if rest:
            worst = max(rest, key=lambda r: abs(r[3]))
            text += f" Largest difference from the samples: {worst[3]:+d} at raw {worst[0]}. Squares are curve points, circles are samples."
        self.fitted.configure(text=text)

    # ---- live reading, which only reads the pin

    def closed(self, event):
        if event.widget is self.win:
            if self.job:
                self.win.after_cancel(self.job)
                self.job = None
            if self.ui.calibration is self:
                self.ui.calibration = None

    def read(self):
        kind, pin = mcu_project.ids(self.ui.data).get(self.table[self.form.vars["source"].get()], ("", ""))
        if kind != "signal":
            return self.ui.error("Only an ADC input can be read here. Type the samples instead.")
        if not self.ui.connected:
            return self.ui.error("Connect to matching firmware under Live test first.")
        if self.job:
            return
        self.pin, self.taken, self.left = pin, [], 60
        self.ui.calibration = self
        self.ask()

    def ask(self):
        self.job = None
        if len(self.taken) >= 20 or not self.left or not self.ui.connected:
            if len(self.taken) < 20:
                return self.ui.error("Too few readings arrived. Check the connection and read again.")
            x = round(mean(self.taken))
            self.boxes["samples"].insert("end", f"{x} =   # type the true value, {max(self.taken) - min(self.taken)} noise\n")
            self.boxes["samples"].see("end")
            return self.note.configure(text=f"Read {x}. Type the value that the reference shows after the equals sign.")
        self.left -= 1
        try:
            self.ui.app.session.monitor.send(f"BF1 {self.ui.connected[1]} READ {self.pin}", "LF")
        except RuntimeError:
            return self.ui.error("The serial connection was lost.")
        self.job = self.win.after(60, self.ask)

    def take(self, line):
        found = re.fullmatch(rf"BF1 {re.escape(self.pin)}=(-?[0-9]+)", line)
        if found:
            self.taken.append(int(found[1]))

    # ---- try

    def calculate(self):
        try:
            m = self.settings()
            words = self.readings.get().split()
            if not all(w == "-" or re.fullmatch(r"-?[0-9]{1,9}", w) for w in words):
                raise ValueError("Use whole numbers or a dash.")
            if problem := next(measure.problems(m), None):
                raise ValueError(f"This measurement {problem}.")
        except ValueError as exc:
            return self.ui.error(exc)
        v = next(x for x in logic.variables(self.ui.data) if x["id"] == self.ident)
        low, high = logic.bounds(v)
        curve_first = m["order"] == measure.ORDERS[1]
        titles = ("After the curve", "After the filter") if curve_first else ("After the filter", "After the curve")
        self.stages.heading("one", text=titles[0])
        self.stages.heading("two", text=titles[1])
        self.stages.delete(*self.stages.get_children())
        meter, published = measure.Meter(m), None
        for i, w in enumerate(words[:500]):
            keep, y = meter.feed(None if w == "-" else int(w))
            quality = meter.quality
            if y is not None and not low <= y <= high:
                y, quality = None, 4
            if not keep:
                published = y
            stages = [meter.stages.get(k) for k in (("curve", "filter") if curve_first else ("filter", "curve"))]
            text = "unknown" if published is None else logic.value_text(self.ui.data, self.ident, published)
            row = (f"{i * m['every']} ms", w, *("" if s is None else s for s in stages), text, measure.QUALITY[quality])
            self.stages.insert("", "end", values=row)

    # ---- records

    def show_records(self):
        self.list.delete(*self.list.get_children())
        for i, r in enumerate(self.records):
            self.list.insert("", "end", iid=str(i), values=(r["date"], r["instance"], r["equipment"], len(r["points"]), "valid" if r["valid"] else "invalid"))

    def keep(self):
        try:
            r = {**measure.RECORD, **self.details.get(), "variable": self.ident, "points": self.read_box("points"), "samples": self.read_box("samples"), "outside": self.form.get()["outside"]}
            if not r["points"]:
                raise ValueError("There is no curve to keep.")
            if problem := next(measure.problems(self.settings()), None):
                raise ValueError(f"This measurement {problem}.")
            if not r["instance"].strip():
                raise ValueError("Name the sensor, so that the record can be told from the one of another sensor.")
            date.fromisoformat(r["date"])
        except ValueError as exc:
            return self.ui.error("Use a date such as 2026-01-31." if "isoformat" in str(exc) else exc)
        self.records.append(r)
        self.show_records()
        self.list.selection_set(str(len(self.records) - 1))

    def chosen(self):
        found = self.list.selection()
        if not found:
            self.ui.error("Choose a record first.")
            return None
        return self.records[int(found[0])]

    def restore(self):
        r = self.chosen()
        if r:
            if not r["valid"]:
                return self.ui.error("This record is marked invalid. Mark it valid first if it still belongs to the sensor.")
            self.form.vars["outside"].set(r["outside"])
            self.write("samples", r["samples"])
            self.write("points", r["points"])

    def compare(self):
        r = self.chosen()
        if not r:
            return
        try:
            m = self.settings()
        except ValueError as exc:
            return self.ui.error(exc)
        if next(measure.problems(m), None) or not m["points"] or len(r["points"]) < 2:
            return self.ui.error("Both curves need at least two valid points.")
        low, high = max(m["points"][0][0], r["points"][0][0]), min(m["points"][-1][0], r["points"][-1][0])
        if low > high:
            return self.compared.configure(text="The two curves have no raw values in common.")
        xs = {low + (high - low) * i // 200 for i in range(201)}
        x = max(xs, key=lambda x: abs(measure.curve(m["points"], measure.OUTSIDE[0], x) - measure.curve(r["points"], measure.OUTSIDE[0], x)))
        gap = measure.curve(m["points"], measure.OUTSIDE[0], x) - measure.curve(r["points"], measure.OUTSIDE[0], x)
        self.compared.configure(text=f"The present curve differs from this record by at most {gap:+d}, at raw {x}. Compared from {low} to {high} raw.")

    def toggle(self):
        r = self.chosen()
        if r:
            i = self.records.index(r)
            r["valid"] = not r["valid"]
            self.show_records()
            self.list.selection_set(str(i))

    # ---- result

    def store(self, m):
        d = deepcopy(self.ui.data)
        v = next(x for x in d["variables"] if x["id"] == self.ident)
        v.pop("measure", None)
        if m is not None:
            v["measure"] = m
            v.pop("calc", None)
            v.update(type="Whole number", keep=False, age=0)
        others = [r for r in d.get("calibrations", []) if r.get("variable") != self.ident]
        d["calibrations"] = others + self.records
        if not d["calibrations"]:
            del d["calibrations"]
        issues = new_errors(self.ui.data, d)
        if issues:
            return self.ui.error("\n".join(issues))
        self.ui.commit(d)
        self.win.destroy()

    def accept(self):
        try:
            self.store(self.settings())
        except ValueError as exc:
            self.ui.error(exc)

    def remove(self):
        self.store(None)


class ThermistorDialog:
    def __init__(self, owner):
        self.owner, ui = owner, owner.ui
        self.win = win = window(ui, "Thermistor curve")
        body = ttk.Frame(win, padding=16)
        body.pack(fill="both", expand=True)
        footer(body, win, "Make curve", self.accept)
        self.form = f = Form(body)
        f.frame.pack(fill="x")
        f.add("full_scale", "Reading at full supply", 4095)
        f.add("resistor", "Fixed resistor", 10000, note="ohm")
        f.add("nominal", "Thermistor at 25 degrees", 10000, note="ohm")
        f.add("beta", "Beta", 3950, note="from its datasheet")
        f.add("pulled_up", "Fixed resistor to the supply", True, note="otherwise to ground")
        f.add("low", "From", -20, note="degrees C")
        f.add("high", "To", 100, note="degrees C")
        f.add("scale", "Steps for one degree", 10, note="10 with one decimal place")
        ttk.Label(body, wraplength=460, text="The curve comes from the formula with your numbers. Check it against a thermometer before you rely on it.").pack(anchor="w", pady=(10, 0))

    def accept(self):
        try:
            v = self.form.get()
            if not 1 <= v["scale"] <= 1000:
                raise ValueError("Use 1 to 1000 steps for one degree.")
            points = measure.thermistor(**v)
        except (ValueError, OverflowError) as exc:
            return self.owner.ui.error(exc)
        self.owner.write("points", points)
        self.win.destroy()
