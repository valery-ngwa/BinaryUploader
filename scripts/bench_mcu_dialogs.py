"""Windows of the MCU Configurator for reviewing changes, moving signals and recovering work."""

import difflib
import json
import tkinter as tk
from pathlib import Path
from tkinter import messagebox, ttk
from tkinter.scrolledtext import ScrolledText

import mcu_compat
import mcu_model as model
import mcu_project
import mcu_store


def window(ui, title, size=None):
    win = tk.Toplevel(ui.win)
    win.title(title)
    win.transient(ui.win)
    win.configure(background=ui.app.palette["bg"])
    if size:
        grow = max(1, ui.app.text_size.get() / 100)  # Larger text needs a larger window.
        width = min(int(size[0] * grow), win.winfo_screenwidth() - 40)
        height = min(int(size[1] * grow), win.winfo_screenheight() - 100)
        win.geometry(f"{width}x{height}")
    win.bind("<Escape>", lambda event: win.destroy())
    win.focus_set()  # The keyboard works in the new window at once.
    return win


def text_box(ui, parent, **options):
    pal = ui.app.palette
    box = ScrolledText(
        parent, font=("Consolas", 10), wrap="none", bg=pal["field"], fg=pal["text"], **options
    )
    box.configure(state="disabled")
    return box


def fill(box, text):
    box.configure(state="normal")
    box.delete("1.0", "end")
    box.insert("end", text)
    box.configure(state="disabled")


def tree(parent, columns, height=10):
    """A table with both scrollbars. columns maps a key to (heading, width)."""
    panel = ttk.Frame(parent)
    view = ttk.Treeview(
        panel, columns=list(columns), show="headings", selectmode="browse", height=height
    )
    for key, (label, width) in columns.items():
        view.heading(key, text=label, anchor="w")
        view.column(key, width=width, minwidth=50, stretch=False)
    view.column(list(columns)[-1], stretch=True)
    for direction, axis, place in (
        ("vertical", "y", dict(row=0, column=1, sticky="ns")),
        ("horizontal", "x", dict(row=1, column=0, sticky="ew")),
    ):
        bar = ttk.Scrollbar(panel, orient=direction, command=getattr(view, axis + "view"))
        bar.grid(**place)
        view.configure(**{axis + "scrollcommand": bar.set})
    view.grid(row=0, column=0, sticky="nsew")
    panel.rowconfigure(0, weight=1)
    panel.columnconfigure(0, weight=1)
    view.panel = panel
    return view


def show_text(ui, title, text):
    win = window(ui, title, (820, 600))
    box = text_box(ui, win)
    box.pack(fill="both", expand=True, padx=12, pady=12)
    fill(box, text)
    return win


ACTIONS = {
    "create": "New file",
    "update": "Will be replaced",
    "same": "No change",
    "keep": "Kept",
    "blocked": "Blocked",
}


class ReviewDialog:
    """Shows what an export changes. accepted stays False unless the user applies it."""

    def __init__(self, ui, todo, again=None):
        self.accepted = False
        self.todo = todo
        self.again = again  # Plans once more with the choices for manually edited files.
        self.resolve = {}
        self.win = win = window(ui, "Review changes", (940, 660))
        body = ttk.Frame(win, padding=14)
        body.pack(fill="both", expand=True)
        ttk.Label(body, text=str(todo.folder), font=("Segoe UI", 11, "bold")).pack(anchor="w")
        self.note = ttk.Label(body, wraplength=880)
        self.note.pack(anchor="w", pady=(4, 8))
        self.files = tree(
            body, {"name": ("File", 230), "action": ("Action", 130), "reason": ("Reason", 380)}, 8
        )
        self.files.panel.pack(fill="x")
        self.box = text_box(ui, body, height=10)
        actions = ttk.Frame(body)
        actions.pack(side="bottom", fill="x", pady=(10, 0))
        self.box.pack(fill="both", expand=True, pady=(8, 0))
        ttk.Button(actions, text="Cancel", command=win.destroy).pack(side="right")
        self.apply_button = ttk.Button(
            actions, text="Apply changes", style="Primary.TButton", command=self.accept
        )
        self.apply_button.pack(side="right", padx=8)
        self.combine = ttk.Button(actions, text="Combine with my edits", command=lambda: self.choose("combine"))
        self.replace = ttk.Button(actions, text="Replace my edits", command=lambda: self.choose("replace"))
        if again:
            self.combine.pack(side="left")
            self.replace.pack(side="left", padx=8)
        self.files.bind("<<TreeviewSelect>>", self.show)
        self.list()

    def choose(self, how):
        name = self.todo.changes[int(self.files.selection()[0])].name
        self.resolve[name] = how
        self.todo = self.again(self.resolve)
        self.list()

    def list(self):
        todo = self.todo
        if todo.problems:
            note = "Nothing can be written yet.\n" + "\n".join(dict.fromkeys(todo.problems))
            if self.again and any(c.action == "blocked" for c in todo.changes):
                note += "\nSelect each blocked file, compare it, then choose what happens to your edits."
        else:
            note = "Replaced files are backed up first. Configuration > Restore previous export undoes this."
        self.note.configure(text=note)
        self.apply_button.state(["disabled" if todo.problems else "!disabled"])
        self.files.delete(*self.files.get_children())
        order = list(ACTIONS)
        ranked = sorted(
            range(len(todo.changes)),
            key=lambda i: (
                todo.changes[i].action != "blocked",
                todo.changes[i].action != "update",
                order.index(todo.changes[i].action),
            ),
        )
        for i in ranked:
            c = todo.changes[i]
            self.files.insert("", "end", iid=str(i), values=(c.name, ACTIONS[c.action], c.reason))
        if ranked:
            self.files.selection_set(str(ranked[0]))
            self.show()

    def show(self, event=None):
        selected = self.files.selection()
        if selected:
            c = self.todo.changes[int(selected[0])]
            text = c.diff() if c.action in ("update", "blocked") else c.text
            fill(self.box, "This file is not text." if isinstance(text, bytes) else text or ACTIONS[c.action])
            blocked = c.action == "blocked"
            self.combine.state(["!disabled" if blocked and c.combined is not None else "disabled"])
            self.replace.state(["!disabled" if blocked else "disabled"])

    def accept(self):
        self.accepted = True
        self.win.destroy()


def review_changes(ui, todo, again=None):
    """The plan to apply, or False when the user cancels."""
    dialog = ReviewDialog(ui, todo, again)
    dialog.win.grab_set()
    ui.win.wait_window(dialog.win)
    return dialog.accepted and dialog.todo


class MoveDialog:
    """Lists every pin a signal can move to, and why the others are rejected."""

    def __init__(self, ui, pin):
        self.ui = ui
        self.pin = pin
        c = ui.data["pins"][pin]
        self.win = win = window(ui, "Move signal", (600, 520))
        body = ttk.Frame(win, padding=14)
        body.pack(fill="both", expand=True)
        name = c["label"] or pin
        ttk.Label(body, text=f"Move {name} from {pin}", font=("Segoe UI", 12, "bold")).pack(anchor="w")
        parts = [ui.data["components"][i]["type"] for i, _ in mcu_project.dependents(ui.data, pin)]
        note = "Settings and wiring templates move with it."
        if parts:
            note += " Also updates: " + ", ".join(dict.fromkeys(parts)) + "."
        ttk.Label(body, text=note, wraplength=550).pack(anchor="w", pady=(4, 8))
        self.pins = tree(body, {"pin": ("Pin", 80), "note": ("Availability", 420)}, 14)
        actions = ttk.Frame(body)
        actions.pack(side="bottom", fill="x", pady=(10, 0))
        self.pins.panel.pack(fill="both", expand=True)
        for target, reason in sorted(
            mcu_project.move_options(ui.data, pin), key=lambda option: bool(option[1])
        ):
            free = ui.board.warning.get(target, "")
            text = "Unavailable. " + reason if reason else "Available" + (". " + free if free else "")
            self.pins.insert("", "end", iid=target, values=(target, text))
        ttk.Button(actions, text="Cancel", command=win.destroy).pack(side="right")
        ttk.Button(actions, text="Move", style="Primary.TButton", command=self.accept).pack(
            side="right", padx=8
        )
        self.pins.bind("<Double-1>", lambda event: self.accept())
        win.grab_set()

    def accept(self):
        selected = self.pins.selection()
        if selected and self.ui.move_signal(self.pin, selected[0]):
            self.win.destroy()


def comparison(record):
    """Text for the Compare button: the draft against the project file as it is now."""
    source = record.get("source", "")
    draft = json.dumps(record["data"], indent=2, sort_keys=True).splitlines()
    if not source:
        return "This project was never saved.\n\n" + "\n".join(draft)
    try:
        raw = Path(source).read_bytes()
        text = raw.decode("utf-8-sig")
        saved = json.dumps(mcu_project.migrate(model.decode(text)), indent=2, sort_keys=True)
    except (OSError, ValueError) as exc:
        return f"{source} cannot be read. {exc}\n\n" + "\n".join(draft)
    note = f"Compared with {source}\n"
    if mcu_store.digest(raw) != record.get("baseline"):
        note += "That file changed after this draft was started. Recovering never overwrites it.\n"
    lines = difflib.unified_diff(saved.splitlines(), draft, "saved file", "draft", lineterm="")
    return note + "\n" + ("\n".join(lines) or "No differences.")


class RecoveryWindow:
    """Unsaved edits of earlier windows. Closing it keeps the drafts for the next start."""

    def __init__(self, ui, found):
        self.ui = ui
        self.found = {str(path): record for path, record in found}
        self.win = win = window(ui, "Recover unsaved work", (760, 540))
        body = ttk.Frame(win, padding=14)
        body.pack(fill="both", expand=True)
        ttk.Label(body, text="Bench Flasher closed with unsaved edits", font=("Segoe UI", 12, "bold")).pack(
            anchor="w"
        )
        ttk.Label(
            body, text="Recover as copy opens the draft unsaved. The original file is not touched."
        ).pack(anchor="w", pady=(4, 8))
        self.list = tree(
            body, {"name": ("Project", 170), "time": ("Last edit (UTC)", 150), "source": ("File", 380)}, 5
        )
        self.list.panel.pack(fill="x")
        for key, record in self.found.items():
            when = str(record.get("time", ""))
            when = f"{when[:4]}-{when[4:6]}-{when[6:8]} {when[9:11]}:{when[11:13]}"
            self.list.insert(
                "",
                "end",
                iid=key,
                values=(record["data"].get("name", "?"), when, record.get("source") or "Never saved"),
            )
        self.list.selection_set(next(iter(self.found)))
        actions = ttk.Frame(body)
        actions.pack(side="bottom", fill="x", pady=(10, 0))
        self.box = text_box(ui, body, height=8)
        self.box.pack(fill="both", expand=True, pady=(8, 0))
        for text, command, style in (
            ("Recover as copy", self.recover, "Primary.TButton"),
            ("Compare", self.compare, "TButton"),
            ("Discard", self.discard, "TButton"),
        ):
            ttk.Button(actions, text=text, command=command, style=style).pack(side="left", padx=(0, 8))
        ttk.Button(actions, text="Later", command=win.destroy).pack(side="right")

    def selected(self):
        items = self.list.selection()
        return items[0] if items else None

    def compare(self):
        key = self.selected()
        if key:
            fill(self.box, comparison(self.found[key]))

    def recover(self):
        key = self.selected()
        if not key:
            return
        try:
            d = mcu_project.migrate(model.decode(json.dumps(self.found[key]["data"])))
        except ValueError as exc:
            return self.ui.error(f"This draft cannot be opened. {exc}")
        if not self.ui.discard():
            return
        self.ui.load(d, None)
        self.ui.clean = {}
        self.ui.refresh()
        self.ui.write_draft()
        # Remove the old draft only once the new window has stored its own.
        if self.ui.draft and self.ui.draft.path.exists():
            self.forget(key)

    def discard(self):
        key = self.selected()
        if key and messagebox.askyesno(
            "Discard draft", "Delete this draft? The project file is not affected.", parent=self.win
        ):
            self.forget(key)

    def forget(self, key):
        mcu_store.discard(key)
        self.found.pop(key)
        self.list.delete(key)
        fill(self.box, "")
        if self.found:
            self.list.selection_set(next(iter(self.found)))
        else:
            self.win.destroy()


class CompatibilityWindow:
    """Searchable view of mcu_compat.rows."""

    def __init__(self, ui):
        self.win = win = window(ui, "Compatibility matrix", (1180, 640))
        body = ttk.Frame(win, padding=14)
        body.pack(fill="both", expand=True)
        bar = ttk.Frame(body)
        bar.pack(fill="x", pady=(0, 8))
        ttk.Label(bar, text="Search").pack(side="left")
        self.query = tk.StringVar()
        entry = ttk.Entry(bar, textvariable=self.query)
        entry.pack(side="left", fill="x", expand=True, padx=8)
        self.count = ttk.Label(bar)
        self.count.pack(side="right")
        widths = dict(zip(mcu_compat.COLUMNS, mcu_compat.WIDTHS))
        self.view = tree(body, {name: (name, widths[name]) for name in mcu_compat.COLUMNS}, 18)
        ttk.Label(body, text=mcu_compat.NOTE, wraplength=1120).pack(
            side="bottom", anchor="w", pady=(8, 0)
        )
        self.view.panel.pack(fill="both", expand=True)
        self.rows = list(mcu_compat.rows())
        self.query.trace_add("write", lambda *_: self.search())
        self.search()
        entry.focus_set()

    def search(self):
        self.view.delete(*self.view.get_children())
        found = mcu_compat.search(self.rows, self.query.get())
        for row in found:
            self.view.insert("", "end", values=[row[name] for name in mcu_compat.COLUMNS])
        self.count.configure(text=f"{len(found)} of {len(self.rows)}")
