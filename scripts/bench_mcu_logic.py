"""Windows of the MCU Configurator for buttons, PWM timing, variables, rules and the offline preview."""

import tkinter as tk
from copy import deepcopy
from tkinter import ttk

import mcu_logic as logic
import mcu_model as model
import mcu_project
import mcu_pwm
import mcu_sim
from bench_mcu_dialogs import fill, text_box, tree, window


class Form:
    """Labelled controls in a grid. get() returns whole numbers, choices and check marks as stored values."""

    def __init__(self, parent):
        self.frame = ttk.Frame(parent)
        self.frame.columnconfigure(1, weight=1)
        self.vars = {}
        self.maps = {}
        self.numbers = set()
        self.row = 0

    def add(self, key, label, value, choices=None, note=""):
        """choices is a list, or a dict of shown text to stored value."""
        ttk.Label(self.frame, text=label).grid(row=self.row, column=0, sticky="w", pady=3, padx=(0, 10))
        if type(value) is bool:
            var = tk.BooleanVar(value=value)
            widget = ttk.Checkbutton(self.frame, variable=var)
        elif choices is None:
            var = tk.StringVar(value=value)
            widget = ttk.Entry(self.frame, textvariable=var, width=24)
            if type(value) is int:
                self.numbers.add(key)
        else:
            table = choices if isinstance(choices, dict) else {str(c): c for c in choices}
            self.maps[key] = table
            shown = next((text for text, stored in table.items() if stored == value), "")
            var = tk.StringVar(value=shown)
            widget = ttk.Combobox(
                self.frame, textvariable=var, values=list(table), state="readonly", width=24
            )
        widget.grid(row=self.row, column=1, sticky="ew" if type(value) is not bool else "w", pady=3)
        if note:
            ttk.Label(self.frame, text=note).grid(row=self.row, column=2, sticky="w", padx=(8, 0))
        self.vars[key] = var
        self.row += 1
        return var

    def get(self):
        out = {}
        for key, var in self.vars.items():
            value = var.get()
            if key in self.maps:
                if value not in self.maps[key]:
                    raise ValueError("Choose a value in every list.")
                value = self.maps[key][value]
            elif key in self.numbers:
                try:
                    value = int(value)
                except ValueError:
                    raise ValueError("Use whole numbers for numeric settings.") from None
            out[key] = value
        return out

    def watch(self, fn):
        for var in self.vars.values():
            var.trace_add("write", lambda *_: fn())


def buttons_row(parent, *items):
    row = ttk.Frame(parent)
    for text, command in items:
        ttk.Button(row, text=text, command=command).pack(side="left", padx=(0, 6))
    return row


def footer(parent, win, text, command):
    row = ttk.Frame(parent)
    row.pack(side="bottom", fill="x", pady=(12, 0))
    ttk.Button(row, text="Cancel", command=win.destroy).pack(side="right")
    ttk.Button(row, text=text, style="Primary.TButton", command=command).pack(side="right", padx=8)
    return row


def new_errors(before, after):
    """Validation errors that an edit adds."""
    known = {(p, msg) for level, p, msg in model.validate(before) if level == "Error"}
    return [
        f"{p} {msg}".strip()
        for level, p, msg in model.validate(after)
        if level == "Error" and (p, msg) not in known
    ]


# ---- GPIO page ---------------------------------------------------------------------------------------

SAMPLES = ("Short click", "Double click", "Triple click", "Long press", "Very long press")


def sample_trace(b, name):
    """(length, [(time, pressed)]) of one example gesture, in raw input times."""
    base, gap = 100, b["debounce"]
    short = min(100, max(1, b["long"] // 4)) + gap
    if name in SAMPLES[:3]:
        pause = max(1, min(150, b["window"] // 3)) + gap
        edges, t = [], base
        for _ in range(SAMPLES.index(name) + 1):
            edges += [(t, 1), (t + short, 0)]
            t += short + pause
        return t + b["window"] + 200, edges
    hold = b["long"] + min(600, max(1, (b["very"] - b["long"]) // 2)) if name == "Long press" else b["very"] + 500
    return base + hold + b["window"] + 300, [(base, 1), (base + hold, 0)]


class ButtonDialog:
    """Behaviour of one input: contact type, timing, callbacks and an example timeline."""

    def __init__(self, ui, pin):
        self.ui, self.pin = ui, pin
        self.c = c = ui.data["pins"][pin]
        self.touch = c["mode"] == "Touch"
        default = dict(logic.BUTTON, active="HIGH" if c["pull"] == "Down" else "LOW")
        b = logic.full(c.get("button", {}), default)
        self.win = win = window(ui, "Button behaviour", (720, 720))
        body = ttk.Frame(win, padding=14)
        body.pack(fill="both", expand=True)
        ttk.Label(body, text=c["label"] or pin, font=("Segoe UI", 12, "bold")).pack(anchor="w")
        row = footer(body, win, "Apply", self.accept)
        if "button" in c:
            ttk.Button(row, text="Use as plain input", command=self.remove).pack(side="left")
        columns = ttk.Frame(body)
        columns.pack(fill="x", pady=(8, 0))
        self.form = Form(columns)
        self.form.frame.pack(side="left", anchor="n")
        self.form.add("mode", "Behaviour", b["mode"], logic.BEHAVIOURS)
        if self.touch:
            t = logic.full(c.get("touch", {}), self.touch_default())
            self.form.add("press", "Press above", t["press"], note="counts from idle")
            self.form.add("release", "Release below", t["release"], note="counts from idle")
            self.form.add("direction", "Touch makes value", t["direction"], ("Falling", "Rising"))
        else:
            self.form.add("active", "Pressed level", b["active"], ("LOW", "HIGH"))
        self.form.add("debounce", "Debounce", b["debounce"], note="ms")
        self.form.add("window", "Click window", b["window"], note="ms")
        self.form.add("long", "Long press", b["long"], note="ms")
        self.form.add("very", "Very long press", b["very"], note="ms")
        self.form.add("repeat", "Repeat every", b["repeat"], note="ms")
        side = ttk.LabelFrame(columns, text="Call user_event for", padding=8)
        side.pack(side="left", anchor="n", padx=(24, 0), fill="y")
        self.events = {}
        for e in logic.EVENTS:
            var = tk.BooleanVar(value=e in b["events"])
            box = ttk.Checkbutton(side, text=e, variable=var, command=self.redraw)
            box.pack(anchor="w")
            self.events[e] = (var, box)
        line = ttk.Frame(body)
        line.pack(fill="x", pady=(12, 4))
        ttk.Label(line, text="Example").pack(side="left")
        self.sample = ttk.Combobox(line, state="readonly", values=SAMPLES, width=18)
        self.sample.set(SAMPLES[0])
        self.sample.pack(side="left", padx=8)
        self.sample.bind("<<ComboboxSelected>>", lambda event: self.redraw())
        self.canvas = tk.Canvas(
            body, height=150, highlightthickness=1, background=ui.app.palette["field"]
        )
        self.canvas.configure(highlightbackground=ui.app.palette["border"])
        self.canvas.pack(fill="x")
        self.canvas.bind("<Configure>", lambda event: self.redraw())
        self.note = ttk.Label(body, wraplength=680, justify="left")
        self.note.pack(anchor="w", pady=(8, 0))
        self.form.watch(self.redraw)
        self.redraw()

    def touch_default(self):
        if self.ui.board.model == "ESP32-WROOM-32":
            return logic.TOUCH
        return dict(press=4000, release=2000, direction="Rising")

    def draft(self):
        values = self.form.get()
        d = deepcopy(self.ui.data)
        c = d["pins"][self.pin]
        if self.touch:
            c["touch"] = {k: values.pop(k) for k in ("press", "release", "direction")}
            values["active"] = "HIGH"
        usable = logic.available(values)
        events = [e for e in usable if self.events[e][0].get()]
        c["button"] = {**c.get("button", {}), **values, "events": events}
        return d

    def redraw(self):
        try:
            d = self.draft()
        except ValueError as exc:
            self.canvas.delete("all")
            return self.note.configure(text=str(exc))
        b = d["pins"][self.pin]["button"]
        for e, (_, box) in self.events.items():
            box.state(["!disabled" if e in logic.available(b) else "disabled"])
        issues = new_errors(self.ui.data, d)
        d = {**d, "pins": {self.pin: dict(d["pins"][self.pin], mode="Input")}}
        text = [logic.button_text(self.pin, self.c, b)]
        if issues:
            self.canvas.delete("all")
            return self.note.configure(text="\n".join(text + issues))
        if {"Long", "Very long"} <= set(b["events"]):
            text.append("Long press is reported on release, because Very long press may still follow.")
        if self.touch:
            text.append("Read this electrode under Live test and set thresholds between idle and touched values.")
        self.draw(d, b)
        self.note.configure(text="\n".join(text))

    def draw(self, d, b):
        # Rules are left out, so the example shows only the callbacks selected here.
        d = {k: v for k, v in d.items() if k not in ("rules", "variables")}
        length, edges = sample_trace(b, self.sample.get())
        key = d["pins"][self.pin]["id"]
        engine = mcu_sim.run(d, [(t, key, on) for t, on in edges], min(length, 700000))
        w, pal = max(300, self.canvas.winfo_width()), self.ui.app.palette
        x = lambda t: 20 + (w - 60) * t / length
        self.canvas.delete("all")
        points, level = [x(0), 110], 0
        for t, on in edges + [(length, 0)]:
            points += [x(t), 110 - 30 * level, x(t), 110 - 30 * on]
            level = on
        self.canvas.create_line(*points, fill=pal["muted"], width=2)
        self.canvas.create_text(20, 130, text="0 ms", anchor="w", fill=pal["muted"])
        self.canvas.create_text(w - 20, 130, text=f"{length} ms", anchor="e", fill=pal["muted"])
        ends = [0, 0, 0]
        for t, kind, *entry in engine.log:
            if kind != "event":
                continue
            left = x(t) + 4
            # The top row is kept for gestures, so raw edges and repeats never hide them.
            rows = (1, 2) if entry[1] in ("Press", "Release", "Repeat") else (0,)
            row = next((i for i in rows if ends[i] < left), None)
            self.canvas.create_line(x(t), 20, x(t), 112, fill=pal["accent"])
            if row is not None:
                item = self.canvas.create_text(
                    left, 14 + 18 * row, text=f"{entry[1]} {t}", anchor="w", fill=pal["text"]
                )
                ends[row] = self.canvas.bbox(item)[2] + 4

    def accept(self):
        try:
            d = self.draft()
        except ValueError as exc:
            return self.ui.error(exc)
        issues = new_errors(self.ui.data, d)
        if issues:
            return self.ui.error("\n".join(issues))
        self.ui.commit(d)
        self.win.destroy()

    def remove(self):
        d = deepcopy(self.ui.data)
        names = logic.where_used(d, self.c["id"])
        if names and not self.ui.ask(
            "Remove button behaviour", "These rules use this input: " + ", ".join(names) + ". Continue?"
        ):
            return
        d["pins"][self.pin].pop("button")
        d["pins"][self.pin].pop("touch", None)
        self.ui.commit(d)
        self.win.destroy()


class PwmDialog:
    """Requested against achievable PWM timing of one pin. Offline only."""

    def __init__(self, ui, pin):
        self.ui, self.pin = ui, pin
        self.c = c = ui.data["pins"][pin]
        own = mcu_pwm.settings(c) or dict(
            mcu_pwm.DEFAULT, permille=(c["duty"] * 2000 + 255) // 510
        )
        self.win = win = window(ui, "PWM timing", (700, 700))
        body = ttk.Frame(win, padding=14)
        body.pack(fill="both", expand=True)
        ttk.Label(body, text=c["label"] or pin, font=("Segoe UI", 12, "bold")).pack(anchor="w")
        row = footer(body, win, "Apply", self.accept)
        if "pwm" in c:
            ttk.Button(row, text="Use shared settings", command=self.remove).pack(side="left")
        self.form = f = Form(body)
        f.frame.pack(anchor="w", pady=(8, 0))
        preset = f.add("preset", "Preset", "Custom", ["Custom", *mcu_pwm.PRESETS])
        f.add("hz", "Frequency", own["hz"], note="Hz")
        f.add("bits", "Resolution", own["bits"], {"Highest possible": 0, **{f"{n} bits": n for n in range(1, 16)}})
        f.add("unit", "Set duty as", own["unit"], {"Percent": "percent", "Pulse width": "us"})
        self.percent = f.add("value", "Start value", self.shown(own, "value"), note="% or us")
        f.add("low", "Lowest value", self.shown(own, "low"), note="% or us")
        f.add("high", "Highest value", self.shown(own, "high"), note="% or us")
        self.group = tk.BooleanVar()
        self.group_box = ttk.Checkbutton(body, variable=self.group, command=self.redraw)
        self.canvas = tk.Canvas(body, height=130, highlightthickness=1, background=ui.app.palette["field"])
        self.canvas.configure(highlightbackground=ui.app.palette["border"])
        self.canvas.pack(fill="x", pady=(10, 0))
        self.canvas.bind("<Configure>", lambda event: self.redraw())
        self.note = ttk.Label(body, wraplength=660, justify="left")
        self.note.pack(anchor="w", pady=(8, 0))
        self.loading = False
        preset.trace_add("write", lambda *_: self.load_preset())
        f.watch(self.redraw)
        self.redraw()

    @staticmethod
    def shown(c, key):
        if key == "value":
            key = "pulse" if c["unit"] == "us" else "permille"
        return str(c[key]) if c["unit"] == "us" else f"{c[key]/10:g}"

    def load_preset(self):
        name = self.form.vars["preset"].get()
        if name not in mcu_pwm.PRESETS:
            return
        c = {**mcu_pwm.DEFAULT, **mcu_pwm.PRESETS[name]}
        self.loading = True
        for key in ("hz", "bits", "unit"):
            table = self.form.maps.get(key)
            self.form.vars[key].set(
                next(t for t, v in table.items() if v == c[key]) if table else str(c[key])
            )
        for key in ("value", "low", "high"):
            self.form.vars[key].set(self.shown(c, key))
        self.loading = False
        self.redraw()

    def draft(self):
        v = self.form.get()
        try:
            scale = 1 if v["unit"] == "us" else 10
            value, low, high = (round(float(v[k].replace(",", ".")) * scale) for k in ("value", "low", "high"))
        except (ValueError, OverflowError):
            raise ValueError("Use numbers for the start value and its limits.") from None
        values = {k: v[k] for k in ("hz", "bits", "unit")}
        values.update({"pulse" if v["unit"] == "us" else "permille": value, "low": low, "high": high})
        group = mcu_pwm.shared(self.ui.data, self.pin) if self.group.get() else ()
        return mcu_pwm.apply(self.ui.data, self.pin, values, group)

    def redraw(self):
        if self.loading:
            return
        others = mcu_pwm.shared(self.ui.data, self.pin)
        if others:
            pins = self.ui.data["pins"]
            names = ", ".join(pins[q]["label"] or q for q in others)
            self.group_box.configure(text=f"Also change {names} on the same timer")
            self.group_box.pack(anchor="w", before=self.canvas)
        self.canvas.delete("all")
        try:
            d = self.draft()
            lines = mcu_pwm.describe(d, self.pin)
            plan = mcu_pwm.plan(d, self.pin)
        except ValueError as exc:
            return self.note.configure(text=str(exc))
        issues = new_errors(self.ui.data, d)
        self.note.configure(text="\n".join(lines + issues))
        self.draw(plan)

    def draw(self, plan):
        w, pal = max(300, self.canvas.winfo_width()), self.ui.app.palette
        share, span = plan.count / plan.full, (w - 60) / 2
        high, low = (30, 85) if not self.c["invert"] else (85, 30)
        points = []
        for i in range(2):
            left = 30 + i * span
            middle = left + share * span
            if share:
                points += [left, high, middle, high]
            if share < 1:
                points += [middle, low, left + span, low]
        self.canvas.create_line(*points, fill=pal["accent"], width=2)
        for i in range(3):
            text = f"{i*plan.period_us:.6g} us"
            self.canvas.create_text(30 + i * span, 108, text=text, fill=pal["muted"], anchor="n" if i == 1 else "nw" if not i else "ne")
        self.canvas.create_text(8, 30, text="H", fill=pal["muted"], anchor="w")
        self.canvas.create_text(8, 85, text="L", fill=pal["muted"], anchor="w")
        self.canvas.create_text(30, 12, text="Calculated, not measured", fill=pal["muted"], anchor="w")

    def accept(self):
        try:
            d = self.draft()
        except ValueError as exc:
            return self.ui.error(exc)
        issues = new_errors(self.ui.data, d)
        if issues:
            return self.ui.error("\n".join(issues))
        self.ui.commit(d)
        self.win.destroy()

    def remove(self):
        d = deepcopy(self.ui.data)
        d["pins"][self.pin].pop("pwm")
        issues = new_errors(self.ui.data, d)
        if issues:
            return self.ui.error("\n".join(issues))
        self.ui.commit(d)
        self.win.destroy()


# ---- rules -------------------------------------------------------------------------------------------


def names(d, *kinds):
    """Shown text to ID of everything a rule can refer to.

    kinds: button, adc, output, pwm, number (variables), rule
    """
    out = {}

    def put(text, value):
        while text in out:
            text += " "
        out[text] = value

    for p, c in d["pins"].items():
        text = f"{c['label']} ({p})" if c["label"] else p
        wanted = (
            ("button" in kinds and "button" in c)
            or ("adc" in kinds and c["mode"] == "ADC")
            or ("output" in kinds and c["mode"] in ("Output", "Open drain"))
            or ("pwm" in kinds and c["mode"] == "PWM")
        )
        if wanted:
            put(text, c["id"])
    if "number" in kinds:
        for v in d.get("variables", []):
            put(v["name"], v["id"])
    if "rule" in kinds:
        for r in d.get("rules", []):
            put(f"rule {r['name']}", r["id"])
    return out


def first(table):
    return next(iter(table.values()), "")


class StepDialog:
    """Edit one step. result is None unless accepted."""

    def __init__(self, owner, d, step):
        self.d, self.result = d, None
        ui = owner.ui
        self.ui = ui
        self.step = s = logic.full(step, logic.STEP[step["do"]])
        self.win = win = window(ui, step["do"], (470, 330))
        win.transient(owner.win)
        body = ttk.Frame(win, padding=14)
        body.pack(fill="both", expand=True)
        footer(body, win, "OK", self.accept)
        self.form = f = Form(body)
        f.frame.pack(fill="x")
        do = s["do"]
        if do in ("Output", "Pulse"):
            f.add("target", "Output", s["target"], names(d, "output"))
        if do == "Output":
            f.add("value", "Set to", s["value"], ("On", "Off", "Toggle"))
        if do == "PWM":
            f.add("target", "PWM output", s["target"], names(d, "pwm"))
            shown = f"{s['value']/10:g}" if s["unit"] == "percent" else str(s["value"])
            f.add("value", "Value", shown)
            f.add("unit", "Unit", s["unit"], {"Percent": "percent", "Microseconds": "us"})
            f.add("ms", "Ramp time", s["ms"], note="ms, 0 is immediate")
        if do in ("Pulse", "Wait"):
            f.add("ms", "Duration", s["ms"], note="ms")
        if do == "Variable":
            f.add("target", "Variable", s["target"], names(d, "number"))
            f.add("op", "Operation", s["op"], ("Set", "Add"))
            f.add("value", "Value", s["value"], note="a State counts from 0")
        if do == "Callback":
            f.add("name", "Name", s["name"], note="letters, digits, _")
        if do == "Cancel":
            f.add("target", "Cancel", s["target"], names(d, "rule"))
        if do == "Repeat":
            f.add("count", "Runs in total", s["count"], note="0 until cancelled")
        win.grab_set()

    def accept(self):
        try:
            v = self.form.get()
            if self.step["do"] == "PWM":
                try:
                    number = float(v["value"].replace(",", "."))
                    v["value"] = round(number * (10 if v["unit"] == "percent" else 1))
                except (ValueError, OverflowError):
                    raise ValueError("Use a number for the value.") from None
            if self.step["do"] == "Callback":
                # Callbacks with one name are one function, so they share an ID.
                v["id"] = callback_id(self.d, v["name"], self.step["id"])
        except ValueError as exc:
            return self.ui.error(exc)
        self.result = {**self.step, **v}
        self.win.destroy()


def callback_id(d, name, current):
    for r in d.get("rules", []):
        for branch in logic.BRANCHES:
            for s in r.get(branch, []):
                if s.get("do") == "Callback" and s.get("name", "").upper() == name.upper():
                    return s["id"]
    return current or mcu_project.fresh("action")


class CompareDialog:
    """Edit one comparison of a condition."""

    def __init__(self, owner, d, leaf=None):
        self.d, self.result, self.ui = d, None, owner.ui
        self.table = names(d, "button", "output", "adc", "number", "rule")
        leaf = leaf or dict(left=first(self.table), op="", right=1)
        self.win = win = window(owner.ui, "Condition", (470, 250))
        win.transient(owner.win)
        body = ttk.Frame(win, padding=14)
        body.pack(fill="both", expand=True)
        footer(body, win, "OK", self.accept)
        self.slot = ttk.Frame(body)
        self.slot.pack(fill="x")
        self.build(leaf)
        win.grab_set()

    def numeric(self, value):
        kind, key = mcu_project.ids(self.d).get(value, ("", ""))
        return kind == "variable" or (kind == "signal" and self.d["pins"][key]["mode"] == "ADC")

    def build(self, leaf):
        for w in self.slot.winfo_children():
            w.destroy()
        self.form = f = Form(self.slot)
        f.frame.pack(fill="x")
        left = f.add("left", "Compare", leaf["left"], self.table)
        if self.numeric(leaf["left"]):
            op = leaf["op"] if leaf["op"] in logic.COMPARE else "=="
            f.add("op", "Is", op, logic.COMPARE)
            f.add("right", "Value", leaf["right"], note="a State counts from 0")
        else:
            f.add("right", "Is", leaf["right"], {"On / pressed / running": 1, "Off / released / stopped": 0})
        left.trace_add(
            "write", lambda *_: self.build(dict(left=self.table[left.get()], op="", right=1))
        )

    def accept(self):
        try:
            self.result = {"op": "is", **self.form.get()}
        except ValueError as exc:
            return self.ui.error(exc)
        self.win.destroy()


class ConditionEditor:
    """Tree of All, Any and Not groups. Works with the mouse and the keyboard."""

    def __init__(self, owner, parent, d, condition):
        self.owner, self.d, self.win, self.ui = owner, d, owner.win, owner.ui
        self.value = deepcopy(condition)
        self.frame = ttk.Frame(parent)
        self.view = ttk.Treeview(self.frame, show="tree", height=4, selectmode="browse")
        self.view.pack(fill="both", expand=True)
        self.view.bind("<Double-1>", lambda event: self.edit())
        buttons_row(
            self.frame,
            ("Compare...", self.compare),
            ("All of", lambda: self.insert({"all": []})),
            ("Any of", lambda: self.insert({"any": []})),
            ("Not", self.negate),
            ("Edit...", self.edit),
            ("Remove", self.remove),
        ).pack(anchor="w", pady=(6, 0))
        self.refresh()

    def refresh(self, select=None):
        self.view.delete(*self.view.get_children())
        self.nodes = {}

        def show(node, parent, holder, key):
            if "all" in node or "any" in node:
                text = "All of" if "all" in node else "Any of"
            else:
                text = "Not" if "not" in node else logic.condition_text(self.d, node)
            item = self.view.insert(parent, "end", text=text, open=True)
            self.nodes[item] = (node, holder, key)
            if node is select:
                self.view.selection_set(item)
            for name in ("all", "any"):
                for i, child in enumerate(node.get(name, [])):
                    show(child, item, node[name], i)
            if "not" in node:
                show(node["not"], item, node, "not")

        if self.value is None:
            self.view.insert("", "end", text="Always")
        else:
            show(self.value, "", None, None)

    def current(self):
        items = self.view.selection()
        return self.nodes.get(items[0]) if items else None

    def replace(self, holder, key, node):
        if holder is None:
            self.value = node
        else:
            holder[key] = node

    def insert(self, node):
        """Add to the selected group, or join the selected item with the new one."""
        if self.value is None:
            self.value = node
            return self.refresh(node)
        old, holder, key = self.current() or (self.value, None, None)
        members = old.get("all", old.get("any"))
        if members is not None:
            members.append(node)
        elif node.get("all") == [] or node.get("any") == []:
            next(iter(node.values())).append(old)
            self.replace(holder, key, node)
        else:
            self.replace(holder, key, {"all": [old, node]})
        self.refresh(node)

    def compare(self):
        result = self.ask(None)
        if result:
            self.insert(result)

    def ask(self, leaf):
        if not names(self.d, "button", "output", "adc", "number", "rule"):
            return self.ui.error("Add a button, an ADC input, an output or a variable first.")
        dialog = CompareDialog(self, self.d, leaf)
        self.win.wait_window(dialog.win)
        return dialog.result

    def edit(self):
        found = self.current()
        if found and "left" in found[0]:
            result = self.ask(found[0])
            if result:
                self.replace(found[1], found[2], result)
                self.refresh(result)

    def negate(self):
        found = self.current() or ((self.value, None, None) if self.value else None)
        if found:
            node, holder, key = found
            new = node["not"] if "not" in node else {"not": node}
            self.replace(holder, key, new)
            self.refresh(new)

    def remove(self):
        found = self.current()
        if found:
            _, holder, key = found
            while key == "not":
                # Removing the content of Not removes the Not itself.
                _, holder, key = next(n for n in self.nodes.values() if n[0] is holder)
            if holder is None:
                self.value = None
            else:
                del holder[key]
            self.refresh()


BRANCH_NAMES = {"Then": "then", "Otherwise": "else", "If unavailable": "unavailable"}


class RuleDialog:
    """Edit one rule. The project changes only on Apply, as one undo step."""

    def __init__(self, ui, rule, index=None):
        self.ui, self.index = ui, index
        self.d = ui.data
        self.rule = r = {**logic.fresh_rule(self.d), **deepcopy(rule)}
        self.win = win = window(ui, "Rule", (780, 800))
        body = ttk.Frame(win, padding=14)
        body.pack(fill="both", expand=True)
        footer(body, win, "Apply", self.accept)
        self.text = ttk.Label(body, wraplength=740, justify="left")
        self.text.pack(side="bottom", anchor="w", pady=(8, 0))
        top = ttk.Frame(body)
        top.pack(fill="x")
        self.form = f = Form(top)
        f.frame.pack(side="left", anchor="n")
        f.add("name", "Name", r["name"])
        f.add("enabled", "Enabled", r["enabled"])
        f.add("priority", "Priority", r["priority"], note="0-100, higher first")
        f.add(
            "policy",
            "If still running",
            r["policy"],
            {"Ignore the new event": "Ignore", "Start again": "Restart", "Run once more after": "Queue"},
        )
        when = ttk.LabelFrame(top, text="When", padding=8)
        when.pack(side="left", anchor="n", padx=(20, 0), fill="both", expand=True)
        self.kind = ttk.Combobox(when, state="readonly", values=logic.TRIGGERS)
        self.kind.set(r["trigger"]["type"])
        self.kind.pack(fill="x")
        self.kind.bind("<<ComboboxSelected>>", lambda event: self.trigger_form({}))
        self.slot = ttk.Frame(when)
        self.slot.pack(fill="x")
        self.trigger_form(r["trigger"])
        box = ttk.LabelFrame(body, text="If", padding=8)
        box.pack(fill="x", pady=(10, 0))
        self.condition = ConditionEditor(self, box, self.d, r["when"])
        self.condition.frame.pack(fill="x")
        actions = ttk.LabelFrame(body, text="Actions", padding=8)
        actions.pack(fill="both", expand=True, pady=(10, 0))
        line = ttk.Frame(actions)
        line.pack(fill="x")
        self.branch = ttk.Combobox(line, state="readonly", values=list(BRANCH_NAMES), width=16)
        self.branch.set("Then")
        self.branch.pack(side="left")
        self.branch.bind("<<ComboboxSelected>>", lambda event: self.show_steps())
        self.new_step = ttk.Combobox(line, state="readonly", values=logic.STEPS, width=12)
        self.new_step.set(logic.STEPS[0])
        self.new_step.pack(side="left", padx=(16, 6))
        ttk.Button(line, text="Add...", command=self.add_step).pack(side="left")
        foot = buttons_row(
            actions,
            ("Edit...", self.edit_step),
            ("Up", lambda: self.shift(-1)),
            ("Down", lambda: self.shift(1)),
            ("Remove", self.remove_step),
        )
        foot.pack(side="bottom", anchor="w", pady=(6, 0))
        pal = ui.app.palette
        self.steps = tk.Listbox(
            actions,
            height=6,
            exportselection=False,
            background=pal["field"],
            foreground=pal["text"],
            relief="flat",
            highlightthickness=1,
            highlightbackground=pal["border"],
        )
        self.steps.pack(fill="both", expand=True, pady=(6, 0))
        self.steps.bind("<Double-1>", lambda event: self.edit_step())
        self.show_steps()

    def trigger_form(self, t):
        for w in self.slot.winfo_children():
            w.destroy()
        kind = self.kind.get()
        t = logic.full(t, logic.TRIGGER[kind])
        self.trigger = f = Form(self.slot)
        f.frame.pack(fill="x", pady=(6, 0))
        if kind == "Button":
            table = names(self.d, "button")
            f.add("source", "Input", t["source"] or first(table), table)
            f.add("event", "Event", t["event"], logic.EVENTS)
        if kind == "Threshold":
            table = names(self.d, "adc", "number")
            f.add("source", "Value of", t["source"] or first(table), table)
            f.add("op", "Becomes", t["op"], logic.OPS)
            f.add("level", "Level", t["level"])
            f.add("hysteresis", "Hysteresis", t["hysteresis"], note="to arm again")
            f.add("dwell", "For at least", t["dwell"], note="ms")
            f.add("first", "First value may trigger", t["first"])
        if kind == "Timer":
            f.add("ms", "Every", t["ms"], note="ms")
        if kind == "Variable":
            table = names(self.d, "number")
            f.add("source", "Change of", t["source"] or first(table), table)
        if kind == "Start":
            ttk.Label(self.slot, text="Once, when the program starts.").pack(anchor="w", pady=6)

    def items(self):
        return self.rule[BRANCH_NAMES[self.branch.get()]]

    def show_steps(self, select=None):
        self.steps.delete(0, "end")
        for i, s in enumerate(self.items(), 1):
            self.steps.insert("end", f"{i}.  {logic.step_text(self.d, s)}")
        if select is not None and self.items():
            self.steps.selection_set(max(0, min(select, len(self.items()) - 1)))
        self.text.configure(text=self.summary())

    def summary(self):
        try:
            return logic.rule_text(self.d, self.collect())
        except ValueError as exc:
            return str(exc)

    def selected(self):
        found = self.steps.curselection()
        return found[0] if found else None

    def add_step(self):
        do = self.new_step.get()
        step = dict(do=do)
        if do == "Check":
            step["when"] = None
        sources = dict(Output="output", Pulse="output", PWM="pwm", Variable="number", Cancel="rule")
        if do in sources:
            table = names(self.d, sources[do])
            if not table:
                return self.ui.error(f"There is nothing to choose for {do} yet. Configure it first.")
            step["target"] = first(table)
        result = self.ask(step)
        if result:
            at = self.selected()
            at = len(self.items()) if at is None else at + 1
            self.items().insert(at, result)
            self.show_steps(at)

    def ask(self, step):
        if step["do"] == "Check":
            dialog = CheckDialog(self, self.d, step)
        else:
            dialog = StepDialog(self, self.d, step)
        self.win.wait_window(dialog.win)
        return dialog.result

    def edit_step(self):
        at = self.selected()
        if at is not None:
            result = self.ask(self.items()[at])
            if result:
                self.items()[at] = result
                self.show_steps(at)

    def remove_step(self):
        at = self.selected()
        if at is not None:
            del self.items()[at]
            self.show_steps(at)

    def shift(self, by):
        at, items = self.selected(), self.items()
        if at is not None and 0 <= at + by < len(items):
            items[at], items[at + by] = items[at + by], items[at]
            self.show_steps(at + by)

    def collect(self):
        trigger = {"type": self.kind.get(), **self.trigger.get()}
        return {**self.rule, **self.form.get(), "trigger": trigger, "when": self.condition.value}

    def accept(self):
        try:
            r = self.collect()
            r["name"] = r["name"].strip()
            d = deepcopy(self.ui.data)
            items = d.setdefault("rules", [])
            at = next((i for i, x in enumerate(items) if x["id"] == r["id"]), None)
            if at is None:
                items.append(r)
            else:
                items[at] = r
            logic.check(d)
        except ValueError as exc:
            return self.ui.error(exc)
        issues = new_errors(self.ui.data, d)
        if issues:
            return self.ui.error(
                "\n".join(issues) + "\n\nCorrect this, or clear Enabled to keep the rule as a draft."
            )
        self.ui.commit(d)
        self.win.destroy()


class CheckDialog:
    """Edit the condition of a Check step."""

    def __init__(self, owner, d, step):
        self.ui, self.step, self.result = owner.ui, step, None
        self.win = win = window(owner.ui, "Continue only if", (620, 330))
        win.transient(owner.win)
        body = ttk.Frame(win, padding=14)
        body.pack(fill="both", expand=True)
        footer(body, win, "OK", self.accept)
        self.condition = ConditionEditor(self, body, d, step["when"])
        self.condition.frame.pack(fill="both", expand=True)
        win.grab_set()

    def accept(self):
        if self.condition.value is None:
            return self.ui.error("Add a comparison.")
        self.result = dict(self.step, when=self.condition.value)
        self.win.destroy()


class VariableDialog:
    def __init__(self, ui, variable):
        self.ui = ui
        self.variable = v = logic.full(variable, logic.VARIABLE)
        self.win = win = window(ui, "Variable", (520, 440))
        body = ttk.Frame(win, padding=14)
        body.pack(fill="both", expand=True)
        footer(body, win, "Apply", self.accept)
        self.form = f = Form(body)
        f.frame.pack(fill="x")
        f.add("name", "Name", v["name"])
        f.add("type", "Type", v["type"], logic.TYPES)
        f.add("low", "Lowest", v["low"], note="whole numbers")
        f.add("high", "Highest", v["high"], note="whole numbers")
        f.add("unit", "Unit", v["unit"])
        f.add("choices", "States", ", ".join(v.get("choices", [])), note="separated by commas")
        f.add("initial", "Start value", v["initial"], note="a State counts from 0")
        f.add("known", "Known at start", v["known"])
        f.add("age", "Expires after", v["age"], note="ms, 0 never")
        ttk.Label(
            body,
            text="Code in user.h sets it with bench_set. An expired or unknown value makes conditions unavailable.",
            wraplength=480,
        ).pack(anchor="w", pady=(10, 0))

    def accept(self):
        try:
            v = {**self.variable, **self.form.get()}
        except ValueError as exc:
            return self.ui.error(exc)
        v["choices"] = [x.strip() for x in v["choices"].split(",") if x.strip()]
        d = deepcopy(self.ui.data)
        items = d.setdefault("variables", [])
        at = next((i for i, x in enumerate(items) if x["id"] == v["id"]), None)
        if at is None:
            items.append(v)
        else:
            items[at] = v
        issues = new_errors(self.ui.data, d)
        if issues:
            return self.ui.error("\n".join(issues))
        self.ui.commit(d)
        self.win.destroy()


class LogicWindow:
    """Rules, variables and the offline preview of one project."""

    def __init__(self, ui):
        self.ui = ui
        self.job = None
        self.win = win = window(ui, "Rules and variables", (1060, 680))
        win.protocol("WM_DELETE_WINDOW", self.close)
        win.bind("<Escape>", lambda event: self.close())
        tabs = self.tabs = ttk.Notebook(win)
        tabs.pack(fill="both", expand=True, padx=12, pady=12)
        self.make_rules()
        self.make_variables()
        self.make_preview()
        self.refresh()

    def make_rules(self):
        page = ttk.Frame(self.tabs, padding=10)
        self.tabs.add(page, text="Rules")
        line = ttk.Frame(page)
        line.pack(fill="x", pady=(0, 8))
        ttk.Label(line, text="Search").pack(side="left")
        self.query = tk.StringVar()
        ttk.Entry(line, textvariable=self.query).pack(side="left", fill="x", expand=True, padx=8)
        self.query.trace_add("write", lambda *_: self.refresh())
        self.memory = ttk.Label(line)
        self.memory.pack(side="right")
        self.rules = tree(
            page,
            {
                "on": ("On", 50),
                "name": ("Name", 150),
                "priority": ("Priority", 70),
                "text": ("Rule", 540),
                "status": ("Check", 200),
            },
            12,
        )
        foot = buttons_row(
            page,
            ("Add...", self.add_rule),
            ("Edit...", self.edit_rule),
            ("Enable / disable", self.toggle_rule),
            ("Duplicate", self.copy_rule),
            ("Up", lambda: self.shift(-1)),
            ("Down", lambda: self.shift(1)),
            ("Delete", lambda: self.delete("rules", self.rules)),
        )
        foot.pack(side="bottom", anchor="w", pady=(8, 0))
        self.detail = ttk.Label(page, wraplength=1000, justify="left")
        self.detail.pack(side="bottom", anchor="w", pady=(8, 0))
        self.rules.panel.pack(fill="both", expand=True)
        self.rules.bind("<<TreeviewSelect>>", lambda event: self.show_detail())
        self.rules.bind("<Double-1>", lambda event: self.edit_rule())

    def make_variables(self):
        page = ttk.Frame(self.tabs, padding=10)
        self.tabs.add(page, text="Variables")
        self.variables = tree(
            page,
            {
                "name": ("Name", 180),
                "type": ("Type", 120),
                "range": ("Range", 180),
                "start": ("Start", 120),
                "used": ("Used by", 340),
            },
            12,
        )
        buttons_row(
            page,
            ("Add...", lambda: VariableDialog(self.ui, logic.fresh_variable(self.ui.data))),
            ("Edit...", self.edit_variable),
            ("Delete", lambda: self.delete("variables", self.variables)),
        ).pack(side="bottom", anchor="w", pady=(8, 0))
        self.variables.panel.pack(fill="both", expand=True)
        self.variables.bind("<Double-1>", lambda event: self.edit_variable())

    def make_preview(self):
        page = ttk.Frame(self.tabs, padding=10)
        self.tabs.add(page, text="Offline preview")
        ttk.Label(
            page, text="Runs the enabled rules on this PC. No serial port or board is used.\n" + mcu_sim.HELP
        ).pack(anchor="w")
        line = ttk.Frame(page)
        line.pack(fill="x", pady=8)
        ttk.Label(line, text="Simulated time").pack(side="left")
        self.length = tk.StringVar(value="5000")
        ttk.Entry(line, textvariable=self.length, width=9).pack(side="left", padx=6)
        ttk.Label(line, text="ms").pack(side="left")
        self.run_button = ttk.Button(line, text="Run preview", command=self.run_preview)
        self.run_button.pack(side="left", padx=12)
        ttk.Button(line, text="Stop", command=self.stop_preview).pack(side="left")
        self.progress = ttk.Label(line)
        self.progress.pack(side="left", padx=12)
        panes = ttk.Frame(page)
        panes.pack(fill="both", expand=True)
        panes.columnconfigure(0, weight=1, uniform="half")
        panes.columnconfigure(1, weight=1, uniform="half")
        panes.rowconfigure(0, weight=1)
        self.script = text_box(self.ui, panes, height=10, width=20)
        self.script.configure(state="normal", insertbackground=self.ui.app.palette["text"])
        self.script.grid(row=0, column=0, sticky="nsew", padx=(0, 8))
        self.output = text_box(self.ui, panes, height=10, width=20)
        self.output.grid(row=0, column=1, sticky="nsew")
        d = self.ui.data
        for p, c, _ in logic.buttons(d)[:1]:
            if c["mode"] == "Input":
                name = c["label"] or p
                self.script.insert("end", f"100 {name} press\n250 {name} release\n")

    # ---- lists

    def refresh(self):
        if not self.win.winfo_exists():
            return
        d = self.ui.data
        problems = {}
        for level, _, msg in model.validate(d):
            for r in d.get("rules", []):
                if msg.startswith((f"Rule {r['name']} ", "Rules ")) and f" {r['name']} " in msg + " ":
                    if problems.get(r["id"], ("", ""))[0] != "Error":
                        problems[r["id"]] = (level, msg)
        chosen = self.rules.selection()
        self.rules.delete(*self.rules.get_children())
        words = self.query.get().lower().split()
        for r in d.get("rules", []):
            text = logic.rule_text(d, r)
            if not all(w in f"{r['name']} {text}".lower() for w in words):
                continue
            level, msg = problems.get(r["id"], ("", ""))
            on = "Yes" if r.get("enabled") else "No"
            status = f"{level}: {msg}" if msg else "OK"
            values = (on, r["name"], r.get("priority", 50), text, status)
            self.rules.insert("", "end", iid=r["id"], values=values)
        self.restore(self.rules, chosen)
        chosen = self.variables.selection()
        self.variables.delete(*self.variables.get_children())
        for v in logic.variables(d):
            low, high = logic.bounds(v)
            span = ", ".join(v["choices"]) if v["type"] == "State" else f"{low} to {high} {v['unit']}"
            start = logic.value_text(d, v["id"], v["initial"]) if v["known"] else "unknown"
            used = ", ".join(logic.where_used(d, v["id"]))
            self.variables.insert("", "end", iid=v["id"], values=(v["name"], v["type"], span, start, used))
        self.restore(self.variables, chosen)
        size = logic.memory(d)
        self.memory.configure(text=f"About {size} bytes of RAM" if size else "")
        self.show_detail()

    @staticmethod
    def restore(view, chosen):
        if chosen and view.exists(chosen[0]):
            view.selection_set(chosen[0])
            view.see(chosen[0])

    def index(self, key, view):
        found = view.selection()
        items = self.ui.data.get(key, [])
        return next((i for i, x in enumerate(items) if found and x["id"] == found[0]), None)

    def show_detail(self):
        i = self.index("rules", self.rules)
        text = ""
        if i is not None:
            r = self.ui.data["rules"][i]
            text = logic.rule_text(self.ui.data, r)
            status = self.rules.set(r["id"], "status")
            if status != "OK":
                text += "\n" + status
        self.detail.configure(text=text)

    # ---- edits

    def add_rule(self, source=None):
        r = logic.fresh_rule(self.ui.data)
        table = names(self.ui.data, "button")
        if source or table:
            source = source or first(table)
            pin = self.ui.data["pins"][mcu_project.ids(self.ui.data)[source][1]]
            events = logic.available(logic.full(pin["button"], logic.BUTTON))
            event = "Single" if "Single" in events else events[0]
            r["trigger"] = dict(type="Button", source=source, event=event)
        self.editor = RuleDialog(self.ui, r)

    def edit_rule(self):
        i = self.index("rules", self.rules)
        if i is not None:
            self.editor = RuleDialog(self.ui, self.ui.data["rules"][i])

    def edit_variable(self):
        i = self.index("variables", self.variables)
        if i is not None:
            VariableDialog(self.ui, self.ui.data["variables"][i])

    def toggle_rule(self):
        i = self.index("rules", self.rules)
        if i is None:
            return
        d = deepcopy(self.ui.data)
        d["rules"][i]["enabled"] = not d["rules"][i].get("enabled")
        issues = new_errors(self.ui.data, d)
        if issues:
            return self.ui.error("\n".join(issues))
        self.ui.commit(d)

    def copy_rule(self):
        i = self.index("rules", self.rules)
        if i is not None:
            d = deepcopy(self.ui.data)
            d["rules"].insert(i + 1, logic.duplicate_rule(d, i))
            self.ui.commit(d)

    def shift(self, by):
        i = self.index("rules", self.rules)
        if i is not None and 0 <= i + by < len(self.ui.data["rules"]):
            d = deepcopy(self.ui.data)
            items = d["rules"]
            items[i], items[i + by] = items[i + by], items[i]
            self.ui.commit(d)

    def delete(self, key, view):
        i = self.index(key, view)
        if i is None:
            return
        d = deepcopy(self.ui.data)
        item = d[key].pop(i)
        users = [n for n in logic.where_used(d, item["id"]) if n != item["name"]]
        if users and not self.ui.ask(
            "Delete", f"{item['name']} is used by {', '.join(users)}. Delete it anyway? Undo restores it."
        ):
            return
        if not d[key]:
            del d[key]
        self.ui.commit(d)

    # ---- preview

    def run_preview(self):
        d = deepcopy(self.ui.data)
        issues = [msg for level, _, msg in model.validate(d) if level == "Error"]
        try:
            if issues:
                raise ValueError("Resolve the validation errors first.\n" + "\n".join(issues))
            script = mcu_sim.parse(d, self.script.get("1.0", "end"))
            length = int(self.length.get()) if self.length.get().strip().isdigit() else -1
            if not 1 <= length <= 600000:
                raise ValueError("Use a simulated time from 1 to 600000 ms.")
        except ValueError as exc:
            return self.ui.error(exc)
        self.stop_preview()
        self.run_button.state(["disabled"])
        self.player = mcu_sim.play(d, script, length)
        self.total = length
        self.engine = None
        self.advance()

    def advance(self):
        self.job = None
        for engine in self.player:
            self.engine = engine
            if engine.clock < self.total and len(engine.trace) < 5000:
                self.progress.configure(text=f"{engine.clock} ms")
                self.job = self.win.after(1, self.advance)
                return
            break
        self.finish()

    def finish(self):
        self.run_button.state(["!disabled"])
        if self.engine:
            lines = [f"{t:>8} ms  {text}" for t, text in self.engine.trace]
            fill(self.output, "\n".join(lines) or "Nothing happened.")
            self.progress.configure(text=f"Stopped at {self.engine.clock} ms")

    def stop_preview(self):
        if self.job:
            self.win.after_cancel(self.job)
            self.job = None
            self.finish()

    def close(self):
        self.stop_preview()
        self.win.destroy()
