"""Device tab: partition table viewer with per-partition backup / erase / write, and a read-only
security overview from the eFuses (espefuse summary). Nothing here burns eFuses."""

from __future__ import annotations

import re
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from bench_partitions import Partition, describe_app, parse_partition_table

_EFUSE = re.compile(
    r"^(?P<name>[A-Z0-9_]+) \(BLOCK\d+\)\s.*?=\s(?P<value>.*?)\s(?:R/W|R/-|-/W|-/-)\s+\((?P<bits>0b[01]+|0x[0-9a-fA-F]+)\)",
    re.MULTILINE,
)
TYPE_COLORS = {
    "bootloader": "#8b949e",
    "partition_table": "#6e7781",
    "app": "#58a6ff",
    "nvs": "#3fb950",
    "ota": "#d2a8ff",
    "phy": "#39c5cf",
    "coredump": "#ff7b72",
    "spiffs": "#f0883e",
    "littlefs": "#f0883e",
    "fat": "#f0883e",
}


def parse_efuse_summary(text):
    """eFuse name -> (displayed value, raw bits as int)."""
    fuses = {}
    for match in _EFUSE.finditer(text):
        bits = match.group("bits")
        raw = int(bits[2:], 2) if bits.startswith("0b") else int(bits, 16)
        fuses[match.group("name")] = (match.group("value").strip(), raw)
    return fuses


def _set(fuses, *names):
    return any(fuses.get(name, ("", 0))[1] for name in names)


def _present(fuses, *names):
    return any(name in fuses for name in names)


def security_overview(fuses):
    """[(feature, state, explanation)] from parsed eFuses. state is on / off / unknown."""
    rows = []
    crypt = next((fuses[name][1] for name in ("FLASH_CRYPT_CNT", "SPI_BOOT_CRYPT_CNT") if name in fuses), None)
    if crypt is None:
        rows.append(("Flash encryption", "unknown", "No flash encryption counter in the summary."))
    else:
        on = bin(crypt).count("1") % 2 == 1
        rows.append(("Flash encryption", "on" if on else "off",
                     "Flash contents are encrypted on the chip." if on else "Flash is stored in plain text."))
    if _present(fuses, "ABS_DONE_0", "ABS_DONE_1", "SECURE_BOOT_EN"):
        on = _set(fuses, "ABS_DONE_0", "ABS_DONE_1", "SECURE_BOOT_EN")
        rows.append(("Secure boot", "on" if on else "off",
                     "Only signed bootloaders and apps run." if on else "Any firmware can run."))
    else:
        rows.append(("Secure boot", "unknown", "No secure boot fuse in the summary."))
    if _present(fuses, "JTAG_DISABLE", "DIS_PAD_JTAG"):
        on = _set(fuses, "JTAG_DISABLE", "DIS_PAD_JTAG")
        rows.append(("JTAG disabled", "on" if on else "off",
                     "JTAG debugging is permanently disabled." if on else "JTAG debugging is available."))
    if _present(fuses, "UART_DOWNLOAD_DIS", "DIS_DOWNLOAD_MODE"):
        on = _set(fuses, "UART_DOWNLOAD_DIS", "DIS_DOWNLOAD_MODE")
        rows.append(("Download mode disabled", "on" if on else "off",
                     "The serial bootloader is disabled: this tool can no longer flash the chip over USB."
                     if on else "The serial bootloader is available for flashing."))
    if _present(fuses, "ENABLE_SECURITY_DOWNLOAD"):
        on = _set(fuses, "ENABLE_SECURITY_DOWNLOAD")
        rows.append(("Secure download mode", "on" if on else "off",
                     "Only limited commands are allowed in download mode." if on else "Download mode is unrestricted."))
    return rows


def map_rows(partitions, flash_size=None):
    """Rows for the table and map, including the bootloader and partition table areas."""
    rows = [
        Partition("bootloader", 0x02, 0x00, 0x0, 0x8000),
        Partition("partition table", 0x03, 0x00, 0x8000, 0x1000),
    ]
    rows += sorted(
        (p for p in partitions if p.type not in (0x02, 0x03)), key=lambda item: item.offset
    )
    total = max([flash_size or 0] + [row.end for row in rows])
    return rows, total


def kind_of(partition):
    if partition.type == 0x02:
        return "bootloader"
    if partition.type == 0x03:
        return "partition_table"
    if partition.type == 0x00:
        return "app"
    return partition.subtype_name


class DeviceTab:
    def __init__(self, notebook, app):
        self.app = app
        self.partitions = []
        self.rows = []
        self.total = 0
        self.running = None
        frame = ttk.Frame(notebook, padding=12)
        frame.columnconfigure(0, weight=1)
        frame.rowconfigure(2, weight=1)
        frame.rowconfigure(5, weight=1)
        self.frame = frame
        notebook.add(frame, text="Device")
        top = ttk.Frame(frame)
        top.grid(row=0, column=0, sticky="ew")
        ttk.Label(top, text="Partitions", font=("Segoe UI", 11, "bold")).pack(side="left")
        ttk.Button(top, text="Read from board", command=self.read_board).pack(side="left", padx=(12, 0))
        ttk.Button(top, text="Load partitions.bin", command=self.load_file).pack(side="left", padx=(4, 0))
        ttk.Button(top, text="From project build", command=self.load_build).pack(side="left", padx=(4, 0))
        self.source_label = ttk.Label(top, text="", style="Hint.TLabel")
        self.source_label.pack(side="left", padx=(12, 0))
        self.map = tk.Canvas(frame, height=46, background="#ffffff", highlightthickness=1, highlightbackground="#d5dee8")
        self.map.grid(row=1, column=0, sticky="ew", pady=(8, 6))
        self.map.bind("<Configure>", lambda _event: self.draw_map())
        table = ttk.Frame(frame)
        table.grid(row=2, column=0, sticky="nsew")
        table.columnconfigure(0, weight=1)
        table.rowconfigure(0, weight=1)
        self.tree = ttk.Treeview(
            table, columns=("label", "type", "subtype", "offset", "size", "flags"), show="headings", height=9
        )
        for column, title, width in (
            ("label", "Label", 180), ("type", "Type", 120), ("subtype", "Subtype", 120),
            ("offset", "Offset", 110), ("size", "Size", 190), ("flags", "Flags", 160),
        ):
            self.tree.heading(column, text=title, anchor="w")
            self.tree.column(column, width=width, stretch=column == "flags", anchor="w")
        self.tree.tag_configure("running", background="#dafbe1", foreground="#1c2430")
        self.tree.grid(row=0, column=0, sticky="nsew")
        actions = ttk.Frame(frame)
        actions.grid(row=3, column=0, sticky="w", pady=(6, 0))
        ttk.Button(actions, text="Back up partition", command=self.backup_partition).pack(side="left")
        ttk.Button(actions, text="Write file to partition", command=self.write_partition).pack(side="left", padx=(4, 0))
        ttk.Button(actions, text="Erase partition", style="Danger.TButton", command=self.erase_partition).pack(
            side="left", padx=(4, 0)
        )
        sec = ttk.Frame(frame)
        sec.grid(row=4, column=0, sticky="ew", pady=(16, 6))
        ttk.Label(sec, text="Security", font=("Segoe UI", 11, "bold")).pack(side="left")
        ttk.Button(sec, text="Read security info", command=self.read_security).pack(side="left", padx=(12, 0))
        ttk.Button(sec, text="Show full eFuse summary", command=self.show_summary).pack(side="left", padx=(4, 0))
        ttk.Label(sec, text="Read only. This tool never burns eFuses.", style="Hint.TLabel").pack(side="left", padx=(12, 0))
        security = ttk.Frame(frame)
        security.grid(row=5, column=0, sticky="nsew")
        security.columnconfigure(0, weight=1)
        security.rowconfigure(0, weight=1)
        self.security = ttk.Treeview(security, columns=("feature", "state", "meaning"), show="headings", height=6)
        for column, title, width in (("feature", "Feature", 200), ("state", "State", 80), ("meaning", "Meaning", 560)):
            self.security.heading(column, text=title)
            self.security.column(column, width=width, stretch=column == "meaning")
        self.security.tag_configure("on", foreground="#9a6700")
        self.security.grid(row=0, column=0, sticky="nsew")
        self.summary_text = ""

    # Partition table

    def show(self, partitions, source, running=None):
        self.partitions = partitions
        self.running = running
        flash_size = (self.app.device_info or {}).get("flash_size") if source.startswith("board") else None
        self.rows, self.total = map_rows(partitions, flash_size)
        self.tree.delete(*self.tree.get_children())
        for index, row in enumerate(self.rows):
            tags = ("running",) if running is not None and row.offset == running.offset else ()
            type_name = {"bootloader": "bootloader", "partition_table": "table"}.get(kind_of(row), row.type_name)
            subtype = "" if row.type in (0x02, 0x03) else row.subtype_name
            self.tree.insert(
                "", "end", iid=str(index), tags=tags,
                values=(row.label, type_name, subtype, hex(row.offset),
                        f"{hex(row.size)} ({self.app.core.format_size(row.size)})", row.flag_names),
            )
        used = max(row.end for row in self.rows)
        self.source_label.configure(
            text=f"{source}. {len(partitions)} partitions, {self.app.core.format_size(used)} used"
            + (f" of {self.app.core.format_size(self.total)}" if self.total > used else "")
        )
        self.draw_map()

    def draw_map(self):
        canvas = self.map
        canvas.delete("all")
        width = canvas.winfo_width()
        if not self.rows or width < 50:
            canvas.create_text(10, 23, anchor="w", text="Read the partition table to see the flash map.", fill="#5c6b7a")
            return
        scale = (width - 4) / self.total
        for row in self.rows:
            x0 = 2 + row.offset * scale
            x1 = max(x0 + 2, 2 + row.end * scale)
            color = TYPE_COLORS.get(kind_of(row), "#c9d1d9")
            outline = "#1a7f37" if self.running is not None and row.offset == self.running.offset else "#ffffff"
            canvas.create_rectangle(x0, 4, x1, 42, fill=color, outline=outline, width=2)
            if x1 - x0 > 40:
                canvas.create_text((x0 + x1) / 2, 23, text=row.label, fill="#ffffff", font=("Segoe UI", 8, "bold"))

    def load_file(self, name=None):
        name = name or filedialog.askopenfilename(
            parent=self.frame, title="Partition table", filetypes=[("Partition table", "*.bin"), ("All files", "*.*")]
        )
        if not name:
            return
        try:
            self.show(parse_partition_table(Path(name).read_bytes()[:0xC00]), f"File {Path(name).name}")
        except (OSError, ValueError) as exc:
            messagebox.showerror("Partitions", str(exc), parent=self.frame)

    def load_build(self):
        project = self.app.project_path.get().strip()
        environment = self.app.environment.get().strip()
        path = Path(project) / ".pio" / "build" / environment / "partitions.bin" if project and environment else None
        if path is None or not path.is_file():
            messagebox.showinfo("Partitions", "Build the project on the Build & Upload tab first.", parent=self.frame)
            return
        self.load_file(path)

    def read_board(self):
        if not self.app.guard_esptool():
            return
        try:
            port, chip = self.app.target()
        except ValueError as exc:
            messagebox.showerror("Partitions", str(exc), parent=self.frame)
            return
        from bench_library import read_board_app

        runner = self.app.core.esptool_runner()
        baud = self.app.flash_baud.get()
        result = {}

        def work():
            desc, running, partitions = read_board_app(self.app, runner, port, chip, baud)
            result.update(desc=desc, running=running, partitions=partitions)
            return f"Read {len(partitions)} partitions. Running {running.label}: {describe_app(desc)}."

        def done():
            self.show(result["partitions"], f"board on {port}", result["running"])
            self.source_label.configure(
                text=self.source_label.cget("text") + f". Running {result['running'].label}: {describe_app(result['desc'])}"
            )

        self.app.begin("Read partitions", f"\nRead partition table on {port}\n", work, uses_port=True, on_success=done)

    def selected_partition(self, action):
        selection = self.tree.selection()
        if not selection:
            messagebox.showinfo(action, "Select a partition first.", parent=self.frame)
            return None
        return self.rows[int(selection[0])]

    def _target(self, action):
        if not self.app.guard_esptool():
            return None
        try:
            return self.app.target()
        except ValueError as exc:
            messagebox.showerror(action, str(exc), parent=self.frame)
            return None

    def backup_partition(self):
        part = self.selected_partition("Back up partition")
        target = part and self._target("Back up partition")
        if not target:
            return
        port, chip = target
        name = filedialog.asksaveasfilename(
            parent=self.frame, title="Save partition backup", defaultextension=".bin",
            initialfile=f"{part.label.replace(' ', '-')}-{hex(part.offset)}.bin", filetypes=[("Binary", "*.bin")],
        )
        if not name:
            return
        core = self.app.core
        command = core.read_flash_command(core.esptool_runner(), port, chip, part.offset, part.size, name, self.app.flash_baud.get())

        def work():
            code, output = self.app.run_command(command)
            if code:
                raise RuntimeError(core.explain_tool_error("Backup", output, code))
            return f"Saved {part.label} ({core.format_size(part.size)}) to {name}."

        self.app.begin("Partition backup", f"\nBack up {part.label} on {port}\n", work, uses_port=True,
                       record={"action": "Partition backup", "firmware": f"{part.label} → {name}"})

    def erase_partition(self):
        part = self.selected_partition("Erase partition")
        target = part and self._target("Erase partition")
        if not target:
            return
        port, chip = target
        warning = {
            "app": "The board will not start this firmware any more.",
            "nvs": "All saved settings, including Wi-Fi credentials, are lost.",
            "bootloader": "The board will not boot until it is flashed again.",
            "partition_table": "The board will not boot until it is flashed again.",
        }.get(kind_of(part), "Everything stored in it is lost.")
        if not messagebox.askyesno(
            "Erase partition",
            f"{port}\n{chip}\n\nErase {part.label} ({hex(part.offset)}, {self.app.core.format_size(part.size)})?\n\n{warning}",
            icon="warning",
            parent=self.frame,
        ):
            return
        core = self.app.core
        command = core.erase_region_command(core.esptool_runner(), port, chip, part.offset, part.size)

        def work():
            code, output = self.app.run_command(command)
            if code:
                raise RuntimeError(core.explain_tool_error("Erase", output, code))
            return f"Erased {part.label}."

        self.app.begin("Erase partition", f"\nErase {part.label} on {port}\n", work, uses_port=True,
                       record={"action": "Partition erase", "firmware": part.label})

    def write_partition(self):
        part = self.selected_partition("Write file to partition")
        target = part and self._target("Write file to partition")
        if not target:
            return
        port, chip = target
        name = filedialog.askopenfilename(
            parent=self.frame, title=f"File to write into {part.label}", filetypes=[("Binary", "*.bin"), ("All files", "*.*")]
        )
        if not name:
            return
        size = Path(name).stat().st_size
        if size > part.size:
            messagebox.showerror(
                "Write file to partition",
                f"The file is {self.app.core.format_size(size)}, larger than {part.label} ({self.app.core.format_size(part.size)}).",
                parent=self.frame,
            )
            return
        if not messagebox.askyesno(
            "Write file to partition",
            f"{port}\n{chip}\n\nWrite {Path(name).name} into {part.label} at {hex(part.offset)}?",
            parent=self.frame,
        ):
            return
        self.app.flash_parts([(part.offset, Path(name))], title="Write partition", label=f"{Path(name).name} → {part.label}")

    # Security

    def read_security(self):
        target = self._target("Security")
        if not target:
            return
        port, chip = target
        core = self.app.core
        try:
            command = core.espefuse_command(port, chip, ["summary"])
        except RuntimeError as exc:
            messagebox.showerror("Security", str(exc), parent=self.frame)
            return
        result = {}

        def work():
            code, output = self.app.run_command(command)
            if code:
                raise RuntimeError(core.explain_tool_error("Read eFuses", output, code))
            result["text"] = output
            fuses = parse_efuse_summary(output)
            if not fuses:
                raise RuntimeError("The eFuse summary could not be read. See Tool output.")
            result["rows"] = security_overview(fuses)
            enabled = [name for name, state, _ in result["rows"] if state == "on"]
            return "Security: " + (", ".join(enabled) if enabled else "no protection enabled") + "."

        def done():
            self.summary_text = result.get("text", "")
            self.security.delete(*self.security.get_children())
            for feature, state, meaning in result.get("rows", []):
                self.security.insert("", "end", values=(feature, state.upper(), meaning), tags=(state,))

        self.app.begin("Read eFuses", f"\nRead eFuse summary on {port}\n", work, uses_port=True, on_success=done)

    def show_summary(self):
        if not self.summary_text:
            messagebox.showinfo("eFuse summary", "Click Read security info first.", parent=self.frame)
            return
        self.app.show_text("eFuse summary", self.summary_text)
