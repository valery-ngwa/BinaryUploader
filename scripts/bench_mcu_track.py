"""The Inspect window: recordings from a board, playback, and offline scenarios with checks."""

import time
import tkinter as tk
from bisect import bisect_left, bisect_right
from copy import deepcopy
from pathlib import Path
from tkinter import filedialog, simpledialog, ttk

import mcu_history as history
import mcu_logic as logic
import mcu_project
import mcu_sim
import mcu_track as track
from bench_mcu_dialogs import text_box, tree, window
from bench_mcu_logic import Form, buttons_row, footer
from bench_mcu_project import Background

LEFT, ROW, TOP = 170, 38, 24
STEPPED = "OPVI"  # Kinds that keep their value until the next row. The others are single events.


class Timeline:
    """Signals above each other on one time axis, with a cursor and a marker to measure from."""

    def __init__(self, ui, parent, moved):
        self.ui, self.moved = ui, moved
        self.track = None
        self.rows, self.times = {}, {}
        self.cursor, self.marker = 0, None
        self.start, self.end = 0, 1000
        frame = self.frame = ttk.Frame(parent)
        pal = ui.app.palette
        self.canvas = c = tk.Canvas(frame, background=pal["field"], highlightthickness=1, height=210, takefocus=True)
        c.configure(highlightbackground=pal["border"], highlightcolor=pal["accent"])
        bar = ttk.Scrollbar(frame, orient="vertical", command=c.yview)
        c.configure(yscrollcommand=bar.set)
        self.slide = ttk.Scrollbar(frame, orient="horizontal", command=self.pan)
        c.grid(row=0, column=0, sticky="nsew")
        bar.grid(row=0, column=1, sticky="ns")
        self.slide.grid(row=1, column=0, sticky="ew")
        frame.rowconfigure(0, weight=1)
        frame.columnconfigure(0, weight=1)
        c.bind("<Configure>", lambda e: self.draw())
        c.bind("<Button-1>", self.click)
        c.bind("<B1-Motion>", self.click)
        c.bind("<Control-MouseWheel>", lambda e: self.zoom(0.7 if e.delta > 0 else 1.4, self.time(e.x)))
        c.bind("<MouseWheel>", lambda e: c.yview_scroll(-1 if e.delta > 0 else 1, "units"))
        for key, by in (("<Left>", -1), ("<Right>", 1)):
            c.bind(key, lambda e, by=by: self.step(by))
        c.bind("<plus>", lambda e: self.zoom(0.7))
        c.bind("<minus>", lambda e: self.zoom(1.4))
        c.bind("m", lambda e: self.mark())

    def show(self, t, hidden=()):
        new = t is not self.track
        self.track = t
        self.rows = {} if t is None else {key: [] for key in t.signals() if key not in hidden}
        for r in t.rows if t else ():
            if (r[1], r[2]) in self.rows:
                self.rows[(r[1], r[2])].append(r)
        self.times = {key: [r[0] for r in rows] for key, rows in self.rows.items()}
        self.gaps = [r[0] for r in t.rows if r[2] == "G"] if t else []
        self.moments = sorted({r[0] for r in t.rows}) if t else []
        if new:
            self.cursor, self.marker = 0, None
            self.start, self.end = 0, max(100, t.length if t else 1000)
        self.draw()

    def width(self):
        return max(50, self.canvas.winfo_width() - LEFT - 12)

    def x(self, ms):
        return LEFT + (ms - self.start) * self.width() / (self.end - self.start)

    def time(self, x):
        return round(self.start + (max(LEFT, x) - LEFT) * (self.end - self.start) / self.width())

    def limit(self):
        return max(100, self.track.length if self.track else 1000)

    def zoom(self, factor, about=None):
        about = self.cursor if about is None else about
        span = min(self.limit(), max(20, (self.end - self.start) * factor))
        part = (about - self.start) / (self.end - self.start)
        part = part if 0 <= part <= 1 else 0.5
        self.place(about - span * part, span)

    def place(self, start, span):
        self.start = max(0, min(start, self.limit() - span))
        self.end = self.start + span
        self.draw()

    def pan(self, action, value, unit=""):
        span = self.end - self.start
        if action == "moveto":
            self.place(float(value) * self.limit(), span)
        else:
            self.place(self.start + int(value) * span * (0.9 if unit == "pages" else 0.1), span)

    def click(self, event):
        self.canvas.focus_set()
        if event.x >= LEFT:
            self.go(self.time(event.x))

    def go(self, ms):
        self.cursor = max(0, min(ms, self.limit()))
        if not self.start <= self.cursor <= self.end:
            self.place(self.cursor - (self.end - self.start) / 2, self.end - self.start)
        else:
            self.draw()
        self.moved()

    def step(self, by, moments=None):
        """Move to the next or previous moment at which something happened."""
        moments = self.moments if moments is None else moments
        i = bisect_right(moments, self.cursor) if by > 0 else bisect_left(moments, self.cursor) - 1
        if 0 <= i < len(moments):
            self.go(moments[i])
            return True
        return False

    def mark(self):
        self.marker = None if self.marker == self.cursor else self.cursor
        self.draw()
        self.moved()

    def draw(self):
        c, pal = self.canvas, self.ui.app.palette
        c.delete("all")
        bottom = TOP + ROW * len(self.rows)
        c.configure(scrollregion=(0, 0, LEFT + self.width(), max(bottom + 4, 60)))
        self.slide.set(self.start / self.limit(), self.end / self.limit())
        if not self.rows:
            c.create_text(14, 30, anchor="w", fill=pal["text"], text="Record from a board, open a recording or run a scenario.")
            return
        span = self.end - self.start
        unit = next(u for n in range(9) for u in (10**n, 2 * 10**n, 5 * 10**n) if span / u <= 8)
        for i in range(int(self.start // unit) + 1, int(self.end // unit) + 1):
            x = self.x(i * unit)
            c.create_line(x, TOP, x, bottom, fill=pal["border"])
            c.create_text(x, 12, text=f"{i * unit} ms" if span < 5000 else f"{i * unit / 1000:g} s", fill=pal["text"])
        for g in self.gaps:
            if self.start <= g <= self.end:
                x = self.x(g)
                c.create_rectangle(x - 3, TOP, x + 3, bottom, fill=pal["border"], outline="", stipple="gray50")
        for n, (key, rows) in enumerate(self.rows.items()):
            self.line(key, rows, TOP + ROW * n)
        for ms, dash in ((self.marker, (3, 3)), (self.cursor, None)):
            if ms is not None and self.start <= ms <= self.end:
                c.create_line(self.x(ms), TOP - 6, self.x(ms), bottom, fill=pal["text"], dash=dash)

    def line(self, key, rows, y):
        c, pal = self.canvas, self.ui.app.palette
        kind, colour = key[1], pal["accent"]
        c.create_line(0, y + ROW, LEFT + self.width(), y + ROW, fill=pal["border"])
        name = self.track.name(key[0])
        c.create_text(8, y + 13, anchor="w", text=name if len(name) < 22 else name[:20] + "...", fill=pal["text"])
        c.create_text(8, y + 27, anchor="w", text=track.KINDS[kind], fill=pal["text"], font=("Segoe UI", 8))
        times = self.times[key]
        first, last = bisect_left(times, self.start), bisect_right(times, self.end)
        seen = rows[max(0, first - 1) : last] if kind in STEPPED else rows[first:last]
        if kind not in STEPPED:
            shown = -99
            for r in seen:
                x = self.x(r[0])
                if x - shown >= 2:  # More markers than pixels would only cost time.
                    c.create_line(x, y + 8, x, y + ROW - 6, fill=colour, width=2)
                    shown = x
            free = 0
            for r in seen[:200]:
                x = self.x(r[0]) + 4
                if x >= free:  # Labels that would overlap are left to the table.
                    item = c.create_text(x, y + 12, anchor="w", text=self.track.text(r), fill=pal["text"], font=("Segoe UI", 8))
                    free = (c.bbox(item) or (0, 0, x))[2] + 6
            return
        values = [r[3] for r in rows]
        low, high = (0, 1) if kind == "O" else (min(values), max(values))
        height = lambda v: y + ROW - 7 - (ROW - 14) * ((v - low) / (high - low) if high > low else 0.5)
        points, column, old = [], None, None

        def flush():
            if len(points) > 1:
                c.create_line(*[v for p in points for v in p], fill=colour, width=2)
            points.clear()

        for r in seen:
            x, v = max(LEFT, self.x(r[0])), height(r[3])
            if old is not None and any(old[0] < g <= r[0] for g in self.gaps):
                flush()
                old = None
            if old is not None and int(x) != column:
                points.append((x, height(old[3])))
            points.append((x, v))
            old, column = r, int(x)
        if old is not None:
            stop = next((g for g in self.gaps if g > old[0]), self.track.length)
            points.append((min(self.x(self.end), self.x(stop)), height(old[3])))
        flush()


class InspectWindow:
    def __init__(self, ui):
        self.ui = ui
        self.win = window(ui, "Inspect and simulate", (1120, 760))
        self.win.protocol("WM_DELETE_WINDOW", self.close)
        self.win.bind("<Escape>", lambda e: self.close())
        self.track = None
        self.unsaved = False
        self.hidden = set()
        self.job = Background(self.win)
        self.recorder = None
        self.seen = self.known = None
        body = ttk.Frame(self.win, padding=14)
        body.pack(fill="both", expand=True)
        self.state = ttk.Label(body, style="Column.TLabel")
        self.state.pack(anchor="w")
        self.detail = ttk.Label(body, wraplength=1070)
        self.detail.pack(anchor="w", pady=(2, 8))
        tabs = self.tabs = ttk.Notebook(body)
        tabs.pack(fill="both", expand=True)
        self.make_timeline()
        self.make_scenarios()
        self.show(None)
        self.watch()

    # ---- timeline

    def make_timeline(self):
        self.stop_text = ""
        page = ttk.Frame(self.tabs, padding=10)
        self.tabs.add(page, text="Timeline")
        bar = ttk.Frame(page)
        bar.pack(fill="x", pady=(0, 8))
        self.record_button = ttk.Button(bar, text="Record from board", style="Primary.TButton", command=self.record)
        self.record_button.pack(side="left")
        for text, fn in (("Open...", self.open), ("Save...", self.save), ("Export CSV...", self.export)):
            ttk.Button(bar, text=text, command=fn).pack(side="left", padx=(8, 0))
        self.reports = tk.BooleanVar()
        self.reports_check = ttk.Checkbutton(bar, text="Firmware reports events", variable=self.reports, command=self.set_reports)
        self.reports_check.pack(side="right")
        lower = ttk.Frame(page)
        lower.pack(side="bottom", fill="x")
        move = ttk.Frame(lower)
        move.pack(fill="x", pady=8)
        for text, fn in (
            ("Previous event", lambda: self.timeline.step(-1)), ("Next event", lambda: self.timeline.step(1)),
            ("Next of selected", self.next_of), ("Run to...", self.run_to), ("Set marker", lambda: self.timeline.mark()),
            ("Zoom in", lambda: self.timeline.zoom(0.5)), ("Zoom out", lambda: self.timeline.zoom(2)),
            ("Hide selected", self.hide), ("Show all", self.show_all),
        ):
            ttk.Button(move, text=text, command=fn).pack(side="left", padx=(0, 6))
        self.where = ttk.Label(move)
        self.where.pack(side="right")
        columns = {"name": ("Signal", 200), "kind": ("Kind", 90), "value": ("At the cursor", 190), "since": ("Since", 110), "quality": ("Quality", 380)}
        self.values = tree(lower, columns, 8)
        self.values.panel.pack(fill="x")
        self.values.bind("<Double-1>", lambda e: self.open_source())
        self.timeline = Timeline(self.ui, page, self.fill_values)
        self.timeline.frame.pack(fill="both", expand=True)

    def set_reports(self):
        d = deepcopy(self.ui.data)
        d["trace"] = self.reports.get()
        if not d["trace"]:
            del d["trace"]
        elif not d["diagnostic"]:
            d["diagnostic"] = True
        self.ui.commit(d)
        self.update_live()

    def update_live(self):
        d = self.ui.data
        able = logic.used(d) and d["framework"] in ("Arduino", "ESP-IDF", "Pico SDK")
        self.reports.set(bool(d.get("trace")))
        self.reports_check.state(["!disabled" if able or d.get("trace") else "disabled"])
        self.record_button.configure(text="Stop recording" if self.recorder else "Record from board")
        self.record_button.state(["!disabled" if self.recorder or self.ui.connected else "disabled"])
        t = self.track
        if self.recorder:
            self.state.configure(text="Recording from the board")
        elif t is None:
            self.state.configure(text="Nothing loaded. No device is used until you connect on the Live test tab.")
        else:
            same = "the open configuration" if t.token == self.token() else "another version of the configuration"
            self.state.configure(text=f"{t.source}: {t.d['name']}, {t.started[:16].replace('T', ' ')} UTC, {t.length} ms, {len(t.rows)} rows, made with {same}")
        self.detail.configure(text=self.explain(able))

    def token(self):
        if self.ui.data is not self.seen:
            self.seen, self.known = self.ui.data, mcu_project.token(self.ui.data)
        return self.known

    def explain(self, able):
        if self.recorder:
            n = len(self.recorder.track.rows)
            return f"{n} rows so far, {self.recorder.lost} lost. Readings that you poll on the Live test tab are recorded too."
        if self.track is not None:
            text = " ".join(self.track.notes)
            if self.track.full:
                text = f"The recording stopped at its limit of {track.LIMIT} rows. " + text
            if self.track.source == track.SIMULATED:
                text = "A prediction for the rules on this PC, not a measurement. " + text
            return text
        if not self.ui.connected:
            return "To record, turn on event reports, flash the configuration, then press Handshake on the Live test tab." if able else (
                "To record readings, enable diagnostics, flash, then press Handshake on the Live test tab. "
                "Event reports need buttons or rules and the Arduino, ESP-IDF or Pico SDK framework."
            )
        return "The board is connected. " + ("It reports events." if self.ui.trace_capable else "This firmware has no event reports, so only polled readings are recorded.")

    def watch(self):
        if not self.win.winfo_exists():
            return
        if self.recorder and (not self.ui.connected or self.recorder.track.full):
            if not self.ui.connected:
                self.recorder.track.notes.append("The connection ended during the recording.")
            self.record()
        if self.ui.data["project_id"] != self.project:
            self.collect()
            self.current = None
            self.read_scenarios()
            self.list()
        elif self.ui.data is not self.judged:
            # Results belong to the configuration that they were made with.
            self.judged = self.ui.data
            if self.results:
                self.results.clear()
                for i in self.names.get_children():
                    self.names.set(i, "result", "Not run")
                self.list_checks()
        self.update_live()
        self.win.after(400, self.watch)

    def record(self):
        if self.recorder:
            recorder, self.recorder, self.ui.recorder = self.recorder, None, None
            t = recorder.finish()
            t.length = max(t.length, round((time.monotonic() - recorder.begin) * 1000))
            self.unsaved = bool(t.rows)
            self.show(t)
            return
        if not self.ui.connected or not self.keep():
            return
        self.show(None)
        self.recorder = self.ui.recorder = track.Recorder(self.ui.data, time.monotonic())
        self.ui.ask_reports()
        self.update_live()

    def keep(self):
        """False when an unsaved recording should stay."""
        if self.unsaved and not self.ui.ask("Recording", "The recording is not saved. Discard it?"):
            return False
        self.unsaved = False
        return True

    def show(self, t):
        self.track = t
        self.hidden.clear()
        self.timeline.show(t)
        self.fill_values()
        self.update_live()

    def fill_values(self):
        chosen = self.values.selection()
        self.values.delete(*self.values.get_children())
        line = self.timeline
        text = f"Cursor {line.cursor} ms"
        if line.marker is not None:
            text += f", {line.cursor - line.marker:+d} ms from the marker"
        self.where.configure(text=text)
        for n, (ident, kind) in enumerate(line.rows):
            i = bisect_right(line.times[(ident, kind)], line.cursor)
            r = line.rows[(ident, kind)][i - 1] if i else None
            gap = r and any(r[0] < g <= line.cursor for g in line.gaps)
            row = (self.track.name(ident), track.KINDS[kind], self.track.text(r) if r else "not known yet", f"{r[0]} ms" if r else "", ("before a gap, may be old. " if gap else "") + (r[4] if r else ""))
            self.values.insert("", "end", iid=str(n), values=row)
        if chosen and self.values.exists(chosen[0]):
            self.values.selection_set(chosen[0])

    def selected(self):
        chosen = self.values.selection()
        return list(self.timeline.rows)[int(chosen[0])] if chosen else None

    def next_of(self):
        key = self.selected()
        if not key:
            return self.ui.error("Select a signal in the table first.")
        if not self.timeline.step(1, self.timeline.times[key]):
            self.ui.app.status.configure(text="There is no later change of this signal.")

    def run_to(self):
        """Go to the next moment when a condition becomes true, like a breakpoint."""
        if not self.track:
            return self.ui.error("Run a scenario or open a recording first.")
        text = simpledialog.askstring(
            "Run to", "Signal, variable or rule, and its value, such as LAMP on, temperature 40 or a rule name.\nWithout a value every change counts.",
            initialvalue=self.stop_text, parent=self.win,
        )
        if not text or not text.strip():
            return
        self.stop_text = text.strip()
        name, _, what = self.stop_text.partition(" ")
        try:
            at = track.next_stop(self.track, self.timeline.cursor, name, what.strip())
        except ValueError as exc:
            return self.ui.error(exc)
        if at is None:
            self.ui.app.status.configure(text=f"{self.stop_text} does not happen after the cursor.")
        else:
            self.timeline.go(at)

    def hide(self):
        key = self.selected()
        if key:
            self.hidden.add(key)
            self.timeline.show(self.track, self.hidden)
            self.fill_values()

    def show_all(self):
        self.hidden.clear()
        self.timeline.show(self.track)
        self.fill_values()

    def open_source(self):
        """Go to the rule behind the selected line."""
        key = self.selected()
        if key and key[1] == "R" and any(r["id"] == key[0] for r in self.ui.data.get("rules", [])):
            view = self.ui.rules()
            view.tabs.select(0)
            view.rules.selection_set(key[0])
            view.rules.see(key[0])

    # ---- files

    def open(self):
        path = filedialog.askopenfilename(parent=self.win, filetypes=[("Recording", "*.json")])
        if path and self.keep():
            try:
                if Path(path).stat().st_size > 60_000_000:
                    raise ValueError("The file is too large for a recording.")
                self.show(track.load(Path(path).read_text(encoding="utf8")))
            except (OSError, ValueError, KeyError, TypeError) as exc:
                self.ui.error(f"This recording cannot be opened. {exc}")

    def ready(self):
        if self.track is None:
            self.ui.error("Record, open or simulate something first.")
        return self.track is not None

    def save(self):
        if not self.ready():
            return
        path = filedialog.asksaveasfilename(parent=self.win, defaultextension=".json", filetypes=[("Recording", "*.json")])
        if path:
            try:
                self.track.save(path)
                self.unsaved = False
            except OSError as exc:
                self.ui.error(exc)

    def export(self):
        if not self.ready():
            return
        line, part = self.timeline, ()
        if line.marker is not None and line.marker != line.cursor and self.ui.ask("CSV", "Export only the time between the marker and the cursor?"):
            part = sorted((line.marker, line.cursor))
        path = filedialog.asksaveasfilename(parent=self.win, defaultextension=".csv", filetypes=[("CSV", "*.csv")])
        if path:
            try:
                Path(path).write_bytes(self.track.csv(*part).encode("utf8"))
            except OSError as exc:
                self.ui.error(exc)

    # ---- scenarios

    def make_scenarios(self):
        page = ttk.Frame(self.tabs, padding=10)
        self.tabs.add(page, text="Scenarios")
        self.current = None
        self.read_scenarios()
        left = ttk.Frame(page)
        left.pack(side="left", fill="y", padx=(0, 12))
        buttons_row(left, ("New", self.add), ("Copy", self.copy), ("Delete", self.remove)).pack(side="bottom", anchor="w", pady=(8, 0))
        self.names = tree(left, {"name": ("Scenario", 190), "result": ("Result", 100)}, 12)
        self.names.panel.pack(fill="both", expand=True)
        self.names.bind("<<TreeviewSelect>>", lambda e: self.choose())
        right = ttk.Frame(page)
        right.pack(side="left", fill="both", expand=True)
        run = ttk.Frame(right)
        run.pack(side="bottom", fill="x", pady=(8, 0))
        self.run_button = ttk.Button(run, text="Run", style="Primary.TButton", command=self.run)
        self.run_button.pack(side="left")
        for text, fn in (("Run all", self.run_all), ("Stop", self.stop), ("Compare with a version...", self.compare), ("Take inputs from the timeline", self.take)):
            ttk.Button(run, text=text, command=fn).pack(side="left", padx=(8, 0))
        self.message = ttk.Label(right, wraplength=760)
        self.message.pack(side="bottom", anchor="w", pady=(6, 0))
        line = ttk.Frame(right)
        line.pack(fill="x")
        self.name, self.length = tk.StringVar(), tk.StringVar()
        ttk.Label(line, text="Name").pack(side="left")
        ttk.Entry(line, textvariable=self.name, width=30).pack(side="left", padx=(6, 16))
        ttk.Label(line, text="Simulated time").pack(side="left")
        ttk.Entry(line, textvariable=self.length, width=9).pack(side="left", padx=6)
        ttk.Label(line, text="ms").pack(side="left")
        ttk.Label(right, text=mcu_sim.HELP, wraplength=700).pack(anchor="w", pady=6)
        self.script = text_box(self.ui, right, height=8, width=40)
        self.script.configure(state="normal", insertbackground=self.ui.app.palette["text"])
        self.script.pack(fill="both", expand=True)
        columns = {"check": ("Expected", 330), "result": ("Result", 100), "text": ("Found", 330)}
        checks = ttk.Frame(right)
        checks.pack(fill="both", expand=True, pady=(8, 0))
        buttons_row(checks, ("Add check...", self.add_check), ("Edit...", self.edit_check), ("Remove", self.remove_check)).pack(side="bottom", anchor="w", pady=(6, 0))
        self.checks = tree(checks, columns, 5)
        self.checks.panel.pack(fill="both", expand=True)
        self.checks.bind("<Double-1>", lambda e: self.edit_check())
        self.checks.bind("<<TreeviewSelect>>", lambda e: self.jump())
        self.list()

    def read_scenarios(self):
        self.project = self.ui.data["project_id"]
        self.judged = self.ui.data
        self.results = {}
        self.items, self.locked = [], False
        try:
            self.items = track.scenarios(self.project)
        except (OSError, ValueError) as exc:
            self.locked = True  # Never write over a file that could not be read.
            self.ui.error(f"The stored scenarios cannot be read, so changes are not kept. {exc}")

    def list(self, choose=0):
        self.names.delete(*self.names.get_children())
        for i, s in enumerate(self.items):
            self.names.insert("", "end", iid=str(i), values=(s["name"], self.verdict(s)))
        self.current = None
        if self.items:
            self.names.selection_set(str(min(choose, len(self.items) - 1)))
        self.choose()

    def verdict(self, s):
        found = self.results.get(id(s))
        if not found:
            return "Not run"
        states = [r.status for r in found]
        return next((x for x in (track.FAIL, track.OPEN) if x in states), track.PASS if states else "No checks")

    def choose(self):
        self.collect()
        chosen = self.names.selection()
        self.current = self.items[int(chosen[0])] if chosen else None
        s = self.current or track.scenario("", "", 5000)
        self.name.set(s["name"])
        self.length.set(str(s["length"]))
        self.script.delete("1.0", "end")
        self.script.insert("end", s["script"])
        self.list_checks()

    def collect(self):
        """Take the edited fields into the current scenario. False when they are not valid."""
        s = self.current
        if s is None:
            return False
        length = self.length.get().strip()
        if not length.isdigit() or not 1 <= int(length) <= 600000:
            self.message.configure(text="Use a simulated time from 1 to 600000 ms.")
            return False
        new = dict(name=self.name.get().strip()[:60] or "Scenario", script=self.script.get("1.0", "end").rstrip("\n"), length=int(length))
        if any(s[k] != v for k, v in new.items()):
            s.update(new)
            self.results.pop(id(s), None)
            i = str(self.items.index(s))
            self.names.set(i, "name", s["name"])
            self.names.set(i, "result", self.verdict(s))
        self.store()
        return True

    def store(self):
        if self.locked:
            return
        try:
            track.keep_scenarios(self.project, self.items)
        except (OSError, ValueError) as exc:
            self.message.configure(text=f"The scenarios could not be stored. {exc}")

    def list_checks(self):
        self.checks.delete(*self.checks.get_children())
        found = self.results.get(id(self.current), [])
        for i, c in enumerate(self.current["checks"] if self.current else ()):
            r = found[i] if i < len(found) else None
            self.checks.insert("", "end", iid=str(i), values=(sentence(c), r.status if r else "Not run", r.text if r else ""))

    def jump(self):
        chosen, found = self.checks.selection(), self.results.get(id(self.current), [])
        if chosen and int(chosen[0]) < len(found) and self.track and self.track.source == track.SIMULATED:
            self.timeline.go(found[int(chosen[0])].at)

    def add(self):
        self.collect()
        self.items.append(track.scenario(f"Scenario {len(self.items) + 1}"))
        self.list(len(self.items) - 1)

    def copy(self):
        if self.collect():
            self.items.append(dict(deepcopy(self.current), name=self.current["name"] + " copy"))
            self.list(len(self.items) - 1)

    def remove(self):
        if self.current and self.ui.ask("Delete", f"Delete the scenario {self.current['name']}?"):
            i = self.items.index(self.current)
            self.results.pop(id(self.items.pop(i)), None)
            self.current = None
            self.store()
            self.list(i)

    def edit_checks(self, change):
        change(self.current["checks"])
        self.results.pop(id(self.current), None)
        self.names.set(str(self.items.index(self.current)), "result", self.verdict(self.current))
        self.store()
        self.list_checks()

    def add_check(self):
        if self.current is None:
            self.add()
        CheckForm(self, dict(track.CHECK), lambda c: self.edit_checks(lambda items: items.append(c)))

    def edit_check(self):
        chosen = self.checks.selection()
        if chosen:
            i = int(chosen[0])
            CheckForm(self, self.current["checks"][i], lambda c: self.edit_checks(lambda items: items.__setitem__(i, c)))

    def remove_check(self):
        chosen = self.checks.selection()
        if chosen:
            self.edit_checks(lambda items: items.pop(int(chosen[0])))

    def run(self):
        if self.current is None:
            self.add()
        if self.collect():
            self.start([self.current])

    def run_all(self):
        if self.items and self.collect():
            self.start(list(self.items))

    def start(self, items):
        if self.recorder or not self.keep():
            return
        d = deepcopy(self.ui.data)
        copies = deepcopy(items)

        def work(stop):
            out = []
            for s in copies:
                try:
                    t = track.simulate(d, s["script"], s["length"], stop)
                    out.append((t, [track.check(t, c) for c in s["checks"]]))
                except ValueError as exc:
                    out.append((None, str(exc)))
                if stop():
                    break
            return out

        def done(found, exc):
            self.run_button.state(["!disabled"])
            if exc:
                return self.message.configure(text=str(exc))
            for s, (t, result) in zip(items, found):
                if t is not None:
                    self.results[id(s)] = result
                elif s is self.current or len(items) == 1:
                    self.message.configure(text=result)
                if s in self.items:
                    self.names.set(str(self.items.index(s)), "result", "Cannot run" if t is None else self.verdict(s))
                if t is not None and s is self.current:
                    self.show(t)
                    self.message.configure(text="Finished. The Timeline tab shows the run. " + " ".join(t.notes))
            self.list_checks()

        self.message.configure(text="Running...")
        self.run_button.state(["disabled"])
        self.job.start(work, done)

    def stop(self):
        self.job.cancel()
        self.run_button.state(["!disabled"])
        self.message.configure(text="Stopped.")

    def take(self):
        if not self.ready():
            return
        script, notes = track.to_script(self.track)
        length = min(600000, max(1, self.track.length))
        self.collect()
        self.items.append(track.scenario("From recording", script, length))
        self.list(len(self.items) - 1)
        self.message.configure(text=" ".join(notes) or "All recorded inputs were taken over.")

    def compare(self):
        if not self.collect():
            return
        versions = [e for e in history.entries(self.project) if e.data]
        if not versions:
            return self.ui.error("There is no saved version yet. Save the configuration or make a snapshot under History.")
        VersionPicker(self, versions)

    def compare_with(self, entry):
        s, new, old = deepcopy(self.current), deepcopy(self.ui.data), entry.data

        def work(stop):
            a = track.simulate(old, s["script"], s["length"], stop)
            b = track.simulate(new, s["script"], s["length"], stop)
            return b, track.first_difference(a, b)

        def done(found, exc):
            if exc:
                return self.message.configure(text=str(exc))
            t, difference = found
            self.show(t)
            name = entry.label or entry.when
            if difference is None:
                return self.message.configure(text=f"Both versions behave the same in this scenario. Compared with {name}.")
            self.timeline.go(difference[0])
            text = difference[1].replace("in the first", f"in {name}").replace("in the second", "in the draft")
            self.message.configure(text=f"First difference at {difference[0]} ms. {text}.")

        self.message.configure(text="Running both versions...")
        self.job.start(work, done)

    def close(self):
        if self.recorder:
            self.record()
        if self.keep():
            if self.current:
                self.collect()
            self.job.cancel()
            self.win.destroy()


def sentence(c):
    c = {**track.CHECK, **c}
    verb = "runs" if c["what"] in track.BRANCHES else "is"
    what = c["target"] + (f" {verb} {c['what']}" if c["what"] else ", any change")
    span = f"from {c['at']} ms to " + (f"{c['to']} ms" if c["to"] else "the end")
    if c["kind"] == track.VALUE:
        return f"{what} at {c['at']} ms"
    if c["kind"] == track.NEVER:
        return f"Never: {what}, {span}"
    if c["kind"] == track.COUNT:
        return f"{what} {c['count']} time{'s' * (c['count'] != 1)}, {span}"
    return f"First time {what}, {span}"


class CheckForm:
    def __init__(self, view, c, done):
        self.view, self.done = view, done
        ui = view.ui
        self.win = window(ui, "Check")
        body = ttk.Frame(self.win, padding=16)
        body.pack(fill="both", expand=True)
        d = ui.data
        names = [c["label"] or p for p, c in d["pins"].items() if "button" in c or c["mode"] in ("Output", "Open drain", "PWM")]
        names += [v["name"] for v in logic.variables(d)] + [r["name"] for r in logic.rules(d)]
        self.form = f = Form(body)
        c = {**track.CHECK, **c}
        f.add("kind", "Check", c["kind"], track.CHECKS)
        f.add("target", "Signal, variable or rule", c["target"], names)
        f.add("what", "Value", c["what"], note="on, press, a number, then... Empty means any change.")
        f.add("at", "At, or from (ms)", c["at"])
        f.add("to", "To (ms)", c["to"], note="0 means the end of the run")
        f.add("count", "Times", c["count"], note="for Number of times")
        f.add("tolerance", "Allowed difference", c["tolerance"], note="for numbers")
        f.frame.pack(fill="x")
        footer(body, self.win, "Save", self.save)

    def save(self):
        try:
            c = self.form.get()
            if min(c["at"], c["to"], c["count"], c["tolerance"]) < 0:
                raise ValueError("Use numbers from 0.")
            if c["to"] and c["to"] < c["at"]:
                raise ValueError("The end is before the start.")
            _, _, value = track.check_target(self.view.ui.data, c["target"], c["what"])
            if c["kind"] == track.VALUE and value is None:
                raise ValueError("Give the expected value.")
        except ValueError as exc:
            return self.view.ui.error(exc)
        self.win.destroy()
        self.done(c)


class VersionPicker:
    def __init__(self, view, versions):
        self.view, self.versions = view, versions
        self.win = window(view.ui, "Compare with a version", (620, 380))
        body = ttk.Frame(self.win, padding=14)
        body.pack(fill="both", expand=True)
        footer(body, self.win, "Compare", self.go)
        self.table = tree(body, {"time": ("Time", 180), "kind": ("Kind", 110), "label": ("Name", 260)}, 8)
        self.table.panel.pack(fill="both", expand=True)
        for i, e in enumerate(versions):
            self.table.insert("", "end", iid=str(i), values=(e.when, e.kind, e.label))
        self.table.selection_set("0")

    def go(self):
        chosen = self.table.selection()
        if chosen:
            self.win.destroy()
            self.view.compare_with(self.versions[int(chosen[0])])
