"""Board Config tab: writes per-board settings into the NVS partition.

The settings are the rows of an ESP-IDF NVS CSV (namespace, key, encoding, value), the same data the
Arduino Preferences library and nvs_get_* read. Values can contain placeholders that are filled in
for each board:
  {n}  {n:04d}   a counter that can increase after every board
  {mac}          the board MAC, aa:bb:cc:dd:ee:ff
  {mac_hex}      the MAC without colons
  {mac_short}    the last 6 hex digits of the MAC
  {date} {time}  when the board was written
"""

from __future__ import annotations

import base64
import binascii
import csv
import datetime
import io
import re
import tempfile
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, simpledialog, ttk

from bench_partitions import PARTITION_TABLE_OFFSET, PARTITION_TABLE_SIZE, nvs_partition, parse_partition_table

ENCODINGS = ("string", "u8", "i8", "u16", "i16", "u32", "i32", "u64", "i64", "hex2bin", "base64")
INT_RANGES = {
    "u8": (0, 2**8 - 1),
    "i8": (-(2**7), 2**7 - 1),
    "u16": (0, 2**16 - 1),
    "i16": (-(2**15), 2**15 - 1),
    "u32": (0, 2**32 - 1),
    "i32": (-(2**31), 2**31 - 1),
    "u64": (0, 2**64 - 1),
    "i64": (-(2**63), 2**63 - 1),
}
MAX_KEY = 15
MAX_STRING = 4000
_PLACEHOLDER = re.compile(r"\{(n|mac|mac_hex|mac_short|date|time)(?::([^{}]*))?\}")


class ConfigError(ValueError):
    pass


def substitute(value, counter=0, mac=None, now=None):
    now = now or datetime.datetime.now()
    mac_hex = (mac or "").replace(":", "").lower()

    def replace(match):
        name, spec = match.group(1), match.group(2) or ""
        if name == "n":
            return format(counter, spec)
        if name in ("mac", "mac_hex", "mac_short"):
            if not mac:
                raise ConfigError("A value uses the MAC address, but the board MAC is not known yet.")
            return {"mac": mac.lower(), "mac_hex": mac_hex, "mac_short": mac_hex[-6:]}[name]
        if name == "date":
            return now.strftime(spec or "%Y-%m-%d")
        return now.strftime(spec or "%H:%M:%S")

    return _PLACEHOLDER.sub(replace, value)


def uses_mac(rows):
    return any("{mac" in row["value"] for row in rows)


def validate_row(row):
    namespace, key, encoding, value = row["namespace"], row["key"], row["encoding"], row["value"]
    where = f"{namespace}/{key}" if namespace and key else "A row"
    if not namespace:
        raise ConfigError(f"{where}: enter a namespace, such as config.")
    if not key:
        raise ConfigError(f"{where}: enter a key.")
    for label, text in (("namespace", namespace), ("key", key)):
        if len(text) > MAX_KEY:
            raise ConfigError(f"{where}: the {label} {text!r} is longer than {MAX_KEY} characters.")
        if not text.isascii():
            raise ConfigError(f"{where}: the {label} must use plain ASCII characters.")
    if encoding not in ENCODINGS:
        raise ConfigError(f"{where}: choose a type from {', '.join(ENCODINGS)}.")
    if encoding in INT_RANGES:
        try:
            number = int(value, 0)
        except ValueError as exc:
            raise ConfigError(f"{where}: {value!r} is not a whole number.") from exc
        low, high = INT_RANGES[encoding]
        if not low <= number <= high:
            raise ConfigError(f"{where}: {number} does not fit in {encoding} ({low} to {high}).")
    elif encoding == "string":
        if len(value.encode("utf-8")) > MAX_STRING:
            raise ConfigError(f"{where}: the text is longer than {MAX_STRING} bytes.")
    elif encoding == "hex2bin":
        try:
            binascii.unhexlify(value)
        except (binascii.Error, ValueError) as exc:
            raise ConfigError(f"{where}: hex2bin needs an even number of hex digits.") from exc
    elif encoding == "base64":
        try:
            base64.b64decode(value, validate=True)
        except (binascii.Error, ValueError) as exc:
            raise ConfigError(f"{where}: the value is not valid base64.") from exc


def resolve_rows(rows, counter=0, mac=None, now=None):
    resolved = []
    seen = set()
    for row in rows:
        item = dict(row, value=substitute(row["value"], counter, mac, now))
        validate_row(item)
        ident = (item["namespace"], item["key"])
        if ident in seen:
            raise ConfigError(f"{item['namespace']}/{item['key']} appears more than once.")
        seen.add(ident)
        resolved.append(item)
    if not resolved:
        raise ConfigError("Add at least one setting.")
    return resolved


def generate_nvs(rows, size):
    """NVS partition image of exactly size bytes. rows must already be resolved."""
    if size < 0x3000 or size % 0x1000:
        raise ConfigError("The NVS partition must be at least 0x3000 bytes and a multiple of 0x1000.")
    try:
        from esp_idf_nvs_partition_gen import nvs_partition_gen as gen
    except ImportError as exc:
        raise ConfigError(
            "Generating NVS needs esp-idf-nvs-partition-gen. Run: python -m pip install esp-idf-nvs-partition-gen"
        ) from exc
    buffer = io.BytesIO()
    order = []
    for row in rows:
        if row["namespace"] not in order:
            order.append(row["namespace"])
    try:
        with gen.nvs_open(buffer, size - 0x1000, gen.Page.VERSION2) as nvs:
            for namespace in order:
                gen.write_entry(nvs, namespace, "namespace", "", "")
                for row in rows:
                    if row["namespace"] == namespace:
                        gen.write_entry(nvs, row["key"], "data", row["encoding"], row["value"])
    except SystemExit as exc:
        raise ConfigError("The NVS generator rejected the settings. The partition may be too small.") from exc
    except Exception as exc:  # The generator raises its own InputError and struct.error types.
        raise ConfigError(f"Could not build the NVS image: {exc}") from exc
    data = buffer.getvalue()
    if len(data) > size:
        raise ConfigError("The settings do not fit in the NVS partition.")
    return data + b"\xff" * (size - len(data))


def rows_to_csv(rows):
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow(["key", "type", "encoding", "value"])
    current = None
    for row in rows:
        if row["namespace"] != current:
            writer.writerow([row["namespace"], "namespace", "", ""])
            current = row["namespace"]
        writer.writerow([row["key"], "data", row["encoding"], row["value"]])
    return out.getvalue()


def rows_from_csv(text):
    reader = csv.DictReader(line for line in text.splitlines() if line.strip() and not line.startswith("#"))
    if not reader.fieldnames or {"key", "type", "encoding", "value"} - {f.strip() for f in reader.fieldnames}:
        raise ConfigError("This is not an NVS CSV. It needs the columns key,type,encoding,value.")
    rows = []
    namespace = None
    for number, raw in enumerate(reader, start=2):
        raw = {(k or "").strip(): (v or "").strip() for k, v in raw.items()}
        kind = raw.get("type", "")
        if kind == "namespace":
            namespace = raw["key"]
            continue
        if kind == "file":
            raise ConfigError(f"Line {number}: file entries are not supported. Paste the value instead.")
        if kind != "data":
            raise ConfigError(f"Line {number}: type must be namespace or data.")
        if namespace is None:
            raise ConfigError(f"Line {number}: a namespace row must come before the first setting.")
        rows.append({"namespace": namespace, "key": raw["key"], "encoding": raw["encoding"], "value": raw["value"]})
    return rows


class RowDialog(simpledialog.Dialog):
    def __init__(self, parent, row=None):
        self.row = row or {"namespace": "config", "key": "", "encoding": "string", "value": ""}
        self.result = None
        super().__init__(parent, "Setting")

    def body(self, master):
        self.fields = {}
        for index, (label, key) in enumerate(
            (("Namespace", "namespace"), ("Key", "key"), ("Type", "encoding"), ("Value", "value"))
        ):
            ttk.Label(master, text=label).grid(row=index, column=0, sticky="w", padx=4, pady=4)
            if key == "encoding":
                widget = ttk.Combobox(master, state="readonly", values=ENCODINGS, width=40)
                widget.set(self.row[key])
            else:
                widget = ttk.Entry(master, width=44)
                widget.insert(0, self.row[key])
            widget.grid(row=index, column=1, sticky="ew", padx=4, pady=4)
            self.fields[key] = widget
        ttk.Label(
            master,
            text="Placeholders: {n}, {n:04d}, {mac}, {mac_hex}, {mac_short}, {date}, {time}",
            style="Hint.TLabel",
        ).grid(row=4, column=0, columnspan=2, sticky="w", padx=4, pady=(4, 0))
        return self.fields["key"]

    def validate(self):
        row = {key: widget.get().strip() if key != "value" else widget.get() for key, widget in self.fields.items()}
        try:
            validate_row(dict(row, value=substitute(row["value"], 0, "00:00:00:00:00:00")))
        except ConfigError as exc:
            messagebox.showerror("Setting", str(exc), parent=self)
            return False
        self.result = row
        return True


class ConfigTab:
    def __init__(self, notebook, app):
        self.app = app
        self.rows = []
        frame = ttk.Frame(notebook, padding=12)
        frame.columnconfigure(0, weight=1)
        frame.rowconfigure(1, weight=1)
        self.frame = frame
        notebook.add(frame, text="Board Config")
        top = ttk.Frame(frame)
        top.grid(row=0, column=0, columnspan=2, sticky="ew", pady=(0, 8))
        for text, command in (
            ("Add", self.add_row),
            ("Edit", self.edit_row),
            ("Remove", self.remove_row),
            ("Up", lambda: self.move(-1)),
            ("Down", lambda: self.move(1)),
        ):
            ttk.Button(top, text=text, command=command).pack(side="left", padx=(0, 4))
        ttk.Button(top, text="Load CSV", command=self.load_csv).pack(side="left", padx=(12, 4))
        ttk.Button(top, text="Save CSV", command=self.save_csv).pack(side="left")
        table = ttk.Frame(frame)
        table.grid(row=1, column=0, columnspan=2, sticky="nsew")
        table.columnconfigure(0, weight=1)
        table.rowconfigure(0, weight=1)
        self.tree = ttk.Treeview(table, columns=("namespace", "key", "encoding", "value"), show="headings", height=8)
        for column, title, width in (("namespace", "Namespace", 130), ("key", "Key", 150), ("encoding", "Type", 90), ("value", "Value", 420)):
            self.tree.heading(column, text=title)
            self.tree.column(column, width=width, stretch=column == "value")
        self.tree.bind("<Double-1>", lambda _event: self.edit_row())
        scroll = ttk.Scrollbar(table, command=self.tree.yview)
        self.tree.configure(yscrollcommand=scroll.set)
        self.tree.grid(row=0, column=0, sticky="nsew")
        scroll.grid(row=0, column=1, sticky="ns")
        options = ttk.Frame(frame)
        options.grid(row=2, column=0, columnspan=2, sticky="ew", pady=(10, 0))
        ttk.Label(options, text="Next {n}").pack(side="left")
        self.counter = tk.IntVar(value=1)
        ttk.Spinbox(options, from_=0, to=10**9, textvariable=self.counter, width=10).pack(side="left", padx=(6, 12))
        self.auto_increment = tk.BooleanVar(value=True)
        ttk.Checkbutton(options, text="Increase {n} after each board", variable=self.auto_increment).pack(side="left")
        partition = ttk.Frame(frame)
        partition.grid(row=3, column=0, columnspan=2, sticky="ew", pady=(8, 0))
        self.partition_mode = tk.StringVar(value="board")
        ttk.Radiobutton(
            partition, text="Use the NVS partition from the board's partition table", value="board",
            variable=self.partition_mode,
        ).pack(side="left")
        ttk.Radiobutton(partition, text="Offset", value="manual", variable=self.partition_mode).pack(side="left", padx=(16, 4))
        self.offset = ttk.Entry(partition, width=10)
        self.offset.insert(0, "0x9000")
        self.offset.pack(side="left")
        ttk.Label(partition, text="Size").pack(side="left", padx=(8, 4))
        self.size = ttk.Entry(partition, width=10)
        self.size.insert(0, "0x5000")
        self.size.pack(side="left")
        actions = ttk.Frame(frame)
        actions.grid(row=4, column=0, columnspan=2, sticky="w", pady=(10, 0))
        ttk.Button(actions, text="Preview", command=self.preview).pack(side="left")
        ttk.Button(actions, text="Save .bin", command=self.save_bin).pack(side="left", padx=(4, 0))
        self.write_button = ttk.Button(actions, text="Write to board", style="Primary.TButton", command=self.write)
        self.write_button.pack(side="left", padx=(4, 0))
        ttk.Label(
            frame,
            text=(
                "Writes these settings into the board's NVS partition, where Preferences and nvs_get_* read them. "
                "Writing replaces everything stored in that partition, including saved Wi-Fi settings. "
                "The CSV format is the ESP-IDF NVS partition generator format. Encrypted NVS is not supported."
            ),
            style="Hint.TLabel",
            wraplength=900,
            justify="left",
        ).grid(row=5, column=0, columnspan=2, sticky="w", pady=(10, 0))

    def state(self):
        try:
            counter = self.counter.get()
        except tk.TclError:
            counter = 1
        return {
            "rows": self.rows,
            "counter": counter,
            "auto_increment": self.auto_increment.get(),
            "partition_mode": self.partition_mode.get(),
            "offset": self.offset.get().strip(),
            "size": self.size.get().strip(),
        }

    def restore(self, data):
        rows = data.get("rows")
        if isinstance(rows, list):
            keys = ("namespace", "key", "encoding", "value")
            self.rows = [
                {key: str(row.get(key, "")) for key in keys} for row in rows if isinstance(row, dict)
            ]
            self.refresh()
        if isinstance(data.get("counter"), int):
            self.counter.set(data["counter"])
        if isinstance(data.get("auto_increment"), bool):
            self.auto_increment.set(data["auto_increment"])
        if data.get("partition_mode") in ("board", "manual"):
            self.partition_mode.set(data["partition_mode"])
        for entry, key in ((self.offset, "offset"), (self.size, "size")):
            if data.get(key):
                entry.delete(0, "end")
                entry.insert(0, str(data[key]))

    # Rows

    def refresh(self, select=None):
        self.tree.delete(*self.tree.get_children())
        for index, row in enumerate(self.rows):
            self.tree.insert("", "end", iid=str(index), values=(row["namespace"], row["key"], row["encoding"], row["value"]))
        if select is not None and 0 <= select < len(self.rows):
            self.tree.selection_set(str(select))
            self.tree.see(str(select))

    def selected_index(self):
        selection = self.tree.selection()
        return int(selection[0]) if selection else None

    def add_row(self):
        last = self.rows[-1]["namespace"] if self.rows else "config"
        dialog = RowDialog(self.frame, {"namespace": last, "key": "", "encoding": "string", "value": ""})
        if dialog.result:
            self.rows.append(dialog.result)
            self.refresh(len(self.rows) - 1)

    def edit_row(self):
        index = self.selected_index()
        if index is None:
            return
        dialog = RowDialog(self.frame, dict(self.rows[index]))
        if dialog.result:
            self.rows[index] = dialog.result
            self.refresh(index)

    def remove_row(self):
        index = self.selected_index()
        if index is not None:
            del self.rows[index]
            self.refresh(min(index, len(self.rows) - 1))

    def move(self, step):
        index = self.selected_index()
        if index is None:
            return
        target = index + step
        if 0 <= target < len(self.rows):
            self.rows[index], self.rows[target] = self.rows[target], self.rows[index]
            self.refresh(target)

    def load_csv(self, name=None):
        name = name or filedialog.askopenfilename(
            parent=self.frame, title="Load NVS CSV", filetypes=[("CSV", "*.csv"), ("All files", "*.*")]
        )
        if not name:
            return
        try:
            self.rows = rows_from_csv(Path(name).read_text(encoding="utf-8-sig"))
        except (OSError, ConfigError) as exc:
            messagebox.showerror("Load CSV", str(exc), parent=self.frame)
            return
        self.refresh()
        self.app.status.configure(text=f"Loaded {len(self.rows)} settings from {Path(name).name}.")

    def save_csv(self):
        name = filedialog.asksaveasfilename(
            parent=self.frame, title="Save NVS CSV", defaultextension=".csv", initialfile="board-config.csv",
            filetypes=[("CSV", "*.csv")],
        )
        if not name:
            return
        try:
            Path(name).write_text(rows_to_csv(self.rows), encoding="utf-8")
        except OSError as exc:
            messagebox.showerror("Save CSV", str(exc), parent=self.frame)

    # Output

    def manual_partition(self):
        try:
            offset = int(self.offset.get().strip(), 0)
            size = int(self.size.get().strip(), 0)
        except ValueError as exc:
            raise ConfigError("Enter the NVS offset and size, such as 0x9000 and 0x5000.") from exc
        if offset % 0x1000 or size % 0x1000:
            raise ConfigError("The NVS offset and size must be multiples of 0x1000.")
        return offset, size

    def preview(self):
        mac = (self.app.device_info or {}).get("mac") or "aa:bb:cc:dd:ee:ff"
        try:
            rows = resolve_rows(self.rows, self.counter.get(), mac)
        except (ConfigError, tk.TclError) as exc:
            messagebox.showerror("Preview", str(exc), parent=self.frame)
            return
        known = "" if (self.app.device_info or {}).get("mac") else "\n(MAC shown as aa:bb:cc:dd:ee:ff until a board is detected.)"
        text = "\n".join(f"{r['namespace']}/{r['key']} ({r['encoding']}) = {r['value']}" for r in rows)
        self.app.show_text("Board Config preview", text + "\n" + known)

    def save_bin(self):
        try:
            offset, size = self.manual_partition()
            mac = (self.app.device_info or {}).get("mac")
            rows = resolve_rows(self.rows, self.counter.get(), mac)
            data = generate_nvs(rows, size)
        except (ConfigError, tk.TclError) as exc:
            messagebox.showerror("Save .bin", str(exc), parent=self.frame)
            return
        name = filedialog.asksaveasfilename(
            parent=self.frame, title="Save NVS image", defaultextension=".bin", initialfile="nvs.bin",
            filetypes=[("Binary image", "*.bin")],
        )
        if not name:
            return
        Path(name).write_bytes(data)
        self.app.status.configure(text=f"Saved {name}. Flash it at {hex(offset)}.")

    def write(self):
        if not self.app.guard_esptool():
            return
        try:
            port, chip = self.app.target()
            counter = self.counter.get()
            manual = self.manual_partition() if self.partition_mode.get() == "manual" else None
            resolve_rows(self.rows, counter, "00:00:00:00:00:00")
        except (ValueError, ConfigError, tk.TclError) as exc:
            messagebox.showerror("Board Config", str(exc), parent=self.frame)
            return
        where = f"at {hex(manual[0])} ({hex(manual[1])} bytes)" if manual else "in the board's NVS partition"
        if not messagebox.askyesno(
            "Board Config",
            f"{port}\n{chip}\n\nWrite {len(self.rows)} settings {where}?\n\n"
            "This replaces everything stored in NVS, including saved Wi-Fi settings.",
            parent=self.frame,
        ):
            return
        core = self.app.core
        runner = core.esptool_runner()
        baud = self.app.flash_baud.get()
        rows = list(self.rows)

        def work():
            with tempfile.TemporaryDirectory() as folder:
                table_path = Path(folder) / "partitions.bin"
                code, output = self.app.run_command(
                    core.read_flash_command(runner, port, chip, PARTITION_TABLE_OFFSET, PARTITION_TABLE_SIZE, table_path, baud)
                )
                if code:
                    raise RuntimeError(core.explain_tool_error("Read partition table", output, code))
                mac = core.parse_device_info(output)["mac"]
                if manual:
                    offset, size = manual
                else:
                    try:
                        partition = nvs_partition(parse_partition_table(table_path.read_bytes()))
                    except ValueError as exc:
                        raise RuntimeError(f"{exc} Use a manual offset and size.") from exc
                    if partition is None:
                        raise RuntimeError("The board's partition table has no NVS partition.")
                    offset, size = partition.offset, partition.size
                resolved = resolve_rows(rows, counter, mac)
                image = Path(folder) / "nvs.bin"
                image.write_bytes(generate_nvs(resolved, size))
                self.app.events.put(("log", f"NVS image: {len(resolved)} settings, {hex(size)} bytes at {hex(offset)}\n"))
                code, output = self.app.run_command(core.write_flash_command(runner, port, chip, [(offset, image)], baud))
                if code:
                    raise RuntimeError(core.explain_tool_error("Write config", output, code))
            return f"Board config written ({len(resolved)} settings, {{n}} = {counter}, MAC {mac or 'unknown'})."

        self.app.begin(
            "Write config",
            f"\nWrite board config on {port} ({chip})\n",
            work,
            uses_port=True,
            record={"action": "Board config", "firmware": f"NVS, n={counter}"},
            on_success=self.written,
        )

    def written(self):
        if self.auto_increment.get():
            try:
                self.counter.set(self.counter.get() + 1)
            except tk.TclError:
                pass
