"""MCU configuration editor. Hardware actions stay in the main Flasher job queue."""

import json
import time
import csv
import re
from collections import deque
import webbrowser
from copy import deepcopy
from pathlib import Path
import tkinter as tk
from tkinter.scrolledtext import ScrolledText
from tkinter import ttk, filedialog, messagebox, simpledialog
from mcu_devices import BOARDS
import mcu_model as model
import mcu_project
import mcu_resources
import mcu_store
import mcu_clocks
import mcu_catalog
import mcu_history
import mcu_parts
import bench_icons
import mcu_tim
import mcu_advanced
import mcu_board
import mcu_idf
import mcu_ports
from mcu_view import Pinout
import mcu_logic
import mcu_pwm
import bench_mcu_board
import bench_mcu_link
import bench_mcu_desk
import bench_mcu_logic
import bench_mcu_project
import bench_mcu_track
from bench_mcu_logic import ButtonDialog, CalibrateDialog, LogicWindow, PowerDialog, PwmDialog
from bench_mcu_dialogs import (
    CompatibilityWindow,
    MoveDialog,
    RecoveryWindow,
    review_changes,
    show_text,
)


def button(parent, text, fn):
    b = ttk.Button(parent, text=text, command=fn, width=len(text) + 1)
    b.pack(side="left", padx=2)
    return b


def field(parent, label, value, choices=None):
    row = ttk.Frame(parent)
    row.pack(fill="x", pady=2)
    ttk.Label(row, text=label, width=13).pack(side="left")
    var = tk.StringVar(value=value)
    widget = (
        ttk.Entry(row, textvariable=var, width=15)
        if choices is None
        else ttk.Combobox(row, textvariable=var, values=choices, state="readonly", width=15)
    )
    widget.pack(side="left", expand=True, fill="x")
    return var


class Configurator:
    def __init__(self, app):
        self.app = app
        app.mcu_editor = self
        self.win = tk.Toplevel(app.root)
        self.win.geometry(
            f"{min(1290,self.win.winfo_screenwidth()-30)}x{min(870,self.win.winfo_screenheight()-100)}"
        )
        self.win.minsize(1050, 720)
        self.win.protocol("WM_DELETE_WINDOW", self.close)
        self.data = model.new()
        self.path = None
        self.digest = None  # Digest of the opened file, to notice edits by other programs.
        self.legacy = False  # The opened file still has an older format.
        self.draft = None
        self.draft_timer = None
        self.logic = self.linker = None
        self.calibration = None
        self.own_board = None, None
        self.stale_job = None  # A job started for a project that is no longer open.
        self.built = ""
        self.pin = ""
        self.undo = []
        self.redo = []
        self.issues = []
        self.clean = deepcopy(self.data)
        self.recent = app.mcu_recent
        self.make_toolbar()
        menu = tk.Menu(self.win)
        file = tk.Menu(menu, tearoff=False)
        for title, fn in [
            ("New", self.new),
            ("Open JSON", self.open),
            ("Save", self.save),
            ("Save as...", lambda: self.save(True)),
            ("Duplicate", self.duplicate),
            ("Rename", self.rename),
            ("Import existing project...", lambda: bench_mcu_project.ImportWindow(self)),
            ("Compare changes...", lambda: bench_mcu_project.compare_changes(self)),
            ("Export project...", lambda: bench_mcu_project.ExportWindow(self)),
            ("Restore previous export...", self.restore_export),
            ("History...", lambda: bench_mcu_desk.HistoryWindow(self)),
            ("Templates...", lambda: bench_mcu_desk.TemplateWindow(self)),
            ("Move to another board...", lambda: bench_mcu_desk.MigrateWindow(self)),
            ("Reset assignments", self.reset),
        ]:
            file.add_command(label=title, command=fn)
        self.recent_menu = tk.Menu(file, tearoff=False)
        file.add_cascade(label="Recent", menu=self.recent_menu)
        menu.add_cascade(label="Configuration", menu=file)
        device = tk.Menu(menu, tearoff=False)
        device.add_command(label="Toolchain settings", command=self.tools)
        device.add_command(label="Pico SDK settings", command=self.pico_settings)
        device.add_command(label="Match detected chip", command=self.match)
        device.add_command(
            label="Profile sources",
            command=lambda: self.error_info(self.board.sources + "\n" + self.board.docs),
        )
        device.add_command(label="Own boards...", command=lambda: bench_mcu_board.BoardsWindow(self))
        device.add_command(label="Compatibility matrix", command=self.compatibility)
        menu.add_cascade(label="Device", menu=device)
        menu.add_command(label="Rules", command=self.rules)
        menu.add_command(label="Protocols", command=self.protocols)
        menu.add_command(label="Inspect", command=self.inspect)
        editor = tk.Menu(menu, tearoff=False)
        for title, name in [
            ("Open project", "project"),
            ("Show folder", "reveal"),
            ("Compare in editor...", "compare_versions"),
            ("Build in an editor...", "guide"),
            ("Editor settings...", "settings"),
        ]:
            editor.add_command(label=title, command=lambda n=name: getattr(self.desk, n)())
        menu.add_cascade(label="Editor", menu=editor)
        menu.add_command(label="Drivers", command=self.drivers)
        menu.add_command(label="Wiring", command=self.wiring)
        menu.add_command(label="Debug", command=self.debug)
        menu.add_command(label="Releases", command=self.releases)
        menu.add_command(label="Libraries", command=lambda: bench_mcu_project.LibraryWindow(self))
        menu.add_command(label="Power budget", command=lambda: PowerDialog(self))
        self.win.configure(menu=menu)
        self.update_recent()
        for key, fn in [
            ("<Control-s>", self.save),
            ("<Control-o>", self.open),
            ("<Control-n>", self.new),
            ("<F5>", lambda: self.actions["Build"].invoke()),
            ("<F4>", self.validate),
            ("<F7>", lambda: self.show_output(self.serial_page)),
        ]:
            self.win.bind(key, lambda event, action=fn: action())
        target = ttk.Frame(self.win, padding=(12, 6))
        target.pack(fill="x")
        target.columnconfigure(1, weight=1)
        ttk.Label(target, text="Device", style="Column.TLabel").grid(row=0, column=0)
        self.target_keys = list(BOARDS)
        self.target = ttk.Combobox(
            target, state="readonly", width=24, values=[b.name for b in BOARDS.values()]
        )
        self.target.grid(row=0, column=1, sticky="ew", padx=(8, 18))
        self.target.bind("<<ComboboxSelected>>", self.choose_target)
        ttk.Label(target, text="Framework", style="Column.TLabel").grid(row=0, column=2)
        self.framework = ttk.Combobox(target, state="readonly", width=14)
        self.framework.grid(row=0, column=3, padx=(8, 18))
        self.framework.bind("<<ComboboxSelected>>", self.framework_changed)
        self.target_status = ttk.Button(target, command=self.validate)
        self.target_status.grid(row=0, column=4)
        self.workspace = tk.PanedWindow(
            self.win,
            orient="horizontal",
            borderwidth=0,
            sashwidth=10,
            showhandle=True,
            handlesize=8,
            handlepad=36,
            sashcursor="sb_h_double_arrow",
            opaqueresize=True,
        )
        self.workspace.pack(fill="both", expand=True)
        style = ttk.Style(self.win)
        style.configure("Mcu.TNotebook.Tab", padding=(5, 6))
        self.settings = ttk.Notebook(self.workspace, style="Mcu.TNotebook")
        self.output_tabs = ttk.Notebook(self.workspace, style="Output.TNotebook")
        self.center = mid = ttk.Frame(self.workspace, padding=6)
        self.workspace.add(self.settings, width=324, minsize=310, stretch="never")
        self.workspace.add(mid, minsize=330, stretch="always")
        self.workspace.add(
            self.output_tabs,
            width=max(370, min(app.mcu_code_width or 470, 610)),
            minsize=370,
            stretch="never",
        )
        self.workspace.bind("<ButtonRelease-1>", self.remember_code_width, add="+")
        self.device_page = left = self.page("Device")
        self.code_only = False
        self.settings_hidden = False
        self.output_hidden = False
        panels = tk.Menu(menu, tearoff=False)
        menu.add_cascade(label="View", menu=panels)
        for title, fn, key in [
            ("Device selection", lambda: self.show_settings(self.device_page), "F1"),
            ("Toggle settings", self.toggle_settings, "F2"),
            ("Toggle output", self.toggle_output, "F3"),
        ]:
            panels.add_command(label=title, accelerator=key, command=fn)
            self.win.bind("<" + key + ">", lambda event, action=fn: action())
        panels.add_command(label="Code preview", accelerator="F6", command=self.toggle_code)
        self.win.bind("<F6>", lambda event: self.toggle_code())
        panels.add_command(
            label="Toggle light / dark", command=lambda: app.set_theme(not app.dark.get())
        )
        self.code_frame = ttk.Frame(self.output_tabs, padding=(6, 4))
        self.output_tabs.add(self.code_frame, text="Code")
        self.validation = ttk.Frame(self.output_tabs)
        self.messages = tk.Listbox(self.validation, exportselection=False, height=5)
        for direction, side, fill, axis in (
            ("horizontal", "bottom", "x", "x"),
            ("vertical", "right", "y", "y"),
        ):
            scrollbar = ttk.Scrollbar(
                self.validation, orient=direction, command=getattr(self.messages, axis + "view")
            )
            scrollbar.pack(side=side, fill=fill)
            self.messages.configure(**{axis + "scrollcommand": scrollbar.set})
        self.messages.pack(fill="both", expand=True)
        self.output_tabs.add(self.validation, text="Validation")
        self.messages.bind("<<ListboxSelect>>", self.jump)
        self.summary = ScrolledText(self.output_tabs, height=5, wrap="word", state="disabled")
        self.output_tabs.add(self.summary, text="Summary")
        ttk.Label(left, text="Device selection", font=("Segoe UI", 12, "bold")).pack(anchor="w")
        self.query = tk.StringVar()
        ttk.Entry(left, textvariable=self.query, width=25).pack(fill="x", pady=5)
        self.query.trace_add("write", lambda *_: self.filter())
        catalog = ttk.Frame(left)
        catalog.pack(fill="x")
        self.devices = tk.Listbox(catalog, height=7, width=27, exportselection=False)
        scroll = ttk.Scrollbar(catalog, orient="vertical", command=self.devices.yview)
        scroll.pack(side="right", fill="y")
        self.devices.configure(yscrollcommand=scroll.set)
        self.devices.pack(side="left", fill="both", expand=True)
        self.devices.bind("<<ListboxSelect>>", self.choose)
        self.info = ttk.Label(left, wraplength=225, justify="left")
        self.info.pack(fill="x", pady=8)
        ttk.Button(
            left, text="Datasheet / pinout", command=lambda: webbrowser.open(self.board.docs)
        ).pack(fill="x")
        self.view = Pinout(self, mid)
        self.properties = self.page("GPIO")
        self.setup_pages(left)
        self.setup_generation()
        self.advanced(left)
        self.setup_serial()
        self.output_tabs.bind("<<NotebookTabChanged>>", self.output_changed)
        self.output_tabs.bind("<Configure>", self.fit_output_tabs)
        self.output_tabs.select(self.code_frame)
        self.desk = bench_mcu_desk.Desk(self, self.workspace)
        self.console.bind("<Double-1>", self.desk.console_click)
        self.filter()
        self.refresh()
        self.theme()
        self.win.bind("<Configure>", self.resize, add="+")
        self.win.after(400, self.offer_recovery)

    def make_toolbar(self):
        self.toolbar = bar = ttk.Frame(self.win, style="McuBar.TFrame", padding=(9, 6))
        bar.pack(fill="x")
        self.bar_rule = tk.Frame(self.win, height=1)
        self.bar_rule.pack(fill="x")
        self.actions = {}
        self.dividers = []
        self.tip = None
        self.tip_timer = None
        self.compact = None
        groups = [
            [
                ("New", self.new, "New configuration   Ctrl+N"),
                ("Open", self.open, "Open configuration   Ctrl+O"),
                ("Save", self.save, "Save configuration   Ctrl+S"),
            ],
            [
                ("Undo", lambda: self.history(False), "Undo"),
                ("Redo", lambda: self.history(True), "Redo"),
            ],
            [
                ("Validate", self.validate, "Validate configuration   F4"),
                ("Code", self.toggle_code, "Show code   F6"),
                ("Generate", self.preview, "Generate code preview"),
                ("Export", lambda: self.export(True), "Export project"),
            ],
            [
                ("Monitor", lambda: self.show_output(self.serial_page), "Serial monitor   F7"),
                ("Report", self.report, "Export configuration report"),
            ],
            [
                ("Cancel", self.app.cancel_operation, "Cancel current operation"),
                ("Build", lambda: self.build(False), "Build firmware   F5"),
                ("Flash", lambda: self.build(True), "Build and flash firmware"),
            ],
        ]
        col = 0
        for i, group in enumerate(groups):
            if i == len(groups) - 1:
                bar.columnconfigure(col, weight=1, minsize=8)
                col += 1
            elif i:
                divider = tk.Frame(bar, width=1, height=20)
                divider.grid(row=0, column=col, padx=6)
                self.dividers.append(divider)
                col += 1
            for name, fn, hint in group:
                style = name if name in ("Build", "Flash", "Cancel") else "Tool"
                btn = ttk.Button(
                    bar, text=name, command=fn, style="Mcu" + style + ".TButton", compound="left"
                )
                btn.grid(row=0, column=col, padx=2, sticky="ns")
                col += 1
                btn.bind("<Enter>", lambda e, h=hint: self.queue_tip(e.widget, h))
                for event in ("<Leave>", "<ButtonPress-1>", "<Destroy>"):
                    btn.bind(event, self.hide_tip)
                self.actions[name] = btn
        self.set_busy(self.app.busy)

    def rules(self):
        if self.logic is None or not self.logic.win.winfo_exists():
            self.logic = LogicWindow(self)
        self.logic.win.lift()
        return self.logic

    def protocols(self):
        if self.linker is None or not self.linker.win.winfo_exists():
            self.linker = bench_mcu_link.LinkWindow(self)
        self.linker.win.lift()
        return self.linker

    def inspect(self):
        if self.inspector is None or not self.inspector.win.winfo_exists():
            self.inspector = bench_mcu_track.InspectWindow(self)
        self.inspector.win.lift()
        return self.inspector

    def driver_settings(self, index):
        import mcu_driver
        from types import SimpleNamespace

        from bench_mcu_driver import UseDialog

        try:
            p = mcu_driver.check(self.data["components"][index]["package"])
        except ValueError as exc:
            return self.error(f"This driver package cannot be changed here. {exc}")
        UseDialog(SimpleNamespace(ui=self, fill=lambda: None), p, index)

    def drivers(self):
        from bench_mcu_driver import DriversWindow

        return DriversWindow(self)

    def wiring(self):
        from bench_mcu_wiring import WiringWindow

        return WiringWindow(self)

    @staticmethod
    def core_folders():
        import os

        home = [os.environ.get("PLATFORMIO_CORE_DIR"), Path.home() / ".platformio"]
        return [Path(p) for p in home if p]

    def debug(self):
        import bench_mcu_debug

        return bench_mcu_debug.DebugWindow(self, self.core_folders())

    def releases(self):
        import bench_mcu_release

        return bench_mcu_release.ReleaseWindow(self, self.core_folders())

    def ask_reports(self):
        """Event reports stop by themselves 8 seconds after the last request."""
        if self.recorder and self.trace_capable and self.connected:
            self.app.session.monitor.send(f"BF1 {self.connected[1]} TRACE", "LF")

    def ask(self, title, text):
        return messagebox.askyesno(title, text, parent=self.win)

    def add_rule_for(self, pin):
        self.rules().add_rule(self.data["pins"][pin]["id"])

    def compatibility(self):
        CompatibilityWindow(self)

    def offer_recovery(self):
        """List drafts left by a window that ended without closing."""
        try:
            found = mcu_store.abandoned()
        except OSError:
            return
        if found and self.win.winfo_exists():
            self.recovery = RecoveryWindow(self, found)

    def schedule_draft(self):
        if self.draft_timer:
            self.win.after_cancel(self.draft_timer)
        self.draft_timer = self.win.after(800, self.write_draft)

    def write_draft(self):
        """Keep unsaved edits in application storage. A project without edits has no draft."""
        if self.draft_timer:
            self.win.after_cancel(self.draft_timer)
            self.draft_timer = None
        try:
            if self.data == self.clean:
                if self.draft:
                    self.draft.clear()
                return
            if self.draft is None:
                self.draft = mcu_store.Draft()
            self.draft.write(self.data, self.path, self.digest)
        except OSError as exc:
            self.app.status.configure(text=f"Could not save the recovery draft. {exc}")

    def end_draft(self):
        if self.draft_timer:
            self.win.after_cancel(self.draft_timer)
            self.draft_timer = None
        if self.draft:
            try:
                self.draft.close()
            except OSError:
                pass
            self.draft = None

    def hide_tip(self, event=None):
        if self.tip_timer:
            self.win.after_cancel(self.tip_timer)
            self.tip_timer = None
        if self.tip:
            self.tip.destroy()
            self.tip = None

    def queue_tip(self, btn, hint):
        self.hide_tip()

        def show():
            self.tip_timer = None
            self.tip = tk.Toplevel(self.win)
            self.tip.overrideredirect(True)
            ttk.Label(
                self.tip, text=hint, padding=(9, 5), background="#172c43", foreground="white"
            ).pack()
            self.tip.update_idletasks()
            x = min(
                btn.winfo_rootx(),
                self.win.winfo_rootx() + self.win.winfo_width() - self.tip.winfo_reqwidth() - 6,
            )
            self.tip.geometry(f"+{x}+{btn.winfo_rooty()+btn.winfo_height()+4}")

        self.tip_timer = self.win.after(450, show)

    def set_busy(self, busy):
        if not busy:
            self.stale_job = None
        if hasattr(self, "serial_controls"):
            self.update_serial_state()
        btn = self.actions["Cancel"]
        if busy:
            btn.grid()
            btn.state(["!disabled"])
        else:
            btn.grid_remove()
        for name in ("Build", "Flash"):
            self.actions[name].state(["disabled" if busy else "!disabled"])

    def style_toolbar(self, p):
        style = ttk.Style(self.win)
        bg = p["button"]
        style.configure("McuBar.TFrame", background=bg)
        for line in [self.bar_rule, *self.dividers]:
            line.configure(bg=p["border"])
        blue = "#1767ad"
        danger = "#ff9d98" if self.app.dark.get() else "#b42318"
        for role, base, fg, hover in [
            ("Tool", bg, p["text"], p["tab"]),
            ("Build", p["selected"], p["accent"], p["border"]),
            ("Flash", blue, "white", "#10538e"),
            ("Cancel", bg, danger, p["tab"]),
        ]:
            key = "Mcu" + role + ".TButton"
            style.layout(
                key,
                [
                    (
                        "Button.padding",
                        {
                            "sticky": "nswe",
                            "children": [
                                (
                                    "Button.focus",
                                    {"sticky": "nswe", "children": [("Button.label", {"sticky": ""})]},
                                )
                            ],
                        },
                    )
                ],
            )
            style.configure(
                key,
                background=base,
                foreground=fg,
                font=("Segoe UI", 10, "bold" if role in ("Build", "Flash") else "normal"),
                width=0,
                anchor="center",
                padding=(12 if role in ("Build", "Flash") else 7, 5),
            )
            style.map(
                key,
                background=[
                    ("disabled", p["disabled"] if role in ("Build", "Flash") else bg),
                    ("pressed", hover),
                    ("active", hover),
                ],
                foreground=[("disabled", p["disabled_text"])],
            )
        for name, tint in (
            ("Ready", "#48ddbe" if self.app.dark.get() else "#106352"),
            ("Issue", "#ffc279" if self.app.dark.get() else "#924808"),
        ):
            style.configure(name + ".TButton", foreground=tint, font=("Segoe UI", 9, "bold"))
        self.bar_images = []
        size = max(16, self.win.winfo_pixels("13p"))
        for name, btn in self.actions.items():
            color = {"Flash": "white", "Cancel": danger}.get(name, p["accent"])
            normal, disabled = [
                bench_icons.icon(self.win, name, c, size) for c in (color, p["disabled_text"])
            ]
            self.bar_images.extend([normal, disabled])
            btn.configure(
                image=[normal, "disabled", disabled],
                compound="image" if name in ("New", "Open", "Save", "Undo", "Redo") else "left",
            )
        self.win.after_idle(self.measure_toolbar)

    def measure_toolbar(self):
        if not self.win.winfo_exists():
            return
        for name in ("Monitor", "Report", "Export", "Generate", "Validate", "Code", "Cancel"):
            self.actions[name].configure(compound="left")
        self.full_width = sum(btn.winfo_reqwidth() + 4 for btn in self.actions.values()) + 70
        self.compact = None
        self.fit_toolbar(self.win.winfo_width())

    def fit_toolbar(self, width):
        level = 0 if width >= self.full_width else 1 if width >= self.full_width - 135 else 2
        if level == self.compact:
            return
        self.compact = level
        for name in ("Monitor", "Report", "Export", "Generate", "Validate", "Code", "Cancel"):
            hide = level == 2 or (level == 1 and name in ("Monitor", "Report", "Cancel"))
            self.actions[name].configure(compound="image" if hide else "left")

    def resize(self, event):
        if event.widget == self.win and hasattr(self, "full_width"):
            self.fit_toolbar(event.width)

    def remember_code_width(self, event=None):
        if not self.output_hidden and not self.code_only:
            width = self.output_tabs.winfo_width()
            if width >= 370:
                self.app.mcu_code_width = width

    def focus_code(self, enable):
        if self.code_only == enable:
            return
        if enable:
            self.remember_code_width()
        self.code_only = enable
        self.workspace.paneconfigure(self.output_tabs, stretch="always" if enable else "never")
        self.workspace.paneconfigure(self.settings, hide=enable or self.settings_hidden)
        self.workspace.paneconfigure(self.center, hide=enable)
        self.expand_code.configure(text="Restore" if enable else "Expand")

    def fit_output_tabs(self, event):
        # Keep all six labels available at narrow widths and larger Windows font scales.
        from tkinter import font

        tabs = self.output_tabs
        labels = [tabs.tab(tab, "text") for tab in tabs.tabs()]
        for size in (10, 9, 8, 7):
            face = font.Font(root=self.win, family="Segoe UI", size=size)
            spare = event.width - sum(face.measure(label) for label in labels)
            if spare >= len(labels) * 10:
                break
        padding = max(1, min(6, spare // (2 * len(labels)) - 3))
        if getattr(self, "tab_metrics", None) != (size, padding):
            self.tab_metrics = (size, padding)
            style = ttk.Style(self.win)
            style.configure("Output.TNotebook.Tab", font=("Segoe UI", size), padding=(padding, 6))

    def output_changed(self, event):
        if self.output_tabs.select() == str(self.serial_page):
            self.update_serial_state()
        if self.output_tabs.select() != str(self.code_frame):
            self.focus_code(False)

    def toggle_settings(self):
        self.focus_code(False)
        self.settings_hidden = not self.settings_hidden
        self.workspace.paneconfigure(self.settings, hide=self.settings_hidden)

    def show_settings(self, page):
        self.focus_code(False)
        if self.settings_hidden:
            self.toggle_settings()
        self.settings.select(page)

    def toggle_output(self):
        self.focus_code(False)
        self.remember_code_width()
        self.output_hidden = not self.output_hidden
        self.workspace.paneconfigure(self.output_tabs, hide=self.output_hidden)

    def toggle_code(self):
        self.show_output(self.code_frame)

    def show_output(self, page):
        if page != self.code_frame:
            self.focus_code(False)
        if self.output_hidden:
            self.toggle_output()
        self.output_tabs.select(page)

    def theme(self):
        pal = self.app.palette
        self.style_toolbar(pal)
        self.serial_log.configure(highlightbackground=pal["border"])
        for widget in (self.devices, self.messages):
            widget.configure(
                relief="flat",
                highlightthickness=1,
                highlightbackground=pal["border"],
                selectbackground=pal["selected"],
                selectforeground=pal["text"],
                font=("Segoe UI", 10),
            )
        self.workspace.configure(background=pal["border"])
        for canvas in self.scroll_pages.values():
            canvas.configure(background=pal["bg"])
        for w in (
            self.messages,
            self.devices,
            self.summary,
            self.code,
            self.console,
            self.live_log,
            *self.comp.winfo_children(),
        ):
            if isinstance(w, (tk.Text, tk.Listbox)):
                w.configure(bg=pal["field"], fg=pal["text"])
        self.code.tag_configure("keyword", foreground="#67d7ff" if self.app.dark.get() else "#005998")
        self.view.draw()

    def page(self, name):
        frame = ttk.Frame(self.settings, padding=8)
        self.settings.add(frame, text=name)
        return frame

    @property
    def board(self):
        if mcu_board.KEY not in self.data:
            return BOARDS[self.data["board"]]
        if self.own_board[0] is not self.data:
            self.own_board = self.data, mcu_board.of(self.data)
        return self.own_board[1]

    def filter(self):
        self.ids = [
            k
            for k, b in BOARDS.items()
            if all(word in (b.summary() + " " + k).lower() for word in self.query.get().lower().split())
        ]
        self.devices.delete(0, "end")
        for k in self.ids:
            self.devices.insert("end", BOARDS[k].name.split(" / ")[0])

    def choose_target(self, event):
        index = self.target.current()
        if index < 0:
            return
        key = self.target_keys[index]
        if key == self.data["board"]:
            return
        if self.discard():
            self.query.set("")
            self.load(model.new(key), None)
        else:
            self.target.current(self.target_keys.index(self.data["board"]))

    def choose(self, event):
        sel = self.devices.curselection()
        if not sel:
            return
        key = self.ids[sel[0]]
        if key != self.data["board"]:
            if self.discard():
                self.load(model.new(key), None)
            else:
                self.refresh()

    def framework_changed(self, event):
        if self.framework.get() == self.data["framework"]:
            return
        d = deepcopy(self.data)
        d.pop("ports", None)
        d.pop("rtc_utc", None)
        d.update(
            framework=self.framework.get(),
            clock=self.board.mhz,
            tim2=mcu_tim.DEFAULT.copy(),
            advanced=mcu_advanced.DEFAULT.copy(),
            dividers={},
            adc_dma=False,
            ll_gpio=False,
            adc_bits=self.board.adc_bits,
        )
        if self.board.family == "ESP":
            d["system"] = {k: v for k, v in d["system"].items() if k in ("pwm_hz", "ota")}
            d["buses"].pop("I2S", None)
        for bus in d["buses"].values():
            for k in (
                "cs",
                "pullups",
                "address_bits",
                "rx",
                "tx",
                "RTS",
                "CTS",
                "target",
                "dma",
                "width",
            ):
                bus.pop(k, None)
        for pin in d["pins"].values():
            pin.update(
                sample_cycles=0,
                drive=-1,
                samples=1,
                attenuation=11,
                calibrated=False,
                wave_hz=0,
                wave_db=0,
            )
        self.commit(d)

    def select(self, p):
        self.pin = p
        self.show_settings(self.properties)
        self.edit()
        self.view.draw()

    def edit(self):
        frame = self.properties
        for w in frame.winfo_children():
            w.destroy()
        p = self.pin
        b = self.board
        c = self.data["pins"].get(p, model.pin_config())
        modes = b.modes(p, self.data["framework"])
        text = f"{p}   {b.position(p)}" if p else "Select a pin"
        ttk.Label(frame, text=text, font=("Segoe UI", 12, "bold")).pack(anchor="w")
        note = b.reserved.get(p, b.warning.get(p, ""))
        if p in self.signals():
            note += "  " + self.signals()[p]
        if note:
            ttk.Label(frame, text=note, wraplength=270).pack(anchor="w")
        if not modes and p not in self.data["pins"]:
            return
        vars = {}

        def add(key, label, choices=None):
            vars[key] = field(frame, label, c[key], choices)

        add("mode", "Function", modes)
        add("label", "Label")
        add("description", "Description")
        options = ttk.Frame(frame)
        options.pack(fill="x")

        def changed(*_):
            for w in options.winfo_children():
                w.destroy()
            for k in list(vars)[3:]:
                del vars[k]
            mode = vars["mode"].get()
            if mode == "Input":
                vars["pull"] = field(options, "Pull", c["pull"], model.pulls(b, p))
                if p in b.irq.split() and self.data["framework"] in ("Arduino", "ESP-IDF", "Pico SDK"):
                    vars["irq"] = field(
                        options, "Interrupt", c["irq"], model.interrupts(self.data["framework"])
                    )
                    vars["debounce"] = field(options, "Debounce ms", c["debounce"])
            if mode in ("Output", "Open drain"):
                if self.data["framework"] == "STM32Cube":
                    vars["speed"] = field(
                        options, "Output speed", c["speed"], ["Low", "Medium", "High"]
                    )
                for k in (
                    ("initial", "active") if self.data["framework"] == "Arduino" else ("initial",)
                ):
                    vars[k] = field(options, k.title(), c[k], ["LOW", "HIGH"])
                if self.data["framework"] == "ESP-IDF":
                    vars["drive"] = field(options, "Drive (-1 auto)", c["drive"], [-1, 0, 1, 2, 3])
            if mode == "ADC":
                if self.data["framework"] == "STM32Cube":
                    times = model.sample_times(b)
                    vars["sample_cycles"] = field(options, "Cycles x10", c["sample_cycles"], times)
                    ttk.Label(options, text="0 uses default sampling time").pack()
                else:
                    vars["samples"] = field(options, "Average", c["samples"], [1, 2, 4, 8, 16, 32, 64])
                    if b.family == "ESP":
                        vars["attenuation"] = field(
                            options, "Atten. code", c["attenuation"], [0, 2, 6, 11]
                        )
                        ttk.Label(options, text="2 = 2.5 dB, 11 = highest attenuation").pack()
                if self.data["framework"] == "ESP-IDF":
                    vars["calibrated"] = tk.BooleanVar(value=c["calibrated"])
                    ttk.Checkbutton(
                        options, text="Generate calibrated mV reader", variable=vars["calibrated"]
                    ).pack()
            if mode == "DAC" and self.data["framework"] == "ESP-IDF":
                vars["wave_hz"] = field(options, "Cosine Hz", c["wave_hz"])
                vars["wave_db"] = field(options, "Loss dB", c["wave_db"], [0, 6, 12, 18])
                ttk.Label(options, text="0 Hz uses fixed output value below.").pack()
            if mode == "PWM":
                vars["invert"] = tk.BooleanVar(value=c["invert"])
                ttk.Checkbutton(options, text="Invert duty", variable=vars["invert"]).pack()
            if mode in ("PWM", "DAC"):
                vars["duty"] = field(options, "Value 0-255", c["duty"])

        changed()
        vars["mode"].trace_add("write", changed)
        locked = tk.BooleanVar(value=c["locked"])
        ttk.Checkbutton(frame, text="Lock assignment", variable=locked).pack(anchor="w")

        def apply():
            if c["locked"] and locked.get():
                return self.error("Unlock this assignment before editing.")
            entry = mcu_project.carry(c, model.pin_config(), model.pin_config())
            try:
                for k, v in vars.items():
                    entry[k] = type(entry[k])(v.get())
            except ValueError:
                return self.error("Use whole numbers for numeric properties.")
            entry["locked"] = locked.get()
            extras = {"button": ("Input", "Touch"), "touch": ("Touch",), "pwm": ("PWM",)}
            lost = [k for k, modes in extras.items() if k in entry and entry["mode"] not in modes]
            if lost and not self.ask(
                "Change function",
                f"{entry['mode']} does not support the {' and '.join(lost)} settings of this pin. "
                "Remove them? Undo restores them.",
            ):
                return
            for k in lost:
                del entry[k]
            d = deepcopy(self.data)
            d["pins"][p] = entry
            self.commit(d)

        actions = ttk.Frame(frame)
        actions.pack(pady=6)
        button(actions, "Apply", apply)
        button(actions, "Reset pin", self.clear_pin)
        if p in self.data["pins"]:
            button(actions, "Move...", lambda: MoveDialog(self, p))
            button(actions, "Code...", lambda: self.desk.go(self.data["pins"][p]["id"]))
            self.pin_extras(frame, p, self.data["pins"][p])

    def pin_extras(self, frame, p, c):
        """Behaviour of a configured pin that has its own window."""
        row = ttk.Frame(frame)
        text = ""
        if c["mode"] in ("Input", "Touch"):
            button(row, "Button behaviour...", lambda: ButtonDialog(self, p))
            if "button" in c:
                button(row, "Add rule...", lambda: self.add_rule_for(p))
                text = mcu_logic.button_text(p, c, mcu_logic.full(c["button"], mcu_logic.BUTTON))
        elif c["mode"] == "PWM" and (not mcu_pwm.managed(self.data) or "pwm" in c):
            button(row, "PWM timing...", lambda: PwmDialog(self, p))
            if "pwm" in c:
                text = "This pin has its own timing. The value above is not used."
        used = mcu_logic.where_used(self.data, c["id"])
        if used:
            text += ("\n" if text else "") + "Used by rules: " + ", ".join(used)
        row.pack(pady=2)
        if c["mode"] == "Touch" and "button" in c and self.data["diagnostic"]:
            row = ttk.Frame(frame)
            button(row, "Calibrate touch...", lambda: CalibrateDialog(self, p))
            row.pack(pady=2)
        if text:
            ttk.Label(frame, text=text, wraplength=270, justify="left").pack(anchor="w", pady=4)

    def clear_pin(self):
        if self.data["pins"].get(self.pin, {}).get("locked"):
            return self.error("Unlock and apply before resetting.")
        d = deepcopy(self.data)
        used = mcu_logic.where_used(d, d["pins"].get(self.pin, {}).get("id"))
        if used and not self.ask(
            "Reset pin", f"These rules use {self.pin}: {', '.join(used)}. Reset it anyway? Undo restores it."
        ):
            return
        d["pins"].pop(self.pin, None)
        self.commit(d)

    def move_signal(self, source, target):
        """Move a signal with its wiring references as one undo step."""
        try:
            d = mcu_project.move(self.data, source, target)
        except ValueError as exc:
            self.error(exc)
            return False
        self.pin = target
        self.commit(d)
        return True

    def commit(self, d):
        if d != self.data:
            d = mcu_project.fill_ids(deepcopy(d))
            self.undo = (self.undo + [self.data])[-80:]
            self.redo.clear()
            self.data = d
            self.refresh()
            self.schedule_draft()

    def history(self, redo):
        src, dst = (self.redo, self.undo) if redo else (self.undo, self.redo)
        if src:
            dst.append(self.data)
            self.data = src.pop()
            self.refresh()
            self.schedule_draft()

    def refresh(self):
        for key, stack in (("Undo", self.undo), ("Redo", self.redo)):
            self.actions[key].state(["!disabled" if stack else "disabled"])
        target = (self.data["name"], self.data["board"], self.data["framework"])
        if target != getattr(self, "output_target", None):
            self.output = None
            self.output_target = target
        self.win.title(
            f"MCU Configurator  |  {self.data['name']}"
            + (" *" if self.data != self.clean else "")
            + ("  (older format, file unchanged)" if self.legacy else "")
        )
        self.info.configure(
            text=self.board.summary() + ("\nHeader subset only" if not self.board.pads else "")
        )
        self.devices.selection_clear(0, "end")
        if self.data["board"] in self.ids:
            self.devices.selection_set(self.ids.index(self.data["board"]))
            self.devices.see(self.ids.index(self.data["board"]))
        self.target.current(self.target_keys.index(self.data["board"]))
        self.framework.configure(values=self.board.frameworks)
        self.framework.set(self.data["framework"])
        self.issues = model.validate(self.data)
        errors = sum(level == "Error" for level, *_ in self.issues)
        warnings = sum(level == "Warning" for level, *_ in self.issues)
        label = f"{errors} error{'s' if errors!=1 else ''}   /   {warnings} warning{'s' if warnings!=1 else ''}"
        self.target_status.configure(
            text=label if errors or warnings else "No conflicts",
            style="Issue.TButton" if errors or warnings else "Ready.TButton",
        )
        self.messages.delete(0, "end")
        for level, p, msg in self.issues:
            self.messages.insert("end", f"{level}   {p}   {msg}")
        if not self.issues:
            self.messages.insert("end", "Info   No conflicts in supported resources.")
        for w in (self.messages, self.devices, self.summary):
            w.configure(bg=self.app.palette["field"], fg=self.app.palette["text"])
        self.summary.configure(state="normal")
        self.summary.delete("1.0", "end")
        self.summary.insert(
            "end",
            "Resources\n"
            + "\n".join(mcu_resources.table(self.data))
            + "\n\nConfiguration\n"
            + json.dumps(self.data, indent=2),
        )
        self.summary.configure(state="disabled")
        self.edit()
        self.view.draw()
        self.refresh_pages()
        self.refresh_code()
        if self.logic is not None:
            self.logic.refresh()
        if self.linker and self.linker.win.winfo_exists():
            self.linker.refresh()

    def jump(self, event):
        sel = self.messages.curselection()
        if sel and self.issues:
            _, pin, msg = self.issues[sel[0]]
            if pin in self.board.pins:
                self.select(pin)
            else:
                page = self.system
                if any(k in msg for k in ("I2C", "I2S", "SPI", "UART", "RTS", "CTS", "bus")):
                    page = self.bus_page
                elif any(k in msg for k in ("component", "driver", "display", "address", "Servo")):
                    page = self.comp
                self.show_settings(
                    self.scroll_pages[page].master if page in self.scroll_pages else page
                )

    def validate(self):
        self.refresh()
        self.show_output(self.validation)
        return not any(i[0] == "Error" for i in self.issues)

    def error(self, text):
        messagebox.showerror("MCU Configurator", str(text), parent=self.win)

    def discard(self):
        if self.data == self.clean:
            return True
        answer = messagebox.askyesnocancel(
            "Configuration", "Save changes before continuing?", parent=self.win
        )
        return answer is False or (answer is True and self.save())

    def close(self):
        if self.discard():
            self.end_draft()
            self.win.after_cancel(self.poll_id)
            if self.hello_id:
                self.win.after_cancel(self.hello_id)
            self.win.destroy()

    def load(self, d, path, digest=None, legacy=False):
        if self.app.busy and self.app.job is not self.stale_job:
            # The running job belongs to the project being left. Its output stays in the main window.
            self.app.append_text(
                self.console, "\nProject changed. Follow the running task in the main window.\n"
            )
            self.stale_job = self.app.job
        self.reset_usage()
        self.output = None
        self.path = path
        self.digest = digest
        self.legacy = legacy
        self.connected = self.pending_device = None
        self.attempt += 1
        self.live_state.set("Offline")
        self.watch.set(False)
        self.memory_watch.set(False)
        self.clear_samples()
        self.data = d
        self.clean = deepcopy(d)
        self.pin = ""
        self.undo.clear()
        self.redo.clear()
        self.view.fit()
        self.refresh()
        self.update_recent()
        self.write_draft()

    def new(self):
        if self.discard():
            self.load(model.new(self.data["board"]), None)

    def rename(self):
        name = simpledialog.askstring(
            "Project", "Name", initialvalue=self.data["name"], parent=self.win
        )
        if name:
            self.commit(dict(self.data, name=name))

    def duplicate(self):
        # New IDs, so the copy can never regenerate into the folder of the original.
        self.load(mcu_project.duplicate(self.data, self.data["name"] + "_copy"), None)
        self.clean = {}
        self.refresh()
        self.write_draft()

    def reset(self):
        if messagebox.askyesno("Reset", "Clear all assignments and settings?", parent=self.win):
            d = model.new(self.data["board"], self.data["name"])
            self.commit(dict(d, project_id=self.data["project_id"]))

    def update_recent(self):
        if self.path:
            self.recent[:] = [self.path] + [p for p in self.recent if p != self.path][:7]
        self.recent_menu.delete(0, "end")
        for path in self.recent:
            self.recent_menu.add_command(label=path, command=lambda p=path: self.open(p))

    def open(self, path=None):
        if not self.discard():
            return
        path = path or filedialog.askopenfilename(
            parent=self.win, filetypes=[("Configuration", "*.json")]
        )
        if not path:
            return
        try:
            raw = Path(path).read_bytes()
            text = raw.decode("utf-8-sig")
            d = model.decode(text)
        except mcu_project.NewerSchema as exc:
            return show_text(self, Path(path).name + " (read-only)", f"{exc}\n\n{text}")
        except (OSError, ValueError) as exc:
            return self.error(exc)
        legacy = d["schema"] != mcu_project.SCHEMA
        # The upgrade happens in memory. The file changes only when the user saves.
        self.load(mcu_project.migrate(d), path, mcu_store.digest(raw), legacy)
        if legacy:
            self.app.status.configure(
                text="Opened an older project format. The file stays unchanged until you save an upgrade."
            )

    def recover_write(self, folder):
        """Offer to undo a write that was interrupted. True when the folder is usable again."""
        journal = mcu_store.pending(folder)
        if journal is None:
            return True
        if not messagebox.askyesno(
            "Interrupted write",
            f"An earlier write to {folder} did not finish. Restore the previous files?",
            parent=self.win,
        ):
            return False
        return self.roll_back(journal)

    def roll_back(self, journal):
        try:
            kept = mcu_store.roll_back(journal)
        except (OSError, ValueError) as exc:
            self.error(exc)
            return False
        if kept:
            self.error_info("Kept files that were edited afterwards: " + ", ".join(kept))
        return True

    def restore_export(self):
        folder = filedialog.askdirectory(parent=self.win, title="Exported project to restore")
        if not folder or not self.recover_write(folder):
            return
        found = mcu_store.backups(folder)
        if not found:
            return self.error_info("There is no backup for this folder.")
        journal, record = found[0]
        names = "\n".join(
            item["name"] + ("" if item["old"] else "  (will be removed)") for item in record["files"]
        )
        if messagebox.askyesno(
            "Restore previous export",
            f"Undo the last write to {folder}? Files edited since then are kept.\n\n{names}",
            parent=self.win,
        ) and self.roll_back(journal):
            self.app.status.configure(text=f"Restored the previous files in {folder}")

    def save(self, copy=False):
        path = None if copy else self.path
        if path and self.legacy:
            answer = messagebox.askyesnocancel(
                "Older project format",
                "Saving upgrades this project to the current format. Older Bench Flasher versions cannot "
                "open it afterwards.\n\nYes: upgrade this file and keep the original next to it.\n"
                "No: leave this file alone and save an upgraded copy.",
                parent=self.win,
            )
            if answer is None:
                return False
            if not answer:
                path = None
        in_place = bool(path)
        path = path or filedialog.asksaveasfilename(
            parent=self.win, defaultextension=".json", initialfile="config.json"
        )
        if not path:
            return False
        try:
            if not self.recover_write(Path(path).parent):
                return False
            if in_place and self.legacy:
                self.keep_original(Path(path))
            digest = model.save(path, self.data, self.digest if in_place else None)
        except mcu_store.Stale:
            if messagebox.askyesno(
                "Changed on disk",
                f"{path} was changed by another program after you opened it. Nothing was overwritten.\n\n"
                "Save your version as a separate file?",
                parent=self.win,
            ):
                return self.save(True)
            return False
        except (ValueError, OSError) as exc:
            self.error(exc)
            return False
        self.path = str(path)
        self.digest = digest
        self.legacy = False
        self.clean = deepcopy(self.data)
        try:
            mcu_history.record(self.data)
        except OSError as exc:
            self.app.status.configure(text=f"Saved, but the history could not be written. {exc}")
        self.write_draft()
        self.update_recent()
        self.refresh()
        return True

    def keep_original(self, path):
        """Copy a project file byte for byte before its first upgrade."""
        raw = path.read_bytes()
        if mcu_store.digest(raw) != self.digest:
            raise mcu_store.Stale(f"{path} changed on disk after it was opened.")
        n = 0
        while True:
            target = path.with_name(f"{path.stem}.format1{'-' + str(n) if n else ''}{path.suffix}")
            if not target.exists():
                mcu_store.write_atomic(target, raw)
                return
            if target.read_bytes() == raw:
                return
            n += 1

    def signals(self):
        return model.signals(self.data)

    def scroll_page(self, title):
        tab = self.page(title)
        tab.configure(padding=0)
        canvas = tk.Canvas(tab, highlightthickness=0, width=1, height=1)
        scrollbar = ttk.Scrollbar(tab, orient="vertical", command=canvas.yview)
        scrollbar.pack(side="right", fill="y")
        canvas.configure(yscrollcommand=scrollbar.set)
        canvas.pack(side="left", fill="both", expand=True)
        frame = ttk.Frame(canvas, padding=6)
        item = canvas.create_window(0, 0, window=frame, anchor="nw")
        canvas.bind("<Configure>", lambda event: canvas.itemconfigure(item, width=event.width))
        frame.bind("<Configure>", lambda event: canvas.configure(scrollregion=canvas.bbox("all")))
        self.scroll_pages[frame] = canvas
        return frame

    def scroll_settings(self, event):
        for canvas in self.scroll_pages.values():
            if str(event.widget).startswith(str(canvas)) and canvas.yview() != (0.0, 1.0):
                if not isinstance(event.widget, ttk.Combobox):
                    canvas.yview_scroll(-1 if event.delta > 0 else 1, "units")
                break

    def setup_pages(self, left):
        self.scroll_pages = {}
        self.bus_page = self.scroll_page("Buses")
        self.system = self.scroll_page("System")
        self.win.bind("<MouseWheel>", self.scroll_settings, add="+")
        self.bus = "I2C"

    def refresh_pages(self):
        self.bus_editor()
        self.clock_editor()
        self.component_editor()
        self.diag.set(self.data["diagnostic"])
        self.diag_check.configure(
            state=(
                "normal"
                if self.data["framework"] in ("Arduino", "Pico SDK", "ESP-IDF") or self.diag.get()
                else "disabled"
            )
        )
        self.live_pin.configure(values=list(self.data["pins"]))
        if self.live_pin.get() not in self.data["pins"]:
            self.live_pin.set(next(iter(self.data["pins"]), ""))
        self.update_live()

    def auto(self, buses):
        try:
            self.commit(model.assign(self.data, buses))
        except ValueError as exc:
            self.error(exc)

    def bus_editor(self):
        f = self.bus_page
        for w in f.winfo_children():
            w.destroy()
        buses = list(dict.fromkeys(model.bus_names(self.data) + list(self.data["buses"])))
        if not buses:
            ttk.Label(f, text="GPIO only for this generator.").pack()
            return
        if self.bus not in buses:
            self.bus = buses[0]
        key = self.bus
        instance = ttk.Combobox(f, state="readonly", values=buses)
        instance.set(key)
        instance.pack(fill="x", pady=6)

        def switch(e):
            self.bus = instance.get()
            self.bus_editor()
            self.scroll_pages[self.bus_page].yview_moveto(0)

        instance.bind("<<ComboboxSelected>>", switch)
        c = self.data["buses"].get(
            key, dict(pins=model.routes(self.board)[key].split(), rate=model.rate(key))
        )
        values = []
        for i, r in enumerate(model.roles(key)):
            options = model.candidates(self.board, key, i, self.data["framework"])
            current = c["pins"][i] if i < len(c["pins"]) else ""
            values.append(field(f, r, current, options))
        if self.data["framework"] == "STM32Cube":
            if self.board.mhz == 72 and key in model.REMAP:
                routes = [self.board.routes[key].split(), model.REMAP[key]]

                def select_route(event):
                    for var, pin in zip(values, routes[event.widget.current()]):
                        var.set(pin)

                selector = ttk.Combobox(
                    f,
                    state="readonly",
                    values=["Default / " + " ".join(routes[0]), "Remap / " + " ".join(routes[1])],
                )
                selector.pack(fill="x")
                selector.set("Select pin pair")
                selector.bind("<<ComboboxSelected>>", select_route)
            else:
                ttk.Label(f, text=model.af_label(self.board, key, values[0].get())).pack()
        if self.board.family == "Nucleo" and key == "I2C" and self.board.model.endswith("ZI"):
            ttk.Label(f, text="I2C1 uses D14/D15. I2C4 uses D2/D4.").pack()
        if self.board.family == "ESP8266" and key == "UART":

            def swap_uart():
                tx, rx = ("IO15", "IO13") if values[0].get() == "IO1" else ("IO1", "IO3")
                values[0].set(tx)
                values[1].set(rx)

            ttk.Button(f, text="Swap UART pair", command=swap_uart).pack()
            ttk.Label(
                f,
                text="IO15 TX must stay low at boot. IO13 RX overlaps SPI. Swapping disconnects Serial from the USB bridge.",
                wraplength=250,
            ).pack()
        if self.board.family == "PIC32" and key == "SPI":
            ttk.Label(
                f,
                text="Set the Uno32 SPI jumpers for D11 SDO2 and D12 SDI2. Provide your own chip select.",
                wraplength=255,
            ).pack()
        target = None
        if key == "I2C" and self.board.family == "AVR" and self.data["framework"] == "Arduino":
            target = field(f, "Target addr", c.get("target", 0))
            ttk.Label(f, text="0 = controller, 8-119 = target (decimal)").pack()
        if key == "I2S":
            rate = field(f, "Samples/s", c["rate"], [8000, 16000, 32000, 44100, 48000])
            ttk.Label(
                f,
                text="I2S0 controller, stereo input, 16-bit Philips format. External source required.",
                wraplength=235,
            ).pack()
        elif key == "TWAI":
            rate = field(f, "CAN bit/s", c["rate"], [125000, 250000, 500000, 1000000])
            ttk.Label(f, text="Listen only. External transceiver required.", wraplength=255).pack()
        else:
            rate = field(f, "Baud" if key.startswith("UART") else "Clock Hz", c["rate"])
        pico = self.board.family == "Pico"
        idf = self.data["framework"] == "ESP-IDF"
        address = None
        selects = []
        if idf and key == "I2C" and self.board.chip != "esp32s2":
            address = field(f, "Address bits", c.get("address_bits", 7), [7, 10])
        if idf and key == "SPI":
            options = [""] + model.candidates(self.board, "SPI", 0)
            pins = c.get("cs", []) + [""] * 3
            selects = [field(f, f"CS {n} optional", pins[n], options) for n in range(3)]
        if (pico or idf) and key.startswith("I2C"):
            weak = tk.BooleanVar(value=c.get("pullups", False))
            ttk.Checkbutton(f, text="Enable weak internal pull-ups", variable=weak).pack(anchor="w")
        width = None
        if key.startswith("SPI") and self.data["framework"] in ("STM32Cube", "Pico SDK"):
            width = field(f, "Word bits", c.get("width", 8), [8, 16])
        dma = tk.BooleanVar(value=c.get("dma", False))
        if key == "SPI" and self.data["framework"] == "ESP-IDF":
            ttk.Checkbutton(f, text="Enable SPI2 DMA", variable=dma).pack(anchor="w")
        if key == "UART" and self.data["framework"] == "STM32Cube":
            ttk.Checkbutton(f, text="USART1 circular DMA RX (256 bytes)", variable=dma).pack(anchor="w")
        if key.startswith("UART"):
            buffers = {}
            flow = {}
            if pico:
                for k, pins in model.PICO_FLOW[key].items():
                    flow[k] = field(f, k + " optional", c.get(k, ""), [""] + pins)
            if self.data["framework"] == "ESP-IDF":
                for i, k in enumerate(("RTS", "CTS")):
                    flow[k] = field(
                        f, k + " optional", c.get(k, ""), [""] + model.candidates(self.board, key, i)
                    )
                for direction in ("rx", "tx"):
                    buffers[direction] = field(
                        f,
                        direction.upper() + " bytes",
                        c.get(direction, 512),
                        [256, 512, 1024, 2048, 4096],
                    )
            fmt = field(f, "Frame", c.get("format", "8N1"), model.uart_formats(self.board))
        if key == "SPI" and self.data["framework"] not in ("ESP-IDF", "Pico SDK"):
            order = field(
                f,
                "Bit order",
                c.get("order", "MSBFIRST"),
                ["MSBFIRST"] if self.board.family == "PIC32" else ["MSBFIRST", "LSBFIRST"],
            )
        if key.startswith("SPI"):
            mode = field(f, "SPI mode", c.get("mode", 0), [0, 1, 2, 3])

        def apply():
            d = deepcopy(self.data)
            previous = d["buses"].get(key)
            try:
                d["buses"][key] = dict(
                    pins=[v.get() for v in values],
                    rate=int(rate.get()),
                    mode=int(mode.get()) if key.startswith("SPI") else 0,
                    dma=dma.get(),
                    target=int(target.get()) if target else 0,
                    width=int(width.get()) if width else 8,
                )
            except ValueError:
                return self.error("Enter a numeric rate.")
            if address:
                d["buses"][key]["address_bits"] = int(address.get())
            if selects:
                selected = [v.get() for v in selects]
                if selected != sorted(selected, key=lambda x: not bool(x)):
                    return self.error("Choose chip selects in order, starting with CS 0.")
                d["buses"][key]["cs"] = [p for p in selected if p]
            if (pico or idf) and key.startswith("I2C"):
                d["buses"][key]["pullups"] = weak.get()
            if key.startswith("UART"):
                d["buses"][key]["format"] = fmt.get()
                d["buses"][key].update({k: int(v.get()) for k, v in buffers.items()})
                d["buses"][key].update({k: v.get() for k, v in flow.items()})
            if key == "SPI" and d["framework"] not in ("ESP-IDF", "Pico SDK"):
                d["buses"][key]["order"] = order.get()
            d["buses"][key] = mcu_project.carry(previous, d["buses"][key], mcu_project.BUS_FIELDS)
            self.commit(d)

        def remove():
            d = deepcopy(self.data)
            d["buses"].pop(key, None)
            d.get("ports", {}).pop(key.lower() + "_pdc", None)
            if key == "SPI":
                d.get("ports", {}).pop("spim", None)
            if d["framework"] == "Pico SDK":
                for k, (bus, _, _) in mcu_ports.PICO_TRANSFERS.items():
                    if key == bus:
                        d.get("ports", {}).pop(k, None)
            if d["framework"] in ("STM32Cube", "ESP-IDF"):
                cfg = d.get("ports", {})
                for k in list(cfg):
                    if k.startswith(key.lower() + "_"):
                        cfg.pop(k)
                if not cfg:
                    d.pop("ports", None)
            self.commit(d)

        bar = ttk.Frame(f)
        bar.pack(pady=8)
        button(bar, "Enable", apply)
        button(bar, "Disable", remove)
        button(bar, "Auto assign", lambda: self.auto([key]))
        ttk.Button(
            f, text="Assign all available buses", command=lambda: self.auto(model.bus_names(self.data))
        ).pack(fill="x")
        ttk.Label(
            f,
            wraplength=260,
            text="UART frame = bits, parity, stop. Use external I2C pull-ups. Auto assign keeps configured pins.",
        ).pack(pady=6)
        for k, v in self.data["buses"].items():
            ttk.Label(f, text=k + "   " + " / ".join(v["pins"])).pack(anchor="w")

    def clock_editor(self):
        f = self.system
        for w in f.winfo_children():
            w.destroy()
        d = self.data
        custom = d["advanced"]["source"] != "Auto"
        clock = field(
            f,
            "SYS MHz" if custom else "CPU MHz",
            d["clock"],
            [d["clock"]] if custom else mcu_clocks.options(self.board, d["framework"]),
        )
        bits = field(f, "ADC bits", d["adc_bits"], model.resolutions(self.board, d["framework"]))
        ref = (
            field(f, "ADC reference", d["reference"], ["AVCC", "Internal 1.1V", "External AREF"])
            if self.board.family == "AVR"
            else None
        )
        divs = {}
        dma = tk.BooleanVar(value=d["adc_dma"])
        ll = tk.BooleanVar(value=d["ll_gpio"])
        if d["framework"] == "STM32Cube":
            for key, val in zip(("AHB", "APB1", "APB2", "ADC"), mcu_clocks.dividers(d)):
                divs[key] = field(
                    f, key + " divider", val, [2, 4, 6, 8] if key == "ADC" else [1, 2, 4, 8, 16]
                )
            ttk.Checkbutton(f, text="Use STM32 LL for GPIO", variable=ll).pack()
            ttk.Checkbutton(f, text="ADC1 circular DMA scan", variable=dma).pack()
        preview = ttk.Label(f, wraplength=260)
        preview.pack(pady=3)

        def draft():
            return dict(
                d,
                reference=ref.get() if ref else "AVCC",
                clock=int(clock.get()),
                adc_bits=int(bits.get()),
                adc_dma=dma.get(),
                ll_gpio=ll.get(),
                dividers={k: int(v.get()) for k, v in divs.items()},
            )

        def redraw(*_):
            errors = []
            mcu_clocks.check(self.board, draft(), lambda p, msg: errors.append(msg))
            preview.configure(
                text=mcu_clocks.tree(self.board, draft()) + ("\n" + errors[0] if errors else "")
            )

        for var in [clock, *divs.values()]:
            var.trace_add("write", redraw)
        redraw()
        esp_pwm = self.board.family == "ESP" and (
            d["framework"] in ("Arduino", "ESP-IDF") or "pwm_hz" in d["system"]
        )
        if self.board.family == "Pico":
            import mcu_pico

            cfg = d["system"]
            ttk.Checkbutton(f, text="ADC DMA blocks", variable=dma).pack(anchor="w")
            adc_rate = field(
                f,
                "Samples/s",
                cfg.get("adc_hz", 10000),
                [1000, 5000, 10000, 20000, 50000, 100000, 250000, 500000],
            )
            adc_count = field(f, "Block size", cfg.get("adc_count", 128), [32, 64, 128, 256, 512, 1024])
            freq = field(f, "PWM Hz", cfg.get("pwm_hz", 0))
            resolution = field(f, "PWM bits", cfg.get("pwm_bits", 8), list(range(8, 16)))
            watchdog = field(f, "Watchdog ms", cfg.get("watchdog", 0), [0, 500, 1000, 2000, 4000])
            sleep = tk.BooleanVar(value=bool(cfg.get("sleep")))
            ttk.Checkbutton(f, text="Sleep until an interrupt", variable=sleep).pack(anchor="w")
            ttk.Label(
                f, text="0 Hz uses the fastest divider. 0 ms disables the watchdog.", wraplength=247
            ).pack()
            actual = ttk.Label(f, wraplength=250)
            actual.pack()

            def pico_system():
                return dict(
                    pwm_hz=int(freq.get()),
                    pwm_bits=int(resolution.get()),
                    watchdog=int(watchdog.get()),
                    sleep=int(sleep.get()),
                )

            def changed(*_):
                try:
                    actual.configure(text=mcu_pico.timing(dict(d, system=pico_system())))
                except ValueError as exc:
                    actual.configure(text=str(exc))

            for var in (freq, resolution):
                var.trace_add("write", changed)
            changed()
        if esp_pwm:
            cfg = d["system"]
            ota = tk.BooleanVar(value=bool(cfg.get("ota")))
            ttk.Checkbutton(f, text="Dual OTA slots", variable=ota).pack(anchor="w")
            ttk.Label(
                f,
                text=f"Each slot {mcu_idf.slot_size(self.board)//1024} KiB. Changes the partition table. Back up first.",
                wraplength=245,
            ).pack(anchor="w")
            if d["board"].startswith("esp32-s3-devkitc-1-n"):
                ttk.Label(f, text=self.board.sources, wraplength=240).pack(anchor="w")
            if d["framework"] == "ESP-IDF":
                task_watch = tk.BooleanVar(value=bool(cfg.get("watchdog")))
                ttk.Checkbutton(f, text="Watch main task (IDF watchdog)", variable=task_watch).pack(
                    anchor="w"
                )
                sleep_mode = field(
                    f,
                    "Sleep",
                    mcu_idf.SLEEP[cfg["sleep"]] if cfg.get("sleep") in (1, 2) else "Off",
                    mcu_idf.SLEEP,
                )
                wake = field(f, "Wake ms", cfg.get("wake_ms", 1000))
                ttk.Label(f, text="Deep sleep restarts the program on wake.", wraplength=240).pack(
                    anchor="w"
                )
            pwm = field(f, "PWM Hz", d["system"].get("pwm_hz", 0))
            ttk.Label(f, text="Shared 8-bit LEDC · 0 restores 5000 Hz").pack()
        if self.board.family == "AVR":
            hz = field(f, "Timer1 Hz", d["system"].get("timer_hz", 0))
            ttk.Label(f, text="CTC compare A interrupt. 0 disables.").pack()
            if model.timer(d):
                div, _, reload, actual = model.timer(d)
                ttk.Label(
                    f, text=f"16 MHz / {div} → OCR1A {reload}\n{actual:.4f} Hz  ·  {1000/actual:.4f} ms"
                ).pack()

        def apply():
            try:
                updated = draft()
                if self.board.family == "Pico":
                    updated["system"] = pico_system()
                    if dma.get():
                        updated["system"].update(
                            adc_hz=int(adc_rate.get()), adc_count=int(adc_count.get())
                        )
                if esp_pwm:
                    updated["system"] = {"pwm_hz": int(pwm.get())} if int(pwm.get()) else {}
                    if ota.get():
                        updated["system"]["ota"] = 1
                    if d["framework"] == "ESP-IDF":
                        if task_watch.get():
                            updated["system"]["watchdog"] = 1
                        mode = mcu_idf.SLEEP.index(sleep_mode.get())
                        if mode:
                            updated["system"].update(sleep=mode, wake_ms=int(wake.get()))
                if self.board.family == "AVR":
                    updated["system"] = {"timer_hz": int(hz.get())} if int(hz.get()) else {}
                self.commit(updated)
            except ValueError:
                self.error("Enter a numeric frequency.")

        actions = ttk.Frame(f)
        actions.pack(pady=4)
        button(actions, "Apply", apply)
        if d["framework"] == "STM32Cube":
            button(actions, "TIM2...", self.timer_dialog)
            button(actions, "Advanced", self.hardware_dialog)

        if mcu_ports.options(d):
            row = ttk.Frame(f)
            row.pack()
            button(row, "Peripherals / DMA...", self.ports_dialog)

    def ports_dialog(self):
        d = self.data
        choices = mcu_ports.options(d)
        dialog = tk.Toplevel(self.win)
        dialog.title("Peripherals and DMA routing")
        dialog.transient(self.win)
        panel = ttk.Frame(dialog, padding=14)
        panel.pack(fill="both", expand=True)
        names = {
            "compare": "Timer1 out",
            "dac_dtc": "DAC DTC",
            "oc3": "D5 OC3A",
            **{bus.lower() + "_pdc": bus + " PDC" for bus in mcu_ports.PDC},
            "can": "CAN bus",
            "ticker": "Ticker",
            "wdt": "Watchdog",
            "timer6": "TIM6",
            "core_timer": "Core timer",
            "spi_rx": "SPI1 RX",
            "spi_tx": "SPI1 TX",
            "uart_tx": "USART1 TX",
            "i2c_tx": "I2C1 TX",
            "i2c_rx": "I2C1 RX",
            "i2c_bits": "I2C address",
            "i2c_duty": "I2C duty",
            "uart_stream": "USART1 RX",
            "adc_stream": "ADC1",
            "adc_channel": "ADC DMA",
            "spi_channel": "SPI2 DMA",
            "spim": "SPI EasyDMA",
            **{k: k.replace("_", " ").upper() for k in mcu_ports.PICO_TRANSFERS},
            "rtc": "RTC",
            "usb": "Native USB",
            "ethernet": "Ethernet",
            "sdio": "SDIO",
        }
        controls = {}
        for k, values in choices.items():
            idx = d.get("ports", {}).get(k, 0)
            controls[k] = field(
                panel, names[k], values[idx if idx in range(len(values)) else 0], values
            )
        if "rtc" in choices:
            utc = field(panel, "UTC seed", d.get("rtc_utc", model.now()[:19]))
        hints = {
            "compare": "Apply Timer1 Hz under System first. The output toggles at every compare match, producing half the tick frequency.",
            "oc3": "Timer3 drives D5 at the selected frequency. Leave D5 free in GPIO.",
            "dac_dtc": "A0 starts driving the waveform at boot. Check voltage and load. Leave PWM timers free.",
            "uart1_pdc": "Enable UART1, UART2 or UART3 under Buses first. PDC takes exclusive control of each selected port. Disable live diagnostics.",
            "can": "D4 TX and D5 RX require an external CAN transceiver and bus termination.",
            "wdt": "The main loop feeds the watchdog. Check bootloader support and avoid blocking calls.",
            "timer6": "TIM6 increments bf_ticks. Reserve this timer for the generated code.",
            "ticker": "The ESP8266 SDK ticker increments bf_ticks. Timing depends on system load.",
            "core_timer": "The loop polls the PIC32 core counter. Avoid blocking longer than a counter wrap.",
            "rtc": "UTC seed format YYYY-MM-DDTHH:MM:SS. A cold boot resets the time.",
            "adc_channel": "Enable ADC DMA in system settings before choosing a fixed channel.",
            "adc_stream": "DMA2 routes apply to enabled transfers only. Enable ADC DMA or UART RX DMA first.",
            "ethernet": "LAN8720 needs an external 50 MHz clock on IO0 after boot. SDIO requires pull-ups. Check boot straps.",
            "usb": "IO19 and IO20 become D- and D+. Use the UART bridge and a current-limited VBUS supply with backfeed protection.",
        }
        for k in choices:
            if k in hints:
                ttk.Label(panel, text=hints[k], wraplength=380).pack(anchor="w", pady=5)

        def selected():
            return {
                k: choices[k].index(v.get()) for k, v in controls.items() if v.get() != choices[k][0]
            }

        if "spi0_tx" in choices:

            def arrange_pico():
                cfg = mcu_ports.pico_assign(dict(d, ports=selected()))
                for k, v in controls.items():
                    v.set(choices[k][cfg.get(k, 0)])

            ttk.Label(
                panel,
                text="Enable buses first. Select both SPI directions. UART DMA needs loopback diagnostics off.",
                wraplength=350,
            ).pack()
            ttk.Button(panel, text="Resolve DMA conflicts", command=arrange_pico).pack()
        if "spi_rx" in choices:
            ttk.Label(
                panel,
                text="Enable buses first. SPI master RX requires TX DMA. I2C 16:9 duty requires fast mode.",
                wraplength=365,
            ).pack(anchor="w")
            if "adc_stream" in choices:

                def arrange():
                    cfg = mcu_ports.resolve_dma(dict(d, ports=selected()))
                    for k, v in controls.items():
                        v.set(choices[k][cfg.get(k, 0)])

                ttk.Button(panel, text="Resolve DMA conflicts", command=arrange).pack(pady=4)

        def save():
            updated = deepcopy(d)
            cfg = selected()
            updated.pop("ports", None)
            updated.pop("rtc_utc", None)
            if cfg:
                updated["ports"] = cfg
            if cfg.get("rtc"):
                updated["rtc_utc"] = utc.get().strip()
            errors = []
            mcu_ports.validate(updated, lambda pin, msg: errors.append(msg), [])
            if errors:
                return messagebox.showerror("Peripherals", "\n".join(errors), parent=dialog)
            dialog.destroy()
            self.commit(updated)

        ttk.Button(panel, text="Apply", command=save).pack(anchor="e", pady=6)
        dialog.grab_set()

    def hardware_dialog(self):
        d = self.data
        b = self.board
        c = d["advanced"]
        dialog = tk.Toplevel(self.win)
        dialog.title("STM32 clocks, TIM1 and power")
        dialog.transient(self.win)
        dialog.grab_set()
        panel = ttk.Frame(dialog, padding=15)
        panel.pack()
        left = ttk.LabelFrame(panel, text="PLL source", padding=10)
        left.grid(row=0, column=0, sticky="nsew", padx=5)
        right = ttk.LabelFrame(panel, text="TIM1 and power", padding=10)
        right.grid(row=0, column=1, sticky="nsew", padx=5)
        v = {}
        v["source"] = field(left, "Oscillator", c["source"], ["Auto", "HSI", "HSE"])
        ttk.Label(
            left,
            wraplength=255,
            text="Auto uses the system presets. Check the physical crystal before selecting HSE.",
        ).pack(pady=5)
        ttk.Label(
            left, text="HSI 8 MHz / 2 or HSE 8 MHz" if b.mhz == 72 else "HSI 16 MHz or HSE 25 MHz"
        ).pack(pady=5)
        if b.mhz == 72:
            v["multiplier"] = field(left, "Multiplier", c["multiplier"], list(range(2, 17)))
        else:
            for name in ("m", "n", "p", "q"):
                v[name] = field(
                    left, "PLL " + name.upper(), c[name], [2, 4, 6, 8] if name == "p" else None
                )
        ttk.Label(right, text="Complementary PWM on PA8 / PB13\n0 Hz disables both outputs.").pack(
            pady=5
        )
        for name, title in (("rate", "Rate Hz"), ("duty", "Duty %"), ("dead_ns", "Dead time ns")):
            v[name] = field(right, title, c[name])
        v["watchdog"] = field(right, "IWDG ms", c["watchdog"], [0, 500, 1000, 2000, 4000])
        v["sleep"] = tk.BooleanVar(value=c["sleep"])
        ttk.Checkbutton(right, text="Sleep between interrupts", variable=v["sleep"]).pack()
        ttk.Label(
            right, text="0 disables watchdog. Refresh occurs after each user_loop().", wraplength=250
        ).pack()
        preview = ttk.Label(panel, wraplength=550, justify="center")
        preview.grid(row=1, column=0, columnspan=2, pady=10)

        def draft():
            cfg = dict(c, **{k: type(c[k])(x.get()) for k, x in v.items()})
            clock = mcu_advanced.pll(b, cfg) or (
                d["clock"] if d["clock"] in mcu_clocks.options(b, d["framework"]) else b.mhz
            )
            return dict(d, advanced=cfg, clock=clock)

        def changed(*_):
            try:
                candidate = draft()
                preview.configure(text=mcu_advanced.describe(candidate, b))
            except ValueError as exc:
                preview.configure(text=str(exc))

        def apply():
            try:
                candidate = draft()
                mcu_advanced.describe(candidate, b)
            except ValueError as exc:
                return self.error(exc)
            dialog.destroy()
            self.commit(candidate)

        for var in v.values():
            var.trace_add("write", changed)
        changed()
        ttk.Button(panel, text="Apply settings", command=apply).grid(row=2, column=0, columnspan=2)

    def timer_dialog(self):
        dialog = tk.Toplevel(self.win)
        dialog.transient(self.win)
        dialog.title("TIM2 configuration")
        dialog.grab_set()
        panel = ttk.Frame(dialog, padding=16)
        panel.pack()
        old = self.data["tim2"]
        mode = field(panel, "Mode", old["mode"], mcu_tim.MODES)
        fields = ttk.Frame(panel)
        fields.pack(fill="x")
        message = ttk.Label(panel, wraplength=320)
        message.pack(pady=8)

        def draft():
            tim = dict(old, mode=mode.get(), hz=int(hz.get()), duty=int(duty.get()), invert=invert.get())
            return dict(self.data, tim2=tim)

        def preview(*_):
            try:
                message.configure(text=mcu_tim.describe(draft()))
            except ValueError:
                message.configure(text="Enter integer values.")

        def change(*_):
            nonlocal hz, duty, invert
            for w in fields.winfo_children():
                w.destroy()
            choice = mode.get()
            hz = tk.StringVar(value="1000")
            duty = tk.StringVar(value="50")
            invert = tk.BooleanVar(value=False)
            if choice not in ("Off", "Encoder"):
                hz = field(fields, "Overflow Hz" if choice == "Input capture" else "Rate Hz", old["hz"])
                hz.trace_add("write", preview)
            if choice == "PWM":
                duty = field(fields, "Duty %", old["duty"])
            if choice in ("PWM", "Input capture", "Output compare"):
                invert.set(old["invert"])
                ttk.Checkbutton(
                    fields,
                    text="Falling edge" if choice == "Input capture" else "Active low",
                    variable=invert,
                ).pack()
            preview()

        hz = duty = invert = None
        mode.trace_add("write", change)
        change()

        def save():
            try:
                result = draft()
            except ValueError:
                return self.error("Enter integer values.")
            dialog.destroy()
            self.commit(result)

        ttk.Button(panel, text="Apply timer", command=save).pack()

    def setup_generation(self):

        self.output = None
        self.preview_files = {}
        frame = self.code_frame
        header = ttk.Frame(frame)
        header.pack(fill="x", pady=(0, 4))
        ttk.Label(header, text="Code", font=("Segoe UI", 10, "bold")).pack(side="left")
        ttk.Button(header, text="Hide", width=7, command=self.toggle_output).pack(side="right")
        self.expand_code = ttk.Button(
            header, text="Expand", width=9, command=lambda: self.focus_code(not self.code_only)
        )
        self.expand_code.pack(side="right", padx=4)
        self.file = ttk.Combobox(frame, state="readonly", width=12)
        self.file.pack(fill="x")
        self.file.bind("<<ComboboxSelected>>", lambda e: self.render_code())
        bar = ttk.Frame(frame)
        bar.pack(fill="x", pady=4)
        self.find = ttk.Entry(bar, width=6)
        self.find.pack(side="left", expand=True, fill="x", padx=(0, 4))
        self.find.bind("<Return>", lambda e: self.search_code())
        button(bar, "Find", self.search_code)
        button(bar, "Copy", self.copy_code)
        button(bar, "Save file", self.save_file)
        button(bar, "Go to setting", lambda: self.desk.find_in_configuration())
        area = ttk.Frame(frame)
        area.pack(fill="both", expand=True)
        area.columnconfigure(0, weight=1)
        area.rowconfigure(0, weight=1)
        self.code = tk.Text(
            area,
            width=1,
            height=1,
            font=("Consolas", 10),
            wrap="none",
            state="disabled",
            bg="#102234",
            fg="#e2edf5",
            insertbackground="white",
        )
        xscroll = ttk.Scrollbar(area, orient="horizontal", command=self.code.xview)
        yscroll = ttk.Scrollbar(area, orient="vertical", command=self.code.yview)
        self.code.configure(xscrollcommand=xscroll.set, yscrollcommand=yscroll.set)
        self.code.grid(row=0, column=0, sticky="nsew")
        xscroll.grid(row=1, column=0, sticky="ew")
        yscroll.grid(row=0, column=1, sticky="ns")
        self.code.tag_configure("keyword", foreground="#67d7ff")
        self.code.tag_configure("number", foreground="#9ab3c3")
        self.console = ScrolledText(
            self.output_tabs,
            height=5,
            state="disabled",
            font=("Consolas", 10),
            bg="#102234",
            fg="#e2edf5",
        )
        self.usage_tail = ""
        self.usage = {}
        for kind in ("RAM", "Flash"):
            line = ttk.Frame(self.console.frame)
            line.pack(side="top", fill="x", before=self.console.vbar, padx=4, pady=2)
            label = ttk.Label(line, text=kind + "  -")
            label.pack(side="left")
            meter = ttk.Progressbar(line, length=75)
            meter.pack(side="right", fill="x", expand=True, padx=5)
            self.usage[kind] = (label, meter)
        self.output_tabs.add(self.console, text="Build")

    def match(self):
        chip = (self.app.device_info.get("chip") or "").lower().replace("-", "")
        if not chip:
            return self.error("Use Detect on Flash from Files or select the exact board manually.")
        import re

        match = re.match(r"esp32([sc][236])", chip)
        self.query.set("esp32-" + match[1] if match else chip.split()[0])
        self.error_info(
            "Chip identification does not establish the board revision. Confirm the exact model before generating."
        )

    def error_info(self, text):
        messagebox.showinfo("MCU Configurator", text, parent=self.win)

    def pico_settings(self):
        import mcu_pico

        win = tk.Toplevel(self.win)
        win.title("Pico SDK settings")
        win.transient(self.win)
        panel = ttk.Frame(win, padding=16)
        panel.pack()
        ttk.Label(
            panel,
            text=(
                "Offline kit installed. Leave paths blank to use the bundled SDK and picotool."
                if mcu_pico.bundled()
                else "External tools required. Re-run Setup to install the offline Pico kit."
            ),
        ).pack(anchor="w")
        entries = {}
        for key, title in [
            ("pico_sdk", "Pico SDK root"),
            ("picotool", "picotool CMake folder (optional)"),
        ]:
            ttk.Label(panel, text=title).pack(anchor="w", pady=(10, 0))
            bar = ttk.Frame(panel)
            bar.pack(fill="x")
            var = tk.StringVar(value=getattr(self.app, key))
            entries[key] = var
            ttk.Entry(bar, width=64, textvariable=var).pack(side="left")

            def browse(v=var):
                path = filedialog.askdirectory(parent=win, mustexist=True)
                if path:
                    v.set(path)

            button(bar, "Browse", browse)

        def apply():
            for key, check in [
                ("pico_sdk", "external/pico_sdk_import.cmake"),
                ("picotool", "picotoolConfig.cmake"),
            ]:
                path = entries[key].get().strip()
                if (path or (key == "pico_sdk" and not mcu_pico.bundled())) and not (
                    Path(path) / check
                ).is_file():
                    return messagebox.showerror(
                        "Pico SDK", "Choose the folder containing " + check, parent=win
                    )
            for key, v in entries.items():
                setattr(self.app, key, v.get().strip())
            win.destroy()

        def check():
            if self.app.busy:
                return self.error("Wait for the current task to finish.")
            self.show_output(self.console)
            summary.set("Checking tools...")
            versions = []

            def work():
                failures = []
                for name, path in mcu_pico.tools().items():
                    if not path:
                        failures.append(name)
                        continue
                    self.app.events.put(("log", f"\n{path}\n"))
                    status, output = self.app.run_command([path, "--version"])
                    if output.strip():
                        versions.append(name + "  " + output.strip().splitlines()[0])
                    if status:
                        failures.append(name)
                if failures:
                    raise RuntimeError("Missing or unavailable: " + ", ".join(failures))
                return "Pico build tools detected. See output for versions."

            def complete(ok, message):
                if win.winfo_exists():
                    summary.set("\n".join(versions + [message]))

            self.app.begin(
                "Pico tools",
                "\nChecking Pico build tools on PATH\n",
                work,
                uses_port=False,
                on_done=complete,
            )

        actions = ttk.Frame(panel)
        actions.pack(pady=12)
        summary = tk.StringVar()
        ttk.Label(panel, textvariable=summary, wraplength=480).pack(anchor="w")
        button(actions, "Check versions", check)
        button(actions, "Save", apply)

    def tools(self):
        if self.board.family == "Pico":
            return self.pico_settings()
        if self.app.busy:
            return
        win = tk.Toplevel(self.win)
        win.title("Toolchain settings")
        win.transient(self.win)
        frame = ttk.Frame(win, padding=14)
        frame.pack(fill="both", expand=True)
        self.app.locate_platformio(silent=True)
        ttk.Label(frame, text="PlatformIO Core for PlatformIO builds").pack(anchor="w")
        path = ttk.Entry(frame, width=70)
        path.insert(0, self.app.pio_path.get())
        path.pack(fill="x", pady=6)
        ttk.Label(
            frame,
            text="Leave blank for automatic detection. PlatformIO manages the framework and compiler.",
        ).pack()
        bar = ttk.Frame(frame)
        bar.pack(pady=8)

        def browse():
            filename = filedialog.askopenfilename(parent=win, filetypes=[("Executable", "*.exe")])
            if filename:
                path.delete(0, "end")
                path.insert(0, filename)

        def apply():
            selected = path.get().strip()
            if selected and not Path(selected).is_file():
                return messagebox.showerror(
                    "PlatformIO", "Select an existing PlatformIO executable.", parent=win
                )
            self.app.pio_path.delete(0, "end")
            self.app.pio_path.insert(0, path.get().strip())
            win.destroy()
            self.check_tools()

        button(bar, "Browse", browse)
        button(bar, "Apply and check", apply)
        button(bar, "Cancel", win.destroy)

    def check_tools(self):
        exe = self.app.locate_platformio(silent=False)
        if exe:
            self.show_output(self.console)

            def work():
                code, result = self.app.run_command(exe + ["--version"])
                if code:
                    raise RuntimeError("PlatformIO version check failed.")
                return result.strip()

            self.app.begin("Toolchain", "\n" + " ".join(exe) + "\n", work, uses_port=False)

    def preview(self):
        self.refresh()
        if any(i[0] == "Error" for i in self.issues):
            self.show_output(self.validation)
        else:
            self.toggle_code()

    def refresh_code(self):
        import mcu_codegen as gen

        try:
            self.preview_files = gen.files(self.data)
        except ValueError:
            self.preview_files = {}
        names = list(self.preview_files)
        self.file.configure(values=names)
        if self.file.get() not in names:
            self.file.set(next((name for name in names if name.startswith("src/main.")), ""))
        self.render_code()

    def render_code(self):
        import re

        self.code.configure(state="normal")
        self.code.delete("1.0", "end")
        text = self.preview_files.get(
            self.file.get(), "Resolve validation errors to generate firmware."
        )
        for i, line in enumerate(text.splitlines(), 1):
            self.code.insert("end", f"{i:4}  ", "number")
            self.code.insert("end", line + "\n")
            for word in re.finditer(
                r"#\w+|\b(?:static|if|void|return|int|constexpr|while|for|volatile|long)\b", line
            ):
                self.code.tag_add("keyword", f"{i}.{word.start()+6}", f"{i}.{word.end()+6}")
        self.code.configure(state="disabled")

    def search_code(self):
        term = self.find.get()
        if not term:
            return
        pos = self.code.search(term, "insert+1c", "end", nocase=True) or self.code.search(
            term, "1.0", "end", nocase=True
        )
        if pos:
            self.code.tag_remove("sel", "1.0", "end")
            self.code.tag_add("sel", pos, f"{pos}+{len(term)}c")
            self.code.mark_set("insert", pos)
            self.code.see(pos)
            self.code.focus_set()

    def copy_code(self):
        if self.preview_files:
            self.win.clipboard_clear()
            self.win.clipboard_append(self.preview_files[self.file.get()])

    def save_file(self):
        if not self.preview_files:
            return
        path = filedialog.asksaveasfilename(parent=self.win, initialfile=Path(self.file.get()).name)
        if path:
            try:
                Path(path).write_text(self.preview_files[self.file.get()], encoding="utf8")
            except OSError as exc:
                self.error(exc)

    def export(self, choose=False):
        import mcu_codegen as gen

        if self.app.busy:
            return self.error("Wait until the current operation finishes.")
        if not self.validate():
            return
        if choose or not self.output:
            base = filedialog.askdirectory(
                parent=self.win, title="Parent folder for generated firmware project"
            )
            if not base:
                return
            folder = Path(base) / self.data["name"]
        else:
            folder = self.output
        try:
            if not self.recover_write(folder):
                return
            todo = gen.plan(self.data, folder)
            # A new folder needs no review. Existing files are shown before anything is replaced.
            if todo.updates or todo.problems:
                answer = review_changes(self, todo, lambda resolve: gen.plan(self.data, folder, resolve))
                if not answer:
                    return
                todo = answer if isinstance(answer, gen.Plan) else todo
            self.output = gen.apply(todo)
            self.app.status.configure(text=f"Exported {self.output}")
            self.desk.written()
            return self.output
        except (OSError, ValueError) as exc:
            self.error(exc)

    def build(self, upload):
        folder = self.export()
        if not folder:
            return
        self.built = mcu_project.token(self.data)
        app = self.app
        key = self.data["board"]
        if self.board.family == "Pico":
            import mcu_pico

            self.show_output(self.console)
            try:
                mcu_pico.build(app, folder, key, upload)
            except (ValueError, OSError) as exc:
                self.error(exc)
            return
        if not app.set_project(folder) or app.environment.get() != key:
            return self.error("Generated target mismatch.")
        if upload:
            known = (app.device_info.get("chip") or "").replace("-", "").lower()
            if self.board.family in ("ESP", "ESP8266") and known.startswith(("esp32", "esp8266")):
                import re

                match = re.match(r"esp8266|esp32(s[23]|c\d+|h\d|p\d)?", known)
                if match[0] != (
                    self.board.chip
                    or ("esp32s3" if self.board.model.startswith("ESP32-S3") else "esp32")
                ):
                    return self.error(
                        "Detected ESP chip does not match. Detect the target again before flashing."
                    )
            if not messagebox.askyesno(
                "Confirm target",
                f"{self.board.name}\n{self.board.model}\n"
                "Verify the exact hardware, bootloader, pin wiring and power before proceeding."
                + (
                    "\nThis layout replaces the partition table. Back up existing data first."
                    if self.data["system"].get("ota")
                    else ""
                ),
                parent=self.win,
            ):
                return
        app.profile.set("")
        app.project_upload.set(self.board.family == "STM32" or self.board.project_upload)
        app.select_tab(app.notebook.tabs()[0])
        self.show_output(self.console)
        self.reset_usage()
        app._start_platformio(upload=upload, build=True)

    def reset_usage(self):
        self.usage_tail = ""
        for name, (label, meter) in self.usage.items():
            label.configure(text=name + "  -")
            meter.configure(value=0)

    def log(self, text):
        if self.stale_job is not None and self.app.job is self.stale_job:
            return
        self.app.append_text(self.console, text)
        if not isinstance(text, str):
            return
        lines = (self.usage_tail + text).split("\n")
        tail = lines.pop()[-1024:]
        for line in lines:
            if line.startswith("Processing "):
                self.reset_usage()
            match = re.search(r"^\s*(RAM|Flash):.*\(used (\d+) bytes from (\d+) bytes\)", line)
            if match:
                name, used, total = match.groups()
                used, total = int(used), int(total)
                if total:
                    label, meter = self.usage[name]
                    pct = 100 * used / total
                    note = "" if self.built in ("", mcu_project.token(self.data)) else "  before last edit"
                    label.configure(
                        text=f"{name}  {used/1024:.1f} / {total/1024:g} KiB  ({pct:.1f}%){note}"
                    )
                    meter.configure(value=min(100, pct))
        self.usage_tail = tail

    def setup_serial(self):
        app = self.app
        self.serial_page = page = ttk.Frame(self.output_tabs, padding=6)
        self.output_tabs.add(page, text="Serial")
        row = ttk.Frame(page)
        row.pack(fill="x")
        port = ttk.Combobox(
            row,
            width=12,
            textvariable=app.port_value,
            state="readonly",
            postcommand=lambda: port.configure(values=app.port.cget("values")),
        )
        port.pack(side="left", fill="x", expand=True)
        baud = ttk.Combobox(
            row, width=8, textvariable=app.baud_value, values=app.baud.cget("values"), state="readonly"
        )
        baud.pack(side="left", padx=4)
        refresh = ttk.Button(row, text="Refresh", command=app.refresh_ports)
        refresh.pack(side="right")
        controls = ttk.Frame(page)
        controls.pack(fill="x", pady=5)
        connect = ttk.Button(
            controls, text="Connect", style="Primary.TButton", command=app.connect_clicked
        )
        disconnect = ttk.Button(controls, text="Disconnect", command=app.disconnect_clicked)
        connect.pack(side="left")
        disconnect.pack(side="left", padx=4)
        ttk.Button(controls, text="Save", command=app.save_monitor).pack(side="right")
        ttk.Button(controls, text="Clear", command=app.clear_monitor).pack(side="right", padx=4)
        self.serial_status = ttk.Label(page, style="Hint.TLabel", wraplength=310)
        self.serial_status.pack(anchor="w", pady=(0, 5))
        footer = ttk.Frame(page)
        footer.pack(side="bottom", fill="x", pady=(5, 0))
        self.serial_command = ttk.Entry(footer, width=10)
        self.serial_command.pack(side="left", fill="x", expand=True)
        ending = ttk.Combobox(
            footer,
            state="readonly",
            width=6,
            textvariable=app.ending_value,
            values=app.ending.cget("values"),
        )
        ending.pack(side="left", padx=4)
        send = ttk.Button(
            footer,
            text="Send",
            style="Primary.TButton",
            command=lambda: app.send_command(self.serial_command),
        )
        send.pack(side="right")
        self.serial_command.bind("<Return>", lambda event: send.invoke())
        self.serial_log = ScrolledText(page, height=5, width=12, state="disabled", wrap="word")
        app.core.style_console(self.serial_log)
        for tag in ("sent", "warn", "error"):
            self.serial_log.tag_configure(tag, foreground=app.monitor_log.tag_cget(tag, "foreground"))
        self.serial_log.pack(fill="both", expand=True)
        app.append_text(self.serial_log, app.monitor_log.get("1.0", "end-1c"))
        self.serial_controls = (port, baud, refresh, connect, disconnect, send, ending)
        self.update_serial_state()

    def update_serial_state(self):
        app = self.app
        monitor = app.session.monitor
        owned = app.session.owner == "monitor"
        connected = owned and monitor.active
        state = "Disconnected"
        if owned:
            state = "Connecting..."
            if connected and monitor.settings:
                state = f"Connected to {monitor.settings[0]} at {monitor.settings[1]} baud"
        if app.monitor_paused.get():
            state += "  /  Monitor paused"
        self.serial_status.configure(text=state)
        enabled = (not owned, not owned, not owned, not owned, owned, connected, True)
        for widget, allowed in zip(self.serial_controls, enabled):
            widget.state(["!disabled" if allowed and not app.busy else "disabled"])

    def advanced(self, left):
        self.comp = self.page("Parts")
        self.live = ttk.Frame(self.output_tabs)
        self.output_tabs.add(self.live, text="Live test")
        self.serial_buffer = ""
        self.connected = None
        self.pending_device = None
        self.live_state = tk.StringVar(value="Offline")
        bar = ttk.Frame(self.live)
        bar.pack(fill="x")
        self.diag = tk.BooleanVar()
        self.diag_check = ttk.Checkbutton(
            bar,
            text="Generate diagnostics (115200)",
            variable=self.diag,
            command=lambda: self.commit(dict(self.data, diagnostic=self.diag.get())),
        )
        self.diag_check.pack(side="left")
        button(bar, "Handshake", self.handshake)
        ttk.Label(self.live, textvariable=self.live_state, wraplength=335).pack(anchor="w", padx=6)
        body = ttk.Frame(self.live)
        body.pack(fill="x")
        self.live_pin = ttk.Combobox(body, width=10, state="readonly")
        self.live_pin.pack(side="left")
        self.live_pin.bind("<<ComboboxSelected>>", lambda e: (self.update_live(), self.draw_trace()))
        self.live_actions = {}
        actions = ttk.Frame(self.live)
        actions.pack(fill="x")
        for i, action in enumerate(
            ("READ", "LOW", "HIGH", "TOGGLE", "PWM", "HZ", "SCAN", "UART", "CAN")
        ):
            btn = ttk.Button(actions, text=action, width=7, command=lambda a=action: self.send(a))
            btn.grid(row=i // 3, column=i % 3, sticky="ew", padx=2, pady=2)
            actions.columnconfigure(i % 3, weight=1)
            self.live_actions[action] = btn
        self.memory_capable = self.trace_capable = False
        self.recorder = self.inspector = None
        self.memory_watch = tk.BooleanVar()
        self.memory_poll = ttk.Checkbutton(actions, text="Every 3 s", variable=self.memory_watch)
        self.memory_poll.grid(row=3, column=2, sticky="e", padx=3)
        self.live_actions["MEMORY"] = ttk.Button(
            actions, text="Check memory", command=lambda: self.send("MEMORY")
        )
        self.live_actions["MEMORY"].grid(row=3, column=0, columnspan=2, sticky="ew", padx=2, pady=2)
        self.pwm = tk.Spinbox(body, from_=0, to=255, width=5)
        self.pwm.pack(side="left")
        button(body, "Graph", lambda: self.app.select_tab(self.app.graph_tab.frame))
        controls = ttk.Frame(self.live)
        controls.pack(fill="x")
        self.all_pins = tk.BooleanVar()
        ttk.Checkbutton(controls, text="Cycle pins", variable=self.all_pins).pack(side="left")
        button(controls, "Save CSV", self.save_samples)
        button(controls, "Clear", self.clear_samples)
        button(controls, "Stop", self.stop_live)
        self.samples = deque(maxlen=10000)
        self.traces = {}
        self.chart = tk.Canvas(self.live, height=104, width=180, bg="#102234", highlightthickness=0)
        self.chart.pack(fill="x", pady=3)
        self.chart.bind("<Configure>", lambda e: self.draw_trace())
        self.live_log = tk.Text(self.live, height=3, state="disabled", bg="#102234", fg="#e2edf5")
        self.live_log.pack(fill="both", expand=True)
        self.watch = tk.BooleanVar()
        ttk.Checkbutton(body, text="Poll 2 Hz", variable=self.watch).pack(side="left")
        self.attempt = 0
        self.hello_id = None
        self.poll_id = self.win.after(500, self.poll_live)

    def clear_samples(self):
        self.samples.clear()
        self.traces.clear()
        self.next_pin = 0
        self.draw_trace()

    def save_samples(self):
        if not self.samples:
            return self.error("No readings captured yet.")
        rows = list(self.samples)
        path = filedialog.asksaveasfilename(
            parent=self.win, defaultextension=".csv", filetypes=[("CSV", "*.csv")]
        )
        if path:
            try:
                with open(path, "w", newline="", encoding="utf-8") as f:
                    writer = csv.writer(f)
                    writer.writerow(("unix_seconds", "configuration", "pin", "mode", "value"))
                    writer.writerows(rows)
            except OSError as exc:
                self.error(exc)

    def draw_trace(self):
        c = self.chart
        c.delete("all")
        pin = self.live_pin.get()
        values = self.traces.get(pin)
        if not values:
            c.create_text(
                10, 14, anchor="w", fill="white", text="Select a readable pin and press READ or Poll"
            )
            return
        lo, hi = min(values), max(values)
        c.create_text(
            10,
            14,
            anchor="w",
            fill="white",
            text=f"{pin}   {values[-1]}     Min {lo}    Max {hi}    n={len(values)}",
        )
        width = max(1, c.winfo_width() - 20)
        points = []
        for i, v in enumerate(values):
            x = 10 + width * i / max(1, len(values) - 1)
            y = 62 if hi == lo else 94 - 64 * (v - lo) / (hi - lo)
            points.extend((x, y))
        if len(values) > 1:
            c.create_line(*points, fill="#44ddcb", width=2)
        c.create_oval(x - 3, y - 3, x + 3, y + 3, fill="white")

    def readable(self):
        return [
            p for p, c in self.data["pins"].items() if c["mode"] in ("Input", "Output", "ADC", "Touch")
        ]

    def record_memory(self, line):
        # Keep the numeric fields and units explicit for CSV consumers.
        if not line.startswith("BF1 "):
            return
        fields = {
            "Build flash": "Build flash",
            "Flash KiB": "Flash",
            "RAM KiB": "RAM",
            "Flash": "Flash",
            "PSRAM": "PSRAM",
            "Free heap": "Free heap",
            "Internal heap free": "Internal heap free",
            "largest block": "Largest block",
            "Heap allocated": "Heap allocated",
            "SRAM": "Build SRAM",
            "stack/heap gap": "Estimated stack/heap gap",
            "Stack margin": "Estimated stack margin",
        }
        when = time.time()
        for field, value in re.findall(
            r"(?:^| )(" + "|".join(fields) + r")[=~](\d{1,10})(?= |$)", line[4:]
        ):
            size = int(value) * (1024 if field.endswith(" KiB") else 1)
            self.samples.append((when, self.connected[1], "MEMORY", fields[field] + " (bytes)", size))

    def record_sample(self, line):
        if not line.startswith("BF1 "):
            return
        pin, _, value = line[4:].partition("=")
        if (
            pin not in self.readable()
            or not value.isascii()
            or not value.isdecimal()
            or len(value) > 10
        ):
            return
        v = int(value)
        self.samples.append((time.time(), self.connected[1], pin, self.data["pins"][pin]["mode"], v))
        self.traces.setdefault(pin, deque(maxlen=120)).append(v)
        if pin == self.live_pin.get():
            self.draw_trace()

    def stop_live(self, reason="Offline"):
        self.attempt += 1
        self.connected = self.pending_device = None
        self.watch.set(False)
        self.memory_watch.set(False)
        self.live_state.set(reason)
        self.update_live()

    def live_tick(self):
        self.update_live()
        if not self.connected:
            return
        now = time.monotonic()
        if now - self.last_ready >= 7:
            self.stop_live("No response. Check the board and handshake again.")
            return
        try:
            if now - self.last_probe >= 3:
                self.app.session.monitor.send("BF1 HELLO", "LF")
                self.last_probe = now
                self.ask_reports()
                if self.memory_watch.get() and self.memory_capable:
                    self.app.session.monitor.send(f"BF1 {self.connected[1]} MEMORY", "LF")
            if self.watch.get():
                pins = self.readable()
                if self.all_pins.get() and pins:
                    pin = pins[self.next_pin % len(pins)]
                    self.next_pin += 1
                    self.app.session.monitor.send(f"BF1 {self.connected[1]} READ {pin}", "LF")
                else:
                    self.send("READ")
        except RuntimeError:
            self.stop_live("Serial connection lost")

    def poll_live(self):
        if self.output_tabs.select() == str(self.serial_page):
            self.update_serial_state()
        if self.connected:
            self.live_tick()
        self.poll_id = self.win.after(500, self.poll_live)

    def report(self):
        import mcu_reports

        path = filedialog.asksaveasfilename(
            parent=self.win,
            defaultextension=".pdf",
            filetypes=[("PDF", "*.pdf"), ("CSV", "*.csv"), ("Markdown", "*.md"), ("JSON", "*.json")],
        )
        if path:
            try:
                mcu_reports.write(self.data, path)
            except (ImportError, OSError, ValueError) as exc:
                self.error(exc)

    def component_editor(self):
        f = self.comp
        for w in f.winfo_children():
            w.destroy()
        custom = mcu_catalog.CUSTOM
        arduino = self.data["framework"] == "Arduino" or any(c["type"] != custom for c in self.data["components"])
        ttk.Button(f, text="Add custom part...", command=lambda: bench_mcu_project.CustomPart(self)).pack(anchor="w", pady=(0, 6))
        if not arduino:
            ttk.Label(f, text="The templates with drivers need Arduino.").pack(anchor="w")
        kinds = [k for k in model.COMPONENTS if k != custom and arduino]
        kind = field(f, "Template", "LED" if arduino else "", kinds)
        pin = field(f, "Signal / CS", self.pin, list(self.data["pins"]))
        value = field(f, "Address/note", "")
        driver = tk.BooleanVar()
        check = ttk.Checkbutton(f, text="Initialize driver on boot", variable=driver)
        check.pack(anchor="w")
        desc = ttk.Label(f, wraplength=270)
        desc.pack(anchor="w", pady=5)

        def changed(*_):
            if not kind.get():
                return check.configure(state="disabled")
            mode, note, lib = model.COMPONENTS[kind.get()]
            driver.set(False)
            supported = mcu_parts.supported(kind.get(), self.board)
            check.configure(state="normal" if supported else "disabled")
            if supported:
                lib = mcu_parts.DRIVERS[kind.get()][0]
            desc.configure(
                text=mode
                + " · "
                + note
                + ("\nSuggested driver: " + lib if lib else "")
                + (
                    "\nServo may move on boot."
                    if kind.get() == "Servo motor"
                    else "\nBuild downloads required libraries." if supported else "\nGPIO setup only."
                )
            )

        changed()
        kind.trace_add("write", changed)

        def add():
            if not kind.get():
                return
            item = dict(type=kind.get(), pin=pin.get(), value=value.get(), driver=driver.get())
            if model.COMPONENTS[kind.get()][0] == "I2C":
                item["pin"] = "I2C"
            if kind.get() in {*model.AUX, *mcu_parts.SENSORS, *mcu_parts.SCREENS}:
                self.part_settings(item)
            else:
                self.commit(dict(self.data, components=self.data["components"] + [item]))

        def remove():
            if items.curselection():
                d = deepcopy(self.data)
                d["components"].pop(items.curselection()[0])
                self.commit(d)

        items = tk.Listbox(
            f,
            height=7,
            exportselection=False,
            bg=self.app.palette["field"],
            fg=self.app.palette["text"],
        )
        items.pack(fill="x")
        for c in self.data["components"]:
            items.insert(
                "end",
                ("[Driver] " if c.get("driver") else "")
                + (c["profile"]["name"] if c["type"] == custom else c["type"] + " / " + c["pin"])
                + " "
                + c["value"],
            )
        bar = ttk.Frame(f)
        bar.pack()
        button(bar, "Add", add)
        button(bar, "Remove", remove)

        def settings():
            if items.curselection():
                index = items.curselection()[0]
                item = self.data["components"][index]
                if "package" in item:
                    return self.driver_settings(index)
                if item["type"] == custom:
                    return bench_mcu_project.CustomPart(self, index)
                self.part_settings(deepcopy(item), index)

        more = button(bar, "Settings", settings)
        more.state(["disabled"])

        def selection(event):
            if items.curselection():
                enabled = self.data["components"][items.curselection()[0]]["type"] in model.COMPONENTS
                more.state(["!disabled" if enabled else "disabled"])

        items.bind("<<ListboxSelect>>", selection)

    def part_settings(self, item, index=None):
        kind = item["type"]
        dialog = tk.Toplevel(self.win)
        dialog.transient(self.win)
        dialog.title(kind)
        panel = ttk.Frame(dialog, padding=16)
        panel.pack(fill="both", expand=True)
        dialog.grab_set()
        opts = item.get("options", {})
        values = {}
        init = tk.BooleanVar(value=item.get("driver", False))
        if mcu_parts.supported(kind, self.board):
            ttk.Checkbutton(
                panel, text="Initialize " + mcu_parts.DRIVERS[kind][0] + " on boot", variable=init
            ).pack()
            if kind == "Servo motor":
                ttk.Label(panel, text="Attaching the servo can cause movement.").pack()
        signal = None
        if model.COMPONENTS[kind][0] != "I2C":
            signal = field(panel, "Signal / CS", item["pin"], list(self.data["pins"]))
        note = field(panel, "Address/note", item["value"])
        if kind in model.AUX:
            values["controller"] = field(
                panel, "Controller", opts.get("controller", mcu_parts.DRIVERS[kind][0])
            )
        if kind in model.DISPLAYS:
            for key in ("width", "height"):
                values[key] = field(panel, key.title() + " px", opts.get(key, ""))
            values["rotation"] = field(
                panel, "Rotation °", opts.get("rotation", "0"), ["0", "90", "180", "270"]
            )
        for key, mode in model.AUX.get(kind, {}).items():
            values[key] = field(
                panel,
                key,
                opts.get(key, ""),
                [""] + [p for p, c in self.data["pins"].items() if c["mode"] == mode],
            )
        links = {}
        numbers = {"": "", **bench_mcu_logic.names(self.data, "value")}
        every = {"": "", **bench_mcu_logic.names(self.data, "number")}

        def link(key, text, table):
            shown = next((n for n, v in table.items() if v == opts.get(key, "")), "")
            links[key] = field(panel, text, shown, list(table)), table

        if kind in mcu_parts.SENSORS:
            readings, shortest = mcu_parts.SENSORS[kind]
            for key, unit, _ in readings:
                link(key, f"{key.title()} {unit}", numbers)
            values["scale"] = field(panel, "Multiply by", opts.get("scale", "1"), mcu_parts.SCALES)
            values["interval"] = field(panel, "Read every ms", opts.get("interval", str(max(2000, shortest))))
        for n in range(1, mcu_parts.SCREENS.get(kind, 0) + 1):
            link(f"line{n}", f"Line {n} shows", every)
        if links and len(every) == 1:
            ttk.Label(panel, text="Add variables under Rules > Variables first.").pack()
        text = "Choose the variable for each reading." if kind in mcu_parts.SENSORS else ""
        ttk.Label(panel, text=text or "Set bus speed under Buses. Add touch separately.").pack(pady=8)

        def accept():
            item.update(driver=init.get(), value=note.get(), pin=signal.get() if signal else "I2C")
            item["options"] = {**opts, **{k: v.get() for k, v in values.items()}}
            for key, (v, table) in links.items():
                if table.get(v.get()):
                    item["options"][key] = table[v.get()]
                else:
                    item["options"].pop(key, None)
            parts = self.data["components"].copy()
            if index is None:
                parts.append(item)
            else:
                parts[index] = item
            dialog.destroy()
            self.commit(dict(self.data, components=parts))

        ttk.Button(panel, text="Apply", command=accept).pack()

    def identity(self):
        import mcu_codegen

        session = self.app.session
        if session.owner == "monitor" and session.monitor.active and self.data["diagnostic"]:
            return (session.monitor.connection_id, mcu_codegen.token(self.data))
        return None

    def handshake(self):
        if not self.data["diagnostic"] or not self.validate():
            return self.error(
                "Enable diagnostics and flash this Arduino, ESP-IDF or Pico SDK configuration first."
            )
        self.show_output(self.live)
        monitor = self.app.session.monitor
        if self.app.session.owner != "monitor":
            self.app.baud.set("115200")
        elif not monitor.settings or monitor.settings[1] != 115200:
            return self.error("Reconnect the monitor at 115200 baud.")
        if not self.app.ensure_monitor():
            return
        self.attempt += 1
        attempt = self.attempt
        self.connected = self.pending_device = None
        self.watch.set(False)
        self.memory_watch.set(False)
        self.clear_samples()
        self.serial_buffer = ""
        self.live_state.set("Waiting for matching BF1 firmware...")
        self.update_live()
        if self.hello_id:
            self.win.after_cancel(self.hello_id)
        self.hello_id = self.win.after(1800, lambda: self.hello(attempt, monitor.thread, 5))

    def hello(self, attempt, thread, tries):
        if attempt != self.attempt or self.connected:
            return
        monitor = self.app.session.monitor
        if not tries or monitor.thread is not thread:
            self.pending_device = None
            self.live_state.set("No match. Check firmware and 115200 baud.")
            return
        self.pending_device = self.identity()
        if self.pending_device:
            try:
                monitor.send("BF1 HELLO", "LF")
            except RuntimeError:
                self.pending_device = None
        self.hello_id = self.win.after(1000, lambda: self.hello(attempt, thread, tries - 1))

    def feed(self, text):
        if not (self.connected or self.pending_device):
            return
        self.app.append_text(self.live_log, text)
        self.serial_buffer += text
        while "\n" in self.serial_buffer:
            line, self.serial_buffer = self.serial_buffer.split("\n", 1)
            if (
                self.pending_device
                and self.pending_device == self.identity()
                and line.strip() == "BF1 READY " + self.pending_device[1]
            ):
                self.last_probe = self.last_ready = time.monotonic()
                # The 1.19 S3 diagnostic builds predate the capability announcement.
                self.memory_capable = self.data["framework"] == "Arduino" and self.data[
                    "board"
                ].startswith("esp32-s3-devkitc-1-n")
                self.trace_capable = False
                self.connected = self.pending_device
                self.pending_device = None
                self.live_state.set("Matched · " + self.board.name)
                self.update_live()
            elif self.connected and self.connected == self.identity():
                if line.strip() == "BF1 READY " + self.connected[1]:
                    self.last_ready = time.monotonic()
                elif line.strip() == "BF1 CAPS MEMORY":
                    if not self.memory_capable:
                        self.memory_capable = True
                        self.update_live()
                elif line.strip() == "BF1 CAPS TRACE":
                    self.trace_capable = True
                elif line.startswith("BF1 READY "):
                    self.stop_live("Firmware changed. Handshake again.")
                else:
                    self.record_memory(line.strip())
                    self.record_sample(line.strip())
                    if self.recorder:
                        self.recorder.take(line.strip(), time.monotonic())
                    if self.calibration is not None:
                        self.calibration.take(line.strip())
        self.serial_buffer = self.serial_buffer[-200:]

    def loopback_ports(self):
        return [
            k
            for k, c in self.data["buses"].items()
            if k.startswith("UART")
            and not (self.data["framework"] == "ESP-IDF" and c.get("RTS"))
            and (
                self.board.family == "Pico"
                and not c.get("RTS")
                or self.board.family != "Pico"
                and k != "UART"
            )
        ]

    def update_live(self):
        active = self.connected is not None and self.connected == self.identity()
        if not active and self.connected:
            self.connected = None
            self.watch.set(False)
            self.memory_watch.set(False)
            self.live_state.set("Offline")
        mode = self.data["pins"].get(self.live_pin.get(), {}).get("mode")
        for op, w in self.live_actions.items():
            if op == "MEMORY":
                if self.data["framework"] not in ("Arduino", "ESP-IDF", "Pico SDK"):
                    w.configure(state="disabled")
                    w.grid_remove()
                    self.memory_poll.grid_remove()
                    continue
                self.memory_poll.grid()
                self.memory_poll.configure(
                    state="normal" if active and self.memory_capable else "disabled"
                )
                w.grid()
                w.configure(
                    text="Check memory" if not active or self.memory_capable else "Update diagnostics"
                )
            allowed = {
                "MEMORY": self.memory_capable,
                "READ": mode in ("Input", "Output", "ADC", "Touch"),
                "CAN": "TWAI" in self.data["buses"],
                "PWM": mode == "PWM",
                "HZ": mode == "PWM" and self.board.family == "ESP",
                "SCAN": "I2C" in self.data["buses"] and not self.data["buses"]["I2C"].get("target"),
                "UART": bool(self.loopback_ports()),
            }.get(op, mode == "Output")
            w.configure(state="normal" if active and allowed else "disabled")

    def send(self, op):
        self.update_live()
        if not self.connected or self.live_actions[op].instate(["disabled"]):
            return
        cmd = op if op in ("SCAN", "CAN", "MEMORY") else op + " " + self.live_pin.get()
        if op == "UART":
            choices = self.loopback_ports()
            name = simpledialog.askstring(
                "UART loopback",
                "Disconnect peripherals and connect TX to RX. Send byte 0x55 on "
                + ", ".join(choices)
                + "?",
                initialvalue=choices[0],
                parent=self.win,
            )
            if not name or not self.connected or self.connected != self.identity():
                return
            if name not in choices:
                return self.error("Choose an enabled UART.")
            cmd = "TEST " + name
        if op == "HZ":
            hz = simpledialog.askinteger(
                "PWM frequency", "All PWM pins (Hz)", minvalue=100, maxvalue=40000, parent=self.win
            )
            if hz is None or self.connected != self.identity() or not self.connected:
                return
            cmd = "HZ " + str(hz)
        if op == "PWM":
            try:
                v = int(self.pwm.get())
            except ValueError:
                return self.error("Use a duty value 0-255.")
            if not 0 <= v <= 255:
                return self.error("Use a duty value 0-255.")
            cmd += " " + str(v)
        try:
            self.app.session.monitor.send("BF1 " + self.connected[1] + " " + cmd, "LF")
        except RuntimeError as exc:
            self.error(exc)
