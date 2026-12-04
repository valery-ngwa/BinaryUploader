"""Bench Tests tab: scripted send / expect checks over the serial monitor.

A test plan is a JSON file:

{
  "name": "Cold room smoke test",
  "fail_on": ["Guru Meditation", "Brownout"],
  "steps": [
    {"name": "Boot", "reset": true, "expect": "READY", "timeout": 10},
    {"send": "status", "expect": "OK", "timeout": 2},
    {"send": "relay 1 on", "expect": "re:RELAY1\\s*=\\s*ON"},
    {"expect_value": "temp", "min": -30, "max": 10, "timeout": 10},
    {"wait": 1}
  ]
}
"""

from __future__ import annotations

import datetime
import json
import os
import queue
import re
import threading
import time
import tkinter as tk
from dataclasses import dataclass, field
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from bench_plot import LineSplitter, parse_values

DEFAULT_TIMEOUT = 5.0
EXAMPLE_PLAN = {
    "name": "Example bench test",
    "fail_on": ["Guru Meditation", "Brownout detector"],
    "continue_on_failure": False,
    "steps": [
        {"name": "Board boots", "reset": True, "expect": "re:(ready|setup done|boot)", "timeout": 10},
        {"name": "Status command", "send": "status", "expect": "OK", "timeout": 3},
        {"name": "Temperature in range", "expect_value": "temp", "min": -40, "max": 60, "timeout": 10},
        {"name": "Settle", "wait": 1},
    ],
}


class PlanError(ValueError):
    pass


@dataclass
class Step:
    name: str
    send: str | None = None
    reset: bool = False
    expect: str | None = None
    expect_value: str | None = None
    minimum: float | None = None
    maximum: float | None = None
    wait: float | None = None
    timeout: float = DEFAULT_TIMEOUT

    def describe(self):
        parts = []
        if self.reset:
            parts.append("reset")
        if self.send is not None:
            parts.append(f"send {self.send!r}")
        if self.expect is not None:
            parts.append(f"expect {self.expect!r}")
        if self.expect_value is not None:
            bounds = []
            if self.minimum is not None:
                bounds.append(f">= {self.minimum:g}")
            if self.maximum is not None:
                bounds.append(f"<= {self.maximum:g}")
            parts.append(f"{self.expect_value} {' and '.join(bounds) or 'present'}")
        if self.wait is not None:
            parts.append(f"wait {self.wait:g} s")
        return ", ".join(parts)


@dataclass
class Plan:
    name: str
    steps: list
    fail_on: list = field(default_factory=list)
    continue_on_failure: bool = False


@dataclass
class StepResult:
    index: int
    name: str
    status: str  # running, pass, fail, skip
    detail: str = ""
    seconds: float = 0.0


def _number(value, what):
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise PlanError(f"{what} must be a number.")
    return float(value)


def parse_plan(data):
    if not isinstance(data, dict):
        raise PlanError("A test plan is a JSON object with a steps list.")
    steps = data.get("steps")
    if not isinstance(steps, list) or not steps:
        raise PlanError("The test plan needs a non-empty steps list.")
    parsed = []
    for number, raw in enumerate(steps, start=1):
        where = f"Step {number}"
        if not isinstance(raw, dict):
            raise PlanError(f"{where} must be an object such as {{\"send\": \"status\", \"expect\": \"OK\"}}.")
        known = {"name", "send", "reset", "expect", "expect_value", "min", "max", "wait", "timeout"}
        unknown = set(raw) - known
        if unknown:
            raise PlanError(f"{where} has unknown fields: {', '.join(sorted(unknown))}.")
        step = Step(
            name=str(raw.get("name") or f"Step {number}"),
            send=None if raw.get("send") is None else str(raw["send"]),
            reset=bool(raw.get("reset", False)),
            expect=None if raw.get("expect") is None else str(raw["expect"]),
            expect_value=None if raw.get("expect_value") is None else str(raw["expect_value"]),
            minimum=_number(raw.get("min"), f"{where} min"),
            maximum=_number(raw.get("max"), f"{where} max"),
            wait=_number(raw.get("wait"), f"{where} wait"),
            timeout=_number(raw.get("timeout"), f"{where} timeout") or DEFAULT_TIMEOUT,
        )
        checks = sum(value is not None for value in (step.expect, step.expect_value, step.wait))
        if checks > 1:
            raise PlanError(f"{where}: use only one of expect, expect_value, or wait.")
        if checks == 0 and step.send is None and not step.reset:
            raise PlanError(f"{where} does nothing. Add send, reset, expect, expect_value, or wait.")
        if step.expect is not None and step.expect.startswith("re:"):
            try:
                re.compile(step.expect[3:])
            except re.error as exc:
                raise PlanError(f"{where}: the regular expression is not valid. {exc}") from exc
        if (step.minimum is not None or step.maximum is not None) and step.expect_value is None:
            raise PlanError(f"{where}: min and max need expect_value.")
        parsed.append(step)
    fail_on = data.get("fail_on") or []
    if isinstance(fail_on, str):
        fail_on = [fail_on]
    if not isinstance(fail_on, list):
        raise PlanError("fail_on must be a list of texts.")
    return Plan(
        name=str(data.get("name") or "Bench test"),
        steps=parsed,
        fail_on=[str(item) for item in fail_on],
        continue_on_failure=bool(data.get("continue_on_failure", False)),
    )


def load_plan(path):
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise PlanError(f"{Path(path).name} is not valid JSON: line {exc.lineno}, column {exc.colno}: {exc.msg}.") from exc
    return parse_plan(data)


def text_matches(pattern, line):
    if pattern.startswith("re:"):
        return re.search(pattern[3:], line, re.IGNORECASE) is not None
    return pattern.lower() in line.lower()


class TestRunner:
    """Runs a plan on its own thread. Feed it received lines with feed_line()."""

    def __init__(self, plan, send, reset=None, on_update=None, clock=time.monotonic):
        self.plan = plan
        self.send = send
        self.reset = reset
        self.on_update = on_update or (lambda result: None)
        self.clock = clock
        self.lines = queue.Queue()
        self.stop_event = threading.Event()
        self.results = []

    def feed_line(self, line):
        self.lines.put(line)

    def stop(self):
        self.stop_event.set()

    def _drain(self):
        while True:
            try:
                self.lines.get_nowait()
            except queue.Empty:
                return

    def _watch(self, timeout, predicate):
        """Wait for a line that satisfies predicate. Returns (ok, detail)."""
        deadline = self.clock() + timeout
        while not self.stop_event.is_set():
            remaining = deadline - self.clock()
            if remaining <= 0:
                return False, None
            try:
                line = self.lines.get(timeout=min(remaining, 0.1))
            except queue.Empty:
                continue
            for bad in self.plan.fail_on:
                if text_matches(bad, line):
                    return False, f"Board printed {line.strip()!r}"
            outcome = predicate(line)
            if outcome:
                return True, outcome
        return False, "Stopped."

    def run_step(self, index, step):
        started = self.clock()

        def finish(status, detail):
            return StepResult(index, step.name, status, detail, round(self.clock() - started, 2))

        self._drain()
        if step.reset:
            if self.reset is None:
                return finish("fail", "This connection cannot reset the board.")
            self.reset()
        if step.send is not None:
            self.send(step.send)
        if step.expect is not None:
            ok, detail = self._watch(step.timeout, lambda line: line.strip() if text_matches(step.expect, line) else None)
            if ok:
                return finish("pass", f"Got {detail!r}")
            return finish("fail", detail or f"No line matching {step.expect!r} within {step.timeout:g} s.")
        if step.expect_value is not None:
            seen = []

            def check(line):
                values = parse_values(line)
                if step.expect_value not in values:
                    return None
                value = values[step.expect_value]
                seen.append(value)
                if step.minimum is not None and value < step.minimum:
                    return None
                if step.maximum is not None and value > step.maximum:
                    return None
                return f"{step.expect_value} = {value:g}"

            ok, detail = self._watch(step.timeout, check)
            if ok:
                return finish("pass", detail)
            if detail:
                return finish("fail", detail)
            if seen:
                return finish("fail", f"{step.expect_value} was {seen[-1]:g}, outside the range ({step.describe()}).")
            return finish("fail", f"The board did not print {step.expect_value} within {step.timeout:g} s.")
        if step.wait is not None:
            ok, detail = self._watch(step.wait, lambda _line: None)
            if detail:
                return finish("fail", detail)
            return finish("pass", f"Waited {step.wait:g} s.")
        # send or reset alone: watch briefly for fail_on texts.
        ok, detail = self._watch(0.2, lambda _line: None)
        return finish("fail" if detail else "pass", detail or "Done.")

    def run(self):
        failed = False
        for index, step in enumerate(self.plan.steps):
            if self.stop_event.is_set() or (failed and not self.plan.continue_on_failure):
                result = StepResult(index, step.name, "skip", "Stopped." if self.stop_event.is_set() else "Skipped after a failure.")
            else:
                self.on_update(StepResult(index, step.name, "running", step.describe()))
                try:
                    result = self.run_step(index, step)
                except Exception as exc:  # A broken connection must still produce a result.
                    result = StepResult(index, step.name, "fail", f"{type(exc).__name__}: {exc}")
                failed = failed or result.status == "fail"
            self.results.append(result)
            self.on_update(result)
        return self.passed

    @property
    def passed(self):
        return bool(self.results) and all(result.status == "pass" for result in self.results)


def format_report(plan, results, device=None, started=None):
    started = started or datetime.datetime.now()
    passed = bool(results) and all(result.status == "pass" for result in results)
    lines = [
        f"Bench test: {plan.name}",
        f"Result: {'PASS' if passed else 'FAIL'}",
        f"Time: {started.isoformat(timespec='seconds')}",
    ]
    if device:
        lines.append(f"Device: {device}")
    lines.append("")
    for result in results:
        lines.append(f"{result.index + 1:>3}. [{result.status.upper():4}] {result.name}  ({result.seconds:g} s)")
        if result.detail:
            lines.append(f"       {result.detail}")
    return "\n".join(lines) + "\n"


class TestsTab:
    def __init__(self, notebook, app):
        self.app = app
        self.runner = None
        self.plan = None
        self.splitter = LineSplitter()
        self.started = None
        self.run_after_upload = tk.BooleanVar(value=False)
        frame = ttk.Frame(notebook, padding=12)
        frame.columnconfigure(1, weight=1)
        frame.rowconfigure(3, weight=1)
        self.frame = frame
        notebook.add(frame, text="Bench Tests")
        ttk.Label(frame, text="Test plan").grid(row=0, column=0, sticky="w")
        self.path = ttk.Entry(frame)
        self.path.grid(row=0, column=1, sticky="ew", padx=8)
        buttons = ttk.Frame(frame)
        buttons.grid(row=0, column=2, sticky="e")
        ttk.Button(buttons, text="Browse", command=self.browse).pack(side="left")
        ttk.Button(buttons, text="New", command=self.new_plan).pack(side="left", padx=(4, 0))
        ttk.Button(buttons, text="Edit", command=self.edit_plan).pack(side="left", padx=(4, 0))
        actions = ttk.Frame(frame)
        actions.grid(row=1, column=0, columnspan=3, sticky="ew", pady=(8, 8))
        self.run_button = ttk.Button(actions, text="Run tests", style="Primary.TButton", command=self.run)
        self.run_button.pack(side="left")
        self.stop_button = ttk.Button(actions, text="Stop", command=self.stop, state="disabled")
        self.stop_button.pack(side="left", padx=(4, 0))
        ttk.Button(actions, text="Save report", command=self.save_report).pack(side="left", padx=(4, 0))
        ttk.Checkbutton(
            actions, text="Run after every successful upload", variable=self.run_after_upload
        ).pack(side="left", padx=(16, 0))
        self.verdict = tk.Label(actions, text="", font=("Segoe UI", 14, "bold"), padx=12)
        self.verdict.pack(side="right")
        self.summary = ttk.Label(frame, text="Choose a test plan, or click New to create an example.", style="Hint.TLabel")
        self.summary.grid(row=2, column=0, columnspan=3, sticky="w", pady=(0, 6))
        table = ttk.Frame(frame)
        table.grid(row=3, column=0, columnspan=3, sticky="nsew")
        table.columnconfigure(0, weight=1)
        table.rowconfigure(0, weight=1)
        self.tree = ttk.Treeview(table, columns=("n", "step", "status", "detail", "time"), show="headings")
        for column, title, width, stretch in (
            ("n", "#", 40, False),
            ("step", "Step", 220, False),
            ("status", "Result", 80, False),
            ("detail", "Detail", 460, True),
            ("time", "Time", 70, False),
        ):
            self.tree.heading(column, text=title)
            self.tree.column(column, width=width, stretch=stretch)
        self.tree.tag_configure("pass", foreground="#1a7f37")
        self.tree.tag_configure("fail", foreground="#cf222e")
        self.tree.tag_configure("skip", foreground="#6e7781")
        self.tree.tag_configure("running", foreground="#0969da")
        scroll = ttk.Scrollbar(table, command=self.tree.yview)
        self.tree.configure(yscrollcommand=scroll.set)
        self.tree.grid(row=0, column=0, sticky="nsew")
        scroll.grid(row=0, column=1, sticky="ns")
        ttk.Label(
            frame,
            text=(
                "Each step can reset the board, send a command, and wait for a line (text, or re: for a regular "
                "expression) or for a value in range, such as temp between -30 and 10. Lines in fail_on, such as "
                "Guru Meditation, fail the running step. The test uses the Serial Monitor connection and opens it "
                "if needed."
            ),
            style="Hint.TLabel",
            wraplength=900,
            justify="left",
        ).grid(row=4, column=0, columnspan=3, sticky="w", pady=(8, 0))

    def state(self):
        return {"path": self.path.get().strip(), "run_after_upload": self.run_after_upload.get()}

    def restore(self, data):
        if isinstance(data.get("run_after_upload"), bool):
            self.run_after_upload.set(data["run_after_upload"])
        path = str(data.get("path") or "")
        if path and Path(path).is_file():
            self.set_path(path)

    # Plan files

    def browse(self):
        name = filedialog.askopenfilename(
            parent=self.frame, title="Choose a test plan", filetypes=[("Test plan", "*.json"), ("All files", "*.*")]
        )
        if name:
            self.set_path(name)

    def set_path(self, name):
        self.path.delete(0, "end")
        self.path.insert(0, str(name))
        try:
            plan = load_plan(name)
        except (OSError, PlanError) as exc:
            self.summary.configure(text=str(exc))
            return None
        self.plan = plan
        self.show_plan(plan)
        return plan

    def show_plan(self, plan):
        self.tree.delete(*self.tree.get_children())
        for index, step in enumerate(plan.steps):
            self.tree.insert("", "end", iid=str(index), values=(index + 1, step.name, "", step.describe(), ""))
        self.summary.configure(text=f"{plan.name}: {len(plan.steps)} steps.")
        self.verdict.configure(text="")

    def new_plan(self):
        project = self.app.project_path.get().strip()
        name = filedialog.asksaveasfilename(
            parent=self.frame,
            title="Create a test plan",
            defaultextension=".json",
            initialdir=project or None,
            initialfile="bench-test.json",
            filetypes=[("Test plan", "*.json")],
        )
        if not name:
            return
        try:
            Path(name).write_text(json.dumps(EXAMPLE_PLAN, indent=2) + "\n", encoding="utf-8")
        except OSError as exc:
            messagebox.showerror("New test plan", str(exc), parent=self.frame)
            return
        self.set_path(name)
        self.edit_plan()

    def edit_plan(self):
        name = self.path.get().strip()
        if not name or not Path(name).is_file():
            messagebox.showinfo("Edit test plan", "Choose or create a test plan first.", parent=self.frame)
            return
        try:
            os.startfile(name, "edit")  # noqa: S606 - Windows only
        except OSError:
            self.app.open_path(name)

    # Running

    @property
    def running(self):
        return self.runner is not None

    def run(self, automatic=False):
        if self.running:
            return
        name = self.path.get().strip()
        if not name:
            if not automatic:
                messagebox.showinfo("Run tests", "Choose a test plan first.", parent=self.frame)
            return
        try:
            plan = load_plan(name)
        except (OSError, PlanError) as exc:
            messagebox.showerror("Run tests", str(exc), parent=self.frame)
            return
        if self.app.busy:
            messagebox.showinfo("Run tests", "Wait for the current operation to finish.", parent=self.frame)
            return
        self.plan = plan
        self.show_plan(plan)
        if not self.app.ensure_monitor():
            return
        self.splitter = LineSplitter()
        self.started = datetime.datetime.now()
        monitor = self.app.session.monitor
        ending = self.app.ending.get()

        def send(text):
            monitor.send(text, ending)
            self.app.events.put(("monitor-sent", text))

        def update(result):
            self.app.events.put(("call", lambda: self.show_result(result)))

        self.runner = TestRunner(plan, send, reset=monitor.reset_board, on_update=update)
        self.run_button.configure(state="disabled")
        self.stop_button.configure(state="normal")
        self.verdict.configure(text="RUNNING", fg="#0969da")
        self.app.status.configure(text=f"Bench test {plan.name} running…")
        runner = self.runner

        def work():
            # Wait for the monitor to finish connecting before the first step.
            deadline = time.monotonic() + 8
            while not monitor.active and time.monotonic() < deadline and not runner.stop_event.is_set():
                time.sleep(0.05)
            if not monitor.active:
                runner.results = [StepResult(0, plan.steps[0].name, "fail", "The serial monitor did not connect.")]
                self.app.events.put(("call", lambda: self.show_result(runner.results[0])))
            else:
                runner.run()
            self.app.events.put(("call", lambda: self.finished(runner)))

        threading.Thread(target=work, daemon=True).start()

    def stop(self):
        if self.runner is not None:
            self.runner.stop()

    def feed(self, text):
        runner = self.runner
        lines = self.splitter.feed(text)
        if runner is None:
            return
        for line in lines:
            runner.feed_line(line)

    def show_result(self, result):
        iid = str(result.index)
        if not self.tree.exists(iid):
            return
        values = list(self.tree.item(iid, "values"))
        values[2] = result.status.upper() if result.status != "running" else "…"
        values[3] = result.detail
        values[4] = f"{result.seconds:g} s" if result.status in ("pass", "fail") else ""
        self.tree.item(iid, values=values, tags=(result.status,))
        self.tree.see(iid)

    def finished(self, runner):
        self.runner = None
        self.run_button.configure(state="normal")
        self.stop_button.configure(state="disabled")
        passed = runner.passed
        counts = {status: sum(r.status == status for r in runner.results) for status in ("pass", "fail", "skip")}
        self.verdict.configure(text="PASS" if passed else "FAIL", fg="#1a7f37" if passed else "#cf222e")
        message = (
            f"{runner.plan.name}: {'PASS' if passed else 'FAIL'} — {counts['pass']} passed, "
            f"{counts['fail']} failed, {counts['skip']} skipped."
        )
        self.summary.configure(text=message)
        self.app.status.configure(text=message)
        self.last_results = list(runner.results)
        info = self.app.device_info or {}
        self.app.core.append_history({
            "time": datetime.datetime.now().isoformat(timespec="seconds"),
            "action": "Bench test",
            "result": "ok" if passed else "failed",
            "port": self.app.selected_port(),
            "chip": info.get("chip") or self.app.chip.get(),
            "mac": info.get("mac"),
            "firmware": runner.plan.name,
            "message": message,
        })
        self.app.core.log.info("Bench test %s", message)

    def save_report(self):
        results = getattr(self, "last_results", None)
        if not results or self.plan is None:
            messagebox.showinfo("Save report", "Run the tests first.", parent=self.frame)
            return
        name = filedialog.asksaveasfilename(
            parent=self.frame,
            title="Save test report",
            defaultextension=".txt",
            initialfile=(self.started or datetime.datetime.now()).strftime("bench-test-%Y%m%d-%H%M%S.txt"),
            filetypes=[("Text", "*.txt"), ("All files", "*.*")],
        )
        if not name:
            return
        device = self.app.core.describe_device(self.app.device_info) if self.app.device_info else None
        try:
            Path(name).write_text(format_report(self.plan, results, device, self.started), encoding="utf-8")
        except OSError as exc:
            messagebox.showerror("Save report", str(exc), parent=self.frame)
            return
        self.app.status.configure(text=f"Saved test report to {name}")
