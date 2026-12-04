"""Live Graph tab: plots numbers printed on the serial monitor.

Recognised lines:
  temp=4.2 hum=81          name=value pairs
  temp: 4.2, hum: 81       name: value pairs
  4.2 81 / 4.2,81          numbers only (Arduino Serial Plotter style), named field1, field2, ...
"""

from __future__ import annotations

import csv
import math
import re
import time
import tkinter as tk
from collections import deque
from tkinter import filedialog, messagebox, ttk

_PAIR = re.compile(r"([A-Za-z_][\w.\-\[\]]*)\s*[=:]\s*([-+]?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?)(?![\w.])")
_NUMBER = r"[-+]?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?"
_NUMBERS_ONLY = re.compile(rf"^\s*{_NUMBER}(?:\s*[,;\t ]\s*{_NUMBER})*\s*$")
_IDF_PREFIX = re.compile(r"^[EWIDV] \(\d+\) [^:]*:\s*")
MAX_SAMPLES = 100_000
WINDOWS = {"30 s": 30, "1 min": 60, "5 min": 300, "15 min": 900, "1 h": 3600, "All": None}
COLORS = ("#58a6ff", "#3fb950", "#f0883e", "#d2a8ff", "#ff7b72", "#e3b341", "#39c5cf", "#f778ba")
PLOT_BG = "#15202b"
PLOT_GRID = "#2a3a4b"
PLOT_TEXT = "#9fb0c2"


def parse_values(line):
    """Named numbers in one line of serial output."""
    text = _IDF_PREFIX.sub("", line.strip())
    if not text:
        return {}
    pairs = _PAIR.findall(text)
    if pairs:
        values = {}
        for name, value in pairs:
            try:
                number = float(value)
            except ValueError:
                continue
            if math.isfinite(number):
                values[name] = number
        return values
    if _NUMBERS_ONLY.match(text):
        numbers = re.findall(_NUMBER, text)
        return {f"field{index}": float(value) for index, value in enumerate(numbers, start=1)}
    return {}


class LineSplitter:
    """Turns serial chunks into complete lines."""

    def __init__(self):
        self.partial = ""

    def feed(self, text):
        data = self.partial + text.replace("\r\n", "\n").replace("\r", "\n")
        *lines, self.partial = data.split("\n")
        if len(self.partial) > 4096:
            lines.append(self.partial)
            self.partial = ""
        return lines


class SeriesStore:
    def __init__(self, limit=MAX_SAMPLES):
        self.rows = deque(maxlen=limit)
        self.series = {}
        self.limit = limit
        self.order = []

    def add(self, timestamp, values):
        if not values:
            return
        self.rows.append((timestamp, dict(values)))
        for name, value in values.items():
            if name not in self.series:
                self.series[name] = deque(maxlen=self.limit)
                self.order.append(name)
            self.series[name].append((timestamp, value))

    def clear(self):
        self.rows.clear()
        self.series.clear()
        self.order.clear()

    def names(self):
        return list(self.order)

    def samples(self, name, since=None):
        data = self.series.get(name, ())
        if since is None:
            return list(data)
        return [(t, v) for t, v in data if t >= since]

    def stats(self, name, since=None):
        values = [v for _t, v in self.samples(name, since)]
        if not values:
            return None
        return {
            "last": values[-1],
            "min": min(values),
            "max": max(values),
            "avg": sum(values) / len(values),
            "count": len(values),
        }

    def export_csv(self, path, start=None):
        names = self.names()
        with open(path, "w", newline="", encoding="utf-8") as handle:
            writer = csv.writer(handle)
            writer.writerow(["time", "seconds", *names])
            first = self.rows[0][0] if self.rows else 0
            for timestamp, values in self.rows:
                stamp = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(timestamp))
                stamp += f".{int((timestamp % 1) * 1000):03d}"
                writer.writerow(
                    [stamp, f"{timestamp - first:.3f}", *[_fmt(values.get(name)) for name in names]]
                )
        return len(self.rows)


def _fmt(value):
    if value is None:
        return ""
    return f"{value:g}"


def nice_ticks(low, high, count=5):
    """Round axis ticks covering low..high."""
    if not (math.isfinite(low) and math.isfinite(high)):
        return []
    if high <= low:
        high = low + 1
    raw = (high - low) / max(1, count)
    magnitude = 10 ** math.floor(math.log10(raw))
    step = magnitude
    for multiple in (1, 2, 2.5, 5, 10):
        step = multiple * magnitude
        if step >= raw:
            break
    first = math.floor(low / step) * step
    ticks = []
    value = first
    while value <= high + step * 0.5 and len(ticks) < 50:
        ticks.append(round(value, 10))
        value += step
    return ticks


def value_range(series_samples):
    values = [v for samples in series_samples for _t, v in samples]
    if not values:
        return 0.0, 1.0
    low, high = min(values), max(values)
    if low == high:
        pad = abs(low) * 0.05 or 1.0
        return low - pad, high + pad
    pad = (high - low) * 0.08
    return low - pad, high + pad


def decimate(samples, buckets):
    """At most two points (min and max) per horizontal pixel bucket, in time order."""
    if len(samples) <= buckets * 2 or buckets <= 0:
        return samples
    t0, t1 = samples[0][0], samples[-1][0]
    span = (t1 - t0) or 1
    out = []
    current = None
    group = []
    for sample in samples:
        bucket = int((sample[0] - t0) / span * (buckets - 1))
        if current is None or bucket == current:
            group.append(sample)
        else:
            out.extend(_minmax(group))
            group = [sample]
        current = bucket
    out.extend(_minmax(group))
    return out


def _minmax(group):
    if len(group) <= 2:
        return group
    low = min(group, key=lambda item: item[1])
    high = max(group, key=lambda item: item[1])
    return sorted({low, high}, key=lambda item: item[0])


class GraphTab:
    """The Live Graph notebook tab."""

    def __init__(self, notebook, app):
        self.app = app
        self.store = SeriesStore()
        self.splitter = LineSplitter()
        self.visible = {}
        self.colors = {}
        self.paused = tk.BooleanVar(value=False)
        self.window = tk.StringVar(value="1 min")
        self._frozen_at = None
        self._series_rows = {}
        frame = ttk.Frame(notebook, padding=12)
        frame.columnconfigure(0, weight=1)
        frame.rowconfigure(1, weight=1)
        self.frame = frame
        notebook.add(frame, text="Live Graph")
        controls = ttk.Frame(frame)
        controls.grid(row=0, column=0, columnspan=2, sticky="ew", pady=(0, 8))
        ttk.Label(controls, text="Window").pack(side="left")
        window = ttk.Combobox(controls, state="readonly", width=8, values=tuple(WINDOWS), textvariable=self.window)
        window.pack(side="left", padx=(8, 12))
        ttk.Checkbutton(controls, text="Pause", variable=self.paused, command=self._pause_changed).pack(side="left")
        ttk.Button(controls, text="Clear", command=self.clear).pack(side="left", padx=(12, 0))
        ttk.Button(controls, text="Export CSV", command=self.export).pack(side="left", padx=(4, 0))
        self.summary = ttk.Label(controls, text="Waiting for numbers from the serial monitor…", style="Hint.TLabel")
        self.summary.pack(side="left", padx=(16, 0))
        self.canvas = tk.Canvas(frame, background=PLOT_BG, highlightthickness=1, highlightbackground="#d5dee8")
        self.canvas.grid(row=1, column=0, sticky="nsew")
        self.canvas.bind("<Configure>", lambda _event: self.redraw())
        side = ttk.Frame(frame, padding=(10, 0, 0, 0))
        side.grid(row=1, column=1, sticky="ns")
        ttk.Label(side, text="Series", font=("Segoe UI", 10, "bold")).pack(anchor="w")
        self.series_frame = ttk.Frame(side)
        self.series_frame.pack(anchor="nw", fill="x")
        ttk.Label(
            frame,
            text=(
                "Plots numbers the board prints, such as temp=4.2 hum=81, temp: 4.2, or plain "
                "comma-separated numbers. Connect the Serial Monitor to start. Untick a series to hide it."
            ),
            style="Hint.TLabel",
            wraplength=900,
            justify="left",
        ).grid(row=2, column=0, columnspan=2, sticky="w", pady=(8, 0))
        self._tick()

    def state(self):
        return {"window": self.window.get()}

    def restore(self, data):
        if data.get("window") in WINDOWS:
            self.window.set(data["window"])

    def feed(self, text, now=None):
        now = time.time() if now is None else now
        added = False
        for line in self.splitter.feed(text):
            values = parse_values(line)
            if values:
                self.store.add(now, values)
                added = True
        if added:
            for name in self.store.names():
                if name not in self.visible:
                    self._add_series(name)
        return added

    def _add_series(self, name):
        color = COLORS[len(self.colors) % len(COLORS)]
        self.colors[name] = color
        variable = tk.BooleanVar(value=True)
        self.visible[name] = variable
        row = ttk.Frame(self.series_frame)
        row.pack(anchor="w", fill="x", pady=1)
        swatch = tk.Canvas(row, width=12, height=12, highlightthickness=0, background=color)
        swatch.pack(side="left", padx=(0, 6))
        ttk.Checkbutton(row, text=name, variable=variable, command=self.redraw).pack(side="left")
        stats = ttk.Label(row, text="", style="Hint.TLabel")
        stats.pack(side="left", padx=(8, 0))
        self._series_rows[name] = (row, stats)

    def clear(self):
        self.store.clear()
        for row, _stats in self._series_rows.values():
            row.destroy()
        self._series_rows.clear()
        self.visible.clear()
        self.colors.clear()
        self.summary.configure(text="Cleared. Waiting for numbers from the serial monitor…")
        self.redraw()

    def export(self):
        if not self.store.rows:
            messagebox.showinfo("Export CSV", "There is no data to export yet.", parent=self.frame)
            return
        name = filedialog.asksaveasfilename(
            parent=self.frame,
            title="Export graph data",
            defaultextension=".csv",
            initialfile=time.strftime("graph-%Y%m%d-%H%M%S.csv"),
            filetypes=[("CSV", "*.csv"), ("All files", "*.*")],
        )
        if not name:
            return
        try:
            count = self.store.export_csv(name)
        except OSError as exc:
            messagebox.showerror("Export CSV", str(exc), parent=self.frame)
            return
        self.app.status.configure(text=f"Exported {count} samples to {name}")

    def _pause_changed(self):
        self._frozen_at = time.time() if self.paused.get() else None
        self.redraw()

    def _tick(self):
        try:
            if not self.paused.get():
                self.redraw()
            self.frame.after(500, self._tick)
        except tk.TclError:
            return

    def time_span(self):
        end = self._frozen_at or time.time()
        seconds = WINDOWS.get(self.window.get())
        if seconds is None:
            start = self.store.rows[0][0] if self.store.rows else end - 60
        else:
            start = end - seconds
        return start, end

    def redraw(self):
        canvas = self.canvas
        try:
            width = canvas.winfo_width()
            height = canvas.winfo_height()
        except tk.TclError:
            return
        canvas.delete("all")
        if width < 80 or height < 60:
            return
        start, end = self.time_span()
        names = [name for name in self.store.names() if self.visible.get(name) and self.visible[name].get()]
        samples = {name: self.store.samples(name, start) for name in names}
        left, right, top, bottom = 64, width - 16, 14, height - 30
        plot_w, plot_h = right - left, bottom - top
        low, high = value_range(samples.values())
        ticks = [value for value in nice_ticks(low, high) if low <= value <= high]
        span_v = (high - low) or 1
        span_t = (end - start) or 1
        for value in ticks:
            y = bottom - (value - low) / span_v * plot_h
            canvas.create_line(left, y, right, y, fill=PLOT_GRID)
            canvas.create_text(left - 6, y, text=f"{value:g}", fill=PLOT_TEXT, anchor="e", font=("Consolas", 9))
        for index in range(6):
            x = left + plot_w * index / 5
            seconds_ago = (end - start) * (1 - index / 5)
            canvas.create_line(x, top, x, bottom, fill=PLOT_GRID)
            label = "now" if seconds_ago < 0.5 else f"-{_duration(seconds_ago)}"
            canvas.create_text(x, bottom + 14, text=label, fill=PLOT_TEXT, font=("Consolas", 9))
        canvas.create_rectangle(left, top, right, bottom, outline=PLOT_GRID)
        for name in names:
            points = decimate(samples[name], max(10, int(plot_w)))
            coords = []
            for t, v in points:
                coords.append(left + (t - start) / span_t * plot_w)
                coords.append(bottom - (v - low) / span_v * plot_h)
            if len(coords) >= 4:
                canvas.create_line(*coords, fill=self.colors.get(name, COLORS[0]), width=2)
            elif len(coords) == 2:
                x, y = coords
                canvas.create_oval(x - 2, y - 2, x + 2, y + 2, fill=self.colors.get(name), outline="")
        for name, (_row, label) in self._series_rows.items():
            stats = self.store.stats(name, start)
            label.configure(
                text=(f"{stats['last']:.4g}  (min {stats['min']:.4g}, max {stats['max']:.4g})" if stats else "no data")
            )
        if self.store.rows:
            state = "Paused. " if self.paused.get() else ""
            self.summary.configure(
                text=f"{state}{len(self.store.rows)} samples, {len(self.store.names())} series."
            )


def _duration(seconds):
    if seconds >= 3600:
        return f"{seconds / 3600:.1f}h"
    if seconds >= 60:
        return f"{seconds / 60:.0f}m" if seconds % 60 < 1 else f"{seconds / 60:.1f}m"
    return f"{seconds:.0f}s"
