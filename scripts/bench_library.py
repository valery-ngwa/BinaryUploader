"""Firmware Library tab: keeps released builds with a version and notes, and checks for downgrades.

Each entry is a folder under %LOCALAPPDATA%\\BenchFlasher\\library holding copies of the flash files and
entry.json. The board's running firmware is identified from its partition table, OTA data and the
application description at the start of the app image. Arduino builds record no version of their
own, so they are matched to library entries by the build's SHA-256 fingerprint.
"""

from __future__ import annotations

import datetime
import hashlib
import json
import re
import shutil
import tempfile
from pathlib import Path
from tkinter import filedialog, messagebox, simpledialog, ttk

from bench_partitions import (
    APP_DESC_READ,
    PARTITION_TABLE_OFFSET,
    PARTITION_TABLE_SIZE,
    app_description_from_parts,
    app_version,
    compare_versions,
    describe_app,
    find_partition,
    parse_app_description,
    parse_otadata,
    parse_partition_table,
    running_app_partition,
)

ENTRY_FILE = "entry.json"


def sha256_file(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def _slug(text):
    return re.sub(r"[^A-Za-z0-9._-]+", "-", text).strip("-")[:40] or "firmware"


def add_entry(root, name, version, parts, notes="", meta=None, now=None):
    """Copy the flash files into a new library entry. parts: [(address, path)]."""
    if not parts:
        raise ValueError("There are no flash files to add.")
    now = now or datetime.datetime.now()
    root = Path(root)
    ident = f"{now:%Y%m%d-%H%M%S}-{_slug(name)}-{_slug(version or 'unversioned')}"
    folder = root / ident
    suffix = 1
    while folder.exists():
        suffix += 1
        folder = root / f"{ident}-{suffix}"
    folder.mkdir(parents=True)
    files = []
    try:
        used = set()
        for address, path in sorted(parts, key=lambda item: item[0]):
            path = Path(path)
            target_name = path.name if path.name not in used else f"{hex(address)}-{path.name}"
            used.add(target_name)
            shutil.copy2(path, folder / target_name)
            files.append({"address": address, "file": target_name, "sha256": sha256_file(folder / target_name)})
        desc = app_description_from_parts([(f["address"], folder / f["file"]) for f in files])
        entry = {
            "id": folder.name,
            "name": name,
            "version": version,
            "notes": notes,
            "added": now.isoformat(timespec="seconds"),
            "parts": files,
            "app": desc,
            **(meta or {}),
        }
        (folder / ENTRY_FILE).write_text(json.dumps(entry, indent=2), encoding="utf-8")
    except Exception:
        shutil.rmtree(folder, ignore_errors=True)
        raise
    return entry


def list_entries(root):
    entries = []
    root = Path(root)
    if not root.is_dir():
        return entries
    for folder in root.iterdir():
        meta = folder / ENTRY_FILE
        if not meta.is_file():
            continue
        try:
            entry = json.loads(meta.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        entry["id"] = folder.name
        entries.append(entry)
    entries.sort(key=lambda item: item.get("added", ""), reverse=True)
    return entries


def update_entry(root, ident, **fields):
    meta = Path(root) / ident / ENTRY_FILE
    entry = json.loads(meta.read_text(encoding="utf-8"))
    entry.update(fields)
    meta.write_text(json.dumps(entry, indent=2), encoding="utf-8")
    return entry


def delete_entry(root, ident):
    folder = Path(root) / ident
    if not (folder / ENTRY_FILE).is_file():
        raise ValueError(f"{ident} is not a library entry.")
    shutil.rmtree(folder)


def entry_parts(root, entry):
    """Flash files of an entry, checked against their recorded SHA-256."""
    folder = Path(root) / entry["id"]
    parts = []
    for item in entry.get("parts", []):
        path = folder / item["file"]
        if not path.is_file():
            raise ValueError(f"{path} is missing from the library. Delete this entry and add the build again.")
        if item.get("sha256") and sha256_file(path) != item["sha256"]:
            raise ValueError(f"{path.name} has changed since it was added to the library. Its checksum does not match.")
        parts.append((int(item["address"]), path))
    return parts


def entry_app_sha(entry):
    return ((entry.get("app") or {}).get("sha256")) or None


def find_entry_for_app(entries, desc):
    """The library entry whose app image is the one described by desc (matched by fingerprint)."""
    sha = (desc or {}).get("sha256")
    if not sha:
        return None
    for entry in entries:
        if entry_app_sha(entry) == sha:
            return entry
    return None


def effective_version(desc, entries):
    """A comparable version for firmware: its own version, or the version of the matching library entry."""
    own = app_version(desc)
    if own:
        return own
    entry = find_entry_for_app(entries, desc)
    return entry.get("version") if entry else None


def downgrade_warning(new_version, board_version):
    """Text for a confirmation when new_version is older than board_version, otherwise None."""
    if compare_versions(new_version, board_version) == -1:
        return f"The board runs version {board_version}. You are about to flash the older version {new_version}."
    return None


def read_board_app(app, runner, port, chip, baud):
    """Read the partition table, OTA data and running app description. Returns (desc, partition, partitions)."""
    core = app.core
    with tempfile.TemporaryDirectory() as folder:
        folder = Path(folder)
        table_path = folder / "table.bin"
        code, output = app.run_command(
            core.read_flash_command(runner, port, chip, PARTITION_TABLE_OFFSET, PARTITION_TABLE_SIZE, table_path, baud)
        )
        if code:
            raise RuntimeError(core.explain_tool_error("Read partition table", output, code))
        try:
            partitions = parse_partition_table(table_path.read_bytes())
        except ValueError as exc:
            raise RuntimeError(f"Could not read the board's firmware: {exc}") from exc
        seq = None
        otadata = find_partition(partitions, 0x01, 0x00)
        if otadata is not None:
            ota_path = folder / "otadata.bin"
            code, output = app.run_command(
                core.read_flash_command(runner, port, chip, otadata.offset, min(otadata.size, 0x2000), ota_path, baud)
            )
            if code:
                raise RuntimeError(core.explain_tool_error("Read OTA data", output, code))
            seq = parse_otadata(ota_path.read_bytes())
        partition = running_app_partition(partitions, seq)
        if partition is None:
            raise RuntimeError("The board's partition table has no app partition.")
        head_path = folder / "app.bin"
        code, output = app.run_command(
            core.read_flash_command(runner, port, chip, partition.offset, APP_DESC_READ, head_path, baud)
        )
        if code:
            raise RuntimeError(core.explain_tool_error("Read firmware", output, code))
        return parse_app_description(head_path.read_bytes()), partition, partitions


class LibraryTab:
    def __init__(self, notebook, app):
        self.app = app
        self.root = app.core.app_data_dir() / "library"
        self.entries = []
        self.board_desc = None
        frame = ttk.Frame(notebook, padding=12)
        frame.columnconfigure(0, weight=1)
        frame.rowconfigure(1, weight=1)
        self.frame = frame
        notebook.add(frame, text="Library")
        top = ttk.Frame(frame)
        top.grid(row=0, column=0, sticky="ew", pady=(0, 8))
        ttk.Button(top, text="Add current build", command=self.add_build).pack(side="left")
        ttk.Button(top, text="Add files", command=self.add_files).pack(side="left", padx=(4, 0))
        ttk.Button(top, text="Read board", command=self.read_board).pack(side="left", padx=(12, 0))
        self.board_label = ttk.Label(top, text="", style="Hint.TLabel")
        self.board_label.pack(side="left", padx=(12, 0))
        table = ttk.Frame(frame)
        table.grid(row=1, column=0, sticky="nsew")
        table.columnconfigure(0, weight=1)
        table.rowconfigure(0, weight=1)
        self.tree = ttk.Treeview(table, columns=("name", "version", "firmware", "added", "notes"), show="headings")
        for column, title, width in (
            ("name", "Name", 200),
            ("version", "Version", 90),
            ("firmware", "Firmware", 280),
            ("added", "Added", 140),
            ("notes", "Notes", 260),
        ):
            self.tree.heading(column, text=title)
            self.tree.column(column, width=width, stretch=column in ("firmware", "notes"))
        self.tree.tag_configure("board", background="#dafbe1", foreground="#1c2430")
        scroll = ttk.Scrollbar(table, command=self.tree.yview)
        self.tree.configure(yscrollcommand=scroll.set)
        self.tree.grid(row=0, column=0, sticky="nsew")
        scroll.grid(row=0, column=1, sticky="ns")
        self.tree.bind("<Double-1>", lambda _event: self.edit_notes())
        actions = ttk.Frame(frame)
        actions.grid(row=2, column=0, sticky="w", pady=(8, 0))
        ttk.Button(actions, text="Flash selected", style="Primary.TButton", command=self.flash_selected).pack(side="left")
        ttk.Button(actions, text="Load into Flash tab", command=self.load_into_flash).pack(side="left", padx=(4, 0))
        ttk.Button(actions, text="Use for Batch", command=self.use_for_batch).pack(side="left", padx=(4, 0))
        ttk.Button(actions, text="Version / notes", command=self.edit_notes).pack(side="left", padx=(12, 0))
        ttk.Button(actions, text="Export zip", command=self.export_zip).pack(side="left", padx=(4, 0))
        ttk.Button(actions, text="Open folder", command=self.open_folder).pack(side="left", padx=(4, 0))
        ttk.Button(actions, text="Delete", command=self.delete).pack(side="left", padx=(12, 0))
        ttk.Label(
            frame,
            text=(
                "Keep each release here with its version and notes. Flash selected reads the board first and warns "
                "before flashing an older version. Arduino builds record no version, so the library recognises them "
                "by fingerprint. The row of the firmware the board runs turns green after Read board."
            ),
            style="Hint.TLabel",
            wraplength=900,
            justify="left",
        ).grid(row=3, column=0, sticky="w", pady=(8, 0))
        self.refresh()

    def refresh(self):
        self.entries = list_entries(self.root)
        self.tree.delete(*self.tree.get_children())
        board_sha = (self.board_desc or {}).get("sha256")
        for entry in self.entries:
            tags = ("board",) if board_sha and entry_app_sha(entry) == board_sha else ()
            added = entry.get("added", "").replace("T", " ")
            self.tree.insert(
                "", "end", iid=entry["id"], tags=tags,
                values=(entry.get("name", ""), entry.get("version", ""), describe_app(entry.get("app")), added, entry.get("notes", "")),
            )

    def selected(self):
        selection = self.tree.selection()
        if not selection:
            messagebox.showinfo("Library", "Select a firmware in the list first.", parent=self.frame)
            return None
        return next((entry for entry in self.entries if entry["id"] == selection[0]), None)

    def _ask_version(self, desc, default_name):
        name = simpledialog.askstring("Add to library", "Name", initialvalue=default_name, parent=self.frame)
        if not name:
            return None
        suggested = app_version(desc) or ""
        version = simpledialog.askstring(
            "Add to library",
            "Version, such as 1.4.2" + ("" if suggested else "\nThis build does not record a version, so enter it here."),
            initialvalue=suggested,
            parent=self.frame,
        )
        if version is None:
            return None
        notes = simpledialog.askstring("Add to library", "Notes (optional)", parent=self.frame) or ""
        return name.strip(), version.strip(), notes.strip()

    def _add(self, parts, default_name, meta):
        desc = app_description_from_parts(parts)
        answers = self._ask_version(desc, default_name)
        if answers is None:
            return
        name, version, notes = answers
        try:
            entry = add_entry(self.root, name, version, parts, notes, meta)
        except (OSError, ValueError) as exc:
            messagebox.showerror("Add to library", str(exc), parent=self.frame)
            return
        self.refresh()
        self.tree.selection_set(entry["id"])
        self.app.status.configure(text=f"Added {name} {version} to the library.")

    def add_build(self):
        manifest = self.app.built_manifest()
        if manifest is None:
            messagebox.showinfo(
                "Add current build",
                "No build was found for the project and environment on the Build & Upload tab. Build it first.",
                parent=self.frame,
            )
            return
        try:
            parts = self.app.core.load_flash_manifest(manifest)
        except (OSError, ValueError) as exc:
            messagebox.showerror("Add current build", str(exc), parent=self.frame)
            return
        project = Path(self.app.project_path.get().strip())
        environment = self.app.environment.get().strip()
        self._add(parts, f"{project.name} [{environment}]", {"project": str(project), "environment": environment})

    def add_files(self):
        if self.app.flash_mode.get() == "parts" and self.app.part_rows:
            parts = list(self.app.part_rows)
        else:
            name = self.app.image_path.get().strip()
            if not name or not Path(name).is_file():
                messagebox.showinfo(
                    "Add files",
                    "Load a merged image or separate files on the Flash from Files tab first; they are added from there.",
                    parent=self.frame,
                )
                return
            parts = [(0, Path(name))]
        self._add(parts, Path(parts[-1][1]).stem, {"source": "files"})

    def edit_notes(self):
        entry = self.selected()
        if entry is None:
            return
        version = simpledialog.askstring("Version", "Version", initialvalue=entry.get("version", ""), parent=self.frame)
        if version is None:
            return
        notes = simpledialog.askstring("Notes", "Notes", initialvalue=entry.get("notes", ""), parent=self.frame)
        if notes is None:
            return
        update_entry(self.root, entry["id"], version=version.strip(), notes=notes.strip())
        self.refresh()

    def delete(self):
        entry = self.selected()
        if entry is None:
            return
        if not messagebox.askyesno(
            "Delete", f"Delete {entry.get('name')} {entry.get('version')} from the library?", parent=self.frame
        ):
            return
        delete_entry(self.root, entry["id"])
        self.refresh()

    def open_folder(self):
        self.root.mkdir(parents=True, exist_ok=True)
        entry = self.selected() if self.tree.selection() else None
        self.app.open_path(self.root / entry["id"] if entry else self.root)

    def export_zip(self):
        entry = self.selected()
        if entry is None:
            return
        name = filedialog.asksaveasfilename(
            parent=self.frame, title="Export firmware", defaultextension=".zip",
            initialfile=f"{_slug(entry.get('name', 'firmware'))}-{_slug(entry.get('version') or 'unversioned')}.zip",
            filetypes=[("Zip", "*.zip")],
        )
        if not name:
            return
        base = str(Path(name).with_suffix(""))
        shutil.make_archive(base, "zip", self.root / entry["id"])
        self.app.status.configure(text=f"Exported {name}")

    def load_into_flash(self):
        entry = self.selected()
        if entry is None:
            return
        try:
            parts = entry_parts(self.root, entry)
        except ValueError as exc:
            messagebox.showerror("Library", str(exc), parent=self.frame)
            return
        self.app.part_rows = parts
        self.app.flash_mode.set("parts")
        self.app.refresh_parts()
        self.app.notebook.select(self.app.flash_tab)
        self.app.fit_notebook()
        self.app.status.configure(text=f"Loaded {entry.get('name')} {entry.get('version')} into Flash from Files.")

    def use_for_batch(self):
        entry = self.selected()
        if entry is None:
            return
        self.app.batch_tab.use_library_entry(self.root, entry)

    def read_board(self):
        if not self.app.guard_esptool():
            return
        try:
            port, chip = self.app.target()
        except ValueError as exc:
            messagebox.showerror("Read board", str(exc), parent=self.frame)
            return
        runner = self.app.core.esptool_runner()
        baud = self.app.flash_baud.get()
        result = {}

        def work():
            desc, partition, _partitions = read_board_app(self.app, runner, port, chip, baud)
            result["desc"], result["partition"] = desc, partition
            return f"Board runs {describe_app(desc)} from {partition.label}."

        self.app.begin("Read board", f"\nRead board firmware on {port}\n", work, uses_port=True,
                       on_success=lambda: self.show_board(result.get("desc"), result.get("partition")))

    def show_board(self, desc, partition):
        self.board_desc = desc
        entry = find_entry_for_app(self.entries, desc)
        text = f"Board: {describe_app(desc)}"
        if entry:
            text += f" = library {entry.get('name')} {entry.get('version')}"
        if partition is not None:
            text += f" ({partition.label})"
        self.board_label.configure(text=text)
        self.refresh()

    def flash_selected(self):
        entry = self.selected()
        if entry is None or not self.app.guard_esptool():
            return
        try:
            port, chip = self.app.target()
            parts = entry_parts(self.root, entry)
        except ValueError as exc:
            messagebox.showerror("Flash", str(exc), parent=self.frame)
            return
        listing = "\n".join(f"{hex(a)}  {p.name}" for a, p in parts)
        if not messagebox.askyesno(
            "Flash",
            f"{port}\n{chip}\n\n{entry.get('name')} {entry.get('version')}\n{listing}\n\n"
            "The board is read first, and you are warned if this is older than what it runs.\n\nContinue?",
            parent=self.frame,
        ):
            return
        self.app.flash_parts(
            parts,
            title="Flash",
            label=f"{entry.get('name')} {entry.get('version')}",
            new_version=entry.get("version"),
            check_downgrade=True,
        )
