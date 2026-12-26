"""Recorded signals over time, from a board or from the offline simulator, and checks on them.

Both sources use the same rows, but a track always says where it came from. Playing a track shows it.
It never runs rules and never sends anything.
"""

import csv
import io
import json
from bisect import bisect_right
from copy import deepcopy
from dataclasses import dataclass
from datetime import datetime, timezone

import mcu_logic as logic
import mcu_model as model
import mcu_project
import mcu_sim

FORMAT = 1
LIVE, SIMULATED = "Recorded from a board", "Simulated"
LIMIT = 200_000  # Rows of one recording.
OK, HOST, LOST, RESET = "", "host time", "reports lost", "board restarted"
KINDS = {"O": "output", "P": "pwm", "V": "value", "E": "event", "R": "rule", "A": "action", "I": "reading", "G": "gap"}
BRANCHES = ("then", "else", "unavailable")


class Track:
    """rows are [ms, signal ID, kind, value, quality] in time order."""

    def __init__(self, d, source, started=""):
        self.d = deepcopy(d)
        self.source = source
        self.started = started or datetime.now(timezone.utc).isoformat(timespec="seconds")
        self.token = mcu_project.token(d)
        self.rows = []
        self.notes = []
        self.full = False
        self.length = 0

    def add(self, ms, ident, kind, value, quality=OK):
        if len(self.rows) >= LIMIT:
            self.full = True
            return False
        self.rows.append([ms, ident, kind, value, quality])
        self.length = max(self.length, ms)
        return True

    def name(self, ident):
        found = mcu_project.ids(self.d).get(ident)
        if not found:
            steps = (s for rule in self.d.get("rules", []) for *_, s in logic.steps(rule))
            return next((s["name"] for s in steps if s.get("id") == ident), ident or "-")
        kind, key = found
        if kind == "signal":
            return self.d["pins"][key]["label"] or key
        return self.d[kind + "s"][key]["name"]

    def text(self, row):
        """The value of a row as the user knows it."""
        _, ident, kind, value, _ = row
        if kind == "O":
            return "on" if value else "off"
        if kind == "E":
            return logic.EVENTS[value].lower() if 0 <= value < len(logic.EVENTS) else str(value)
        if kind == "R":
            return "runs " + BRANCHES[value - 1] if 1 <= value <= 3 else str(value)
        if kind == "V":
            return logic.value_text(self.d, ident, value)
        if kind == "P":
            import mcu_pwm

            pin = mcu_project.ids(self.d)[ident][1]
            return f"{100 * value / mcu_pwm.plan(self.d, pin).full:.1f} %"
        return "" if value is None else str(value)

    def signals(self):
        """(ID, kind) of every line of the timeline, in order of appearance."""
        return list(dict.fromkeys((r[1], r[2]) for r in self.rows if r[2] != "G"))

    def of(self, ident, kind=None):
        return [r for r in self.rows if r[1] == ident and kind in (None, r[2])]

    def dump(self):
        return dict(
            format=FORMAT, source=self.source, started=self.started, token=self.token, length=self.length,
            notes=self.notes, full=self.full, project=self.d, rows=self.rows,
        )

    def save(self, path):
        with open(path, "w", encoding="utf8", newline="\n") as f:
            json.dump(self.dump(), f)

    def csv(self, start=0, end=None):
        f = io.StringIO()
        out = csv.writer(f, lineterminator="\n")
        out.writerow(("source", "started_utc", "firmware_id", "time_ms", "signal", "signal_id", "kind", "value", "shown_as", "quality"))
        for r in self.rows:
            if r[0] >= start and (end is None or r[0] <= end):
                name = self.name(r[1])
                out.writerow((self.source, self.started, self.token, r[0], name, r[1], KINDS[r[2]], "" if r[3] is None else r[3], self.text(r) if r[2] != "G" else "", r[4]))
        return f.getvalue()


def load(text):
    item = json.loads(text)
    if not isinstance(item, dict) or item.get("format") != FORMAT or item.get("source") not in (LIVE, SIMULATED):
        raise ValueError("This is not a recording of this version.")
    d = model.decode(json.dumps(item.get("project")))
    rows, ids = item.get("rows"), mcu_project.ids(d)
    if not isinstance(rows, list) or len(rows) > LIMIT:
        raise ValueError("The recording is damaged or too long.")
    for r in rows:
        if (
            not isinstance(r, list) or len(r) != 5 or type(r[0]) is not int or r[0] < 0 or r[2] not in KINDS
            or not (r[3] is None or type(r[3]) is int) or not isinstance(r[4], str) or r[2] not in "GA" and r[1] not in ids
        ):
            raise ValueError("The recording has a damaged row.")
    t = Track(d, item["source"], str(item.get("started", "")))
    t.rows, t.notes, t.full = rows, [str(x) for x in item.get("notes", [])], bool(item.get("full"))
    t.length = max([item["length"] if type(item.get("length")) is int else 0, *(r[0] for r in rows)])
    return t


# From a board


class Recorder:
    """Turns BF1 lines into a track. Times come from the board where it sends them."""

    def __init__(self, d, now):
        import mcu_logic_c

        self.track = Track(d, LIVE)
        self.begin = now
        self.order = mcu_logic_c.Writer(d).traced() if logic.used(d) else {}
        self.offset = self.last = self.number = None
        self.lost = 0

    def take(self, line, now):
        """True when the line was a report or a reading."""
        host = max(0, round((now - self.begin) * 1000))
        words = line.split()
        if len(words) == 7 and words[:2] == ["BF1", "T"]:
            try:
                number, ms, kind, index, value = int(words[2]), int(words[3]), words[4], int(words[5]), int(words[6])
                ident = self.order[kind][index]
            except (ValueError, KeyError, IndexError):
                return False
            if self.last is not None and ms < self.last and self.last - ms < 1 << 31:
                self.gap(host, RESET)
            elif self.number is not None and (self.number + 1) % 256 != number:
                self.lost += (number - self.number - 1) % 256
                self.gap(host, LOST)
            if self.offset is None:
                self.offset = host - ms
            self.last, self.number = ms, number
            at = max(0, (ms + self.offset) % (1 << 32))
            return self.track.add(at, ident, kind, value - 1 if kind == "E" else value)
        if len(words) == 2 and words[0] == "BF1" and "=" in words[1]:
            pin, _, value = words[1].partition("=")
            if pin in self.track.d["pins"] and value.isascii() and value.isdecimal() and len(value) < 11:
                return self.track.add(host, self.track.d["pins"][pin]["id"], "I", int(value), HOST)
        return False

    def gap(self, host, why):
        self.track.add(host, "", "G", None, why)
        self.offset = None

    def finish(self):
        self.track.rows.sort(key=lambda r: r[0])
        if self.lost:
            self.track.notes.append(f"{self.lost} reports were lost on the way.")
        return self.track


# From the simulator


def simulate(d, script, length, stop=lambda: False):
    """Run a script and return its track. The configuration is copied first."""
    problems = [m for level, _, m in model.validate(d) if level == "Error"]
    if problems:
        raise ValueError("Resolve the validation errors first.\n" + "\n".join(problems[:5]))
    t = Track(d, SIMULATED)
    steps = mcu_sim.parse(t.d, script) if isinstance(script, str) else script
    engine = None
    for engine in mcu_sim.play(t.d, steps, length):
        if stop() or len(engine.log) > LIMIT:
            t.notes.append(f"Stopped at {engine.clock} ms.")
            break
    called = set()
    kinds = {"out": "O", "aim": "P", "set": "V", "event": "E", "run": "R", "action": "A"}
    names = {s["id"]: s["name"] for r in logic.rules(t.d) for *_, s in logic.steps(r) if s["do"] == "Callback"}
    for ms, kind, *rest in engine.log:
        if kind == "overflow":
            t.add(ms, "", "G", None, LOST)
        if kind not in kinds:
            continue
        ident, value = rest[0], rest[1] if len(rest) > 1 else None
        if kind == "event":
            value = logic.EVENTS.index(value)
        if kind == "run":
            value = BRANCHES.index(value) + 1
        if kind == "action":
            called.add(names.get(ident, ident))
        t.add(ms, ident, kinds[kind], value)
    t.length = engine.clock
    for name in sorted(called):
        t.notes.append(f"The callback {name} ran. What your code does in it is not simulated.")
    return t


def to_script(track):
    """Inputs of a recording as a script for the simulator. Returns (script, notes)."""
    d, lines, notes, seen = track.d, [], [], {}
    written = {s["target"] for r in logic.rules(d) for *_, s in logic.steps(r) if s["do"] == "Variable"}
    buttons = {c["id"]: (p, b) for p, c, b in logic.buttons(d)}
    analog = {d["pins"][p]["id"] for p in logic.analog(d)}
    for ms, ident, kind, value, _ in track.rows:
        name = track.name(ident)
        if kind == "V" and ident not in written:
            lines.append(f"{ms} {name} {value}")
        elif kind == "V":
            seen[f"{name} is changed by rules, so its recorded values are only for comparison."] = 1
        elif kind == "I" and ident in analog:
            lines.append(f"{ms} {name} {value}")
        elif kind == "E" and ident in buttons:
            event = logic.EVENTS[value]
            if event in ("Press", "Release", "On", "Off") and d["pins"][buttons[ident][0]]["mode"] == "Input":
                # The recorded edge is the accepted one. The raw edge came one debounce time earlier.
                raw = max(0, ms - buttons[ident][1].get("debounce", 0))
                lines.append(f"{raw} {name} {'press' if event in ('Press', 'On') else 'release'}")
            else:
                seen[f"{name}: a recorded {event.lower()} cannot be turned back into presses. Select the events Press and Release to record edges."] = 1
        elif kind == "G":
            seen["The recording has gaps. Inputs in a gap are missing."] = 1
    notes += list(seen)
    lines.sort(key=lambda x: int(x.split()[0]))
    return "\n".join(lines), notes


# Checks

VALUE, COUNT, NEVER, FIRST = "Value at a time", "Number of times", "Never happens", "First time"
CHECKS = (VALUE, COUNT, NEVER, FIRST)
PASS, FAIL, OPEN = "Pass", "Fail", "Inconclusive"
CHECK = dict(kind=VALUE, target="", what="", at=0, to=0, count=1, tolerance=0)


@dataclass
class Result:
    status: str
    text: str
    at: int = 0


def check_target(d, name, what):
    """(ID, kind, value or None) for the name and value of a check. Raises ValueError."""
    ids = {}
    for kind, key, c in mcu_project.objects(d):
        if kind in ("signal", "variable", "rule"):
            ids[(c.get("label") or c.get("name") or str(key)).lower()] = (c["id"], kind, key)
    if name.lower() not in ids:
        raise ValueError(f"Nothing in this configuration is called {name}.")
    ident, kind, key = ids[name.lower()]
    word = what.strip().lower()
    if kind == "rule":
        if word not in ("", *BRANCHES):
            raise ValueError("A rule takes then, else or unavailable.")
        return ident, "R", BRANCHES.index(word) + 1 if word else None
    if kind == "variable":
        return ident, "V", mcu_sim._value(d, ident, word, 1) if word else None
    mode = d["pins"][key]["mode"]
    if "button" in d["pins"][key]:
        events = [e.lower() for e in logic.EVENTS]
        if word and word not in events:
            raise ValueError("Use an event such as " + ", ".join(events[:5]) + ".")
        return ident, "E", events.index(word) if word else None
    if mode == "PWM":
        import mcu_pwm

        if not word:
            return ident, "P", None
        return ident, "P", mcu_pwm.plan(d, key).counts(round(float(word.rstrip("% ")) * 10), "percent")
    if word not in ("", "on", "off"):
        raise ValueError("An output is on or off.")
    return ident, "O", {"": None, "on": 1, "off": 0}[word]


def check(track, c):
    """Judge one expectation. Missing evidence never passes."""
    c = {**CHECK, **c}
    try:
        ident, kind, value = check_target(track.d, c["target"], c["what"])
    except ValueError as exc:
        return Result(OPEN, str(exc))
    end = c["to"] or track.length
    if track.length < (c["at"] if c["kind"] == VALUE else c["at"]) or (c["to"] and track.length < c["to"]):
        return Result(OPEN, f"The run ended at {track.length} ms.")
    gaps = [r for r in track.rows if r[2] == "G" and r[0] <= max(end, c["at"])]
    rows = track.of(ident, kind)
    if c["kind"] == VALUE:
        before = [r for r in rows if r[0] <= c["at"]]
        if gaps and (not before or gaps[-1][0] >= before[-1][0]):
            return Result(OPEN, "A gap hides the value.")
        if not before:
            known = start_value(track.d, ident, kind)
            if known is None:
                return Result(OPEN, "No value is known at that time.")
            before = [[0, ident, kind, known, OK]]
        good = before[-1][3] == value or value is not None and abs(before[-1][3] - value) <= c["tolerance"]
        return Result(PASS if good else FAIL, f"It is {track.text(before[-1])} since {before[-1][0]} ms.", before[-1][0])
    found = [r for r in rows if c["at"] <= r[0] <= end and (value is None or abs(r[3] - value) <= c["tolerance"])]
    inside = [r for r in gaps if r[0] >= c["at"]]
    if c["kind"] == NEVER:
        if found:
            return Result(FAIL, f"It happens at {found[0][0]} ms.", found[0][0])
        return Result(OPEN, "There is a gap in that time.") if inside else Result(PASS, "It does not happen.")
    if c["kind"] == COUNT:
        text = f"It happens {len(found)} time{'s' * (len(found) != 1)}" + (": " + ", ".join(f"{r[0]} ms" for r in found[:6]) if found else "") + "."
        if inside:
            return Result(OPEN, text + " There is a gap in that time.")
        return Result(PASS if len(found) == c["count"] else FAIL, text, found[0][0] if found else 0)
    first = next((r for r in rows if value is None or abs(r[3] - value) <= c["tolerance"]), None)
    if first is None:
        return Result(OPEN if gaps else FAIL, "It does not happen.")
    good = c["at"] <= first[0] <= end
    return Result(PASS if good else FAIL, f"The first time is {first[0]} ms.", first[0])


def next_stop(track, after, name, what):
    """The first moment after a time when a signal gets a value or a rule runs, like a breakpoint. None when it never does."""
    ident, kind, value = check_target(track.d, name, what)
    return next((r[0] for r in track.of(ident, kind) if r[0] > after and (value is None or r[3] == value)), None)


def start_value(d, ident, kind):
    key = mcu_project.ids(d)[ident][1]
    if kind == "V":
        v = logic.full(d["variables"][key], logic.VARIABLE)
        return v["initial"] if v["known"] else None
    if kind == "O":
        return int(d["pins"][key]["initial"] == d["pins"][key]["active"])
    return None


def first_difference(a, b, tolerance=0):
    """The earliest point where two tracks behave differently, as (ms, text), or None.

    Signals are matched by ID, and values as the user sees them, so another board can be compared.
    """
    ids = {i for t in (a, b) for i, _ in t.signals()}
    known = set(mcu_project.ids(a.d)) & set(mcu_project.ids(b.d))
    found = []
    for ident in ids & known:
        for kind in "EROVP":
            x = [(r[0], a.text(r)) for r in a.of(ident, kind)]
            y = [(r[0], b.text(r)) for r in b.of(ident, kind)]
            for n in range(max(len(x), len(y))):
                p, q = x[n] if n < len(x) else None, y[n] if n < len(y) else None
                if p and q and p[1] == q[1] and abs(p[0] - q[0]) <= tolerance:
                    continue
                say = lambda v: f"{v[1]} at {v[0]} ms" if v else "nothing"
                found.append((min(v[0] for v in (p, q) if v), f"{a.name(ident)}: {say(p)} in the first, {say(q)} in the second"))
                break
    return min(found, default=None)


def value_at(track, ident, kind, ms):
    rows = track.of(ident, kind)
    i = bisect_right([r[0] for r in rows], ms)
    return rows[i - 1] if i else None


# Scenarios


def scenario(name="Scenario", script="", length=5000, checks=()):
    return dict(name=name, script=script, length=length, checks=[{**CHECK, **c} for c in checks])


def check_scenarios(items):
    if not isinstance(items, list) or len(items) > 200:
        raise ValueError("Invalid scenario list.")
    for s in items:
        if not isinstance(s, dict) or not all(isinstance(s.get(k), str) for k in ("name", "script")) or type(s.get("length")) is not int:
            raise ValueError("Invalid scenario.")
        if not 1 <= s["length"] <= 600000 or not isinstance(s.get("checks"), list):
            raise ValueError("Use a length from 1 to 600000 ms.")
        for c in s["checks"]:
            if not isinstance(c, dict) or set(c) - set(CHECK) or any(type({**CHECK, **c}[k]) is not type(v) for k, v in CHECK.items()) or c.get("kind", VALUE) not in CHECKS:
                raise ValueError("Invalid check.")
    return items


def scenario_file(project_id):
    import mcu_store

    return mcu_store.root() / "scenarios" / (project_id + ".json")


def scenarios(project_id):
    try:
        return check_scenarios(json.loads(scenario_file(project_id).read_text(encoding="utf8")))
    except FileNotFoundError:
        return []


def keep_scenarios(project_id, items):
    import mcu_store

    path = scenario_file(project_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    mcu_store.write_atomic(path, json.dumps(check_scenarios(items), indent=1).encode("utf8"))
