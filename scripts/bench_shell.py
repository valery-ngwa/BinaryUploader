"""Persistent, non-elevated PowerShell session for the desktop app."""
import base64
import os
import queue
import subprocess
import threading
import tkinter as tk
import uuid
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
from tkinter.scrolledtext import ScrolledText

import bench_tools
import bench_icons

BOOT = r"""
[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)
$OutputEncoding = [Console]::OutputEncoding
$ProgressPreference = 'SilentlyContinue'
if ($env:BENCH_PACK) {
    function pio { & $env:BENCH_PACK -m platformio @args }
    function platformio { & $env:BENCH_PACK -m platformio @args }
    function pyocd { & $env:BENCH_PACK -m pyocd @args }
    function imgtool { & $env:BENCH_PACK -m bench_imgtool @args }
}
if ($env:BENCH_ESP) { function esptool { & $env:BENCH_ESP @args } }
if ($env:BENCH_DFU) { function dfu-util { & $env:BENCH_DFU @args } }
while ($null -ne ($benchLine = [Console]::ReadLine())) {
    try {
        $benchText = [Text.Encoding]::UTF8.GetString([Convert]::FromBase64String($benchLine))
        . ([ScriptBlock]::Create($benchText)) *>&1 | Out-String -Stream -Width 240 | ForEach-Object { [Console]::WriteLine($_) }
    } catch { [Console]::WriteLine($_.ToString()) }
    [Console]::WriteLine($env:BENCH_END + $PWD.Path)
}
"""


def launch(folder, marker):
    env = os.environ.copy()
    for name, path in (("BENCH_PACK", bench_tools.PYTHON if bench_tools.portable("pyocd") else None),
                       ("BENCH_ESP", bench_tools.BASE/"esptool.exe"), ("BENCH_DFU", bench_tools.managed_dfu())):
        env[name] = str(path) if path and path.is_file() else ""
    env["BENCH_END"] = marker
    exe = Path(os.environ["SystemRoot"])/"System32/WindowsPowerShell/v1.0/powershell.exe"
    return subprocess.Popen([str(exe), "-NoLogo", "-NoProfile", "-NonInteractive", "-Command", BOOT],
                            cwd=folder, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT, encoding="utf-8", errors="replace",
                            creationflags=subprocess.CREATE_NO_WINDOW)


def send(process, command):
    process.stdin.write(base64.b64encode(command.encode()).decode() + "\n")
    process.stdin.flush()


class ShellWindow:
    def __init__(self, app):
        self.app = app
        self.win = tk.Toplevel(app.root)
        self.win.title("Bench Flasher | Windows PowerShell")
        self.win.geometry("860x510")
        self.win.minsize(560, 300)
        self.win.protocol("WM_DELETE_WINDOW", self.close)
        self.process = None
        self.pending = False
        self.history = []
        self.index = 0
        project = app.project_path.get().strip()
        self.folder = Path(project).resolve() if project and Path(project).is_dir() else Path.home()
        bar = ttk.Frame(self.win, padding=8)
        bar.pack(fill="x")
        for title, action in (("Folder...", self.choose), ("Clear", self.clear), ("Stop / reset", self.stop)):
            ttk.Button(bar, text=title, command=action).pack(side="right", padx=3)
        self.location = ttk.Label(bar, text=str(self.folder))
        self.location.pack(side="left", fill="x", expand=True)
        bottom = ttk.Frame(self.win, padding=8)
        bottom.pack(side="bottom", fill="x")
        bench_icons.decorate(ttk.Button(bottom, text="Run", command=self.run, style="Primary.TButton"), "Run", "white").pack(side="right")
        self.entry = ttk.Entry(bottom, font=("Consolas", 11))
        self.entry.pack(side="left", fill="x", expand=True, padx=4)
        self.entry.bind("<Return>", lambda e: self.run())
        self.entry.bind("<Up>", lambda e: self.recall(-1))
        self.entry.bind("<Down>", lambda e: self.recall(1))
        self.output = ScrolledText(self.win, bg="#111d2a", fg="#e4effc", font=("Consolas", 11),
                                   wrap="word", padx=10, pady=10, state="disabled")
        self.output.pack(fill="both", expand=True)
        self.write("Windows PowerShell | Enter runs a command. Up / Down recalls history.\n"
                   "Session variables and folders persist until reset. Interactive prompts are unavailable.\n")
        self.entry.focus_set()
        self.timer = self.win.after(60, self.poll)

    def write(self, text):
        self.output.configure(state="normal")
        self.output.insert("end", text)
        if int(self.output.index("end-1c").split(".")[0]) > 6000:
            self.output.delete("1.0", "1001.0")
        self.output.see("end")
        self.output.configure(state="disabled")

    def clear(self):
        self.output.configure(state="normal")
        self.output.delete("1.0", "end")
        self.output.configure(state="disabled")

    def choose(self):
        if not self.pending:
            path = filedialog.askdirectory(parent=self.win, initialdir=str(self.folder))
            if path:
                self.run("Set-Location -LiteralPath '" + path.replace("'", "''") + "'")

    def recall(self, offset):
        self.index = max(0, min(len(self.history), self.index + offset))
        self.entry.delete(0, "end")
        if self.index < len(self.history):
            self.entry.insert(0, self.history[self.index])
        return "break"

    def run(self, command=None):
        command = command or self.entry.get().strip()
        if not command or self.pending:
            return
        try:
            if self.process is None:
                self.marker = uuid.uuid4().hex
                self.process = launch(self.folder, self.marker)
                self.lines = queue.Queue(maxsize=4096)
                threading.Thread(target=self.read, args=(self.process, self.lines), daemon=True).start()
            self.write(f"PS {self.folder}> {command}\n")
            send(self.process, command)
            self.pending = True
            self.history.append(command)
            self.index = len(self.history)
            self.entry.delete(0, "end")
        except OSError as exc:
            self.write(str(exc)+"\n")
            self.reset()

    @staticmethod
    def read(process, lines):
        with process.stdout:
            for line in process.stdout:
                while process.poll() is None:
                    try:
                        lines.put(line, timeout=0.2)
                        break
                    except queue.Full:
                        continue
        process.wait()

    def poll(self):
        if self.process:
            batch = []
            for _ in range(300):
                try:
                    line = self.lines.get_nowait()
                except queue.Empty:
                    break
                if self.marker in line:
                    text, _, location = line.partition(self.marker)
                    batch.append(text)
                    self.location.configure(text=location.strip())
                    if Path(location.strip()).is_dir():
                        self.folder = Path(location.strip())
                    self.pending = False
                else:
                    batch.append(line)
            if batch:
                self.write("".join(batch))
            if self.process.poll() is not None and self.lines.empty():
                self.reset()
        self.timer = self.win.after(60, self.poll)

    def reset(self):
        if self.process:
            self.app.core.kill_process_tree(self.process)
            try:
                self.process.stdin.close()
            except OSError:
                pass
            self.process = None
            self.pending = False
            self.write("Session ended. Run a command to start again.\n")

    def stop(self):
        if not self.pending or messagebox.askyesno("PowerShell", "Stop this command and its child processes? "
                "Interrupting a flash can leave the board unusable.", parent=self.win):
            self.reset()
            return True

    def close(self):
        if self.stop():
            self.win.after_cancel(self.timer)
            self.win.destroy()
            self.app.shell_window = None
            return True

