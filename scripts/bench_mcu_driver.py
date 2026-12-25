"""Driver packages: list, editor with offline test, import, export and use in the project."""

import re
import tkinter as tk
from copy import deepcopy
from pathlib import Path
from tkinter import filedialog, simpledialog, ttk

import mcu_driver as driver
import mcu_store
from bench_mcu_dialogs import show_text, text_box, tree, window
from bench_mcu_logic import Form, buttons_row, footer, new_errors


def describe(p):
    """Everything in a package as text. Works for packages that this version cannot use."""
    import json

    return json.dumps(p, indent=2, ensure_ascii=False)


class DriversWindow:
    def __init__(self, ui):
        self.ui = ui
        self.win = window(ui, "Drivers", (1080, 620))
        body = ttk.Frame(self.win, padding=12)
        body.pack(fill="both", expand=True)
        ttk.Label(
            body, wraplength=1020, justify="left",
            text="A driver package describes an I2C sensor with data only: bytes to write, waits, bytes to read and how to convert them. "
            "Bench Flasher writes the C code. Nothing in a package is run on this computer.",
        ).pack(anchor="w", pady=(0, 8))
        buttons_row(
            body, ("Add to project...", self.add), ("Update in project", self.update), ("Inspect", self.inspect), ("Boards...", self.boards),
            ("New...", self.create), ("New version...", self.edit), ("Import...", self.bring), ("Export...", self.save),
        ).pack(side="bottom", anchor="w", pady=(6, 0))
        buttons_row(body, ("Example project", self.example), ("Other version...", self.version), ("Switch on or off", self.switch), ("Remove", self.remove)).pack(side="bottom", anchor="w", pady=(8, 0))
        self.list = tree(body, {"name": ("Sensor", 260), "id": ("Package", 180), "version": ("Version", 80), "maker": ("Maker", 130), "state": ("State", 170), "used": ("Used in this project", 200)}, 14)
        self.list.panel.pack(fill="both", expand=True)
        self.list.bind("<Double-1>", lambda e: self.inspect())
        self.fill()

    def fill(self):
        chosen = self.list.selection()
        self.list.delete(*self.list.get_children())
        self.packages = {p["id"]: p for p in driver.known_packages()}
        self.built_in = {p["id"] for p in driver._built_in()}
        self.foreign = {}
        for c in self.ui.data["components"]:
            p = c.get(driver.KEY)
            if isinstance(p, dict) and isinstance(p.get("id"), str) and p["id"] not in self.packages:
                self.foreign[p["id"]] = p
        for ident, p in {**self.packages, **self.foreign}.items():
            used = ", ".join(v for _, v in driver.users(self.ui.data, ident))
            state = "Only in this project" if ident in self.foreign else "Switched off" if driver.off(ident) else "Built in" if ident in self.built_in else "In use"
            name = p.get("part", {}).get("name", ident) if isinstance(p.get("part"), dict) else ident
            self.list.insert("", "end", iid=ident, values=(name, ident, p.get("version", "?"), p.get("manufacturer", ""), state, used))
        for path, why in driver.broken():
            self.list.insert("", "end", iid=str(path), values=(path.name, "", "", "", "Cannot be read", why))
        if chosen and self.list.exists(chosen[0]):
            self.list.selection_set(chosen[0])

    def current(self, installed=True):
        found = self.list.selection()
        p = self.packages.get(found[0]) if found else None
        if p is None and found and not installed:
            p = self.foreign.get(found[0])
        if p is None:
            self.ui.error("Choose an installed package first." if installed else "Choose a package first.")
        return p

    def attempt(self, fn, *args):
        try:
            fn(*args)
        except (OSError, ValueError) as exc:
            self.ui.error(exc)
            return False
        self.fill()
        return True

    # ---- actions

    def add(self):
        p = self.current()
        if p:
            UseDialog(self, p)

    def update(self):
        p = self.current()
        if p:
            if not driver.users(self.ui.data, p["id"]):
                return self.ui.error("This project does not use the package.")
            self.attempt(lambda: self.ui.commit(driver.update(self.ui.data, p["id"])))

    def inspect(self):
        p = self.current(False)
        if p:
            show_text(self.ui, f"Package {p.get('id')}", describe(p))

    def boards(self):
        p = self.current()
        if p:
            lines = [f"{name:34} {text}" for name, text in driver.matrix(p)]
            show_text(self.ui, f"Boards for {p['part']['name']}", f"Declared needs: about {p['needs']['ram']} bytes of RAM and {p['needs']['flash']} bytes of flash.\n\n" + "\n".join(lines))

    def create(self):
        PackageDialog(self, driver.new())

    def edit(self):
        p = self.current()
        if p:
            p = deepcopy(p)
            if p["id"] in self.built_in:
                p["id"] = "own." + p["id"].split(".", 1)[1]
            else:
                a, b, c = driver.key(p["version"])
                p["version"] = f"{a}.{b + 1}.0"
            PackageDialog(self, p)

    def bring(self, path=None):
        path = path or filedialog.askopenfilename(parent=self.win, filetypes=[("Driver package", "*.json")])
        if path:
            self.attempt(lambda: driver.install(driver.load(Path(path).read_bytes())))

    def save(self, path=None):
        p = self.current()
        if p:
            path = path or filedialog.asksaveasfilename(parent=self.win, defaultextension=".json", initialfile=f"{p['id']}-{p['version']}.json", filetypes=[("Driver package", "*.json")])
            if path:
                self.attempt(mcu_store.write_atomic, Path(path), driver.dump(p))

    def example(self):
        p = self.current()
        if p and self.ui.discard():
            try:
                d = driver.example(p, self.ui.data["board"])
            except ValueError as exc:
                return self.ui.error(exc)
            self.ui.load(d, None)
            self.ui.clean = {}
            self.ui.refresh()
            self.fill()

    def version(self):
        p = self.current()
        if p:
            found = [x["version"] for x in driver.versions(p["id"])]
            if len(found) < 2:
                return self.ui.error("Only one version is stored.")
            text = simpledialog.askstring("Version", f"Stored: {', '.join(found)}. Use version:", initialvalue=p["version"], parent=self.win)
            if text:
                self.attempt(driver.use, p["id"], text.strip())

    def switch(self):
        p = self.current()
        if p:
            self.attempt(driver.switch, p["id"], driver.off(p["id"]))

    def remove(self):
        p = self.current()
        if p:
            if p["id"] in self.built_in:
                return self.ui.error("A built-in package cannot be removed. You can switch it off.")
            if self.ui.ask("Remove", f"Remove {p['id']} from this computer? Projects keep their own copy. The files stay in the folder drivers\\removed."):
                self.attempt(driver.remove, p["id"])


class UseDialog:
    """Settings of one part. Without an index the part is added with new variables."""

    def __init__(self, owner, p, index=None):
        self.owner, self.p, self.index = owner, p, index
        ui = owner.ui
        old = ui.data["components"][index] if index is not None else {}
        o = old.get("options", {})
        self.win = win = window(ui, ("Settings of " if old else "Add ") + p["part"]["name"], (560, 480))
        body = ttk.Frame(win, padding=16)
        body.pack(fill="both", expand=True)
        footer(body, win, "Apply" if old else "Add", self.accept)
        self.form = f = Form(body)
        f.frame.pack(fill="x")
        f.add("address", "Address", old.get("value") or p["part"]["addresses"][0], p["part"]["addresses"])
        f.add("interval", "Measure every", o.get("interval", str(p["every"])), note=f"ms, from {p['every']}")
        for x in p["parameters"]:
            f.add("param." + x["name"], x["name"], o.get("param." + x["name"], str(x["default"])), note=f"{x['low']} to {x['high']} {x['note']}"[:40])
        if old:
            table = {"Not used": "", **{v["name"]: v["id"] for v in ui.data.get("variables", [])}}
            for v in p["values"]:
                now = o.get("value." + v["name"], "")
                f.add("value." + v["name"], v["name"], now if now in table.values() else "", table)
        f.add("driver", "Use driver", old.get("driver", True), note="off for the wiring only")
        names = ", ".join(f"{v['name']} ({v['unit']})" if v["unit"] else v["name"] for v in p["values"])
        text = "" if old else f"New variables: {names}.\n\n"
        ttk.Label(body, wraplength=510, justify="left", text=f"{text}A failed measurement makes the values unknown.\n\n{p['documentation']}\n\n{p['part']['notes']}").pack(anchor="w", pady=(12, 0))

    def accept(self):
        ui = self.owner.ui
        try:
            v = self.form.get()
            if self.index is None:
                d = driver.component(ui.data, self.p, v["address"], v["driver"])
                c = d["components"][-1]
            else:
                d = deepcopy(ui.data)
                c = d["components"][self.index]
                c.update(value=v["address"], driver=v["driver"])
        except ValueError as exc:
            return ui.error(exc)
        o = c["options"]
        for key, x in v.items():
            if key == "interval" or key.startswith(("param.", "value.")):
                o[key] = x.strip()
                if not o[key] or key == "interval" and o[key] == str(self.p["every"]):
                    del o[key]
        issues = new_errors(ui.data, d)
        if issues:
            return ui.error("\n".join(issues))
        ui.commit(d)
        self.owner.fill()
        self.win.destroy()


class PackageDialog:
    """Editor of one package. It is checked as a whole and tested with typed bytes, without a device."""

    def __init__(self, owner, p):
        self.owner, self.p = owner, p
        ui = owner.ui
        self.win = win = window(ui, "Driver package", (1100, 760))
        body = ttk.Frame(win, padding=12)
        body.pack(fill="both", expand=True)
        footer(body, win, "Install", self.accept)
        left = ttk.Frame(body)
        left.pack(side="left", fill="y", padx=(0, 14))
        self.form = f = Form(left)
        f.frame.pack(fill="x")
        part = p["part"]
        for key, label, value, note in (
            ("id", "Package ID", p["id"], "maker.sensor"), ("version", "Version", p["version"], ""), ("name", "Sensor", part["name"], ""), ("manufacturer", "Maker", p["manufacturer"], ""),
            ("licence", "Licence", p["licence"], ""), ("reference", "Datasheet", part["reference"], "web address"), ("addresses", "Addresses", " ".join(part["addresses"]), "0x44 0x45"),
            ("supply", "Supply", " ".join(f"{x:g}" for x in part["supply"]), "lowest highest V"), ("logic", "Logic", " ".join(f"{x:g}" for x in part["logic"]), "lowest highest V"),
            ("current", "Current", f"{part['current_ma']:g}", "mA"), ("families", "Only boards", ", ".join(p["needs"]["families"]), "empty for all"),
            ("every", "Shortest interval", p["every"], "ms"), ("ram", "RAM", p["needs"]["ram"], "bytes"), ("flash", "Flash", p["needs"]["flash"], "bytes"),
            ("depends", "Needs packages", ", ".join(f"{x['id']} {x['version']}" for x in p["depends"]), ""),
        ):
            f.add(key, label, value, note=note)
        f.add("crc", "Checksum", p["crc"], driver.CRC)
        right = ttk.Frame(body)
        right.pack(side="left", fill="both", expand=True)
        self.boxes = {}
        parameters = "".join(f"{x['name']} {x['low']} {x['high']} {x['default']} {x['note']}".rstrip() + "\n" for x in p["parameters"])
        for key, label, text, height in (
            ("parameters", "Parameters: name lowest highest default note", parameters, 2),
            ("init", "Set up once: write 24 {gain}, wait 20", driver.steps_text(p["init"]), 4),
            ("read", "Measure: write, wait and read 6", driver.steps_text(p["read"]), 5),
            ("values", "Values: " + " ".join(driver.COLUMNS), driver.values_text(p["values"]), 5),
            ("documentation", "Notes for the user", p["documentation"], 3),
        ):
            ttk.Label(right, text=label).pack(anchor="w", pady=(6, 2))
            self.boxes[key] = box = text_box(ui, right, height=height)
            box.configure(state="normal")
            box.insert("1.0", text)
            box.pack(fill="both", expand=True)
        line = ttk.Frame(right)
        line.pack(fill="x", pady=(10, 4))
        ttk.Label(line, text="Offline test, bytes from the device").pack(side="left")
        reads = p["example"].get("reads", [])
        self.reply = tk.StringVar(value=" ".join(f"{b:02X}" for r in reads for b in r))
        ttk.Entry(line, textvariable=self.reply).pack(side="left", fill="x", expand=True, padx=8)
        ttk.Button(line, text="Test", command=self.test).pack(side="left")
        self.outcome = ttk.Label(right, wraplength=640, justify="left")
        self.outcome.pack(anchor="w")

    def package(self):
        v = self.form.get()
        text = {k: b.get("1.0", "end").strip() for k, b in self.boxes.items()}

        def pair(key):
            found = v[key].replace(",", " ").split()
            try:
                low, high = map(float, found)
            except ValueError:
                raise ValueError(f"{key.capitalize()}: use a lowest and a highest voltage.") from None
            return [low, high]

        depends = []
        for item in filter(None, (x.strip() for x in v["depends"].split(","))):
            ident, _, version = item.partition(" ")
            depends.append(dict(id=ident, version=version.strip()))
        try:
            current = float(v["current"])
        except ValueError:
            raise ValueError("Current: use a number of mA, or 0 when it is unknown.") from None
        p = deepcopy(self.p)
        p["part"].update(name=v["name"].strip(), reference=v["reference"].strip(), addresses=v["addresses"].replace(",", " ").split(), supply=pair("supply"), logic=pair("logic"), current_ma=current)
        p.update(
            id=v["id"].strip(), version=v["version"].strip(), manufacturer=v["manufacturer"], licence=v["licence"], documentation=text["documentation"], every=v["every"], crc=v["crc"],
            needs=dict(frameworks=["Arduino"], families=[x.strip() for x in v["families"].split(",") if x.strip()], ram=v["ram"], flash=v["flash"]), depends=depends,
            parameters=driver.parse_parameters(text["parameters"]), init=driver.parse_steps(text["init"], "Set up"), read=driver.parse_steps(text["read"], "Measure"),
            values=driver.parse_values(text["values"]), example={},
        )
        return driver.check(p)

    def replies(self, p):
        words = self.reply.get().replace(",", " ").split()
        if not all(re.fullmatch(r"(0x)?[0-9A-Fa-f]{1,2}", w) for w in words):
            raise ValueError("Type the bytes as hexadecimal numbers, such as 66 0A.")
        data = [int(w, 16) for w in words]
        out = []
        for kind, n in p["read"]:
            if kind == "read":
                out.append(data[:n])
                data = data[n:]
        if data:
            out[-1] += data
        return out

    def test(self):
        try:
            p = self.package()
            got, why = driver.decode(p, self.replies(p))
        except ValueError as exc:
            return self.ui_error(exc)
        self.outcome.configure(text=why or ", ".join(f"{k} = {'unknown, outside its range' if x is None else x}" for k, x in got.items()))

    def ui_error(self, exc):
        self.owner.ui.error(exc)

    def accept(self):
        try:
            p = self.package()
            if self.reply.get().strip():  # A tested answer becomes the example of the package.
                got, why = driver.decode(p, reads := self.replies(p))
                if why:
                    raise ValueError(f"Offline test: {why}")
                p["example"] = dict(reads=reads, values=got)
        except ValueError as exc:
            return self.ui_error(exc)
        if self.owner.attempt(driver.install, p):
            self.win.destroy()
