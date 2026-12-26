"""Windows of the MCU Configurator for the external editor, history, templates and board migration."""

import json
import tkinter as tk
from copy import deepcopy
from pathlib import Path
from tkinter import filedialog, messagebox, simpledialog, ttk

import bench_mcu_project
import mcu_editor
import mcu_export
import mcu_history as history
import mcu_migrate
import mcu_model as model
import mcu_project
import mcu_store
import mcu_sync
import mcu_templates as templates
from bench_mcu_dialogs import fill, show_text, text_box, tree, window
from mcu_devices import BOARDS


class Desk:
    """External editor actions of one configurator window, and the notice about outside changes."""

    PERIOD = 4000

    def __init__(self, ui, before):
        self.ui = ui
        self.watch = None
        self.names = []
        self.bar = ttk.Frame(ui.win, padding=(12, 2))
        self.before = before
        self.text = ttk.Label(self.bar)
        self.text.pack(side="left")
        ttk.Button(self.bar, text="Later", command=self.put_off).pack(side="right")
        ttk.Button(self.bar, text="Compare...", command=self.compare).pack(side="right", padx=6)
        self.timer = ui.win.after(self.PERIOD, self.tick)
        ui.win.bind("<Destroy>", self.stop, add="+")
        ui.win.bind("<FocusIn>", lambda e: self.look() if e.widget is ui.win else None, add="+")

    def stop(self, event):
        if event.widget is self.ui.win and self.timer:
            self.ui.win.after_cancel(self.timer)
            self.timer = None

    def tick(self):
        self.look()
        self.timer = self.ui.win.after(self.PERIOD, self.tick)

    def folder(self):
        """The folder on disk that belongs to the open project, or None."""
        ui = self.ui
        if ui.output:
            return Path(ui.output)
        if ui.path and (Path(ui.path).parent / ".bench-generated.json").exists() and Path(ui.path).name == "config.json":
            return Path(ui.path).parent
        record = mcu_sync.recall(ui.data)
        return Path(record["path"]) / record["root"] if record else None

    def written(self):
        """The app has just written the folder itself. Nothing in it counts as an outside change."""
        self.watch = None
        self.look()

    def look(self):
        folder = self.folder()
        if folder is None:
            self.watch = None
            return self.show([])
        if self.watch is None or self.watch.folder != folder:
            self.watch = mcu_editor.Watch(folder)
            return self.show([])
        try:
            names = self.watch.changed()
        except OSError:
            names = None
        self.show(names)

    def show(self, names):
        self.names = names or []
        if names is None:
            text = "The project folder was moved or deleted. Export again, or import it from its new place."
        elif names:
            text = f"Changed outside Bench Flasher: {', '.join(names[:3])}" + (f" and {len(names) - 3} more" if len(names) > 3 else "")
            if not self.watch.fresh(names):
                text = f"{len(names)} outside changes wait for your review."
        else:
            self.bar.pack_forget()
            return
        self.text.configure(text=text)
        if not self.bar.winfo_ismapped():
            self.bar.pack(fill="x", before=self.before)

    def put_off(self):
        if self.watch and self.names:
            self.watch.put_off(self.names)
            self.show(self.names)
        else:
            self.bar.pack_forget()

    def compare(self):
        if self.names:
            record = mcu_sync.recall(self.ui.data)
            folder = self.folder()
            own = (folder / ".bench-generated.json").exists()
            if own or record:
                bench_mcu_project.CompareWindow(self.ui, folder if own else None)
            self.watch.reset()
            self.show([])

    # The editor

    def program(self):
        chosen = self.ui.app.mcu_editor_path
        if chosen:
            return mcu_editor.check(chosen)
        found = mcu_editor.find()
        if not found:
            raise ValueError("No supported editor was found. Choose one in Editor > Editor settings.")
        return found[0][1]

    def start(self, folder=None, file=None, line=0, column=0, diff=None):
        ui = self.ui
        try:
            program = self.program()
            args = mcu_editor.command(program, folder, file, line, column, ui.app.mcu_editor_new, diff)
            mcu_editor.launch(args)
        except (OSError, ValueError) as exc:
            place = folder or file
            if place and ui.ask("Editor", f"{exc}\n\nOpen the folder in the file manager instead?"):
                self.reveal(place)
            return False
        note = "" if not line or mcu_editor.navigates(program) else f" This editor cannot jump to a line. Go to line {line}."
        ui.app.status.configure(text=f"Asked {Path(program).stem} to open {file or folder or 'the comparison'}.{note}")
        return True

    def reveal(self, path=None):
        path = path or self.folder()
        try:
            if not path:
                raise ValueError("Export the project first.")
            mcu_editor.reveal(path)
        except (OSError, ValueError) as exc:
            self.ui.error(exc)

    def exported(self):
        """The project folder for editing. Tells the user when it is older than the draft."""
        folder = self.folder()
        if folder is None or not folder.is_dir():
            if self.ui.ask("Editor", "This project has no folder on disk yet. Export it now?"):
                return self.ui.export(True)
            return None
        config = folder / "config.json"
        if config.exists():
            try:
                old = model.decode(config.read_text(encoding="utf-8-sig"))
            except (OSError, ValueError):
                return folder
            if history.fingerprint(old) != history.fingerprint(self.ui.data):
                answer = messagebox.askyesnocancel(
                    "Older export",
                    "The folder holds an earlier version of this configuration.\n\nYes: review and export first.\nNo: open the earlier version.",
                    parent=self.ui.win,
                )
                if answer is None or answer and not self.ui.export():
                    return None
        return folder

    def project(self):
        folder = self.exported()
        if folder:
            mine = next((folder / n for n in ("src/user.h", "src/user/user.h", "INTEGRATION.md") if (folder / n).exists()), None)
            self.start(folder, mine)

    def go(self, ident):
        folder = self.exported()
        if folder:
            PlacesWindow(self, folder, ident)

    def console_click(self, event):
        """Open the source line of a compiler message."""
        box = self.ui.console
        line = box.get(f"@{event.x},{event.y} linestart", f"@{event.x},{event.y} lineend")
        found = mcu_editor.diagnostic(line, self.folder())
        if found:
            self.start(self.folder(), *found)
            return "break"
        if mcu_editor.DIAGNOSTIC.match(line):
            self.ui.app.status.configure(text="That file is outside this project, so it is not opened.")

    def find_in_configuration(self):
        """Objects that the current line of the code preview belongs to."""
        ui = self.ui
        line = ui.code.get("insert linestart", "insert lineend")[6:]
        found = mcu_editor.objects_on(ui.data, line)
        if not found:
            return ui.error_info("No part of the configuration is named on this line. Click a line first.")
        kind, key = mcu_project.ids(ui.data)[found[0]]
        if kind == "signal":
            ui.select(key)
        elif kind == "bus":
            ui.show_settings(ui.scroll_pages[ui.bus_page].master if ui.bus_page in ui.scroll_pages else ui.bus_page)
        elif kind == "component":
            ui.show_settings(ui.scroll_pages[ui.comp].master if ui.comp in ui.scroll_pages else ui.comp)
        else:
            logic = ui.rules()
            logic.tabs.select(0 if kind == "rule" else 2)
            table = logic.rules if kind == "rule" else logic.variables
            if table.exists(found[0]):
                table.selection_set(found[0])

    def compare_versions(self):
        """Show a generated file in the editor's own comparison, as private copies."""
        folder = self.folder()
        if not folder or not (folder / ".bench-generated.json").exists():
            return self.ui.error("Export the project first.")
        VersionsWindow(self, folder)

    def guide(self):
        show_text(self.ui, "Build in an editor", mcu_editor.setup_guide(self.ui.data, self.folder()))

    def settings(self):
        EditorSettings(self)


class PlacesWindow:
    def __init__(self, desk, folder, ident):
        self.desk, self.folder = desk, folder
        kind, key = mcu_project.ids(desk.ui.data)[ident]
        title = history.name(kind, key, next(c for _, _, c in mcu_project.objects(desk.ui.data) if c["id"] == ident))
        self.places = mcu_editor.locate(folder, desk.ui.data, ident)
        if not self.places:
            return desk.ui.error_info(f"{title} is not named in the source files. Export the project again if you added it just now.")
        self.win = window(desk.ui, f"Code of {title}", (880, 420))
        body = ttk.Frame(self.win, padding=12)
        body.pack(fill="both", expand=True)
        self.table = tree(body, {"kind": ("Kind", 100), "place": ("Where", 230), "text": ("Line", 520)}, 12)
        self.table.panel.pack(fill="both", expand=True)
        for i, p in enumerate(self.places):
            self.table.insert("", "end", iid=str(i), values=(p.kind, f"{p.path}:{p.line}", p.text))
        self.table.selection_set("0")
        self.table.bind("<Double-1>", lambda e: self.open())
        self.table.bind("<Return>", lambda e: self.open())
        ttk.Button(body, text="Open in editor", style="Primary.TButton", command=self.open).pack(anchor="e", pady=(8, 0))

    def open(self):
        p = self.places[int(self.table.selection()[0])]
        path = mcu_editor.inside(self.folder, self.folder / p.path)
        lines = path.read_text(encoding="utf8", errors="replace").splitlines() if path else []
        if not path or p.line > len(lines) or lines[p.line - 1].strip()[:200] != p.text:
            self.win.destroy()
            return self.desk.ui.error_info("The file changed after the search. Search again.")
        self.desk.start(self.folder, path, p.line)


class VersionsWindow:
    def __init__(self, desk, folder):
        import mcu_codegen as gen

        self.desk = desk
        ui = desk.ui
        try:
            manifest = json.loads((folder / gen.MANIFEST).read_text(encoding="utf8"))
            earlier = gen._earlier(folder, manifest)
            new = gen.files(ui.data)
        except (OSError, ValueError) as exc:
            ui.error(exc)
            return
        self.texts = {}
        for name in new:
            path = mcu_editor.inside(folder, folder / name)
            disk = path.read_text(encoding="utf8", errors="replace") if path else ""
            versions = {"On disk": disk, "New from draft": new[name]}
            if name in earlier:
                versions["Last export"] = earlier[name]
            if len(set(versions.values())) > 1:
                self.texts[name] = versions
        if not self.texts:
            ui.error_info("All generated files are the same on disk and in the draft.")
            return
        self.win = window(ui, "Compare in editor", (560, 210))
        body = ttk.Frame(self.win, padding=14)
        body.pack(fill="both", expand=True)
        body.columnconfigure(1, weight=1)
        self.boxes = []
        for i, (label, values) in enumerate((("File", list(self.texts)), ("Left side", ()), ("Right side", ()))):
            ttk.Label(body, text=label).grid(row=i, column=0, sticky="w", pady=3)
            box = ttk.Combobox(body, state="readonly", values=values)
            box.grid(row=i, column=1, sticky="ew", padx=8)
            self.boxes.append(box)
        self.boxes[0].set(next(iter(self.texts)))
        self.boxes[0].bind("<<ComboboxSelected>>", lambda e: self.pick())
        self.pick()
        ttk.Label(body, text="The editor opens copies. Edits to these copies are not used. Make changes in the project files.", wraplength=520).grid(row=3, columnspan=2, sticky="w", pady=8)
        ttk.Button(body, text="Open comparison", style="Primary.TButton", command=self.open).grid(row=4, column=1, sticky="e")

    def pick(self):
        names = list(self.texts[self.boxes[0].get()])
        for box, name in zip(self.boxes[1:], names):
            box.configure(values=names)
            box.set(name)

    def open(self):
        name, left, right = (b.get() for b in self.boxes)
        versions = self.texts[name]
        self.desk.start(diff=mcu_editor.snapshots(name, [("left - " + left, versions[left]), ("right - " + right, versions[right])]))


class EditorSettings:
    def __init__(self, desk):
        self.desk = desk
        app = desk.ui.app
        self.win = window(desk.ui, "Editor settings", (640, 230))
        body = ttk.Frame(self.win, padding=14)
        body.pack(fill="both", expand=True)
        body.columnconfigure(0, weight=1)
        found = mcu_editor.find()
        ttk.Label(body, text="Editor program. Leave it empty to use the first one found.").grid(sticky="w")
        self.path = ttk.Combobox(body, values=[p for _, p in found])
        self.path.set(app.mcu_editor_path)
        self.path.grid(row=1, column=0, sticky="ew", pady=4)
        ttk.Button(body, text="Browse...", command=self.browse).grid(row=1, column=1, padx=6)
        self.new = tk.BooleanVar(value=app.mcu_editor_new)
        ttk.Checkbutton(body, text="Always open a new window", variable=self.new).grid(row=2, sticky="w")
        text = "Found: " + ", ".join(n for n, _ in found) if found else "No editor was found in the usual folders. The code preview works without one."
        ttk.Label(body, text=text, wraplength=600).grid(row=3, columnspan=2, sticky="w", pady=6)
        line = ttk.Frame(body)
        line.grid(row=4, columnspan=2, sticky="e")
        ttk.Button(line, text="Test", command=self.test).pack(side="left")
        ttk.Button(line, text="Reset", command=lambda: self.path.set("")).pack(side="left", padx=6)
        ttk.Button(line, text="Apply", style="Primary.TButton", command=self.apply).pack(side="left")

    def browse(self):
        path = filedialog.askopenfilename(parent=self.win, filetypes=[("Program", "*.exe")])
        if path:
            self.path.set(str(Path(path)))

    def store(self):
        path = self.path.get().strip()
        if path:
            try:
                mcu_editor.check(path)
            except ValueError as exc:
                self.desk.ui.error(exc)
                return False
        self.desk.ui.app.mcu_editor_path = path
        self.desk.ui.app.mcu_editor_new = self.new.get()
        return True

    def test(self):
        if self.store():
            self.desk.start(mcu_store.root())

    def apply(self):
        if self.store():
            self.win.destroy()


class HistoryWindow:
    """Saved revisions and snapshots of this project."""

    def __init__(self, ui):
        self.ui = ui
        self.win = window(ui, "History", (1080, 660))
        body = ttk.Frame(self.win, padding=14)
        body.pack(fill="both", expand=True)
        actions = ttk.Frame(body)
        actions.pack(side="bottom", fill="x", pady=(10, 0))
        for text, fn in (("New snapshot...", self.snapshot), ("Wiring changes...", self.wiring), ("Clean up...", self.clean)):
            ttk.Button(actions, text=text, command=fn).pack(side="left", padx=(0, 8))
        ttk.Button(actions, text="Close", command=self.win.destroy).pack(side="right")
        self.restore_button = ttk.Button(actions, text="Restore into draft", style="Primary.TButton", command=self.restore)
        self.restore_button.pack(side="right", padx=8)
        ttk.Button(actions, text="Open as new project", command=self.fork).pack(side="right")
        self.state = ttk.Label(body)
        self.state.pack(anchor="w", pady=(0, 6))
        self.table = tree(body, {"time": ("Time", 170), "kind": ("Kind", 110), "label": ("Name", 200), "notes": ("Notes", 520)}, 9)
        self.table.panel.pack(fill="both", expand=True)
        self.table.bind("<<TreeviewSelect>>", lambda e: self.compare())
        self.note = ttk.Label(body, text="Compared with the open draft:")
        self.note.pack(anchor="w", pady=6)
        columns = {"group": ("Area", 90), "name": ("Item", 190), "what": ("Setting", 140), "old": ("In this version", 290), "new": ("In the draft", 290)}
        self.rows = tree(body, columns, 10)
        self.rows.panel.pack(fill="both", expand=True)
        self.fill()

    def fill(self):
        project = self.ui.data["project_id"]
        self.entries = history.entries(project)
        self.table.delete(*self.table.get_children())
        for i, e in enumerate(self.entries):
            self.table.insert("", "end", iid=str(i), values=(e.when if not e.problem or e.digest else e.time, e.kind, e.label, e.problem or e.notes))
        size = history.size(project) if self.entries else 0
        self.state.configure(
            text=f"{len(self.entries)} version{'s' * (len(self.entries) != 1)}, {size / 1024:.0f} KiB on this computer. Each save adds one. "
            f"The last {history.KEEP} saves and all snapshots are kept. Source files are not part of it."
        )
        if self.entries:
            self.table.selection_set("0")
        self.compare()

    def current(self):
        selected = self.table.selection()
        e = self.entries[int(selected[0])] if selected else None
        return e if e and e.data else None

    def compare(self):
        self.rows.delete(*self.rows.get_children())
        e = self.current()
        self.restore_button.state(["!disabled" if e else "disabled"])
        if e:
            found = history.differences(e.data, self.ui.data)
            for row in found:
                self.rows.insert("", "end", values=row)
            self.note.configure(text=f"{len(found)} difference{'s' * (len(found) != 1)} between this version and the open draft:")

    def snapshot(self):
        label = simpledialog.askstring("Snapshot", "Name of this version", parent=self.win)
        if label:
            notes = simpledialog.askstring("Snapshot", "Notes (optional)", parent=self.win) or ""
            history.record(self.ui.data, history.SNAPSHOT, label.strip()[:80], notes[:400])
            self.fill()

    def restore(self):
        e = self.current()
        if e:
            history.record(self.ui.data, history.BEFORE, notes=f"Before restoring {e.label or e.when}")
            self.ui.commit(deepcopy(e.data))
            self.fill()
            self.ui.app.status.configure(text="Restored into the draft. Undo brings the previous draft back. No source file was changed.")

    def fork(self):
        e = self.current()
        if e and self.ui.discard():
            self.ui.load(mcu_project.duplicate(e.data, e.data["name"] + "_copy"), None)
            self.ui.clean = {}
            self.ui.refresh()
            self.win.destroy()

    def wiring(self):
        e = self.current()
        if e:
            rows = history.wiring(e.data, self.ui.data)
            lines = [f"{n:20} {a or '-':8} {x or '-':16} ->  {b or '-':8} {y or '-'}" for n, a, x, b, y in rows]
            show_text(self.ui, "Wiring changes", "\n".join(lines) or "The wiring is the same.")

    def clean(self):
        keep = simpledialog.askinteger("Clean up", "Keep this many of the latest saves. Snapshots always stay.", initialvalue=10, minvalue=1, maxvalue=history.KEEP, parent=self.win)
        if keep is None:
            return
        old = history.expired(self.ui.data["project_id"], keep)
        if not old:
            return self.ui.error_info("There is nothing to remove.")
        if messagebox.askyesno("Clean up", f"Delete {len(old)} saves, the newest from {old[0].when}? This cannot be undone.", parent=self.win):
            for e in old:
                e.path.unlink(missing_ok=True)
            self.fill()


class TemplateWindow:
    """Save parts of a project and use them again."""

    def __init__(self, ui):
        self.ui = ui
        self.win = window(ui, "Templates", (1020, 520))
        body = ttk.Frame(self.win, padding=14)
        body.pack(fill="both", expand=True)
        columns = {"name": ("Template", 200), "version": ("Version", 60), "board": ("Made on", 190), "parts": ("Contains", 210), "text": ("Description", 300)}
        self.table = tree(body, columns, 12)
        self.table.panel.pack(fill="both", expand=True)
        self.state = ttk.Label(body, wraplength=860)
        self.state.pack(anchor="w", pady=6)
        actions = ttk.Frame(body)
        actions.pack(fill="x")
        for text, fn in (("Save from project...", self.create), ("Import...", self.load), ("Export...", self.save), ("Delete", self.delete), ("Used in this project...", self.used)):
            ttk.Button(actions, text=text, command=fn).pack(side="left", padx=(0, 8))
        ttk.Button(actions, text="Close", command=self.win.destroy).pack(side="right")
        ttk.Button(actions, text="Add to project...", style="Primary.TButton", command=self.insert).pack(side="right", padx=8)
        ttk.Button(actions, text="New project from it", command=self.start).pack(side="right")
        self.fill()

    def fill(self):
        self.items, bad = templates.stored()
        self.table.delete(*self.table.get_children())
        for i, t in enumerate(self.items):
            counts = [f"{len(v)} {k}" for k, v in t["data"].items() if v]
            self.table.insert("", "end", iid=str(i), values=(t["name"], t["version"], BOARDS[t["board"]].name, ", ".join(counts), t["description"]))
        self.state.configure(text="Not readable: " + "; ".join(bad) if bad else "" if self.items else "No templates yet.")

    def current(self):
        selected = self.table.selection()
        if not selected:
            self.ui.error_info("Select a template first.")
            return None
        return self.items[int(selected[0])]

    def create(self):
        TemplateForm(self)

    def load(self):
        path = filedialog.askopenfilename(parent=self.win, filetypes=[("Template", "*.json")])
        if path:
            try:
                templates.keep(json.loads(Path(path).read_text(encoding="utf-8-sig")))
            except (OSError, ValueError) as exc:
                return self.ui.error(exc)
            self.fill()

    def save(self):
        t = self.current()
        path = t and filedialog.asksaveasfilename(parent=self.win, defaultextension=".json", initialfile=t["name"] + ".json")
        if path:
            try:
                Path(path).write_text(json.dumps(t, indent=2), encoding="utf8")
            except OSError as exc:
                self.ui.error(exc)

    def delete(self):
        t = self.current()
        if t and messagebox.askyesno("Delete template", f"Delete {t['name']}? Projects that used it do not change.", parent=self.win):
            templates.remove(t)
            self.fill()

    def start(self):
        t = self.current()
        if t and self.ui.discard():
            name = "".join(c for c in t["name"] if c.isalnum() or c == "_")
            self.ui.load(templates.start(t, name if model.valid_label(name) else "Project"), None)
            self.ui.clean = {}
            self.ui.refresh()
            self.win.destroy()

    def insert(self):
        t = self.current()
        if t:
            BindWindow(self, t)


    def used(self):
        if not self.ui.data.get(templates.RECORDS):
            return self.ui.error_info("No template was added to this project since version 1.26.")
        UsedWindow(self.ui)


class UsedWindow:
    """Templates that were added to the project, compared with the stored version."""

    def __init__(self, ui):
        self.ui = ui
        self.win = window(ui, "Templates in this project", (980, 560))
        body = ttk.Frame(self.win, padding=14)
        body.pack(fill="both", expand=True)
        self.records = tree(body, {"name": ("Template", 240), "used": ("Version here", 110), "stored": ("Stored version", 120), "state": ("State", 420)}, 5)
        self.records.panel.pack(fill="x")
        self.records.bind("<<TreeviewSelect>>", lambda e: self.compare())
        self.note = ttk.Label(body, wraplength=940)
        self.note.pack(anchor="w", pady=8)
        columns = {"take": ("Take over", 80), "state": ("Difference", 190), "name": ("Item", 150), "field": ("Setting", 100), "old": ("Original", 130), "own": ("Here", 130), "new": ("New version", 130)}
        self.table = tree(body, columns, 10)
        self.table.panel.pack(fill="both", expand=True)
        for event in ("<Double-1>", "<space>"):
            self.table.bind(event, self.toggle)
        line = ttk.Frame(body)
        line.pack(fill="x", pady=(8, 0))
        self.detach_button = ttk.Button(line, text="Detach", command=self.detach)
        self.detach_button.pack(side="left")
        ttk.Button(line, text="Close", command=self.win.destroy).pack(side="right")
        self.apply = ttk.Button(line, text="Take over the marked changes", style="Primary.TButton", command=self.accept)
        self.apply.pack(side="right", padx=8)
        self.fill()

    def fill(self):
        self.stored = {t["id"]: t for t in templates.stored()[0]}
        self.shown = self.ui.data
        self.records.delete(*self.records.get_children())
        for i, r in enumerate(self.shown.get(templates.RECORDS, [])):
            t = self.stored.get(r["id"])
            state = "The template is no longer stored here" if not t else "A newer version is stored" if t["version"] > r["version"] else "Up to date"
            self.records.insert("", "end", iid=str(i), values=(r["name"], r["version"], t["version"] if t else "", state))
        if self.records.get_children():
            self.records.selection_set("0")
        else:
            self.win.destroy()

    def compare(self):
        chosen = self.records.selection()
        self.rows, self.taken = [], set()
        if chosen and self.shown is self.ui.data:
            self.index = int(chosen[0])
            record = self.shown[templates.RECORDS][self.index]
            self.t = self.stored.get(record["id"])
            if self.t:
                self.rows = templates.compare(self.shown, record, self.t)
                self.taken = {i for i, r in enumerate(self.rows) if r[0] == "new"}
        self.show()

    def show(self, keep=None):
        self.table.delete(*self.table.get_children())
        for i, (state, _, name, field, *values) in enumerate(self.rows):
            mark = ("Yes" if i in self.taken else "No") if state in ("new", "both") else ""
            self.table.insert("", "end", iid=str(i), values=(mark, templates.LABELS[state], name, field, *("" if v is None else history._short(v) for v in values)))
        if keep is not None:
            self.table.selection_set(keep)
            self.table.focus(keep)
        newer = bool(self.rows) and self.t["version"] > self.shown[templates.RECORDS][self.index]["version"]
        self.apply.state(["!disabled" if newer else "disabled"])
        self.note.configure(text=(
            "Double-click or press Space to mark a change. Your own changes stay unless you mark them. "
            "Pins, buses and names always stay. Items that are new in the template are only listed: add the template again to get them."
            if newer else "There is no newer version to compare with. Save the template again under the same name to make one."
        ))

    def toggle(self, event=None):
        chosen = self.table.selection()
        if chosen and self.rows[int(chosen[0])][0] in ("new", "both"):
            self.taken ^= {int(chosen[0])}
            self.show(chosen[0])
        return "break"

    def current(self):
        if self.shown is self.ui.data and self.records.selection():
            return True
        self.ui.error_info("The project has changed. The list is read again.")
        self.fill()
        return False

    def accept(self):
        if not self.current():
            return
        d = templates.update(self.shown, self.index, self.t, [r for i, r in enumerate(self.rows) if i in self.taken])
        old = {m for level, _, m in model.validate(self.shown) if level == "Error"}
        new = [f"{p} {m}".strip() for level, p, m in model.validate(d) if level == "Error" and m not in old]
        if new and not messagebox.askyesno("New problems", "\n".join(new[:8]) + "\n\nTake it over anyway?", parent=self.win):
            return
        self.ui.commit(d)
        self.fill()

    def detach(self):
        if self.current():
            self.ui.commit(templates.detach(self.shown, self.index))
            self.fill()


class TemplateForm:
    def __init__(self, owner):
        self.owner = owner
        self.d = owner.ui.data
        self.win = window(owner.ui, "Save as template", (560, 560))
        body = ttk.Frame(self.win, padding=14)
        body.pack(fill="both", expand=True)
        self.name, self.text = ttk.Entry(body), ttk.Entry(body)
        for label, box in (("Name", self.name), ("Description", self.text)):
            ttk.Label(body, text=label).pack(anchor="w")
            box.pack(fill="x", pady=(0, 6))
        ttk.Label(body, text="Contents. What a part needs is added with it.").pack(anchor="w")
        self.table = tree(body, {"use": ("Use", 50), "name": ("Item", 220), "kind": ("Kind", 140)}, 12)
        self.table.panel.pack(fill="both", expand=True, pady=6)
        self.table.bind("<Double-1>", self.toggle)
        self.table.bind("<space>", self.toggle)
        self.items = {c["id"]: (history.name(k, key, c), k) for k, key, c in mcu_project.objects(self.d) if k != "message"}
        self.chosen = set(self.items)
        self.show()
        line = ttk.Frame(body)
        line.pack(fill="x")
        ttk.Button(line, text="None", command=lambda: self.all(False)).pack(side="left")
        ttk.Button(line, text="All", command=lambda: self.all(True)).pack(side="left", padx=6)
        ttk.Button(line, text="Save template", style="Primary.TButton", command=self.accept).pack(side="right")

    def all(self, on):
        self.chosen = set(self.items) if on else set()
        self.show()

    def show(self, keep=None):
        self.table.delete(*self.table.get_children())
        for ident, (name, kind) in self.items.items():
            self.table.insert("", "end", iid=ident, values=("Yes" if ident in self.chosen else "No", name, kind.title()))
        if keep:
            self.table.selection_set(keep)
            self.table.focus(keep)

    def toggle(self, event=None):
        selected = self.table.selection()
        if selected:
            ident = selected[0]
            if ident in self.chosen:
                graph = mcu_export.needs(self.d)
                gone = {ident}
                while more := {i for i, wanted in graph.items() if i not in gone and wanted & gone}:
                    gone |= more
                self.chosen -= gone
            else:
                self.chosen = templates.closure(self.d, self.chosen | {ident})
            self.show(ident)
        return "break"

    def accept(self):
        try:
            chosen = None if self.chosen == set(self.items) else self.chosen
            t = templates.create(self.d, self.name.get().strip(), self.text.get().strip()[:300], chosen)
            old = next((x for x in self.owner.items if x["name"] == t["name"]), None)
            if old:
                answer = messagebox.askyesnocancel(
                    "Same name", f"{t['name']} exists as version {old['version']}. Save this as its next version?\n\nNo saves a separate template.", parent=self.win
                )
                if answer is None:
                    return
                if answer:
                    t["id"] = old["id"]
            templates.keep(t)
        except (OSError, ValueError) as exc:
            return self.owner.ui.error(exc)
        self.win.destroy()
        self.owner.fill()


class BindWindow:
    """Choose a pin for every signal of a template."""

    def __init__(self, owner, t):
        self.owner, self.t = owner, t
        self.ui = owner.ui
        self.win = window(self.ui, f"Add {t['name']}", (560, 480))
        body = ttk.Frame(self.win, padding=14)
        body.pack(fill="both", expand=True)
        body.columnconfigure(1, weight=1)
        ttk.Label(body, text="Pins that are in use already keep their own settings.", wraplength=520).grid(columnspan=2, sticky="w", pady=(0, 8))
        self.boxes, used = {}, set()
        for row, (ident, name, mode) in enumerate(templates.inputs(t), 1):
            ttk.Label(body, text=f"{name} ({mode})").grid(row=row, column=0, sticky="w", pady=2)
            pins = templates.choices(self.ui.data, t, ident)
            labels = [p + (f"  {self.ui.data['pins'][p]['label']}" if p in self.ui.data["pins"] else "  free") for p in pins]
            box = ttk.Combobox(body, values=labels, state="readonly")
            box.grid(row=row, column=1, sticky="ew", padx=8)
            free = next((x for x, p in zip(labels, pins) if p not in self.ui.data["pins"] and p not in used and p not in self.ui.board.warning), "")
            used.add(free.split(" ")[0])
            box.set(free)
            self.boxes[ident] = box
        ttk.Button(body, text="Add", style="Primary.TButton", command=self.accept).grid(row=99, column=1, sticky="e", pady=12)

    def accept(self):
        try:
            d = templates.insert(self.ui.data, self.t, {i: b.get().split(" ")[0] for i, b in self.boxes.items()})
        except ValueError as exc:
            return self.ui.error(exc)
        old = {m for level, _, m in model.validate(self.ui.data) if level == "Error"}
        new = [f"{p} {m}".strip() for level, p, m in model.validate(d) if level == "Error" and m not in old]
        if new and not messagebox.askyesno("New problems", "\n".join(new[:8]) + "\n\nAdd it anyway?", parent=self.win):
            return
        self.win.destroy()
        self.ui.commit(d)


class MigrateWindow:
    """Suggest a mapping to another board, let the user lock pins, then open the result as a new project."""

    def __init__(self, ui):
        self.ui = ui
        self.source = deepcopy(ui.data)
        self.locks = {}
        self.result = None
        self.win = window(ui, "Move to another board", (1080, 640))
        body = ttk.Frame(self.win, padding=14)
        body.pack(fill="both", expand=True)
        b = ui.board
        ttk.Label(body, text=f"From {b.name}, {ui.data['framework']}. This project stays as it is.", font=("Segoe UI", 11, "bold")).pack(anchor="w")
        line = ttk.Frame(body)
        line.pack(fill="x", pady=8)
        self.keys = list(BOARDS)
        self.board = bench_mcu_project.pair(line, "To board", 38, [BOARDS[k].name for k in self.keys])
        self.framework = bench_mcu_project.pair(line, "Framework", 14)
        self.board.bind("<<ComboboxSelected>>", lambda e: self.changed(True))
        self.framework.bind("<<ComboboxSelected>>", lambda e: self.changed())
        columns = {"name": ("Item", 170), "old": ("Now", 130), "new": ("New", 130), "lock": ("Locked", 60), "status": ("Result", 90), "note": ("Note", 460)}
        self.table = tree(body, columns, 14)
        self.table.panel.pack(fill="both", expand=True)
        line = ttk.Frame(body)
        line.pack(fill="x", pady=8)
        self.pin = bench_mcu_project.pair(line, "Pin for the selected signal", 14)
        ttk.Button(line, text="Lock", command=self.lock).pack(side="left")
        ttk.Button(line, text="Unlock", command=self.unlock).pack(side="left", padx=6)
        self.table.bind("<<TreeviewSelect>>", lambda e: self.selected())
        self.state = ttk.Label(body, wraplength=1040)
        self.state.pack(anchor="w")
        actions = ttk.Frame(body)
        actions.pack(fill="x", pady=(8, 0))
        ttk.Button(actions, text="Save change sheet...", command=self.sheet).pack(side="left")
        ttk.Button(actions, text="Close", command=self.win.destroy).pack(side="right")
        self.go = ttk.Button(actions, text="Create new project", style="Primary.TButton", command=self.accept)
        self.go.pack(side="right", padx=8)
        self.go.state(["disabled"])
        self.state.configure(text="Choose the exact board.")

    def changed(self, board=False):
        key = self.keys[self.board.current()]
        if board:
            self.framework.configure(values=BOARDS[key].frameworks)
            same = self.source["framework"]
            self.framework.set(same if same in BOARDS[key].frameworks else BOARDS[key].frameworks[0])
            self.locks = {}
        self.calculate()

    def calculate(self):
        before = {i.ident: i.new for i in self.result.items} if self.result else {}
        try:
            self.result = mcu_migrate.migrate(self.source, self.keys[self.board.current()], self.framework.get(), self.locks)
        except ValueError as exc:
            return self.ui.error(exc)
        self.table.delete(*self.table.get_children())
        moved = 0
        for i, item in enumerate(self.result.items):
            moved += bool(self.locks and item.ident in before and before[item.ident] != item.new and item.ident not in self.locks)
            self.table.insert("", "end", iid=str(i), values=(item.name, item.old, item.new or "-", "Yes" if item.ident in self.locks else "", item.status, item.note))
        blocked = len(mcu_migrate.unresolved(self.result))
        text = f"{blocked} blocked, {len(self.result.problems)} problems in the new draft."
        if self.result.problems:
            text += f" First: {' '.join(self.result.problems[0])}"
        if moved:
            text += f" The lock moved {moved} other items."
        self.state.configure(text=text + (" You can create the draft now and solve the rest there. An export waits until then." if blocked or self.result.problems else ""))
        self.go.state(["!disabled"])

    def selected(self):
        item = self.item()
        kind = mcu_project.ids(self.source).get(item.ident, ("",))[0] if item else ""
        pins = mcu_migrate.candidates(self.source, item.ident, self.keys[self.board.current()], self.framework.get()) if kind == "signal" else []
        self.pin.configure(values=pins)
        self.pin.set(item.new if item and item.new in pins else "")

    def item(self):
        selected = self.table.selection()
        return self.result.items[int(selected[0])] if selected else None

    def lock(self):
        item = self.item()
        if item and self.pin.get():
            other = next((i for i, p in self.locks.items() if p == self.pin.get() and i != item.ident), None)
            if other:
                return self.ui.error("Another signal is locked to this pin.")
            self.locks[item.ident] = self.pin.get()
            self.calculate()

    def unlock(self):
        item = self.item()
        if item and self.locks.pop(item.ident, None):
            self.calculate()

    def sheet(self):
        if not self.result:
            return
        path = filedialog.asksaveasfilename(parent=self.win, defaultextension=".md", initialfile="board-change.md")
        if path:
            try:
                Path(path).write_text(mcu_migrate.report(self.result), encoding="utf8")
            except OSError as exc:
                self.ui.error(exc)

    def accept(self):
        rewired = [i for i in self.result.items if i.status in (mcu_migrate.REWIRE, mcu_migrate.ADAPT)]
        name = BOARDS[self.result.draft["board"]].name
        if not messagebox.askyesno(
            "Create new project", f"{len(rewired)} items need new wiring or a check on {name}. The result opens as a separate project and the current one stays in its history.\n\nContinue?", parent=self.win
        ):
            return
        history.record(self.source, history.SNAPSHOT, f"Before moving to {name}"[:80])
        if not self.ui.discard():
            return
        d = self.result.draft
        history.record(d, history.BEFORE, notes=f"Moved from {self.source['name']} on {self.ui.board.name}")
        self.ui.load(d, None)
        self.ui.clean = {}
        self.ui.refresh()
        self.win.destroy()
