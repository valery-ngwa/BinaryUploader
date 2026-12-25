"""Wiring window: a drawing with movable parts, the wire list, checks and printable documents."""

import tkinter as tk
from copy import deepcopy
from pathlib import Path
from tkinter import filedialog, ttk

import mcu_history as history
import mcu_project
import mcu_store
import mcu_wiring as wiring
from bench_mcu_dialogs import tree, window
from bench_mcu_logic import Form, buttons_row, footer

LIGHT = {wiring.GROUND: "#c3ccd6", wiring.SUPPLY: "#ff8a80", wiring.SIGNAL: "#7cc0ff", wiring.BUS: "#5fd3c6"}


class WiringWindow:
    def __init__(self, ui):
        self.ui = ui
        self.shown = self.chosen = self.drag = self.previous = None
        self.zoom = 1.0
        self.win = window(ui, "Wiring", (1240, 800))
        bar = ttk.Frame(self.win, padding=(12, 10, 12, 0))
        bar.pack(fill="x")
        for text, fn in (("Zoom in", lambda: self.scale(1.25)), ("Zoom out", lambda: self.scale(0.8)), ("Arrange again", self.arrange), ("Revision...", self.revision), ("Compare with...", self.pick), ("Save as...", self.save)):
            ttk.Button(bar, text=text, command=fn).pack(side="left", padx=(0, 6))
        self.state = ttk.Label(bar)
        self.state.pack(side="left", padx=10)
        panes = ttk.PanedWindow(self.win, orient="vertical")
        panes.pack(fill="both", expand=True, padx=12, pady=10)
        frame = ttk.Frame(panes)
        panes.add(frame, weight=3)
        self.canvas = c = tk.Canvas(frame, background=ui.app.palette["field"], highlightthickness=0, height=380)
        for side, axis, place in (("vertical", "y", dict(row=0, column=1, sticky="ns")), ("horizontal", "x", dict(row=1, column=0, sticky="ew"))):
            b = ttk.Scrollbar(frame, orient=side, command=getattr(c, axis + "view"))
            b.grid(**place)
            c.configure(**{axis + "scrollcommand": b.set})
        c.grid(row=0, column=0, sticky="nsew")
        frame.rowconfigure(0, weight=1)
        frame.columnconfigure(0, weight=1)
        c.bind("<Button-1>", self.press)
        c.bind("<B1-Motion>", self.move)
        c.bind("<ButtonRelease-1>", self.release)
        c.bind("<MouseWheel>", lambda e: c.yview_scroll(-1 if e.delta > 0 else 1, "units"))
        self.tabs = tabs = ttk.Notebook(panes)
        panes.add(tabs, weight=2)
        page = ttk.Frame(tabs, padding=8)
        tabs.add(page, text="Wires")
        head = {"number": ("Wire", 50), "net": ("Net", 130), "contact": ("Board contact", 110), "pin": ("Pin", 80), "part": ("Part", 210), "terminal": ("Terminal", 110), "cable": ("Cable", 140), "state": ("State", 280)}
        self.table = tree(page, head, 9)
        buttons_row(page, ("Edit wire...", self.edit), ("Show pin", self.show_pin), ("Show code", self.show_code)).pack(side="bottom", anchor="w", pady=(6, 0))
        self.table.panel.pack(fill="both", expand=True)
        self.table.bind("<<TreeviewSelect>>", self.picked)
        self.table.bind("<Double-1>", lambda e: self.edit())
        self.table.bind("<Return>", lambda e: self.edit())
        for key, name, columns in (
            ("checks", "Checks", {"level": ("Level", 90), "wire": ("Wire", 60), "text": ("Text", 900)}),
            ("schedule", "Connectors", {"a": ("Connector", 110), "b": ("Contact", 70), "c": ("Name", 100), "d": ("Wires", 110), "e": ("Goes to", 600)}),
            ("materials", "Materials", {"a": ("Quantity", 80), "b": ("Item", 280), "c": ("Address or note", 190), "d": ("Library", 280), "e": ("Datasheet", 380)}),
            ("steps", "Assembly", {"n": ("Step", 60), "text": ("What to do", 1000)}),
            ("changes", "Changes", {"a": ("Change", 90), "b": ("Part", 220), "c": ("Terminal", 110), "d": ("Before", 300), "e": ("After", 300)}),
        ):
            page = ttk.Frame(tabs, padding=8)
            tabs.add(page, text=name)
            view = tree(page, columns, 9)
            view.panel.pack(fill="both", expand=True)
            setattr(self, key, view)
        self.refresh()
        self.poll()

    # ---- content

    def poll(self):
        """Follow edits in the main window."""
        if self.win.winfo_exists():
            if self.shown is not self.ui.data and not self.drag:
                self.refresh()
            self.win.after(400, self.poll)

    @staticmethod
    def put(view, rows):
        view.delete(*view.get_children())
        for row in rows:
            view.insert("", "end", values=row)

    def refresh(self):
        d = self.shown = self.ui.data
        self.items = {w.key: w for w in wiring.wires(d)}
        self.table.delete(*self.table.get_children())
        for w in self.items.values():
            cable = " ".join(x for x in (w.colour, w.length) if x)
            self.table.insert("", "end", iid=w.key, values=(w.number, w.net, w.contact, w.pin, w.part, w.terminal, cable, w.state or w.note))
        found = wiring.problems(d)
        self.put(self.checks, [(level, n or "", text) for level, n, text in found])
        self.put(self.schedule, list(wiring.schedule(d))[1:])
        self.put(self.materials, list(wiring.materials(d))[1:])
        self.put(self.steps, enumerate(wiring.steps(d), 1))
        self.put(self.changes, wiring.compare(self.previous, d) if self.previous else [])
        warnings = sum(level == wiring.WARN for level, _, _ in found)
        self.state.configure(text=f"{len(self.items)} wires, {warnings or 'no'} warning{'s' * (warnings != 1)}. Drag a part to move it. The firmware stays the same.")
        self.draw()
        if self.chosen in self.items:
            self.table.selection_set(self.chosen)

    def draw(self):
        c, pal, z = self.canvas, self.ui.app.palette, self.zoom
        g = self.drawing = wiring.draw(self.ui.data)
        dark = sum(int(pal["field"][i : i + 2], 16) for i in (1, 3, 5)) < 384
        c.delete("all")
        for s in g.shapes:
            colour, dash, width = wiring.STYLES[s.style]
            colour = LIGHT[s.style] if dark else colour
            at = [v * z for v in s.at]
            if self.chosen and self.chosen in s.tag.split():
                width += 2.5
            if s.kind == "line":
                c.create_line(*at, fill=colour, width=width, dash=dash or None)
            elif s.kind == "box":
                c.create_rectangle(*at, fill=pal["bg"], outline=pal["accent"] if s.tag == self.chosen else pal["border"], width=1 + 2 * (s.tag == self.chosen))
            elif s.kind == "dot":
                c.create_oval(at[0] - 4 * z, at[1] - 4 * z, at[0] + 4 * z, at[1] + 4 * z, fill=colour, outline="")
            else:
                font = ("Segoe UI", -max(8, round((s.size + 2) * z)), "bold" if s.bold else "normal")
                c.create_text(at[0], at[1] + 3 * z, text=s.text, anchor="se" if s.anchor == "end" else "sw", font=font, fill=pal["text"])
        c.configure(scrollregion=(0, 0, g.width * z, g.height * z))

    def scale(self, factor):
        self.zoom = min(3.0, max(0.4, self.zoom * factor))
        self.draw()

    # ---- pointing and moving

    def at(self, event):
        return self.canvas.canvasx(event.x) / self.zoom, self.canvas.canvasy(event.y) / self.zoom

    def hit(self, x, y):
        """Key of the wire, or ID of the part, under the pointer."""
        for ident, (a, b, c, d) in self.drawing.boxes.items():
            if a <= x <= c and b <= y <= d:
                return ident
        best = None
        for s in self.drawing.shapes:
            if s.kind == "line" and s.tag:
                a, b, c, d = s.at
                away = max(min(a, c) - x, x - max(a, c), min(b, d) - y, y - max(b, d))
                if away <= 5 and (best is None or away < best[0]):
                    best = (away, s.tag.split()[0])
        return best and best[1]

    def press(self, event):
        x, y = self.at(event)
        found = self.hit(x, y)
        self.chosen = found
        if found in self.drawing.boxes:
            a, b, *_ = self.drawing.boxes[found]
            self.drag = (found, x - a, y - b, self.ui.data)
        if found in self.items:
            self.table.selection_set(found)
            self.table.see(found)
        self.draw()

    def move(self, event):
        if self.drag:
            ident, dx, dy, start = self.drag
            x, y = self.at(event)
            place = [min(20000, max(0, round((x - dx) / 10) * 10)), min(20000, max(0, wiring.TOP + round((y - dy - wiring.TOP) / wiring.ROW) * wiring.ROW))]
            self.moved = self.changed("places", ident, place, start)
            real, self.ui.data = self.ui.data, self.moved
            try:
                self.draw()
            finally:
                self.ui.data = real

    def release(self, event):
        if self.drag:
            self.drag = None
            moved, self.moved = getattr(self, "moved", None), None
            if moved is not None:
                self.ui.commit(moved)
                self.refresh()

    def changed(self, part, key, value, d=None):
        """A copy of the configuration with one changed entry. Entries of removed parts are dropped."""
        d = deepcopy(d or self.ui.data)
        w = d["wiring"] = deepcopy(wiring.full(d))
        w[part][key] = value
        if not value or value == wiring.CABLE:
            del w[part][key]
        known = {c["id"] for c in d["components"]} | {wiring.FREE}
        w["places"] = {k: v for k, v in w["places"].items() if k in known}
        for name in ("supply", "cables"):
            w[name] = {k: v for k, v in w[name].items() if k.split("/")[0] in known}
        if w == wiring.DEFAULT:
            del d["wiring"]
        return d

    def picked(self, event=None):
        found = self.table.selection()
        if found and found[0] != self.chosen:
            self.chosen = found[0]
            self.draw()

    def wire(self):
        found = self.table.selection()
        if not found:
            self.ui.error("Choose a wire first.")
            return None
        return self.items[found[0]]

    def edit(self):
        w = self.wire()
        if w:
            WireDialog(self, w)

    def show_pin(self):
        w = self.wire()
        if w and w.pin in self.ui.board.pins:
            self.ui.select(w.pin)
        elif w:
            self.ui.error("This wire does not end at a GPIO pin.")

    def show_code(self):
        w = self.wire()
        if w and w.ident in mcu_project.ids(self.ui.data) and w.kind in (wiring.SIGNAL, wiring.BUS):
            self.ui.desk.go(w.ident)
        elif w:
            self.ui.error("No code belongs to this wire.")

    # ---- documents

    def arrange(self):
        d = deepcopy(self.ui.data)
        if d.get("wiring", {}).pop("places", None):
            if wiring.full(d) == wiring.DEFAULT:
                del d["wiring"]
            self.ui.commit(d)
            self.refresh()

    def revision(self):
        from tkinter import simpledialog

        text = simpledialog.askstring("Revision", "Label for the drawing, such as B or 2026-02:", initialvalue=wiring.full(self.ui.data)["revision"], parent=self.win)
        if text is not None:
            d = deepcopy(self.ui.data)
            d["wiring"] = {**wiring.full(d), "revision": text.strip()[:80]}
            self.ui.commit(d)
            self.refresh()

    def pick(self):
        found = [e for e in history.entries(self.ui.data["project_id"]) if e.data]
        if not found:
            return self.ui.error("There is no saved version of this project yet.")
        CompareDialog(self, found)

    def save(self, path=None):
        types = [("PDF document", "*.pdf"), ("SVG drawing", "*.svg"), ("Wire list", "*.csv")]
        path = path or filedialog.asksaveasfilename(parent=self.win, defaultextension=".pdf", filetypes=types, initialfile=self.ui.data["name"] + "_wiring")
        if not path:
            return
        d, path = self.ui.data, Path(path)
        try:
            kind = path.suffix.lower()
            if kind == ".pdf":
                wiring.pdf(d, path, self.previous)
            elif kind == ".svg":
                mcu_store.write_atomic(path, wiring.svg(d).encode("utf8"))
            elif kind == ".csv":
                mcu_store.write_atomic(path, wiring.text_csv(wiring.table(d)).encode("utf-8-sig"))
            else:
                raise ValueError("Use a name that ends in .pdf, .svg or .csv.")
        except (OSError, ValueError) as exc:
            return self.ui.error(exc)
        self.state.configure(text=f"Saved {path}")


class WireDialog:
    def __init__(self, owner, w):
        self.owner, self.wire = owner, w
        ui = owner.ui
        self.win = win = window(ui, f"Wire {w.number}")
        body = ttk.Frame(win, padding=16)
        body.pack(fill="both", expand=True)
        footer(body, win, "Apply", self.accept)
        ttk.Label(body, text=f"{w.part}, {w.terminal}", font=("Segoe UI", 12, "bold")).pack(anchor="w", pady=(0, 8))
        self.form = f = Form(body)
        f.frame.pack(fill="x")
        if w.kind == wiring.SUPPLY:
            chosen = wiring.full(ui.data)["supply"].get(w.key, "")
            inside = wiring.rails(ui.data)
            f.add("rail", "Supply contact of the board", chosen if chosen in inside else "Outside" if chosen else "Not chosen", ["Not chosen", *inside, "Outside"])
            f.add("outside", "Outside supply", "" if chosen in inside else chosen, note="such as Motor 12 V")
        f.add("colour", "Wire colour", w.colour)
        f.add("length", "Length", w.length, note="such as 20 cm")
        f.add("note", "Note", w.note)
        ttk.Label(body, text="The pin of a signal is changed in the configuration, not here.", wraplength=440).pack(anchor="w", pady=(10, 0))

    def accept(self):
        v = {k: x.strip() if isinstance(x, str) else x for k, x in self.form.get().items()}
        d = self.owner.ui.data
        if self.wire.kind == wiring.SUPPLY:
            rail = {"Not chosen": "", "Outside": v["outside"][:60]}.get(v["rail"], v["rail"])
            if v["rail"] == "Outside" and (not rail or rail in wiring.RAILS):
                return self.owner.ui.error("Name the outside supply with its voltage, such as Motor 12 V.")
            d = self.owner.changed("supply", self.wire.key, rail)
        d = self.owner.changed("cables", self.wire.key, {k: v[k][:200] for k in wiring.CABLE}, d)
        self.owner.ui.commit(d)
        self.owner.refresh()
        self.win.destroy()


class CompareDialog:
    def __init__(self, owner, found):
        self.owner, self.found = owner, found
        self.win = win = window(owner.ui, "Compare the wiring with", (620, 420))
        body = ttk.Frame(win, padding=12)
        body.pack(fill="both", expand=True)
        footer(body, win, "Compare", self.accept)
        self.list = tree(body, {"when": ("Saved", 190), "kind": ("Kind", 110), "label": ("Name", 260)}, 12)
        self.list.panel.pack(fill="both", expand=True)
        for i, e in enumerate(found):
            self.list.insert("", "end", iid=str(i), values=(e.when, e.kind, e.label))
        self.list.selection_set("0")

    def accept(self):
        if self.list.selection():
            self.owner.previous = self.found[int(self.list.selection()[0])].data
            self.owner.refresh()
            self.owner.tabs.select(5)
            self.win.destroy()
