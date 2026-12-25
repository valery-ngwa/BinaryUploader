"""Windows of the MCU Configurator for existing projects, comparison, export, libraries and own parts."""

import json
import queue
import subprocess
import re
import threading
import tkinter as tk
from copy import deepcopy
from pathlib import Path
from tkinter import filedialog, messagebox, simpledialog, ttk

import mcu_catalog as catalog
import mcu_export
import mcu_import
import mcu_model as model
import mcu_project
import mcu_store
import mcu_sync
from bench_mcu_dialogs import fill, review_changes, show_text, text_box, tree, window
from mcu_devices import BOARDS


class Background:
    """Runs one job at a time in a thread and reports back in the window's own thread."""

    def __init__(self, win):
        self.win = win
        self.results = queue.Queue()
        self.stop = None

    def start(self, work, done):
        self.cancel()
        stop = self.stop = threading.Event()

        def run():
            try:
                self.results.put((stop, done, work(stop.is_set), None))
            except Exception as exc:  # Shown to the user by done.
                self.results.put((stop, done, None, exc))

        threading.Thread(target=run, daemon=True).start()
        self.win.after(60, self.poll)

    def cancel(self):
        if self.stop:
            self.stop.set()
        self.stop = None

    def poll(self):
        if not self.win.winfo_exists():
            return
        try:
            stop, done, result, exc = self.results.get_nowait()
        except queue.Empty:
            if self.stop:
                self.win.after(60, self.poll)
            return
        if stop is self.stop:
            self.stop = None
            done(result, exc)
        elif self.stop:
            self.win.after(60, self.poll)


def pair(parent, label, width=30, values=()):
    ttk.Label(parent, text=label).pack(side="left", padx=(0, 6))
    box = ttk.Combobox(parent, state="readonly", width=width, values=list(values))
    box.pack(side="left", padx=(0, 14))
    return box


class ImportWindow:
    """Read an existing project, review what was found and turn the accepted part into a draft."""

    def __init__(self, ui, path=None):
        self.ui = ui
        self.path = None
        self.roots, self.scan = [], None
        self.chosen, self.values = set(), {}
        self.win = window(ui, "Import existing project", (1120, 760))
        self.job = Background(self.win)
        body = ttk.Frame(self.win, padding=14)
        body.pack(fill="both", expand=True)
        top = ttk.Frame(body)
        top.pack(fill="x")
        ttk.Button(top, text="Choose folder...", command=self.browse).pack(side="left")
        self.where = ttk.Label(top, text="The folder is only read. Nothing in it runs or changes.")
        self.where.pack(side="left", padx=10)
        line = ttk.Frame(body)
        line.pack(fill="x", pady=8)
        self.project = pair(line, "Project", 34)
        self.target = pair(line, "Target", 22)
        self.board = pair(line, "Board", 34)
        self.names = {b.name: k for k, b in BOARDS.items()}
        for box in (self.project, self.target, self.board):
            box.bind("<<ComboboxSelected>>", self.changed)
        line = ttk.Frame(body)
        line.pack(fill="x")
        self.show = pair(line, "Show", 16, ["All", *(mcu_import.CONFIRMED, mcu_import.INFERRED, mcu_import.UNRESOLVED, mcu_import.CONFLICT)])
        self.show.set("All")
        self.show.bind("<<ComboboxSelected>>", lambda e: self.fill())
        self.state = ttk.Label(line)
        self.state.pack(side="left")
        self.table = tree(
            body, {"use": ("Use", 60), "text": ("Found", 430), "status": ("Status", 100), "place": ("Where", 420)}, 13
        )
        self.table.panel.pack(fill="both", expand=True, pady=8)
        self.table.bind("<<TreeviewSelect>>", self.detail)
        self.table.bind("<Double-1>", lambda e: self.toggle())
        self.table.bind("<space>", lambda e: self.toggle())
        self.box = text_box(ui, body, height=11)
        self.box.pack(fill="both", expand=True)
        actions = ttk.Frame(body)
        actions.pack(fill="x", pady=(10, 0))
        for text, fn in (("Use / leave out", self.toggle), ("Correct...", self.correct), ("Open in editor", self.open_editor), ("Not covered...", self.gaps), ("Save report...", self.report)):
            ttk.Button(actions, text=text, command=fn).pack(side="left", padx=(0, 8))
        ttk.Button(actions, text="Close", command=self.win.destroy).pack(side="right")
        self.accept_button = ttk.Button(actions, text="Create draft", style="Primary.TButton", command=self.accept)
        self.accept_button.pack(side="right", padx=8)
        self.accept_button.state(["disabled"])
        self.win.bind("<Destroy>", lambda e: self.job.cancel() if e.widget is self.win else None)
        if path:
            self.open(path)

    def browse(self):
        path = filedialog.askdirectory(parent=self.win, title="Existing firmware project")
        if path:
            self.open(path)

    def open(self, path):
        self.path = Path(path)
        self.where.configure(text=str(self.path))
        self.state.configure(text="Reading the folder...")

        def done(result, exc):
            if exc:
                return self.state.configure(text=str(exc))
            self.roots = result
            names = [f"{r.path or self.path.name} ({r.kind})" for r in result]
            self.project.configure(values=names)
            self.target.set("")
            self.board.set("")
            if not names:
                self.scan = None
                self.fill()
                return self.state.configure(text="No supported firmware project was found in this folder.")
            self.project.set(names[0])
            if len(names) > 1:
                self.state.configure(text=f"{len(names)} independent projects. Choose one.")
            self.changed(None)

        self.job.start(lambda stop: mcu_import.discover(mcu_import.Folder(path, stop)), done)

    def changed(self, event):
        if not self.roots:
            return
        root = self.roots[self.project.current()]
        if event is None or event.widget is self.project:
            self.target.configure(values=root.targets)
            self.target.set(root.targets[0])
            self.board.set("")
        elif event.widget is self.target:
            self.board.set("")
        self.scan = None
        self.accept_button.state(["disabled"])
        self.state.configure(text="Analysing...")
        target, board = self.target.get(), self.names.get(self.board.get(), "")
        self.job.start(
            lambda stop: mcu_import.scan(mcu_import.Folder(self.path, stop), root, target, board), self.scanned
        )

    def scanned(self, scan, exc):
        if exc:
            return self.state.configure(text=str(exc) or type(exc).__name__)
        self.scan = scan
        self.values = {}
        self.chosen = {f.key for f in scan.findings if mcu_import.selectable(f) and f.area != "Setting" or "clock" in f.value}
        self.board.configure(values=[BOARDS[k].name for k in scan.boards or BOARDS])
        if scan.board:
            self.board.set(BOARDS[scan.board].name)
        self.fill()

    def fill(self):
        self.table.delete(*self.table.get_children())
        findings = self.scan.findings if self.scan else []
        for i, f in enumerate(findings):
            if self.show.get() in ("All", f.status):
                usable = bool(f.value) and (mcu_import.selectable(f) or f.key in self.values)
                use = "Yes" if f.key in self.chosen else "No" if usable else ""
                note = " (corrected)" if f.key in self.values else ""
                self.table.insert("", "end", iid=str(i), values=(use, f.text + note, f.status, f.place))
        if self.scan:
            self.check()
        else:
            fill(self.box, "")

    def check(self):
        s = self.scan
        text = f"{len(s.read)} source files read, {len(s.gaps)} gaps. "
        ready = bool(s.board) and s.framework in BOARDS[s.board].frameworks
        if s.board and not ready:
            text += f"{s.framework or 'This framework'} is not supported for this board. You can inspect the project only."
        elif ready:
            errors = [m for level, _, m in model.validate(self.draft()) if level == "Error"]
            text += f"{len(errors)} problems to solve in the draft. " + (errors[0] if errors else "")
        else:
            text += "Choose the board to see the pins."
        self.state.configure(text=text[:170])
        self.accept_button.state(["!disabled" if ready else "disabled"])

    def draft(self):
        name = re.sub(r"\W", "_", self.path.name if not self.scan.root.path else self.scan.root.path.rsplit("/", 1)[-1])
        name = name if model.valid_label(name) else "Imported"
        return mcu_import.draft(self.scan, self.chosen, self.values, name)

    def current(self):
        selected = self.table.selection()
        return self.scan.findings[int(selected[0])] if selected and self.scan else None

    def detail(self, event=None):
        f = self.current()
        if f is None:
            return
        out = [f"{f.status}. {f.note}".strip()]
        if f.key in self.values:
            out.append(f"Corrected from {json.dumps(f.value)} to {json.dumps(self.values[f.key])}")
        if f.needs:
            out.append("Needs: " + ", ".join(k.partition(":")[2] for k in f.needs))
        for path, line, text in f.where:
            out.append(f"\n{path}:{line}")
            source = self.around(path, line)
            out.append(source or "  " + text)
        fill(self.box, "\n".join(out))

    def around(self, path, line):
        try:
            lines = (self.path / path).read_text(encoding="utf8", errors="replace").splitlines()
        except OSError:
            return ""
        first = max(0, line - 3)
        return "\n".join(
            f"{'>' if n == line else ' '} {n:5}  {mcu_import.redact(text)}" for n, text in enumerate(lines[first : line + 2], first + 1)
        )

    def toggle(self):
        f = self.current()
        if f is None:
            return "break"
        if not f.value or not (mcu_import.selectable(f) or f.key in self.values):
            self.ui.error_info("This finding needs a correction before it can be used.")
            return "break"
        if f.key in self.chosen:
            # What depends on it goes too.
            gone = {f.key}
            while more := {x.key for x in self.scan.findings if x.key in self.chosen - gone and gone & set(x.needs)}:
                gone |= more
            self.chosen -= gone
        else:
            self.chosen |= {f.key, *(k for k in f.needs if (n := self.scan.get(k)) and mcu_import.selectable(n))}
        self.refill(f)
        return "break"

    def refill(self, f):
        self.fill()
        iid = str(self.scan.findings.index(f))
        if self.table.exists(iid):
            self.table.selection_set(iid)
            self.table.focus(iid)

    def correct(self):
        f = self.current()
        if f is None or not self.scan.board:
            return
        value = dict(self.values.get(f.key, f.value))
        b = BOARDS[self.scan.board]
        if f.key.startswith("duty:"):
            duty = simpledialog.askinteger("Start duty", "Duty at start-up in percent", parent=self.win, minvalue=0, maxvalue=100)
            if duty is None:
                return
            value = dict(duty=duty)
        elif f.key.startswith("pin:") or f.key.startswith("call:"):
            value = PinValue(self, b, value).result
        elif f.key.startswith("bus:") and value.get("pins"):
            text = simpledialog.askstring("Bus pins", " / ".join(model.roles(value["bus"])) + ", separated by commas",
                                          initialvalue=", ".join(value["pins"]), parent=self.win)
            if not text:
                return
            value["pins"] = [p.strip().upper() for p in text.split(",")]
            if len(value["pins"]) != len(model.roles(value["bus"])) or set(value["pins"]) - set(b.pins):
                return self.ui.error("Use pins of this board, one for each signal.")
        else:
            return self.ui.error_info("Set this up in the configurator after the import.")
        if not value:
            return
        self.values[f.key] = value
        if not f.value:
            f.value = dict(value)
        self.chosen.add(f.key)
        self.refill(f)

    def open_editor(self):
        f = self.current()
        if f and f.where:
            path, line = f.where[0][:2]
            self.ui.desk.start(self.path, self.path / path, line)

    def gaps(self):
        if self.scan:
            text = "A pin without a finding is not proven to be free.\n\n" + ("\n".join(self.scan.gaps) or "Nothing was skipped.")
            show_text(self.ui, "Not covered by this analysis", text)

    def report(self):
        if not self.scan:
            return
        path = filedialog.asksaveasfilename(parent=self.win, defaultextension=".txt", initialfile="import-report.txt")
        if path:
            try:
                Path(path).write_text(mcu_import.report(self.scan), encoding="utf8")
            except OSError as exc:
                self.ui.error(exc)

    def accept(self):
        scan, path = self.scan, self.path

        def done(folder, exc):
            if exc or any(folder.digests.get(n) != v for n, v in scan.digests.items()):
                if exc:
                    return self.ui.error(exc)
                # Same project, target and board, with the files as they are now.
                self.changed(type("Again", (), {"widget": self.board})())
                return self.state.configure(text="Files changed since the analysis. Reading them again.")
            d = self.draft()
            if not self.ui.discard():
                return
            mcu_sync.remember(d, scan, path)
            self.ui.load(d, None)
            self.ui.clean = {}  # Not saved yet.
            self.win.destroy()
            self.ui.app.status.configure(text="Imported as a new draft. The original folder was not changed.")

        def again(stop):
            folder = mcu_import.Folder(path, stop)
            for name in scan.digests:
                folder.read(name)
            return folder

        self.job.start(again, done)


class PinValue:
    """Small form for the pin, mode and name of a finding."""

    def __init__(self, owner, b, value):
        self.result = None
        win = self.win = window(owner.ui, "Correct pin")
        win.transient(owner.win)
        body = ttk.Frame(win, padding=14)
        body.pack()
        self.boxes = {}
        for i, (key, label, values) in enumerate(
            (("pin", "Pin", b.pins), ("mode", "Mode", ["Input", "Output", "Open drain", "PWM", "ADC", "Touch"]), ("label", "Name", None))
        ):
            ttk.Label(body, text=label).grid(row=i, column=0, sticky="w", pady=4)
            box = ttk.Combobox(body, values=values, state="readonly") if values else ttk.Entry(body)
            box.grid(row=i, column=1, padx=8, sticky="ew")
            text = value.get(key, "")
            box.set(text) if values else box.insert(0, text)
            self.boxes[key] = box
        self.value = value
        ttk.Button(body, text="Apply", command=self.accept).grid(row=3, column=1, sticky="e", pady=(10, 0))
        self.owner = owner
        win.grab_set()
        owner.win.wait_window(win)

    def accept(self):
        got = {k: b.get().strip() for k, b in self.boxes.items()}
        if not got["pin"] or not got["mode"] or got["label"] and not model.valid_label(got["label"]):
            return self.owner.ui.error("Choose a pin and a mode. A name starts with a letter and has no spaces.")
        self.result = {k: v for k, v in {**self.value, **got}.items() if k != "modes"}
        self.win.destroy()


class CompareWindow:
    """Last agreed value, value on disk and value in the draft, side by side."""

    def __init__(self, ui, folder=None):
        self.ui = ui
        self.folder = folder
        self.record = None if folder else mcu_sync.recall(ui.data)
        self.rows, self.taken, self.scan = [], set(), None
        self.win = window(ui, "Compare changes", (1080, 640))
        self.job = Background(self.win)
        body = ttk.Frame(self.win, padding=14)
        body.pack(fill="both", expand=True)
        source = folder or (self.record and Path(self.record["path"]) / self.record["root"])
        ttk.Label(body, text=str(source), font=("Segoe UI", 11, "bold")).pack(anchor="w")
        self.state = ttk.Label(body, wraplength=1020, text="Comparing...")
        self.state.pack(anchor="w", pady=(4, 8))
        columns = {"take": ("Take", 60), "name": ("Setting", 230), "agreed": ("Last agreed", 170), "disk": ("On disk", 170),
                   "here": ("Here", 170), "state": ("State", 170)}
        self.table = tree(body, columns, 15)
        self.table.panel.pack(fill="both", expand=True)
        self.table.bind("<Double-1>", lambda e: self.toggle())
        self.table.bind("<space>", lambda e: self.toggle())
        self.table.bind("<<TreeviewSelect>>", self.detail)
        self.info = ttk.Label(body, wraplength=1020)
        self.info.pack(anchor="w", pady=6)
        actions = ttk.Frame(body)
        actions.pack(fill="x", pady=(8, 0))
        ttk.Button(actions, text="Take from disk / leave", command=self.toggle).pack(side="left")
        ttk.Button(actions, text="Compare again", command=self.run).pack(side="left", padx=8)
        ttk.Button(actions, text="Close", command=self.win.destroy).pack(side="right")
        self.take_button = ttk.Button(actions, text="Import into draft", style="Primary.TButton", command=self.accept)
        self.take_button.pack(side="right", padx=8)
        if folder:
            ttk.Button(actions, text="Apply draft to project...", command=self.apply).pack(side="right")
        self.win.bind("<Destroy>", lambda e: self.job.cancel() if e.widget is self.win else None)
        self.run()

    def run(self):
        draft = deepcopy(self.ui.data)
        self.take_button.state(["disabled"])
        self.state.configure(text="Comparing...")
        if self.folder:
            work = lambda stop: mcu_sync.compare_export(self.folder, draft, stop)
        else:
            work = lambda stop: mcu_sync.compare_import(self.record, draft, stop)
        self.job.start(work, self.done)

    def done(self, result, exc):
        if exc:
            return self.state.configure(text=str(exc) or type(exc).__name__)
        self.rows, self.scan = result
        # Only edits on disk that nothing here contradicts are proposed. Everything else waits for a choice.
        self.taken = {i for i, r in enumerate(self.rows) if r.state == mcu_sync.DISK}
        self.fill()

    def fill(self):
        self.table.delete(*self.table.get_children())
        shown = lambda v: "" if v is None else v if isinstance(v, str) else json.dumps(v)
        for i, r in enumerate(self.rows):
            take = "Yes" if i in self.taken else "No" if r.state in self.possible else ""
            name = r.name + (f": {r.field}" if r.field else "")
            self.table.insert("", "end", iid=str(i), values=(take, name, shown(r.agreed), shown(r.disk), shown(r.here), r.state))
        open_ = sum(r.state == mcu_sync.BOTH for r in self.rows)
        if not self.rows:
            text = "No differences. Nothing needs to be written."
        else:
            text = f"{len(self.rows)} difference{'s' * (len(self.rows) != 1)}, {open_} changed on both sides. Importing changes only the draft, never the files."
        if self.scan and self.scan.gaps:
            text += f" {len(self.scan.gaps)} gaps in the analysis."
        self.state.configure(text=text)
        self.take_button.state(["!disabled" if self.taken else "disabled"])

    possible = (mcu_sync.DISK, mcu_sync.BOTH, mcu_sync.ADDED, mcu_sync.MISSING)

    def detail(self, event=None):
        r = self.current()
        if r is None:
            return
        texts = {
            mcu_sync.MISSING: "Nothing is deleted unless you take this row. The setting may have moved to code that cannot be read.",
            mcu_sync.BOTH: "Take the disk value, or leave the row to keep yours.",
            mcu_sync.HERE: "This is written when you export the draft.",
        }
        where = f" {r.finding.place}" if r.finding else ""
        self.info.configure(text=texts.get(r.state, "") + where)

    def current(self):
        selected = self.table.selection()
        return self.rows[int(selected[0])] if selected else None

    def toggle(self):
        r = self.current()
        if r is not None and r.state in self.possible:
            i = self.rows.index(r)
            self.taken ^= {i}
            self.fill()
            self.table.selection_set(str(i))
        return "break"

    def accept(self):
        rows = [self.rows[i] for i in sorted(self.taken)]
        try:
            d = mcu_sync.take(self.ui.data, rows)
        except ValueError as exc:
            return self.ui.error(exc)
        old = {m for level, _, m in model.validate(self.ui.data) if level == "Error"}
        new = [f"{p} {m}".strip() for level, p, m in model.validate(d) if level == "Error" and m not in old]
        if new and not messagebox.askyesno(
            "New problems", "With these values the draft has new problems:\n\n" + "\n".join(new[:8]) + "\n\nImport anyway?", parent=self.win
        ):
            return
        self.ui.commit(d)
        if self.record:
            self.record = mcu_sync.advance(self.record, self.scan, rows, self.ui.data)
            mcu_sync.write(self.ui.data["project_id"], self.record)
        self.run()

    def apply(self):
        self.ui.output = Path(self.folder)
        if self.ui.export():
            self.run()


def compare_changes(ui):
    """Compare with the exported folder, or with the project that was imported."""
    folder = ui.output
    if not folder and not mcu_sync.recall(ui.data):
        folder = filedialog.askdirectory(parent=ui.win, title="Exported project to compare with")
        if not folder:
            return None
    return CompareWindow(ui, Path(folder) if folder else None)


class ExportWindow:
    """Choose what to export, which part of the project, and where."""

    MODES = {
        "Complete project, one source file": "",
        "Complete project, separate modules": mcu_export.MODULES,
        "Library for another application": "library",
        "Arduino IDE sketch": "sketch",
        "Documents only": "documents",
    }

    def __init__(self, ui):
        self.ui = ui
        self.gone = set()
        self.win = window(ui, "Export project", (980, 700))
        body = ttk.Frame(self.win, padding=14)
        body.pack(fill="both", expand=True)
        b = ui.board
        ttk.Label(body, text=f"{ui.data['name']} / {b.name} / {ui.data['framework']}", font=("Segoe UI", 11, "bold")).pack(anchor="w")
        line = ttk.Frame(body)
        line.pack(fill="x", pady=8)
        self.mode = pair(line, "Export as", 38, self.MODES)
        layout = ui.data.get("layout", "")
        self.mode.set(next(k for k, v in self.MODES.items() if v == layout))
        self.mode.bind("<<ComboboxSelected>>", lambda e: self.refresh())
        self.state = ttk.Label(body, wraplength=920)
        self.state.pack(anchor="w")
        both = ttk.Panedwindow(body, orient="horizontal")
        both.pack(fill="both", expand=True, pady=8)
        self.items = tree(both, {"use": ("Use", 50), "name": ("Part of the project", 220), "why": ("Needed by", 150)}, 16)
        self.files = tree(both, {"name": ("File", 270), "who": ("Belongs to", 120)}, 16)
        both.add(self.items.panel, weight=1)
        both.add(self.files.panel, weight=1)
        self.items.bind("<Double-1>", lambda e: self.toggle())
        self.items.bind("<space>", lambda e: self.toggle())
        self.files.bind("<Double-1>", self.view)
        actions = ttk.Frame(body)
        actions.pack(fill="x")
        ttk.Button(actions, text="Use / leave out", command=self.toggle).pack(side="left")
        ttk.Button(actions, text="Close", command=self.win.destroy).pack(side="right")
        self.go = ttk.Button(actions, text="Export...", style="Primary.TButton", command=self.accept)
        self.go.pack(side="right", padx=8)
        self.refresh()

    def data(self):
        d = mcu_project.fill_ids(deepcopy(self.ui.data))
        if self.kind in ("library", "sketch") and self.gone:
            d, _ = mcu_export.without(d, self.gone)
        if self.kind in ("", mcu_export.MODULES):
            d.pop("layout", None)
            if self.kind:
                d["layout"] = self.kind
        return d

    def content(self, d):
        import mcu_codegen

        if self.kind == "library":
            return mcu_export.library(d)
        if self.kind == "sketch":
            return mcu_export.sketch(d)
        if self.kind == "documents":
            return mcu_export.documents(d, "")
        out = mcu_codegen.files(d)
        return {**out, **mcu_export.documents(d)} if self.kind else out

    def refresh(self):
        self.kind = self.MODES[self.mode.get()]
        d = mcu_project.fill_ids(deepcopy(self.ui.data))
        partial = self.kind in ("library", "sketch")
        if not partial:
            self.gone = set()
        self.items.delete(*self.items.get_children())
        graph = mcu_export.needs(d)
        names = {}
        for kind, key, c in mcu_project.objects(d):
            if kind == "message":
                continue  # Part of its protocol.
            names[c["id"]] = c.get("label") or c.get("name") or (c["profile"]["name"] if "profile" in c else c.get("type")) or key
        for ident, name in names.items():
            users = [names[i] for i, wanted in graph.items() if ident in wanted and i not in self.gone]
            self.items.insert("", "end", iid=ident, values=("No" if ident in self.gone else "Yes", name, ", ".join(users)))
        self.files.delete(*self.files.get_children())
        self.output = {}
        try:
            self.output = self.content(self.data())
            note = {
                "library": "Your application keeps its own setup and loop. INTEGRATION.md shows the two calls it needs.",
                "sketch": "Install the libraries listed in README.md first.",
                "documents": "Pinout, wiring, parts and settings. This also works while the project has open problems.",
                mcu_export.MODULES: "Generated files are separate from your code. Builds from the toolbar use this layout too.",
            }.get(self.kind, "The layout of earlier versions.")
        except ValueError as exc:
            note = "Not possible yet.\n" + "\n".join(str(exc).split("\n")[:4])
        mine = mcu_export.owned(self.output)
        for name in sorted(self.output):
            self.files.insert("", "end", iid=name, values=(name, "You" if name in mine or name == "src/user.h" else "Bench Flasher"))
        self.state.configure(text=note + ("" if partial else " All parts of the project are exported."))
        self.go.state(["!disabled" if self.output else "disabled"])

    def toggle(self):
        selected = self.items.selection()
        if not selected or self.kind not in ("library", "sketch"):
            return "break"
        ident = selected[0]
        d = mcu_project.fill_ids(deepcopy(self.ui.data))
        if ident in self.gone:
            graph, back = mcu_export.needs(d), [ident]
            while back:
                i = back.pop()
                if i in self.gone:
                    self.gone.discard(i)
                    back += graph[i]
        else:
            self.gone = mcu_export.without(d, self.gone | {ident})[1]
        self.refresh()
        self.items.selection_set(ident)
        return "break"

    def view(self, event=None):
        selected = self.files.selection()
        if selected and isinstance(self.output[selected[0]], str):
            show_text(self.ui, selected[0], self.output[selected[0]])

    def accept(self):
        import mcu_codegen

        ui, kind = self.ui, self.kind
        if kind in ("", mcu_export.MODULES):
            if kind != ui.data.get("layout", ""):
                d = {k: v for k, v in ui.data.items() if k != "layout"}
                ui.commit({**d, "layout": kind} if kind else d)
            if ui.export(True):
                self.win.destroy()
            return
        base = filedialog.askdirectory(parent=self.win, title="Folder that will contain the export")
        if not base:
            return
        folder = Path(base) / (ui.data["name"] + ("_documents" if kind == "documents" else ""))
        try:
            if kind == "documents":
                if folder.exists() and any(folder.iterdir()):
                    raise ValueError(f"{folder} is not empty. Choose another folder.")
                writes = {n: t if isinstance(t, bytes) else mcu_store.encode(t) for n, t in self.output.items()}
                mcu_store.apply(folder, writes, {n: "" for n in writes})
            else:
                if not ui.recover_write(folder):
                    return
                again = lambda resolve: mcu_codegen.plan(self.data(), folder, resolve, self.content(self.data()))
                todo = again({})
                if todo.updates or todo.problems:
                    todo = review_changes(ui, todo, again)
                    if not todo:
                        return
                mcu_codegen.apply(todo)
        except (OSError, ValueError) as exc:
            return ui.error(exc)
        ui.app.status.configure(text=f"Exported {folder}")
        self.win.destroy()


class LibraryWindow:
    """Libraries the project asks for, why, and what a build has installed."""

    def __init__(self, ui):
        self.ui = ui
        self.newest = {}
        self.win = window(ui, "Project libraries", (960, 520))
        self.job = Background(self.win)
        body = ttk.Frame(self.win, padding=14)
        body.pack(fill="both", expand=True)
        ttk.Label(body, text="A build downloads missing libraries into the exported project. This window only changes which version is asked for.", wraplength=900).pack(anchor="w")
        columns = {"name": ("Library", 330), "by": ("Needed by", 200), "installed": ("Installed", 90), "newest": ("Newest", 90), "state": ("State", 200)}
        self.table = tree(body, columns, 12)
        self.table.panel.pack(fill="both", expand=True, pady=8)
        self.state = ttk.Label(body, wraplength=900)
        self.state.pack(anchor="w")
        actions = ttk.Frame(body)
        actions.pack(fill="x", pady=(8, 0))
        for text, fn in (("Add...", self.add), ("Change version...", self.version), ("Remove", self.remove), ("Look for newer versions", self.look)):
            ttk.Button(actions, text=text, command=fn).pack(side="left", padx=(0, 8))
        ttk.Button(actions, text="Close", command=self.win.destroy).pack(side="right")
        self.fill()

    def fill(self):
        d = self.ui.data
        self.items = catalog.requirements(d, BOARDS[d["board"]])
        found = catalog.installed(self.ui.output, d["board"])
        self.table.delete(*self.table.get_children())
        for i, (text, owners, others) in enumerate(self.items):
            name = catalog.package(text)
            here, new = found.get(name, ""), self.newest.get(name, "")
            wanted = catalog.version(text)
            exact = re.fullmatch(r"[\d.]+", wanted)
            state = "Requested in several versions" if others else "Missing until the next build" if not here else "Installed"
            if here and exact and here != wanted:
                state = "The next build changes the version"
            if new and new != "?" and exact and new != wanted:
                state += ", newer version exists"
            self.table.insert("", "end", iid=str(i), values=(text, ", ".join(owners), here, new, state))
        self.state.configure(text="No libraries are needed." if not self.items else "" if d["framework"] == "Arduino" else "Libraries are only added to Arduino projects.")

    def current(self):
        selected = self.table.selection()
        return self.items[int(selected[0])] if selected else None

    def put(self, old, text):
        libraries = [x for x in self.ui.data.get("libraries", []) if catalog.package(x) != catalog.package(old or text)]
        if text:
            try:
                libraries.append(catalog.check_library(text.strip()))
            except ValueError as exc:
                return self.ui.error(exc)
        d = {k: v for k, v in self.ui.data.items() if k != "libraries"}
        self.ui.commit({**d, "libraries": libraries} if libraries else d)
        self.fill()

    def add(self):
        text = simpledialog.askstring("Library", "owner/name@version, as in the PlatformIO registry", parent=self.win)
        if text:
            self.put(None, text)

    def version(self):
        item = self.current()
        if not item:
            return
        old = item[0]
        text = simpledialog.askstring("Library version", "Library and version. Your choice wins over the version of a driver.", initialvalue=old, parent=self.win)
        if text and catalog.package(text) == catalog.package(old):
            self.put(old, text)

    def remove(self):
        item = self.current()
        if not item:
            return
        if "Project" not in item[1]:
            return self.ui.error_info("A part of the project needs this library. Remove the part or turn its driver off.")
        self.put(item[0], "")

    def look(self):
        names = [t.split("@")[0].strip() for t, _, _ in self.items if "/" in t and not t.startswith("https://")]
        program = self.ui.app.pio_path.get()
        if not names:
            return
        if not program:
            return self.state.configure(text="Set the PlatformIO path in the main window first.")
        self.state.configure(text="Asking the PlatformIO registry...")

        def work(stop):
            out = {}
            for name in names:
                if stop():
                    break
                flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
                r = subprocess.run([program, "pkg", "show", name, "--type", "library"], capture_output=True, timeout=60, creationflags=flags)
                text = r.stdout.decode("utf8", "replace")
                found = re.search(r"(?m)^Library\W+([\d.]+)\b", text)
                out[catalog.package(name)] = found.group(1) if found else "?"
            return out

        def done(result, exc):
            if exc:
                return self.state.configure(text=f"The registry could not be asked: {exc}")
            self.newest = result
            self.fill()
            failed = [n for n, v in result.items() if v == "?"]
            self.state.configure(text="No answer for: " + ", ".join(failed) if failed else "Versions were read from the registry just now.")

        self.job.start(work, done)


class CustomPart:
    """Add or change a part that uses a wiring profile."""

    def __init__(self, ui, index=None):
        self.ui, self.index = ui, index
        self.item = deepcopy(ui.data["components"][index]) if index is not None else None
        self.win = window(ui, "Custom part", (620, 640))
        body = self.body = ttk.Frame(self.win, padding=14)
        body.pack(fill="both", expand=True)
        line = ttk.Frame(body)
        line.pack(fill="x")
        self.choice = pair(line, "Profile", 34)
        self.choice.bind("<<ComboboxSelected>>", lambda e: self.show())
        if self.item:
            self.choice.configure(state="disabled")
        line = ttk.Frame(body)
        line.pack(fill="x", pady=8)
        for text, fn in (("New profile...", self.create), ("Import...", self.load), ("Export...", self.save), ("Delete profile", self.delete)):
            ttk.Button(line, text=text, command=fn).pack(side="left", padx=(0, 6))
        self.form = ttk.Frame(body)
        self.form.pack(fill="both", expand=True)
        actions = ttk.Frame(body)
        actions.pack(fill="x")
        ttk.Button(actions, text="Cancel", command=self.win.destroy).pack(side="right")
        ttk.Button(actions, text="Apply" if self.item else "Add part", style="Primary.TButton", command=self.accept).pack(side="right", padx=8)
        self.reload(self.item["profile"]["name"] if self.item else None)

    def reload(self, name=None):
        try:
            mine = catalog.own()
        except ValueError as exc:
            self.ui.error(exc)
            mine = []
        self.mine = mine
        self.profiles = {p["name"]: p for p in [*catalog.BUILT_IN, *mine]}
        if self.item:
            self.profiles[self.item["profile"]["name"]] = self.item["profile"]  # The version the project uses.
        self.choice.configure(values=list(self.profiles))
        self.choice.set(name if name in self.profiles else next(iter(self.profiles)))
        self.show()

    def show(self):
        for w in self.form.winfo_children():
            w.destroy()
        p = self.profile = self.profiles[self.choice.get()]
        d = self.ui.data
        text = f"Supply {p['supply'][0]:g} to {p['supply'][1]:g} V, logic {p['logic'][0]:g} to {p['logic'][1]:g} V"
        text += f", {p['current_ma']:g} mA" if p["current_ma"] else ", current not known"
        ttk.Label(self.form, text=text + ("\n" + p["notes"] if p["notes"] else ""), wraplength=570).grid(columnspan=2, sticky="w", pady=(0, 8))
        self.pins = {}
        options = (self.item or {}).get("options", {})
        shown = dict(type=catalog.CUSTOM, profile=p, options=options)
        free = [x for x in self.ui.board.pins if x not in d["pins"] and x not in model.signals(d) and x not in self.ui.board.reserved]
        for row, (name, mode, pin, optional) in enumerate(catalog.wires(d, shown), 1):
            ttk.Label(self.form, text=name + (" (optional)" if optional else "")).grid(row=row, column=0, sticky="w", pady=3)
            if mode in catalog.GPIO:
                fits = [x for x, c in d["pins"].items() if c["mode"] == mode]
                box = ttk.Combobox(self.form, values=["", *fits, *free], state="readonly")
                box.set(pin)
                self.pins[name] = box
            else:
                state = pin or ("Enable a bus first" if mode in catalog.BUS else "Not a GPIO")
                box = ttk.Label(self.form, text=f"{mode}: {state}")
            box.grid(row=row, column=1, sticky="ew", padx=10)
        self.form.columnconfigure(1, weight=1)
        self.address = None
        if p["addresses"]:
            ttk.Label(self.form, text="Address").grid(row=99, column=0, sticky="w")
            self.address = ttk.Combobox(self.form, values=p["addresses"], state="readonly")
            self.address.set((self.item or {}).get("value") or p["addresses"][0])
            self.address.grid(row=99, column=1, sticky="ew", padx=10)
        ttk.Label(self.form, text="Free pins are set up with the mode that the part needs. Only the wiring is covered: no driver code is added.", wraplength=570).grid(row=100, columnspan=2, sticky="w", pady=10)

    def accept(self):
        item = {**(self.item or {}), "type": catalog.CUSTOM, "pin": "", "driver": False, "profile": deepcopy(self.profile)}
        item["value"] = self.address.get() if self.address else ""
        item["options"] = {"wire." + n: b.get() for n, b in self.pins.items() if b.get()}
        d = deepcopy(self.ui.data)
        if self.index is not None:
            d["components"].pop(self.index)
        d = catalog.connect(d, item)
        if self.index is not None:
            d["components"].insert(self.index, d["components"].pop())
        self.win.destroy()
        self.ui.commit(d)

    def store(self, p):
        try:
            catalog.check_profile(p)
            if p["name"] in {x["name"] for x in catalog.BUILT_IN}:
                raise ValueError("A built-in profile has this name. Choose another one.")
            old = next((x for x in self.mine if x["name"] == p["name"]), None)
            if old:
                if old == p:
                    return True
                p = dict(p, version=max(p["version"], old["version"] + 1))
            catalog.keep([x for x in self.mine if x["name"] != p["name"]] + [p])
        except (OSError, ValueError) as exc:
            self.ui.error(exc)
            return False
        self.reload(p["name"])
        return True

    def create(self):
        ProfileForm(self)

    def load(self):
        path = filedialog.askopenfilename(parent=self.win, filetypes=[("Part profile", "*.json")])
        if path:
            try:
                p = json.loads(Path(path).read_text(encoding="utf-8-sig"))
            except (OSError, ValueError) as exc:
                return self.ui.error(exc)
            self.store(p)

    def save(self):
        path = filedialog.asksaveasfilename(parent=self.win, defaultextension=".json", initialfile="part.json")
        if path:
            try:
                Path(path).write_text(json.dumps(self.profile, indent=2), encoding="utf8")
            except OSError as exc:
                self.ui.error(exc)

    def delete(self):
        name = self.choice.get()
        if name not in {p["name"] for p in self.mine}:
            return self.ui.error_info("Only your own profiles can be deleted.")
        if messagebox.askyesno("Delete profile", f"Delete {name}? Projects that use it keep their copy.", parent=self.win):
            catalog.keep([p for p in self.mine if p["name"] != name])
            self.reload()


class ProfileForm:
    """Define an own part profile. Starts from the profile that is shown."""

    def __init__(self, owner):
        self.owner = owner
        p = owner.profile
        self.win = window(owner.ui, "Part profile", (640, 620))
        self.win.transient(owner.win)
        body = ttk.Frame(self.win, padding=14)
        body.pack(fill="both", expand=True)
        body.columnconfigure(1, weight=1)
        self.boxes = {}
        span = lambda v: f"{v[0]:g} - {v[1]:g}"
        fields = (
            ("name", "Name", p["name"] + " (own)"), ("supply", "Supply in V", span(p["supply"])), ("logic", "Logic in V", span(p["logic"])),
            ("current_ma", "Current in mA, 0 = unknown", f"{p['current_ma']:g}"), ("addresses", "I2C addresses", ", ".join(p["addresses"])),
            ("library", "Library", p["library"]), ("reference", "Data sheet address", p["reference"]), ("notes", "Notes", p["notes"]),
        )
        for i, (key, label, value) in enumerate(fields):
            ttk.Label(body, text=label).grid(row=i, column=0, sticky="w", pady=3)
            box = self.boxes[key] = ttk.Entry(body)
            box.insert(0, value)
            box.grid(row=i, column=1, sticky="ew", padx=8)
        pal = owner.ui.app.palette
        ttk.Label(body, text="Terminals, one per line: name, mode, optional\nModes: " + ", ".join(catalog.MODES), wraplength=590).grid(row=20, columnspan=2, sticky="w", pady=(10, 4))
        self.terminals = tk.Text(body, height=10, font=("Consolas", 10), bg=pal["field"], fg=pal["text"], insertbackground=pal["text"])
        self.terminals.grid(row=21, columnspan=2, sticky="nsew")
        body.rowconfigure(21, weight=1)
        self.terminals.insert("1.0", "\n".join(f"{t['name']}, {t['mode']}" + (", optional" if t["optional"] else "") for t in p["terminals"]))
        ttk.Button(body, text="Save profile", style="Primary.TButton", command=self.accept).grid(row=22, column=1, sticky="e", pady=(10, 0))

    def accept(self):
        v = {k: b.get().strip() for k, b in self.boxes.items()}
        try:
            span = {}
            for key in ("supply", "logic"):
                parts = [float(x) for x in re.split(r"\s*-\s*", v[key].replace(",", "."))]
                span[key] = [parts[0], parts[-1]]
            current = float(v["current_ma"].replace(",", ".") or 0)
        except ValueError:
            return self.owner.ui.error("Write voltages as 3.0 - 3.6 and the current as a number.")
        terminals = []
        for line in self.terminals.get("1.0", "end").splitlines():
            cells = [x.strip() for x in line.split(",")]
            if cells[0]:
                terminals.append(dict(name=cells[0], mode=cells[1] if len(cells) > 1 else "", optional=len(cells) > 2 and cells[2] == "optional"))
        p = dict(catalog.BUILT_IN[0], **span, name=v["name"], version=1, current_ma=current, library=v["library"], notes=v["notes"],
                 reference=v["reference"], addresses=[a.strip() for a in v["addresses"].split(",") if a.strip()], terminals=terminals)
        if self.owner.store(p):
            self.win.destroy()
