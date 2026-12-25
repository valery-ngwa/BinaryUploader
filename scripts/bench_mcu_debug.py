"""Debug window: symbols of the last build, crash addresses and the hand-off to VS Code."""

import subprocess
from pathlib import Path
from tkinter import filedialog, ttk
import tkinter as tk

import mcu_debug as debug
from bench_mcu_dialogs import text_box, tree, window
from bench_mcu_logic import buttons_row


class DebugWindow:
    def __init__(self, ui, folders):
        self.ui, self.folders = ui, folders
        self.elf = None
        self.win = window(ui, "Debug", (980, 680))
        tabs = self.tabs = ttk.Notebook(self.win)
        tabs.pack(fill="both", expand=True, padx=12, pady=12)
        self.make_attach()
        self.make_symbols()
        self.make_matrix()
        self.refresh()

    def make_attach(self):
        page = ttk.Frame(self.tabs, padding=12)
        self.tabs.add(page, text="Attach")
        self.state = ttk.Label(page, wraplength=900, justify="left")
        self.state.pack(anchor="w")
        line = ttk.Frame(page)
        line.pack(anchor="w", pady=12)
        ttk.Label(line, text="Probe").pack(side="left", padx=(0, 8))
        self.probe = ttk.Combobox(line, state="readonly", width=16)
        self.probe.pack(side="left", padx=(0, 12))
        self.write = ttk.Button(line, text="Write workspace file", style="Primary.TButton", command=self.save)
        self.write.pack(side="left")
        self.open = ttk.Button(line, text="Open it in the editor", command=self.show)
        self.open.pack(side="left", padx=8)
        ttk.Button(line, text="Check again", command=self.refresh).pack(side="left")
        self.notes = ttk.Label(page, wraplength=900, justify="left")
        self.notes.pack(anchor="w")

    def make_symbols(self):
        page = ttk.Frame(self.tabs, padding=12)
        self.tabs.add(page, text="Addresses and symbols")
        ttk.Label(page, text="Paste a crash report or addresses. Each address in the program gets its function and line.").pack(anchor="w")
        self.report = text_box(self.ui, page, height=7)
        self.report.configure(state="normal")
        self.report.pack(fill="x", pady=8)
        line = ttk.Frame(page)
        line.pack(fill="x")
        ttk.Button(line, text="Decode", command=self.decode).pack(side="left")
        ttk.Button(line, text="Another program...", command=self.choose).pack(side="left", padx=8)
        ttk.Label(line, text="Function or variable").pack(side="left", padx=(20, 8))
        self.query = tk.StringVar()
        entry = ttk.Entry(line, textvariable=self.query, width=24)
        entry.pack(side="left")
        entry.bind("<Return>", lambda e: self.find())
        ttk.Button(line, text="Find", command=self.find).pack(side="left", padx=8)
        self.program = ttk.Label(page, wraplength=900)
        self.program.pack(anchor="w", pady=8)
        self.found = tree(page, {"address": ("Address", 110), "name": ("Name", 330), "place": ("Where or size", 430)}, 14)
        self.found.panel.pack(fill="both", expand=True)

    def make_matrix(self):
        page = ttk.Frame(self.tabs, padding=12)
        self.tabs.add(page, text="Supported boards")
        table = tree(page, {"board": ("Board", 250), "probe": ("Probes", 210), "server": ("Server", 230), "state": ("State", 420)}, 18)
        table.panel.pack(fill="both", expand=True)
        for row in debug.matrix():
            table.insert("", "end", values=row)

    def refresh(self):
        d, folder = self.ui.data, self.ui.desk.folder()
        self.folder = folder
        built = debug.programs(folder) if folder else []
        self.elf = built[0] if built else None
        offered = debug.probes(d["board"])
        self.probe.configure(values=offered)
        self.probe.set(offered[0] if offered else "")
        reasons = debug.mismatches(d, folder, self.elf) if folder else ["Export and build the project first."]
        if not offered:
            row = next(r for r in debug.matrix() if r[0] == self.ui.board.name or r[0] == debug.BOARDS[d["board"]].name)
            reasons = [row[3]]
        ready = offered and not reasons
        text = f"The program {self.elf.relative_to(folder)} belongs to this configuration." if ready else "\n".join(reasons)
        self.state.configure(text=text)
        self.write.state(["!disabled" if ready else "disabled"])
        self.open.state(["!disabled" if ready and (folder / debug.FILE).exists() else "disabled"])
        lines = []
        if offered:
            lines = debug.cautions(d) + [
                "The workspace file needs the VS Code extension Cortex-Debug. After it attaches, compare-sections shows whether the flash holds exactly this program. "
                "Stop if a section is reported as mis-matched.",
                "In the debug console, bench-fault, bench-reset-cause and bench-variables show more. They only read.",
            ]
            if not debug.server(self.folders) and self.probe.get() != "J-Link":
                lines.append("OpenOCD was not found in the PlatformIO folder. Install it yourself, for example with PlatformIO's debugger, or set its path in Cortex-Debug.")
        self.notes.configure(text="\n\n".join(lines))
        self.program.configure(text=f"Program: {self.elf}" if self.elf else "No built program found. Build the project or choose a file with symbols.")

    def tools(self):
        return dict(gdbPath=debug.tool(self.ui.data["board"], "gdb", self.folders), serverpath=debug.server(self.folders))

    def save(self):
        try:
            path = debug.write(self.ui.data, self.folder, self.elf, self.probe.get(), self.tools())
        except (OSError, ValueError) as exc:
            return self.ui.error(exc)
        self.refresh()
        self.state.configure(text=f"Wrote {path}. Open it in VS Code and start the session there. Nothing was sent to the board.")

    def show(self):
        # The file can be old, so it is written again before it opens.
        try:
            path = debug.write(self.ui.data, self.folder, self.elf, self.probe.get(), self.tools())
        except (OSError, ValueError) as exc:
            return self.ui.error(exc)
        self.ui.desk.start(path)

    # ---- symbols

    def choose(self):
        path = filedialog.askopenfilename(parent=self.win, filetypes=[("Program with symbols", "*.elf"), ("All files", "*.*")])
        if path:
            self.elf = Path(path)
            self.program.configure(text=f"Program: {self.elf}. It may not belong to this configuration.")

    def query_tool(self, name, fn):
        """Rows from a toolchain program, or None after an error message."""
        if not self.elf:
            self.ui.error("Build the project or choose a program with symbols first.")
            return None
        tool = debug.tool(self.ui.data["board"], name, self.folders)
        if not tool:
            self.ui.error("The toolchain of this board is not installed yet. Build the project once.")
            return None
        try:
            return fn(tool)
        except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
            self.ui.error(exc)
            return None

    def fill(self, rows, empty):
        self.found.delete(*self.found.get_children())
        for row in rows or [("", empty, "")]:
            self.found.insert("", "end", values=row)

    def decode(self):
        values = debug.addresses(self.report.get("1.0", "end"))
        if not values:
            return self.ui.error("There is no address in the text. Addresses look like 0x080012a4.")
        rows = self.query_tool("addr2line", lambda t: debug.places(t, self.elf, values))
        if rows is not None:
            self.fill([(f"0x{v:08x}", f, place) for v, f, place in rows], "None of the addresses lies in this program.")

    def find(self):
        text = self.query.get().strip()
        if not text:
            return
        rows = self.query_tool("nm", lambda t: debug.symbols(t, self.elf, text))
        if rows is not None:
            self.fill([(f"0x{a:08x}", n, f"{kind}, {size} bytes") for a, size, kind, n in rows], "No name contains this text. The compiler may have removed or renamed it.")
