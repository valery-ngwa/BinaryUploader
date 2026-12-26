"""Settings of a knob, keypad or touch slider that drives a variable."""

from copy import deepcopy
from tkinter import ttk

import mcu_inputs as inputs
from bench_mcu_dialogs import window
from bench_mcu_logic import Form, footer, new_errors

HELP = """Encoder: A, B. Every click changes the variable by one step.
Keypad: the variable is 0 without a key and otherwise the number of the key, counted along the rows. Use a State variable to give the keys names.
Slider and wheel: the pads in their order, set to the Touch function and calibrated on the GPIO page. Two separate touches have no clear position, so the variable becomes unknown.

The pins are read in the main loop. A long pause in your own code can miss clicks."""


class InputDialog:
    def __init__(self, ui, ident):
        self.ui, self.ident = ui, ident
        v = next(x for x in ui.data["variables"] if x["id"] == ident)
        now = inputs.full(v.get("input") or {})
        self.win = win = window(ui, f"Knob, keypad or slider for {v['name']}", (620, 620))
        body = ttk.Frame(win, padding=14)
        body.pack(fill="both", expand=True)
        row = footer(body, win, "Apply", self.accept)
        if v.get("input") is not None:
            ttk.Button(row, text="Make it a normal variable", command=self.remove).pack(side="left")
        where = {c["id"]: p for p, c in ui.data["pins"].items() if "id" in c}
        pins = [where.get(p, "?") for p in now["pins"]]
        self.form = f = Form(body)
        f.frame.pack(fill="x")
        f.add("kind", "Input", now["kind"], inputs.KINDS)
        f.add("pins", "Pins or pads", ", ".join(pins[now["rows"] :]), note="encoder A, B or keypad columns")
        f.add("rows", "Keypad rows", ", ".join(pins[: now["rows"]]), note="keypad only")
        f.add("pulses", "Pulses for each click", now["pulses"], inputs.PULSES)
        f.add("step", "Step", now["step"], note="encoder")
        f.add("wrap", "Start again at the end", now["wrap"], note="encoder")
        f.add("reverse", "Reverse direction", now["reverse"])
        f.add("smooth", "Smoothing", now["smooth"], note="slider and wheel, 0 to 4")
        f.add("move", "Smallest movement", now["move"], note="slider and wheel")
        f.add("release", "After the release", now["release"], {"Keep the position": "Keep", "Unknown": "Unknown"})
        ttk.Label(body, text=HELP, wraplength=580, justify="left").pack(anchor="w", pady=(12, 0))

    def parse(self, text):
        table = {}
        for p, c in self.ui.data["pins"].items():
            table[(c["label"] or p).lower()] = table[p.lower()] = c["id"]
        out = []
        for word in filter(None, (x.strip() for x in text.split(","))):
            if word.lower() not in table:
                raise ValueError(f"{word} is not a configured pin. Set its function on the GPIO page first.")
            out.append(table[word.lower()])
        return out

    def commit(self, settings):
        d = deepcopy(self.ui.data)
        v = next(x for x in d["variables"] if x["id"] == self.ident)
        v.pop("input", None)
        if settings:
            v["input"] = settings
        issues = new_errors(self.ui.data, d)
        if issues:
            return self.ui.error("\n".join(issues))
        self.win.destroy()
        self.ui.commit(d)

    def remove(self):
        self.commit(None)

    def accept(self):
        try:
            x = self.form.get()
            rows = self.parse(x.pop("rows")) if x["kind"] == "Keypad" else []
            x["pins"] = rows + self.parse(x["pins"])
        except ValueError as exc:
            return self.ui.error(exc)
        x["rows"] = len(rows)
        self.commit({k: x[k] for k in x if k in ("kind", "pins") or x[k] != inputs.INPUT[k]})
