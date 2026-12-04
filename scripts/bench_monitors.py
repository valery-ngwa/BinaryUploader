"""Extra serial monitor windows, one per board, next to the main Serial Monitor tab."""

from __future__ import annotations

import datetime
import queue
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk


class MonitorWindow:
    def __init__(self, app):
        self.app = app
        core = app.core
        self.events = queue.Queue()
        self.monitor = core.Monitor(self.events)
        self.paused_resume = None
        self.window = tk.Toplevel(app.root)
        self.window.title("Serial monitor")
        self.window.geometry("760x520")
        self.window.minsize(520, 300)
        self.window.columnconfigure(0, weight=1)
        self.window.rowconfigure(1, weight=1)
        self.window.protocol("WM_DELETE_WINDOW", self.close)
        bar = ttk.Frame(self.window, padding=(10, 10, 10, 6))
        bar.grid(row=0, column=0, sticky="ew")
        ttk.Label(bar, text="Port").pack(side="left")
        self.port = ttk.Combobox(bar, state="readonly", width=34, values=[label for _d, label in app.ports])
        self.port.pack(side="left", padx=(6, 10))
        ttk.Label(bar, text="Baud").pack(side="left")
        self.baud = ttk.Combobox(bar, state="readonly", width=9, values=core.BAUD_RATES)
        self.baud.set(app.baud.get())
        self.baud.pack(side="left", padx=(6, 10))
        self.connect_button = ttk.Button(bar, text="Connect", style="Primary.TButton", command=self.connect)
        self.connect_button.pack(side="left")
        ttk.Button(bar, text="Disconnect", command=self.disconnect).pack(side="left", padx=(4, 0))
        ttk.Button(bar, text="Reset board", command=self.reset).pack(side="left", padx=(4, 0))
        ttk.Button(bar, text="Clear", command=self.clear).pack(side="left", padx=(10, 0))
        ttk.Button(bar, text="Save log", command=self.save).pack(side="left", padx=(4, 0))
        self.text = tk.Text(self.window, state="disabled", wrap="word")
        core.style_console(self.text)
        self.text.tag_configure("error", foreground="#ff7b72")
        self.text.tag_configure("warn", foreground="#e3b341")
        self.text.grid(row=1, column=0, sticky="nsew", padx=10)
        send = ttk.Frame(self.window, padding=10)
        send.grid(row=2, column=0, sticky="ew")
        send.columnconfigure(0, weight=1)
        self.command = ttk.Entry(send)
        self.command.grid(row=0, column=0, sticky="ew")
        self.command.bind("<Return>", lambda _event: self.send())
        ttk.Button(send, text="Send", command=self.send).grid(row=0, column=1, padx=(8, 0))
        self.status = ttk.Label(self.window, text="Not connected.", style="Hint.TLabel", padding=(10, 0, 10, 8))
        self.status.grid(row=3, column=0, sticky="w")
        self.window.after(75, self.poll)

    @property
    def port_name(self):
        label = self.port.get()
        return label.split("—", 1)[0].strip().upper() if label else ""

    def connect(self):
        port = self.port_name
        if not port:
            messagebox.showinfo("Serial monitor", "Choose a port.", parent=self.window)
            return
        if self.app.port_in_use_by_main(port):
            messagebox.showerror(
                "Serial monitor",
                f"{port} is used by the main window. Choose another port, or disconnect it there first.",
                parent=self.window,
            )
            return
        try:
            self.monitor.connect(port, int(self.baud.get()), self.app.ending.get())
        except (RuntimeError, ValueError) as exc:
            messagebox.showerror("Serial monitor", str(exc), parent=self.window)
            return
        self.window.title(f"Serial monitor — {port}")

    def disconnect(self):
        self.monitor.disconnect()
        self.status.configure(text="Disconnected.")

    def suspend_for(self, port):
        """Release port for an operation in the main window. Returns resume settings or None."""
        if self.monitor.settings and self.monitor.settings[0] == port and self.monitor.active:
            settings = self.monitor.suspend()
            self.status.configure(text=f"Released {port} for an operation in the main window…")
            return settings
        return None

    def resume(self, settings):
        if settings:
            try:
                self.monitor.connect(*settings, retries=10)
            except (RuntimeError, ValueError) as exc:
                self.status.configure(text=f"Could not reconnect. {exc}")

    def reset(self):
        try:
            self.monitor.reset_board()
        except RuntimeError as exc:
            messagebox.showerror("Reset board", str(exc), parent=self.window)

    def send(self):
        text = self.command.get()
        try:
            self.monitor.send(text, self.app.ending.get())
        except (RuntimeError, ValueError) as exc:
            messagebox.showerror("Serial monitor", str(exc), parent=self.window)
            return
        self.append(f"> {text}\n")
        self.command.delete(0, "end")

    def append(self, text):
        self.text.configure(state="normal")
        for line in text.splitlines(keepends=True):
            tag = self.app.core.classify_line(line)
            self.text.insert("end", line, tag or ())
        self.text.see("end")
        self.text.configure(state="disabled")

    def clear(self):
        self.text.configure(state="normal")
        self.text.delete("1.0", "end")
        self.text.configure(state="disabled")

    def save(self):
        name = filedialog.asksaveasfilename(
            parent=self.window, title="Save serial log", defaultextension=".txt",
            initialfile=f"serial-{self.port_name or 'log'}-{datetime.datetime.now():%Y%m%d-%H%M%S}.txt",
        )
        if name:
            Path(name).write_text(self.text.get("1.0", "end-1c"), encoding="utf-8")

    def poll(self):
        try:
            while True:
                kind, payload = self.events.get_nowait()
                if kind == "monitor":
                    self.append(payload)
                elif kind in ("monitor-connected", "monitor-failed", "monitor-error", "monitor-waiting"):
                    self.status.configure(text=str(payload))
                    if kind != "monitor-connected":
                        self.append(f"\n{payload}\n")
        except queue.Empty:
            pass
        try:
            self.window.after(75, self.poll)
        except tk.TclError:
            return

    def close(self):
        self.monitor.disconnect()
        if self in self.app.extra_monitors:
            self.app.extra_monitors.remove(self)
        self.window.destroy()
