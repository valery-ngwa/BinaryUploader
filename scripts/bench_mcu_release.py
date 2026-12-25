"""Release window: make releases, program devices one after the other, and see what runs where."""

import tkinter as tk
from tkinter import messagebox, ttk

import mcu_debug
import mcu_editor
import mcu_release as release
from bench_mcu_dialogs import fill, show_text, text_box, tree, window
from bench_mcu_logic import Form, buttons_row, footer


class ReleaseWindow:
    def __init__(self, ui, folders):
        self.ui, self.folders = ui, folders
        self.project = ui.data["project_id"]
        self.batch = None
        self.win = window(ui, f"Releases of {ui.data['name']}", (1140, 740))
        self.tabs = tabs = ttk.Notebook(self.win)
        tabs.pack(fill="both", expand=True, padx=12, pady=12)
        self.make_releases()
        self.make_batch()
        self.make_devices()
        self.refresh()

    def make_releases(self):
        page = ttk.Frame(self.tabs, padding=10)
        self.tabs.add(page, text="Releases")
        ttk.Label(page, wraplength=1040, justify="left", text="A release is a copy of a finished build with its configuration and checksums. It stays on this computer and never changes.").pack(anchor="w", pady=(0, 8))
        self.list = tree(page, {"version": ("Version", 110), "made": ("Made", 170), "profile": ("Profile", 120), "board": ("Board", 240), "framework": ("Framework", 110), "notes": ("Notes", 320)}, 8)
        self.list.panel.pack(fill="both", expand=True)
        buttons_row(
            page, ("New release...", self.create), ("Check files", self.check), ("Details...", self.details), ("OTA check...", self.ota),
            ("Use for OTA upload", self.send_ota), ("Show folder", self.reveal), ("Enter a result...", self.by_hand),
        ).pack(anchor="w", pady=8)
        self.files = tree(page, {"role": ("File", 130), "file": ("Name", 160), "address": ("Address", 100), "size": ("Bytes", 90), "route": ("Way to the board", 330), "sha": ("SHA-256", 480)}, 6)
        self.files.panel.pack(fill="both", expand=True)
        self.list.bind("<<TreeviewSelect>>", lambda e: self.show_files())

    def make_batch(self):
        page = ttk.Frame(self.tabs, padding=10)
        self.tabs.add(page, text="Program devices")
        top = ttk.Frame(page)
        top.pack(fill="x")
        self.port_list = tk.Listbox(top, selectmode="multiple", height=5, width=54, exportselection=False)
        pal = self.ui.app.palette
        self.port_list.configure(bg=pal["field"], fg=pal["text"], selectbackground=pal["accent"], highlightthickness=1, highlightbackground=pal["border"], relief="flat")
        self.port_list.pack(side="left")
        side = ttk.Frame(top)
        side.pack(side="left", fill="x", padx=14)
        self.pilot = tk.BooleanVar(value=True)
        ttk.Checkbutton(side, text="Program the first device alone and wait", variable=self.pilot).pack(anchor="w")
        line = ttk.Frame(side)
        line.pack(anchor="w", pady=6)
        ttk.Label(line, text="Stop after").pack(side="left")
        self.stop_after = tk.StringVar(value="1")
        ttk.Entry(line, textvariable=self.stop_after, width=5).pack(side="left", padx=6)
        ttk.Label(line, text="failures, 0 never").pack(side="left")
        ttk.Button(side, text="Find ports", command=self.ports).pack(anchor="w")
        line = ttk.Frame(page)
        line.pack(anchor="w", pady=10)
        self.start_button = ttk.Button(line, text="Start batch...", style="Primary.TButton", command=self.start)
        self.start_button.pack(side="left")
        self.go_button = ttk.Button(line, text="Continue batch...", command=self.go_on)
        self.go_button.pack(side="left", padx=6)
        self.cancel_button = ttk.Button(line, text="Cancel", command=self.cancel, state="disabled")
        self.cancel_button.pack(side="left")
        self.batch_text = ttk.Label(page, wraplength=1040, justify="left")
        self.batch_text.pack(anchor="w")
        self.old = tree(page, {"made": ("Batch", 170), "version": ("Version", 100), "state": ("Result", 700)}, 5)
        self.old.panel.pack(fill="x", pady=8)
        self.old.bind("<<TreeviewSelect>>", self.choose_batch)
        self.rows = tree(page, {"port": ("Port", 90), "mac": ("Device", 160), "state": ("State", 130), "tries": ("Tries", 60), "message": ("Message", 620)}, 8)
        self.rows.panel.pack(fill="both", expand=True)

    def make_devices(self):
        page = ttk.Frame(self.tabs, padding=10)
        self.tabs.add(page, text="Devices")
        ttk.Label(page, wraplength=1040, justify="left", text="Verified transfer means that the files are on the device. Started means that the running build also answered with its number.").pack(anchor="w", pady=(0, 8))
        self.log = tree(page, {"time": ("Time", 170), "device": ("Device", 160), "version": ("Version", 90), "before": ("Before", 90), "result": ("Result", 130), "route": ("Way", 100), "message": ("Message", 420)}, 18)
        self.log.panel.pack(fill="both", expand=True)
        buttons_row(page, ("Rollback options...", self.rollback)).pack(anchor="w", pady=(8, 0))

    # ---- content

    def refresh(self):
        self.found, bad = release.releases(self.project)
        chosen = self.list.selection()
        self.list.delete(*self.list.get_children())
        for r in self.found:
            self.list.insert("", "end", iid=r["id"], values=(r["version"], self.when(r["created"]), r["profile"], release.BOARDS[r["board"]].name, r["framework"], r["notes"].replace("\n", " ")))
        for i, text in enumerate(bad):
            self.list.insert("", "end", iid=f"bad{i}", values=("?", "", "", "", "", text))
        if self.found:
            self.list.selection_set(chosen[0] if chosen and self.list.exists(chosen[0]) else self.found[0]["id"])
        self.show_files()
        self.history = release.records(self.project)
        self.log.delete(*self.log.get_children())
        for i, x in reversed(list(enumerate(self.history))):
            self.log.insert("", "end", iid=str(i), values=(self.when(x["time"]), x["device"], x.get("version"), x.get("before"), x["result"], x.get("route"), x.get("message")))
        self.batches = release.batches(self.project)
        self.old.delete(*self.old.get_children())
        for i, b in enumerate(self.batches):
            self.old.insert("", "end", iid=str(i), values=(self.when(b["created"]), b["version"], release.summary(b)))
        if self.batch:
            self.batch = next((b for b in self.batches if b["id"] == self.batch["id"]), None)
        self.show_batch()

    @staticmethod
    def when(t):
        return f"{t[:4]}-{t[4:6]}-{t[6:8]} {t[9:11]}:{t[11:13]} UTC"

    def chosen(self):
        found = self.list.selection()
        return next((r for r in self.found if found and r["id"] == found[0]), None)

    def need(self):
        r = self.chosen()
        if r is None:
            self.ui.error("Make or choose a release first.")
        return r

    def show_files(self):
        self.files.delete(*self.files.get_children())
        r = self.chosen()
        for f in r["files"] if r else []:
            self.files.insert("", "end", values=(f["role"], f["file"], "" if f["address"] is None else hex(f["address"]), f["size"], f["route"], f["sha256"]))

    def show_batch(self):
        self.rows.delete(*self.rows.get_children())
        b, busy = self.batch, self.ui.app.busy
        for x in b["devices"] if b else []:
            self.rows.insert("", "end", iid=x["port"], values=(x["port"], x["mac"], x["state"], x["attempts"], x["message"]))
        self.go_button.state(["!disabled" if b and release.open_devices(b) and not busy else "disabled"])
        self.start_button.state(["disabled" if busy else "!disabled"])

    def choose_batch(self, event=None):
        found = self.old.selection()
        if found and not self.running():
            self.batch = self.batches[int(found[0])]
            self.show_batch()

    # ---- releases

    def create(self):
        CreateDialog(self)

    def check(self):
        r = self.need()
        if r:
            wrong = release.verify(r)
            if wrong:
                return self.ui.error(f"Changed or missing: {', '.join(wrong)}. Do not use this release.")
            show_text(self.ui, "Check files", f"All {len(r['files'])} files of release {r['version']} match their checksums.")

    def details(self):
        r = self.need()
        if r:
            lines = [f"{k}: {r[k]}" for k in ("version", "profile", "created", "name", "board", "chip", "framework", "platform", "token", "configuration", "sources", "floor", "signing")]
            lines += ["libraries: " + (", ".join(r["libraries"]) or "none"), "", "Notes", r["notes"] or "None"]
            show_text(self.ui, f"Release {r['version']}", "\n".join(lines))

    def ota(self):
        r = self.need()
        if r:
            OtaDialog(self, r)

    def send_ota(self):
        r = self.need()
        if not r:
            return
        # The device is unknown here, so only the image itself is judged.
        why = release.ota_problems(r, r) + ["Its files changed." for _ in release.verify(r)[:1]]
        if why:
            return self.ui.error("\n".join(why))
        tab = self.ui.app.ota_tab
        tab.file.delete(0, "end")
        tab.file.insert(0, str(r["folder"] / release.pick(r, release.APP)["file"]))
        tab.source.set("file")
        tab.target.set("firmware")
        self.ui.app.notebook.select(tab.frame)
        self.ui.app.status.configure(text=f"Release {r['version']} is chosen for the OTA upload. Compare the device with OTA check first.")

    def reveal(self):
        r = self.need()
        if r:
            mcu_editor.reveal(r["folder"])

    def by_hand(self):
        r = self.need()
        if r:
            ResultDialog(self, r)

    # ---- batch

    def ports(self):
        try:
            self.known = self.ui.app.core.serial_ports()
        except RuntimeError as exc:
            return self.ui.error(exc)
        self.port_list.delete(0, "end")
        for _, label in self.known:
            self.port_list.insert("end", label)
        self.batch_text.configure(text="" if self.known else "No serial port was found.")

    def running(self):
        return self.batch is not None and getattr(self, "job", None) is not None and self.ui.app.busy and self.ui.app.job is self.job

    def start(self):
        r = self.need()
        if not r:
            return
        ports = [self.known[i][0] for i in self.port_list.curselection()] if getattr(self, "known", None) else []
        try:
            if not ports:
                raise ValueError("Find and choose at least one port.")
            stop = int(self.stop_after.get()) if self.stop_after.get().strip().isdigit() else -1
            if self.pilot.get() and len(ports) == 1:
                pilot = False
            else:
                pilot = self.pilot.get()
            if not self.confirm(r, ports):
                return
            self.batch = release.new_batch(r, ports, pilot, stop)
        except ValueError as exc:
            return self.ui.error(exc)
        self.launch(r)

    def confirm(self, r, ports):
        """Show what is written, where, and what can be done afterwards."""
        now = release.installed(self.project)
        back, why = release.rollback(r, self.found)
        text = (
            f"Write release {r['version']} ({r['profile']}) to {', '.join(ports)}?\n\n"
            f"Board: {release.BOARDS[r['board']].name}\nEach device is identified first. A device with another chip or too little flash is not written.\n"
            f"Known devices of this project: {len(now)}\n"
            f"Rollback later: {'release ' + back['version'] if back else 'not available. ' + why[0]}\n\n"
            "The bootloader, partition table and application are replaced. Outputs change during the restart."
        )
        return messagebox.askokcancel("Program devices", text, parent=self.win)

    def go_on(self):
        b = self.batch
        r = next((r for r in self.found if b and r["id"] == b["release"]), None)
        if r is None:
            return self.ui.error("The release of this batch was not found.")
        try:
            if not b["approved"] and b["devices"][0]["state"] in release.DONE:
                if not messagebox.askokcancel("Pilot device", f"The pilot device is finished: {b['devices'][0]['message']}\n\nHave you checked it? Continue with {len(release.open_devices(b))} devices?", parent=self.win):
                    return
                release.approve(b)
            elif not self.confirm(r, [x["port"] for x in release.open_devices(b)]):
                return
        except ValueError as exc:
            return self.ui.error(exc)
        self.launch(r)

    def launch(self, r):
        app, core, b = self.ui.app, self.ui.app.core, self.batch
        if app.busy:
            return self.ui.error("Wait for the current operation to finish.")
        if not app.guard_esptool():
            return
        runner, baud = core.esptool_runner(), app.flash_baud.get()

        def changed(device):
            row = dict(device)
            app.events.put(("call", lambda: self.show_row(row)))

        def work():
            device = release.Device(core, app.job, runner, r, baud, lambda line: app.events.put(("log", line)))
            text = release.run(b, r, device, lambda: app.job.cancelled, changed)
            if release.open_devices(b) and "pilot device is finished" not in text:
                raise RuntimeError(text)
            return text

        def done(ok, message):
            self.job = None
            if self.win.winfo_exists():
                self.cancel_button.state(["disabled"])
                self.refresh()
                self.batch_text.configure(text=message)

        ports = [x["port"] for x in release.open_devices(b)]
        app.begin("Program devices", f"\nRelease {r['version']} to {', '.join(ports)}\n", work, uses_port=True, on_done=done, ports=ports)
        if app.busy:
            self.job = app.job
            self.cancel_button.state(["!disabled"])
            self.batch_text.configure(text="Running. Keep the cables connected.")
            self.show_batch()

    def show_row(self, x):
        if self.win.winfo_exists() and self.rows.exists(x["port"]):
            self.rows.item(x["port"], values=(x["port"], x["mac"], x["state"], x["attempts"], x["message"]))

    def cancel(self):
        if self.running() and messagebox.askyesno("Cancel", "Stop now? A device that is being written needs to be programmed again.", parent=self.win):
            self.job.cancel()

    # ---- devices

    def rollback(self):
        found = self.log.selection()
        if not found:
            return self.ui.error("Choose a device first.")
        device = self.history[int(found[0])]["device"]
        last = release.installed(self.project).get(device)
        now = next((r for r in self.found if last and r["id"] == last["release"]), None)
        if now is None:
            return self.ui.error("The release on this device is not known, so a rollback cannot be judged.")
        back, why = release.rollback(now, self.found)
        if back:
            self.list.selection_set(back["id"])
            text = f"{device} runs {now['version']}. Release {back['version']} can replace it: the bootloader, partition table, version rule and stored values fit.\n\nIt is now chosen. Connect the device and use Program devices."
        else:
            text = f"{device} runs {now['version']}. A rollback is not available.\n\n" + "\n".join(why)
        show_text(self.ui, "Rollback", text)


class CreateDialog:
    def __init__(self, owner):
        self.owner = owner
        ui = owner.ui
        self.win = win = window(ui, "New release", (620, 560))
        body = ttk.Frame(win, padding=16)
        body.pack(fill="both", expand=True)
        footer(body, win, "Make release", self.accept)
        self.folder = ui.desk.folder()
        built = mcu_debug.programs(self.folder) if self.folder else []
        self.elf = built[0] if built else None
        why = mcu_debug.mismatches(ui.data, self.folder, self.elf) if self.folder else ["Export and build the project first."]
        state = "\n".join(why) if why else f"Build: {self.elf}"
        profile = "Development, with diagnostics" if ui.data["diagnostic"] else "Production, without diagnostics. Its start cannot be checked after programming"
        self.state = ttk.Label(body, wraplength=570, justify="left", text=f"{state}\nProfile: {profile}.")
        self.state.pack(anchor="w", pady=(0, 10))
        self.form = f = Form(body)
        f.frame.pack(fill="x")
        f.add("version", "Version", "1.0.0")
        f.add("floor", "Oldest version allowed later", "", note="empty for any")
        f.add("signing", "Signing key reference", "", note="only a name")
        ttk.Label(body, text="Release notes").pack(anchor="w", pady=(10, 4))
        self.notes = text_box(ui, body, height=8)
        fill(self.notes, "")
        self.notes.configure(state="normal")
        self.notes.pack(fill="both", expand=True)
        ttk.Label(body, wraplength=570, text="Bench Flasher does not sign files. Never enter a key or password here.").pack(anchor="w", pady=(8, 0))

    def accept(self):
        try:
            if not self.folder:
                raise ValueError("Export and build the project first.")
            v = self.form.get()
            release.create(self.owner.ui.data, self.folder, self.elf, v["version"], self.notes.get("1.0", "end").strip(), v["floor"], v["signing"].strip(), self.owner.folders)
        except (OSError, ValueError) as exc:
            return self.owner.ui.error(exc)
        self.win.destroy()
        self.owner.refresh()


class OtaDialog:
    def __init__(self, owner, r):
        self.owner, self.r = owner, r
        self.win = win = window(owner.ui, f"OTA check of {r['version']}", (640, 340))
        body = ttk.Frame(win, padding=16)
        body.pack(fill="both", expand=True)
        ttk.Label(body, text="Release on the device now").pack(anchor="w")
        self.versions = {"Not known": None, **{x["version"]: x for x in owner.found}}
        self.now = ttk.Combobox(body, state="readonly", values=list(self.versions), width=24)
        self.now.set("Not known")
        self.now.pack(anchor="w", pady=8)
        self.now.bind("<<ComboboxSelected>>", lambda e: self.show())
        self.text = ttk.Label(body, wraplength=590, justify="left")
        self.text.pack(anchor="w", pady=8)
        self.show()

    def show(self):
        why = release.ota_problems(self.r, self.versions[self.now.get()])
        self.text.configure(text="Do not send this update.\n" + "\n".join(why) if why else "The image, slots, bootloader, partition table and version rule fit. The start still has to be checked on the device.")


class ResultDialog:
    """A result that the user saw on a device, for boards and ways that are not programmed here."""

    def __init__(self, owner, r):
        self.owner, self.r = owner, r
        self.win = win = window(owner.ui, f"Result of {r['version']}")
        body = ttk.Frame(win, padding=16)
        body.pack(fill="both", expand=True)
        footer(body, win, "Save", self.accept)
        self.form = f = Form(body)
        f.frame.pack(fill="x")
        f.add("device", "Serial number or address", "")
        f.add("result", "Result", release.WRITTEN, [release.WRITTEN, release.STARTED, release.FAILED])
        f.add("route", "Way", "OTA", ["OTA", "Cable", "UF2 drive", "Programmer"])
        f.add("message", "Note", "")

    def accept(self):
        v = self.form.get()
        try:
            release.record(self.r, v["device"], v["result"], ("Entered by hand. " + v["message"]).strip()[:400], route=v["route"])
        except (OSError, ValueError) as exc:
            return self.owner.ui.error(exc)
        self.win.destroy()
        self.owner.refresh()
