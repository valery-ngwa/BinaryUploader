"""Windows for own boards: the list of stored profiles and the designer."""

import tkinter as tk
from copy import deepcopy
from pathlib import Path
from tkinter import filedialog, ttk

import mcu_board as boards
import mcu_model as model
from bench_mcu_dialogs import fill, show_text, text_box, tree, window
from bench_mcu_logic import Form, buttons_row
from mcu_devices import BOARDS
from mcu_view import COLORS


class BoardsWindow:
    def __init__(self, ui):
        self.ui = ui
        self.win = window(ui, "Own boards", (980, 600))
        body = ttk.Frame(self.win, padding=14)
        body.pack(fill="both", expand=True)
        self.state = ttk.Label(body, wraplength=930)
        self.state.pack(anchor="w", pady=(0, 8))
        lower = ttk.Frame(body)
        lower.pack(side="bottom", fill="x")
        buttons_row(
            lower, ("New from the open device...", self.create), ("Edit...", self.edit), ("Duplicate...", self.duplicate),
            ("Import...", self.bring), ("Export...", self.export), ("Pinout", self.pinout),
        ).pack(side="top", anchor="w", pady=(8, 8))
        use = ttk.Frame(lower)
        use.pack(fill="x")
        ttk.Button(use, text="Use in this project", style="Primary.TButton", command=self.use).pack(side="left")
        for text, fn in (("New project for this board", self.start), ("Compare with the project", self.compare), ("Remove from the project", self.drop)):
            ttk.Button(use, text=text, command=fn).pack(side="left", padx=(8, 0))
        ttk.Button(use, text="Close", command=self.win.destroy).pack(side="right")
        columns = {"name": ("Board", 220), "revision": ("Revision", 80), "base": ("Based on", 280), "state": ("State", 330)}
        self.table = tree(body, columns, 14)
        self.table.panel.pack(fill="both", expand=True)
        self.table.bind("<Double-1>", lambda e: self.edit())
        self.list()

    def list(self, choose=None):
        self.items, bad = boards.stored()
        own = self.ui.data.get(boards.KEY)
        self.table.delete(*self.table.get_children())
        for i, p in enumerate(self.items):
            notes = []
            if own and own["id"] == p["id"]:
                if own["revision"] == p["revision"]:
                    notes.append("Used by this project")
                elif p["revision"] > own["revision"]:
                    notes.append("Newer than in this project")
            count = sum(level == "Warning" for level, _ in boards.problems(p))
            if count:
                notes.append(f"{count} warning{'s' * (count != 1)}")
            self.table.insert("", "end", iid=str(i), values=(p["name"], p["revision"], BOARDS[p["base"]].name, ", ".join(notes)))
        if self.items:
            at = next((i for i, p in enumerate(self.items) if choose and (p["id"], p["revision"]) == (choose["id"], choose["revision"])), 0)
            self.table.selection_set(str(at))
        text = f"This project uses {own['name']}, revision {own['revision']}. Its copy inside the project never changes by itself." if own else "This project uses the headers of the device itself."
        if bad:
            text += f" These files cannot be read: {', '.join(bad)}."
        self.state.configure(text=text)

    def current(self):
        chosen = self.table.selection()
        if not chosen:
            self.ui.error("Create or import a board first.")
        return self.items[int(chosen[0])] if chosen else None

    def create(self):
        Designer(self, boards.new(self.ui.data["board"]))

    def edit(self):
        p = self.current()
        if p:
            Designer(self, deepcopy(p))

    def duplicate(self):
        p = self.current()
        if p:
            Designer(self, dict(deepcopy(p), id=boards.new(p["base"])["id"], name=p["name"] + " copy"))

    def pinout(self):
        p = self.current()
        if p:
            show_text(self.ui, p["name"], boards.table(p))

    def export(self):
        p = self.current()
        path = p and filedialog.asksaveasfilename(
            parent=self.win, defaultextension=".json", initialfile=f"{p['name'].replace(' ', '_')}-r{p['revision']}", filetypes=[("Board profile", "*.json"), ("Pinout", "*.md")]
        )
        if path:
            try:
                Path(path).write_bytes(boards.table(p).encode("utf8") if path.lower().endswith(".md") else boards.dump(p))
            except OSError as exc:
                self.ui.error(exc)

    def bring(self):
        path = filedialog.askopenfilename(parent=self.win, filetypes=[("Board profile", "*.json")])
        if path:
            try:
                if Path(path).stat().st_size > 2_000_000:
                    raise ValueError("The file is too large for a board profile.")
                p, text = boards.bring(boards.load(Path(path).read_text(encoding="utf8")))
            except (OSError, ValueError) as exc:
                return self.ui.error(f"This profile cannot be imported. {exc}")
            self.list(p)
            self.ui.app.status.configure(text=text)

    def use(self):
        p = self.current()
        if not p:
            return
        try:
            d = boards.apply(self.ui.data, p)
        except ValueError as exc:
            return self.ui.error(exc)
        old = self.ui.data.get(boards.KEY)
        problems = [f"{x} {text}" for level, x, text in model.validate(d) if level == "Error" and (level, x, text) not in self.ui.issues]
        text = ""
        if old:
            changes = boards.differences(old, p)
            text = f"{len(changes)} change{'s' * (len(changes) != 1)} from revision {old['revision']} of {old['name']}:\n" + "\n".join(changes[:12]) + "\n\n"
        if problems:
            text += "These conflicts appear and block the export until they are solved:\n" + "\n".join(problems[:8]) + "\n\n"
        if text and not self.ui.ask("Use this board", text + "Use it? No signal is moved."):
            return
        self.ui.commit(d)
        self.ui.view.fit()
        self.list(p)

    def start(self):
        p = self.current()
        if p and self.ui.discard():
            self.ui.load(boards.apply(model.new(p["base"]), p), None)
            self.list(p)

    def compare(self):
        p, own = self.current(), self.ui.data.get(boards.KEY)
        if p and not own:
            return self.ui.error("This project does not use an own board.")
        if p:
            show_text(self.ui, "Changes from the project to the selected revision", "\n".join(boards.differences(own, p)) or "There is no difference.")

    def drop(self):
        if boards.KEY in self.ui.data:
            d = deepcopy(self.ui.data)
            del d[boards.KEY]
            self.ui.commit(d)
            self.ui.view.fit()
            self.list(self.items and self.current())


class Designer:
    """Edits a copy. Saving makes a new revision, older ones stay."""

    def __init__(self, owner, p):
        self.owner, self.ui, self.p = owner, owner.ui, p
        self.before = deepcopy(p)
        self.win = window(self.ui, "Board designer", (1100, 720))
        self.win.protocol("WM_DELETE_WINDOW", self.close)
        self.win.bind("<Escape>", lambda e: self.close())
        body = ttk.Frame(self.win, padding=14)
        body.pack(fill="both", expand=True)
        lower = ttk.Frame(body)
        lower.pack(side="bottom", fill="x", pady=(8, 0))
        ttk.Button(lower, text="Cancel", command=self.close).pack(side="right")
        self.save_button = ttk.Button(lower, text="Save revision", style="Primary.TButton", command=self.save)
        self.save_button.pack(side="right", padx=8)
        self.issues = text_box(self.ui, body, height=5)
        self.issues.configure(wrap="word")
        self.issues.pack(side="bottom", fill="x", pady=(8, 0))
        tabs = ttk.Notebook(body)
        tabs.pack(fill="both", expand=True)
        self.make_general(tabs)
        self.make_connectors(tabs)
        self.make_fixed(tabs)
        self.refresh()

    def make_general(self, tabs):
        page = ttk.Frame(tabs, padding=10)
        tabs.add(page, text="Board")
        b = BOARDS[self.p["base"]]
        ttk.Label(
            page, wraplength=1000,
            text=f"Chip and memory come from {b.name}: {b.model}, {b.package}, flash {b.flash}, RAM {b.ram}, {', '.join(b.frameworks)}. "
            "They cannot be changed here, because the generated settings were checked for exactly this part. Start from another device for another chip.",
        ).pack(anchor="w")
        form = Form(page)
        self.name = form.add("name", "Name", self.p["name"])
        form.frame.pack(fill="x", pady=8)
        self.name.trace_add("write", lambda *_: self.edited(name=self.name.get()))
        self.texts = {}
        for key, title in (
            ("supply", "Supplies, one per line, for example: 3V3_SENSOR 3.3 V 200 mA from U2. The first word can be used as a contact."),
            ("clock", "Crystals and oscillators on the board"), ("sources", "Schematic, datasheet and other sources"),
            ("open", "Open questions that nobody checked yet"), ("notes", "Notes"),
        ):
            ttk.Label(page, text=title).pack(anchor="w", pady=(6, 2))
            box = text_box(self.ui, page, height=3)
            box.configure(state="normal", wrap="word", insertbackground=self.ui.app.palette["text"])
            box.insert("1.0", self.p[key])
            box.pack(fill="both", expand=True)
            box.bind("<KeyRelease>", lambda e, k=key: self.edited(**{k: self.texts[k].get("1.0", "end").rstrip("\n")}))
            self.texts[key] = box

    def make_connectors(self, tabs):
        page = ttk.Frame(tabs, padding=10)
        tabs.add(page, text="Connectors")
        left = ttk.Frame(page)
        left.pack(side="left", fill="y", padx=(0, 12))
        buttons_row(left, ("Add", self.add), ("Remove", self.remove), ("Up", lambda: self.shift(-1)), ("Down", lambda: self.shift(1))).pack(side="bottom", anchor="w", pady=(8, 0))
        self.list = tree(left, {"name": ("Connector", 110), "side": ("Side", 70), "n": ("Contacts", 80)}, 5)
        self.list.panel.pack(side="top", fill="x")
        self.list.bind("<<TreeviewSelect>>", lambda e: self.choose())
        self.form = f = Form(left)
        for key, title, value, options in (("name", "Name", "", None), ("side", "Side", "Top", boards.SIDES), ("order", "Numbering", 1, boards.ORDERS)):
            f.add(key, title, value, options)
        f.frame.pack(fill="x", pady=8)
        ttk.Label(left, text="Signals from contact 1 on, separated by spaces or lines.\nUse the names of the chip, supplies, GND and NC.").pack(anchor="w")
        self.contacts = text_box(self.ui, left, height=10, width=40)
        self.contacts.configure(state="normal", wrap="word", insertbackground=self.ui.app.palette["text"])
        self.contacts.pack(fill="both", expand=True)
        self.contacts.bind("<KeyRelease>", lambda e: self.take())
        self.loading = False
        f.watch(self.take)
        pal = self.ui.app.palette
        right = ttk.Frame(page)
        right.pack(side="left", fill="both", expand=True)
        ttk.Label(right, text="Seen from the top. Connectors on the bottom are mirrored. The dot marks contact 1.").pack(anchor="w")
        self.canvas = tk.Canvas(right, background=pal["canvas"], highlightthickness=0)
        self.canvas.pack(fill="both", expand=True)
        self.canvas.bind("<Configure>", lambda e: self.draw())

    def make_fixed(self, tabs):
        page = ttk.Frame(tabs, padding=10)
        tabs.add(page, text="Fixed connections")
        ttk.Label(
            page, wraplength=1000,
            text="Parts and nets on the board. Reserved signals cannot be used in a project. Shared signals can, with a warning, for example a user LED.",
        ).pack(anchor="w", pady=(0, 8))
        line = ttk.Frame(page)
        line.pack(side="bottom", fill="x", pady=(8, 0))
        self.new = {}
        b = BOARDS[self.p["base"]]
        for key, title, options, width in (
            ("pin", "Signal", b.pins, 9), ("use", "Use", None, 26), ("kind", "Kind", boards.KINDS, 14), ("state", "State", (boards.RESERVED, boards.SHARED), 11),
        ):
            ttk.Label(line, text=title).pack(side="left", padx=(0, 4))
            var = self.new[key] = tk.StringVar(value="" if key in ("pin", "use") else options[0])
            box = ttk.Entry(line, textvariable=var, width=width) if options is None else ttk.Combobox(line, textvariable=var, values=list(options), state="readonly", width=width)
            box.pack(side="left", padx=(0, 12))
        ttk.Button(line, text="Add", command=self.add_fixed).pack(side="left", padx=(0, 6))
        ttk.Button(line, text="Remove selected", command=self.remove_fixed).pack(side="left")
        self.fixed = tree(page, {"pin": ("Signal", 100), "use": ("Use", 380), "kind": ("Kind", 140), "state": ("State", 200)}, 14)
        self.fixed.panel.pack(fill="both", expand=True)

    # ---- edits

    def edited(self, **values):
        self.p.update(values)
        self.show_issues()

    def selected(self):
        chosen = self.list.selection()
        return int(chosen[0]) if chosen else None

    def refresh(self, choose=0):
        self.list.delete(*self.list.get_children())
        for i, c in enumerate(self.p["connectors"]):
            self.list.insert("", "end", iid=str(i), values=(c["name"], c["side"], len(c["contacts"])))
        if self.p["connectors"]:
            self.list.selection_set(str(max(0, min(choose, len(self.p["connectors"]) - 1))))
        self.choose()
        self.fixed.delete(*self.fixed.get_children())
        for i, f in enumerate(self.p["fixed"]):
            self.fixed.insert("", "end", iid=str(i), values=(f["pin"], f["use"], f["kind"], f["state"]))
        self.show_issues()

    def choose(self):
        i = self.selected()
        c = self.p["connectors"][i] if i is not None else dict(name="", side="Top", order=1, contacts=[])
        self.loading = True
        self.form.vars["name"].set(c["name"])
        self.form.vars["side"].set(c["side"])
        self.form.vars["order"].set(next(k for k, v in boards.ORDERS.items() if v == c["order"]))
        self.contacts.delete("1.0", "end")
        self.contacts.insert("1.0", " ".join(c["contacts"]))
        self.loading = False
        self.draw()

    def take(self):
        i = self.selected()
        if self.loading or i is None:
            return
        c = self.p["connectors"][i]
        c.update(self.form.get())
        c["name"] = c["name"].strip()
        c["contacts"] = [x[:20] for x in self.contacts.get("1.0", "end").replace(",", " ").split()][:200]
        self.list.item(str(i), values=(c["name"], c["side"], len(c["contacts"])))
        self.show_issues()
        self.draw()

    def add(self):
        names = {c["name"] for c in self.p["connectors"]}
        name = next(f"J{n}" for n in range(1, 99) if f"J{n}" not in names)
        self.p["connectors"].append(dict(name=name, side="Top", order=1, contacts=["GND"]))
        self.refresh(len(self.p["connectors"]) - 1)

    def remove(self):
        i = self.selected()
        if i is not None:
            self.p["connectors"].pop(i)
            self.refresh(i)

    def shift(self, by):
        i, items = self.selected(), self.p["connectors"]
        if i is not None and 0 <= i + by < len(items):
            items[i], items[i + by] = items[i + by], items[i]
            self.refresh(i + by)

    def add_fixed(self):
        f = {k: v.get().strip()[:200] for k, v in self.new.items()}
        if not f["pin"]:
            return self.ui.error("Choose a signal.")
        self.p["fixed"].append(f)
        self.refresh(self.selected() or 0)

    def remove_fixed(self):
        chosen = self.fixed.selection()
        if chosen:
            self.p["fixed"].pop(int(chosen[0]))
            self.refresh(self.selected() or 0)

    def judge(self):
        try:
            boards.check(self.p)
        except ValueError as exc:
            return [("Error", str(exc))]
        return boards.problems(self.p)

    def show_issues(self):
        found = self.judge()
        fill(self.issues, "\n".join(f"{level}: {text}" for level, text in sorted(found)) or "No problems found.")
        self.save_button.state(["disabled" if any(level == "Error" for level, _ in found) else "!disabled"])

    def draw(self):
        c = self.canvas
        c.delete("all")
        b = BOARDS[self.p["base"]]
        fixed = {f["pin"]: f["state"] for f in self.p["fixed"]}
        points = list(boards.places(self.p))
        w, h = c.winfo_width(), c.winfo_height()
        if not points or w < 50:
            return
        dx = (w - 90) / max(1, max(p[0] for p in points))
        dy = min(24, (h - 50) / (max(p[1] for p in points) + 1))
        half = min(44, max(14, dx * (2.3 if len({p[0] for p in points}) > 1 else 9)))
        chosen = self.selected()
        name = self.p["connectors"][chosen]["name"] if chosen is not None else None
        titles = {}
        for x, y, label, signal in points:
            owner, number = label.rsplit(".", 1)
            X, Y = 45 + x * dx, 38 + y * dy
            titles.setdefault(owner, []).append(X)
            kind = "Ground" if signal in ("GND", "AGND") else "Free" if signal in b.pins else "Power"
            if fixed.get(signal) == boards.RESERVED or signal in b.reserved:
                kind = "Reserved"
            elif fixed.get(signal) or signal in b.warning:
                kind = "Warning"
            c.create_rectangle(X - half, Y - dy * 0.42, X + half, Y + dy * 0.42, fill=COLORS[kind], outline="#ffffff" if owner == name else "")
            text = f"{number} {signal}" if half > 30 else number
            c.create_text(X, Y, text=text, fill="black" if kind == "Warning" else "white", font=("Segoe UI", -max(6, min(12, int(dy * 0.6)))))
            if number == "1":
                c.create_oval(X - half - 6, Y - 2, X - half - 2, Y + 2, fill="#ffca28", outline="")
        sides = {k["name"]: k["side"] for k in self.p["connectors"]}
        for owner, xs in titles.items():
            c.create_text(sum(xs) / len(xs), 14, text=owner + (" (bottom)" if sides.get(owner) == "Bottom" else ""), fill=self.ui.app.palette["text"])

    def save(self):
        try:
            p = boards.keep(self.p)
        except (OSError, ValueError) as exc:
            return self.ui.error(exc)
        self.win.destroy()
        if self.owner.win.winfo_exists():
            self.owner.list(p)

    def close(self):
        if self.p == self.before or self.ui.ask("Board designer", "Discard the changes to this board?"):
            self.win.destroy()
