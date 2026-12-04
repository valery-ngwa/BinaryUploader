"""Batch Flash tab: the same firmware on many boards.

Two modes:
  Parallel   flash every ticked COM port at the same time.
  Production one port; each new board is flashed when it is plugged in (its port appears) or when
             Next board is pressed, then the result is shown until the board is removed.
"""

from __future__ import annotations

import datetime
import threading
import tkinter as tk
from pathlib import Path
from tkinter import messagebox, ttk

CHECK = "☑"
UNCHECK = "☐"
TRIGGERS = {"plug": "it is plugged in", "button": "Next board is pressed"}


def flash_one(core, job, runner, port, chip, parts, baud, erase_all, verify, emit):
    """Write (and verify) parts on one port. Returns (ok, message, device-info). Used from worker threads."""
    output = []

    def on_line(line):
        output.append(line)
        emit(f"[{port}] {line}")

    command = core.write_flash_command(runner, port, chip, parts, baud, erase_all=erase_all)
    try:
        code = core.stream_process(command, on_line, on_start=job.started)
    except RuntimeError as exc:
        return False, str(exc), {}
    text = "".join(output)
    info = core.parse_device_info(text)
    if job.cancelled:
        return False, "Cancelled.", info
    if code:
        return False, core.explain_tool_error("Flash", text, code), info
    if verify:
        output.clear()
        code = core.stream_process(core.verify_command(runner, port, chip, parts, baud), on_line, on_start=job.started)
        if job.cancelled:
            return False, "Cancelled.", info
        if code:
            return False, "Verification failed. The flash does not match the files.", info
        return True, "Flashed and verified.", info
    return True, "Flashed.", info


class BatchTab:
    def __init__(self, notebook, app):
        self.app = app
        self.parts = []
        self.source_text = "No firmware chosen."
        self.checked = set()
        self.production = None
        self.passed = 0
        self.failed = 0
        frame = ttk.Frame(notebook, padding=12)
        frame.columnconfigure(0, weight=1)
        frame.rowconfigure(2, weight=1)
        self.frame = frame
        notebook.add(frame, text="Batch Flash")
        source = ttk.Frame(frame)
        source.grid(row=0, column=0, sticky="ew")
        ttk.Label(source, text="Firmware").pack(side="left")
        ttk.Button(source, text="Use Flash tab files", command=self.use_flash_tab).pack(side="left", padx=(8, 0))
        ttk.Button(source, text="Use project build", command=self.use_build).pack(side="left", padx=(4, 0))
        self.source_label = ttk.Label(source, text=self.source_text, style="Hint.TLabel")
        self.source_label.pack(side="left", padx=(12, 0))
        options = ttk.Frame(frame)
        options.grid(row=1, column=0, sticky="ew", pady=(8, 8))
        self.mode = tk.StringVar(value="parallel")
        ttk.Radiobutton(options, text="Flash ticked ports at once", value="parallel", variable=self.mode).pack(side="left")
        ttk.Radiobutton(options, text="Production line (one port)", value="production", variable=self.mode).pack(
            side="left", padx=(12, 0)
        )
        self.trigger_label = tk.StringVar(value=TRIGGERS["plug"])
        ttk.Label(options, text="Start each board when").pack(side="left", padx=(16, 4))
        ttk.Combobox(
            options, state="readonly", width=22, textvariable=self.trigger_label, values=tuple(TRIGGERS.values()),
        ).pack(side="left")
        self.erase_all = tk.BooleanVar(value=False)
        ttk.Checkbutton(options, text="Erase all first", variable=self.erase_all).pack(side="left", padx=(16, 0))
        self.verify = tk.BooleanVar(value=True)
        ttk.Checkbutton(options, text="Verify", variable=self.verify).pack(side="left", padx=(8, 0))
        table = ttk.Frame(frame)
        table.grid(row=2, column=0, sticky="nsew")
        table.columnconfigure(0, weight=1)
        table.rowconfigure(0, weight=1)
        columns = ("use", "port", "description", "status", "chip", "mac", "message")
        self.tree = ttk.Treeview(table, columns=columns, show="headings", height=8)
        for column, title, width, stretch in (
            ("use", "", 34, False),
            ("port", "Port", 70, False),
            ("description", "Adapter", 220, False),
            ("status", "Result", 80, False),
            ("chip", "Chip", 170, False),
            ("mac", "MAC", 140, False),
            ("message", "Message", 260, True),
        ):
            self.tree.heading(column, text=title)
            self.tree.column(column, width=width, stretch=stretch, anchor="center" if column == "use" else "w")
        self.tree.tag_configure("ok", foreground="#1a7f37")
        self.tree.tag_configure("failed", foreground="#cf222e")
        self.tree.tag_configure("running", foreground="#0969da")
        self.tree.bind("<Button-1>", self.toggle)
        scroll = ttk.Scrollbar(table, command=self.tree.yview)
        self.tree.configure(yscrollcommand=scroll.set)
        self.tree.grid(row=0, column=0, sticky="nsew")
        scroll.grid(row=0, column=1, sticky="ns")
        actions = ttk.Frame(frame)
        actions.grid(row=3, column=0, sticky="ew", pady=(8, 0))
        ttk.Button(actions, text="Refresh ports", command=self.refresh_ports).pack(side="left")
        ttk.Button(actions, text="All", command=lambda: self.check_all(True)).pack(side="left", padx=(4, 0))
        ttk.Button(actions, text="None", command=lambda: self.check_all(False)).pack(side="left", padx=(4, 0))
        self.start_button = ttk.Button(actions, text="Start", style="Primary.TButton", command=self.start)
        self.start_button.pack(side="left", padx=(16, 0))
        self.next_button = ttk.Button(actions, text="Next board", command=self.next_board, state="disabled")
        self.next_button.pack(side="left", padx=(4, 0))
        self.stop_button = ttk.Button(actions, text="Stop production", command=self.stop_production, state="disabled")
        self.stop_button.pack(side="left", padx=(4, 0))
        self.counts = ttk.Label(actions, text="", font=("Segoe UI", 10, "bold"))
        self.counts.pack(side="left", padx=(16, 0))
        self.banner = tk.Label(frame, text="", font=("Segoe UI", 16, "bold"), pady=6)
        self.banner.grid(row=4, column=0, sticky="ew", pady=(8, 0))
        ttk.Label(
            frame,
            text=(
                "Tick ports by clicking the first column. Production line flashes one port again and again. "
                "'It is plugged in' starts each board when its USB port appears and waits for it to be removed. "
                "'Next board is pressed' suits jigs whose USB adapter stays connected. Every board is recorded "
                "in the flash history with its MAC."
            ),
            style="Hint.TLabel",
            wraplength=900,
            justify="left",
        ).grid(row=5, column=0, sticky="w", pady=(6, 0))
        self.refresh_ports()

    def trigger(self):
        label = self.trigger_label.get()
        return next((key for key, text in TRIGGERS.items() if text == label), "plug")

    def state(self):
        return {
            "mode": self.mode.get(),
            "trigger": self.trigger(),
            "erase_all": self.erase_all.get(),
            "verify": self.verify.get(),
        }

    def restore(self, data):
        if data.get("mode") in ("parallel", "production"):
            self.mode.set(data["mode"])
        if data.get("trigger") in TRIGGERS:
            self.trigger_label.set(TRIGGERS[data["trigger"]])
        for variable, key in ((self.erase_all, "erase_all"), (self.verify, "verify")):
            if isinstance(data.get(key), bool):
                variable.set(data[key])

    # Firmware source

    def set_source(self, parts, text):
        self.parts = list(parts)
        self.source_text = text
        self.source_label.configure(text=text)

    def use_flash_tab(self):
        app = self.app
        if app.flash_mode.get() == "parts" and app.part_rows:
            parts = list(app.part_rows)
            text = ", ".join(f"{hex(a)} {Path(p).name}" for a, p in parts)
        else:
            name = app.image_path.get().strip()
            if not name or not Path(name).is_file():
                messagebox.showinfo("Batch Flash", "Load files on the Flash from Files tab first.", parent=self.frame)
                return
            try:
                app.core.check_merged_image(name)
            except (OSError, ValueError) as exc:
                messagebox.showerror("Batch Flash", str(exc), parent=self.frame)
                return
            parts = [(0, Path(name))]
            text = f"0x0 {Path(name).name} (merged)"
        self.set_source(parts, text)

    def use_build(self):
        manifest = self.app.built_manifest()
        if manifest is None:
            messagebox.showinfo("Batch Flash", "Build the project on the Build & Upload tab first.", parent=self.frame)
            return
        try:
            parts = self.app.core.load_flash_manifest(manifest)
        except (OSError, ValueError) as exc:
            messagebox.showerror("Batch Flash", str(exc), parent=self.frame)
            return
        self.set_source(parts, f"{Path(self.app.project_path.get()).name} [{self.app.environment.get()}] build")

    def use_library_entry(self, root, entry):
        from bench_library import entry_parts

        try:
            parts = entry_parts(root, entry)
        except ValueError as exc:
            messagebox.showerror("Batch Flash", str(exc), parent=self.frame)
            return
        self.set_source(parts, f"Library: {entry.get('name')} {entry.get('version')}")
        self.app.notebook.select(self.frame)
        self.app.fit_notebook()

    # Ports

    def refresh_ports(self, ports=None):
        if ports is None:
            try:
                ports = self.app.core.serial_ports()
            except RuntimeError:
                ports = []
        existing = {self.tree.item(iid, "values")[1]: iid for iid in self.tree.get_children()}
        current = {device for device, _label in ports}
        for device, iid in existing.items():
            if device not in current and not self._busy_row(iid):
                self.tree.delete(iid)
        for device, label in ports:
            description = label.split("—", 1)[1].strip() if "—" in label else ""
            if device in existing and self.tree.exists(existing[device]):
                continue
            mark = CHECK if device in self.checked else UNCHECK
            self.tree.insert("", "end", iid=device, values=(mark, device, description, "", "", "", ""))

    def _busy_row(self, iid):
        return self.tree.item(iid, "values")[3] == "…"

    def toggle(self, event):
        if self.tree.identify_column(event.x) != "#1":
            return None
        iid = self.tree.identify_row(event.y)
        if not iid:
            return None
        self._set_checked(iid, iid not in self.checked)
        return "break"

    def _set_checked(self, iid, on):
        values = list(self.tree.item(iid, "values"))
        values[0] = CHECK if on else UNCHECK
        self.tree.item(iid, values=values)
        (self.checked.add if on else self.checked.discard)(iid)

    def check_all(self, on):
        for iid in self.tree.get_children():
            self._set_checked(iid, on)

    def set_row(self, port, status=None, chip=None, mac=None, message=None, tag=None):
        if not self.tree.exists(port):
            self.tree.insert("", "end", iid=port, values=(CHECK if port in self.checked else UNCHECK, port, "", "", "", "", ""))
        values = list(self.tree.item(port, "values"))
        for index, value in ((3, status), (4, chip), (5, mac), (6, message)):
            if value is not None:
                values[index] = value
        self.tree.item(port, values=values, tags=(tag,) if tag else ())

    def update_counts(self):
        self.counts.configure(text=f"Passed {self.passed}   Failed {self.failed}" if self.passed or self.failed else "")

    # Running

    def ready(self):
        if not self.parts:
            messagebox.showinfo("Batch Flash", "Choose the firmware first.", parent=self.frame)
            return False
        if not self.app.guard_esptool():
            return False
        ports = [iid for iid in self.tree.get_children() if iid in self.checked]
        if not ports:
            messagebox.showinfo("Batch Flash", "Tick at least one port.", parent=self.frame)
            return False
        return True

    def start(self):
        if self.production is not None or not self.ready():
            return
        if self.mode.get() == "production":
            self.start_production()
        else:
            self.start_parallel()

    def start_parallel(self):
        app = self.app
        core = app.core
        ports = [iid for iid in self.tree.get_children() if iid in self.checked]
        chip = app.chip.get()
        baud = app.flash_baud.get()
        parts = list(self.parts)
        erase_all, verify = self.erase_all.get(), self.verify.get()
        if not messagebox.askyesno(
            "Batch Flash",
            f"Flash {len(ports)} board(s) at once?\n\n{', '.join(ports)}\n{self.source_text}"
            + ("\n\nAll flash is erased first." if erase_all else ""),
            parent=self.frame,
        ):
            return
        runner = core.esptool_runner()
        source = self.source_text
        for port in ports:
            self.set_row(port, status="…", message="Waiting", tag="running")

        def work():
            job = app.job
            results = {}

            def one(port):
                app.events.put(("call", lambda: self.set_row(port, status="…", message="Flashing", tag="running")))
                ok, message, info = flash_one(
                    core, job, runner, port, chip, parts, baud, erase_all, verify,
                    lambda line: app.events.put(("log", line)),
                )
                results[port] = ok
                self.record(port, chip, ok, message, info, source, job.cancelled)
                app.events.put(("call", lambda: self.board_done(port, ok, message, info)))

            threads = [threading.Thread(target=one, args=(port,), daemon=True) for port in ports]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join()
            good = sum(results.values())
            if good != len(ports):
                raise RuntimeError(f"Batch flash: {good} of {len(ports)} boards succeeded. See the table.")
            return f"Batch flash: all {len(ports)} boards succeeded."

        app.begin("Batch flash", f"\nBatch flash {source} → {', '.join(ports)}\n", work, uses_port=True)

    def record(self, port, chip, ok, message, info, source, cancelled=False):
        self.app.core.append_history({
            "time": datetime.datetime.now().isoformat(timespec="seconds"),
            "action": "Batch flash",
            "result": "ok" if ok else "cancelled" if cancelled else "failed",
            "port": port,
            "chip": info.get("chip") or chip,
            "mac": info.get("mac"),
            "firmware": source,
            "message": message,
        })

    def board_done(self, port, ok, message, info):
        if ok:
            self.passed += 1
        else:
            self.failed += 1
        self.set_row(
            port, status="PASS" if ok else "FAIL", chip=info.get("chip") or "", mac=info.get("mac") or "",
            message=message, tag="ok" if ok else "failed",
        )
        self.update_counts()

    # Production line

    def start_production(self):
        ports = [iid for iid in self.tree.get_children() if iid in self.checked]
        if len(ports) != 1:
            messagebox.showinfo("Batch Flash", "Production line uses one port. Tick exactly one.", parent=self.frame)
            return
        port = ports[0]
        trigger = self.trigger()
        self.production = {"port": port, "state": "wait-board", "trigger": trigger}
        self.start_button.configure(state="disabled")
        self.stop_button.configure(state="normal")
        self.next_button.configure(state="normal" if trigger == "button" else "disabled")
        if trigger == "plug":
            present = port in {device for device, _label in self.app.ports}
            # A board that is already plugged in is flashed straight away.
            self.production["state"] = "wait-board" if not present else "flash"
        self.show_banner()
        if self.production["state"] == "flash":
            self.flash_production()

    def stop_production(self):
        self.production = None
        self.start_button.configure(state="normal")
        self.stop_button.configure(state="disabled")
        self.next_button.configure(state="disabled")
        self.banner.configure(text="Production stopped.", fg="#5c6b7a")

    def show_banner(self):
        state = (self.production or {}).get("state")
        port = (self.production or {}).get("port", "")
        text, color = {
            "wait-board": (
                f"Connect the next board to {port}" if self.production and self.production["trigger"] == "plug"
                else "Connect the next board, then press Next board", "#0969da",
            ),
            "flash": (f"Flashing {port}…", "#9a6700"),
            "pass": ("PASS — remove the board", "#1a7f37"),
            "fail": ("FAIL — remove the board and check it", "#cf222e"),
        }.get(state, ("", "#000000"))
        self.banner.configure(text=text, fg=color)

    def ports_changed(self, ports):
        """Called by the app's port watcher with the current list of ports."""
        self.refresh_ports(ports)
        production = self.production
        if production is None or production["trigger"] != "plug":
            return
        present = production["port"] in {device for device, _label in ports}
        if production["state"] in ("pass", "fail") and not present:
            production["state"] = "wait-board"
            self.show_banner()
        elif production["state"] == "wait-board" and present and not self.app.busy:
            production["state"] = "flash"
            self.show_banner()
            # Give the USB adapter a moment to settle after it appears.
            self.frame.after(800, self.flash_production)

    def next_board(self):
        if self.production is None or self.app.busy:
            return
        self.production["state"] = "flash"
        self.show_banner()
        self.flash_production()

    def flash_production(self):
        production = self.production
        if production is None or self.app.busy:
            return
        app = self.app
        core = app.core
        port = production["port"]
        chip = app.chip.get()
        baud = app.flash_baud.get()
        parts = list(self.parts)
        erase_all, verify = self.erase_all.get(), self.verify.get()
        runner = core.esptool_runner()
        source = self.source_text
        result = {}
        self.set_row(port, status="…", message="Flashing", tag="running")

        def work():
            ok, message, info = flash_one(
                core, app.job, runner, port, chip, parts, baud, erase_all, verify,
                lambda line: app.events.put(("log", line)),
            )
            result.update(ok=ok, message=message, info=info)
            self.record(port, chip, ok, message, info, source, app.job.cancelled)
            if not ok:
                raise RuntimeError(f"{port}: {message}")
            return f"{port}: {message} MAC {info.get('mac') or 'unknown'}."

        def done(_ok, _message):
            if "ok" in result:
                self.board_done(port, result["ok"], result["message"], result["info"])
            if self.production is None:
                return
            ok = result.get("ok", False)
            self.production["state"] = "pass" if ok else "fail"
            self.show_banner()
            if self.production["trigger"] == "button":
                self.frame.after(100, self._ready_for_next)

        app.begin("Production flash", f"\nProduction flash on {port}\n", work, uses_port=True, on_done=done)

    def _ready_for_next(self):
        if self.production is not None and self.production["trigger"] == "button":
            self.next_button.configure(state="normal")
