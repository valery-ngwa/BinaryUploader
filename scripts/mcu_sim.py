"""Offline preview of buttons, variables and rules. It never touches a serial port.

Engine follows bench_logic.h step by step, with the same order and the same integer arithmetic.
test_mcu_logic.py feeds both the same input and compares every output.
"""

import random
import re
from dataclasses import dataclass

import mcu_expr
import mcu_inputs
import mcu_link
import mcu_logic as logic
import mcu_measure
import mcu_project
import mcu_pwm
from mcu_timing import WRAP, elapsed

OPS = {
    "==": lambda a, b: a == b,
    "!=": lambda a, b: a != b,
    ">": lambda a, b: a > b,
    ">=": lambda a, b: a >= b,
    "<": lambda a, b: a < b,
    "<=": lambda a, b: a <= b,
}


def divide(a, b):
    """C integer division, which truncates towards zero."""
    return abs(a) // b * (1 if a >= 0 else -1)


class Button:
    def __init__(self, engine, i, b, events):
        self.engine, self.i = engine, i
        self.mode = logic.BEHAVIOURS.index(b["mode"])
        self.events = set(events)
        self.most = max([logic.CLICKS.get(e, 0) for e in events] or [0])
        self.debounce, self.window = b["debounce"], b["window"]
        self.hold = b["long"] if {"Long", "Repeat"} & self.events else 0
        self.very = b["very"] if "Very long" in self.events else 0
        self.repeat = b["repeat"] if "Repeat" in self.events else 0
        self.ready = self.raw = self.stable = self.armed = self.clicks = self.held = self.on = 0
        self.edge = self.pressed = self.released = self.repeated = 0

    def emit(self, event, state, ms=0):
        if event in self.events:
            self.engine.emit(self.i, event, state, ms)

    def finish(self):
        event = logic.GESTURES[1 + self.clicks]
        self.clicks = 0
        self.emit(event, self.on)

    def poll(self, raw):
        now = self.engine.clock
        if not self.ready:
            self.ready, self.raw, self.stable, self.edge, self.armed = 1, raw, raw, now, int(not raw)
            self.on = 0 if self.mode == 1 else raw
            return
        if raw != self.raw:
            self.raw, self.edge = raw, now
        if self.clicks and not self.stable and elapsed(now, self.released) >= self.window:
            self.finish()
        held = elapsed(now, self.pressed)
        if self.mode == 0 and self.stable and self.armed:
            if self.hold and not self.held and held >= self.hold:
                self.held, self.clicks = 1, 0
                self.repeated = (self.pressed + self.hold) % WRAP
                if not self.very:
                    self.emit("Long", 1, held)
            if self.very and self.held < 2 and held >= self.very:
                self.held, self.clicks = 2, 0
                self.emit("Very long", 1, held)
        if raw != self.stable and elapsed(now, self.edge) >= self.debounce:
            self.accept(raw, now, held)
        if self.mode == 0 and self.repeat and self.stable and self.armed and self.held:
            late = elapsed(now, self.repeated)
            if late >= self.repeat:
                self.repeated = (self.repeated + late // self.repeat * self.repeat) % WRAP
                self.emit("Repeat", 1, elapsed(now, self.pressed))

    def accept(self, raw, now, held):
        self.stable = raw
        if self.mode == 2:
            self.on = raw
            self.engine.emit(self.i, "On" if raw else "Off", raw, 0)
        elif raw:
            self.pressed, self.held, self.armed = now, 0, 1
            if self.mode == 1:
                self.on = int(not self.on)
                self.engine.emit(self.i, "On" if self.on else "Off", self.on, 0)
            else:
                self.on = 1
                self.emit("Press", 1)
        elif self.mode == 0:
            self.on = 0
            if self.armed:
                self.emit("Release", 0, held)
                if self.held == 1 and self.very:
                    self.emit("Long", 0, held)
                if not self.held and self.most:
                    self.released = now
                    self.clicks += 1
                    if self.clicks >= self.most:
                        self.finish()
            self.armed = 1


class Touch:
    def __init__(self, c):
        self.press, self.release = c["press"], c["release"]
        self.rising = c["direction"] == "Rising"
        self.sum = self.count = self.on = 0
        self.felt = 2

    def feel(self, raw):
        if self.count < 8:
            self.sum += raw
            self.count += 1
            if self.count == 8:
                self.sum *= 2
            return 2
        base = divide(self.sum, 16)
        strength = raw - base if self.rising else base - raw
        if self.on:
            if strength <= self.release:
                self.on = 0
        elif strength >= self.press:
            self.on = 1
        if not self.on and strength <= self.release:
            if strength < -self.press:
                self.sum = raw * 16
            else:
                self.sum += raw - base
        return self.on


class Variable:
    def __init__(self, v):
        self.low, self.high = logic.bounds(v)
        self.value, self.known, self.age, self.at = v["initial"], int(v["known"]), v["age"], 0


class Output:
    def __init__(self, on):
        self.on, self.owner = on, 0


class Dimmer:
    def __init__(self, count):
        self.value, self.start, self.to, self.since, self.ms, self.owner = count, 0, 0, 0, 0, 0


class Sequence:
    def __init__(self):
        self.running = self.loops = self.at = self.wait = self.owner = 0
        self.branch, self.step = "", 0
        self.queued = self.pulse = self.ramp = None
        self.resting = self.asking = False
        self.begun = self.asked = 0


class Engine:
    """levels maps pins to 0 or 1, readings maps pins to ADC or touch values (None when unavailable)."""

    def __init__(self, d, start=0, stored=None):
        self.d = d
        self.stored = dict(stored or {})  # Values of stored variables, by ID. They survive a restart.
        self.writes = 0
        self.dirty = False
        self.changed = self.waiting = 0
        self.rest = self.asleep = None
        self.line = ""
        self.stays = {}
        self.clock = start % WRAP
        self.inputs = logic.buttons(d)
        self.rules = logic.rules(d)
        leaders = logic.leaders(self.rules)
        self.leader = {r["id"]: self.rules[n]["id"] for r, n in zip(self.rules, leaders)}
        self.first = [r for r in self.rules if self.leader[r["id"]] == r["id"]]
        self.levels = {
            p: int(b["active"] == "LOW") for p, c, b in self.inputs if c["mode"] == "Input"
        }
        self.readings = {}
        self.log = []  # (clock, kind, ...) tuples
        self.trace = []  # The same as readable lines
        self.buttons = [
            Button(self, i, b, logic.subscribed(d, c, b)) for i, (_, c, b) in enumerate(self.inputs)
        ]
        self.touches = {
            i: Touch(logic.full(c.get("touch", {}), logic.TOUCH))
            for i, (_, c, _) in enumerate(self.inputs)
            if c["mode"] == "Touch"
        }
        self.variables = {v["id"]: Variable(v) for v in logic.variables(d)}
        self.analog = {d["pins"][p]["id"]: p for p in logic.analog(d)}
        self.sampled = {}
        digital, dimmed = logic.outputs(d)
        pins = d["pins"]
        self.outputs = {
            pins[p]["id"]: Output(int(pins[p]["initial"] == pins[p]["active"])) for p in digital
        }
        self.plans = {pins[p]["id"]: mcu_pwm.plan(d, p) for p in dimmed}
        self.dimmers = {key: Dimmer(plan.count) for key, plan in self.plans.items()}
        self.button = {c["id"]: b for (_, c, _), b in zip(self.inputs, self.buttons)}
        self.sequences = {r["id"]: Sequence() for r in self.rules}
        self.crossing = {r["id"]: [0, 0] for r in self.rules}
        self.timers = {}
        self.watched = {
            r["trigger"]["source"]
            for r in self.rules
            if r["trigger"]["type"] == "State" and r["trigger"]["event"] != "After"
        }
        self.entered = {}
        self.keep = [v["id"] for v in logic.variables(d) if v["keep"]]
        self.called = set()
        self.ports = [mcu_link.Port(self, d, k) for k in mcu_link.links(d)]
        self.frames = {r["trigger"]["source"]: r["id"] for r in self.first if r["trigger"]["type"] == "Frame"}
        self.changes = {(r["trigger"]["source"], r["trigger"]["up"]): r["id"] for r in self.first if r["trigger"]["type"] == "Connection"}
        items = logic.variables(d)
        self.calculated = [(items[i]["id"], items[i].get("calc")) for i in logic.calculated(d)]
        self.meters = {v["id"]: mcu_measure.Meter(v["measure"]) for v in items if v.get("measure") is not None}
        self.metered = {}
        self.held = set()  # Variables that a scenario holds for a time.
        self.keys = set()  # Pressed keypad keys as (variable ID, key number).
        self.controls = mcu_inputs.Controls(self, d)
        self.queue = []
        self.started = self.lost = False
        self.sample_at = 0

    # ---- log

    def record(self, *entry, text=""):
        self.log.append((self.clock, *entry))
        if text:
            self.trace.append((self.clock, text))

    def emit(self, source, event, state, ms):
        if len(self.queue) >= logic.capacity(self.d):
            self.lost = True
            return
        self.queue.append((source, event, state, ms))

    # ---- values

    def set(self, value_id, value, force=False):
        v = self.variables[value_id]
        changed = not v.known or v.value != value
        if not v.low <= value <= v.high:
            return False
        if value_id in self.held and not force:
            return True  # The scenario holds this value. Everything else is ignored until it ends.
        watched = value_id in self.watched
        if changed and v.known and watched:
            self.emit("leave", value_id, v.value, 0)
        v.value, v.at, v.known = value, self.clock, 1
        if changed:
            self.emit(value_id, "", 0, 0)
            self.entered[value_id] = self.clock
            if watched:
                self.emit("enter", value_id, value, 0)
            if value_id in self.keep:
                self.changed = self.clock
            text = f"{logic.label(self.d, value_id)} = {logic.value_text(self.d, value_id, value)}"
            self.record("set", value_id, value, text=text)
        return True

    def invalidate(self, value_id):
        if value_id in self.held:
            return
        self.variables[value_id].known = 0

    def measure(self, key):
        meter = self.meters[key]
        late, every = elapsed(self.clock, self.metered[key]), meter.m["every"]
        if late < every:
            return
        self.metered[key] = (self.metered[key] + late // every * every) % WRAP
        known, x = self.read(meter.m["source"])
        before = meter.quality
        keep, value = meter.feed(x if known else None)
        if value is not None and not self.set(key, value):
            meter.quality = 4
        if meter.quality and not keep:
            self.invalidate(key)
        if meter.quality != before:
            text = f"{logic.label(self.d, key)}: {mcu_measure.QUALITY[meter.quality]}"
            self.record("quality", key, meter.quality, text=text)

    def read(self, source):
        """Return (known, value)."""
        if source in self.variables:
            v = self.variables[source]
            return v.known, v.value
        value = self.sampled.get(source)
        return value is not None, value or 0

    def test(self, c):
        """1 true, 0 false, 2 unknown."""
        if c is None:
            return 1
        if "all" in c:
            results = [self.test(x) for x in c["all"]]
            return 0 if 0 in results else 2 if 2 in results else 1
        if "any" in c:
            results = [self.test(x) for x in c["any"]]
            return 1 if 1 in results else 2 if 2 in results else 0
        if "not" in c:
            return (1, 0, 2)[self.test(c["not"])]
        left, right = c["left"], c["right"]
        if c["op"] == "is":
            if left in self.button:
                return int(self.button[left].on == right) if self.button[left].ready else 2
            if left in self.outputs:
                return int(self.outputs[left].on == right)
            running = self.sequences[left].running if left in self.sequences else 0
            return int(running == right)
        known, value = self.read(left)
        return int(OPS[c["op"]](value, right)) if known else 2

    # ---- protocols

    def arrived(self, message):
        if message in self.frames:
            self.emit("rule", self.frames[message], 0, 0)

    def linked(self, link, up):
        self.record("connection", link, up, text=f"{logic.label(self.d, link)} " + ("connected" if up else "lost its connection"))
        if (link, up) in self.changes:
            self.emit("rule", self.changes[link, up], 0, 0)

    def transmit(self, link, data, message=None):
        if message is not None:
            shown = data.decode() if link["kind"] in mcu_link.TEXT else data.hex(" ").upper()
            self.record("tx", link["id"], data, text=f"{link['name']} sends {message['name']} {shown}".rstrip())
            return
        self.record("tx", link["id"], data, text=f"{link['name']} sends {data.hex(' ').upper()}")

    # ---- messages, storage and sleep

    def receive(self, text):
        """Take received characters like bench_receive."""
        for c in text:
            if c in "\r\n":
                if 0 < len(self.line) <= 47:
                    self.message(self.line)
                self.line = ""
            elif len(self.line) <= 47:
                self.line += c

    def message(self, line):
        for r in self.first:
            t = r["trigger"]
            if t["type"] != "Message":
                continue
            if t["store"]:
                found = re.fullmatch(re.escape(t["text"]) + " (-?[0-9]{1,9})", line)
                if found and self.set(t["store"], int(found[1])):
                    self.emit("rule", r["id"], 0, 0)
            elif line == t["text"]:
                self.emit("rule", r["id"], 0, 0)

    def unsaved(self):
        return any(self.variables[k].known and self.stored.get(k) != self.variables[k].value for k in self.keep)

    def commit(self):
        self.dirty = False
        if self.unsaved():
            self.stored.update({k: self.variables[k].value for k in self.keep if self.variables[k].known})
            self.writes += 1
            self.waiting = self.clock
            self.record("saved", text="Stored variables saved")

    def store(self):
        if not self.unsaved():
            self.dirty = False
            return
        if not self.dirty:
            self.dirty, self.waiting = True, self.clock
        quiet = elapsed(self.clock, self.changed) >= logic.SAVE_QUIET
        if quiet or elapsed(self.clock, self.waiting) >= logic.SAVE_LATEST:
            self.commit()

    def restful(self):
        """Go to sleep when a rule asked for it and nothing is in progress."""
        step, _, since = self.rest
        busy = bool(self.queue) or any(s.pulse for s in self.sequences.values())
        busy = busy or any(x.ms for x in self.dimmers.values())
        busy = busy or any(
            not b.ready or b.raw != b.stable or b.clicks or (b.mode == 0 and b.stable) for b in self.buttons
        )
        if busy:
            if elapsed(self.clock, since) >= logic.SLEEP_PATIENCE:
                self.rest = None
                self.record("blocked", text="Sleep given up, something was still in progress")
            return
        self.commit()
        self.record("sleep", text=f"{step['mode']} sleep")
        self.asleep = self.clock, dict(self.levels)

    def wake(self, now):
        """False while the chip still sleeps."""
        step = self.rest[0]
        since, levels = self.asleep
        if step["mode"] == "Light":
            moved = any(self.levels[p] != levels[p] for p, c, _ in self.inputs if c["mode"] == "Input")
        else:
            moved = any(c["id"] == step["pin"] and self.levels[p] == (b["active"] == "HIGH") for p, c, b in self.inputs if c["mode"] == "Input")
        if not moved and not (step["ms"] and elapsed(now, since) >= step["ms"]):
            return False
        if step["mode"] == "Deep":
            log, trace, levels, readings, held = self.log, self.trace, self.levels, self.readings, self.held
            self.__init__(self.d, now, self.stored)
            self.log, self.trace, self.levels, self.readings, self.held = log, trace, levels, readings, held
            self.trace.append((self.clock, "Restart after deep sleep"))
            return True
        self.clock, self.rest, self.asleep = now, None, None
        for i, b in enumerate(self.buttons):
            if i not in self.touches:
                b.ready = 0
        self.record("wake", int(moved), text="Awake, " + ("an input changed" if moved else "time is over"))
        return True

    # ---- outputs

    def put(self, key, value):
        o = self.outputs[key]
        o.on = int(not o.on) if value == "Toggle" else int(value == "On")
        o.owner = (o.owner + 1) % 65536
        self.record("out", key, o.on, text=f"{logic.label(self.d, key)} {'on' if o.on else 'off'}")

    def dim(self, key, to, ms, shown=None):
        x = self.dimmers[key]
        x.start, x.to, x.since, x.ms = x.value, to, self.clock, ms
        x.owner = (x.owner + 1) % 65536
        self.record("aim", key, to)
        share = shown or f"{100*to/self.plans[key].full:.1f} %"
        note = f" over {logic.duration(ms)}" if ms else ""
        self.trace.append((self.clock, f"{logic.label(self.d, key)} to {share}{note}"))
        if not ms:
            x.value = to
            self.record("pwm", key, to)

    def ramp(self, key):
        x = self.dimmers[key]
        if not x.ms:
            return
        passed = elapsed(self.clock, x.since)
        value = x.to
        if passed >= x.ms:
            x.ms = 0
        else:
            value = x.start + divide((x.to - x.start) * passed, x.ms)
        if value != x.value:
            x.value = value
            self.record("pwm", key, value)

    # ---- sequences

    def release(self, s):
        if s.pulse and self.outputs[s.pulse].owner == s.owner:
            self.put(s.pulse, "Off")
        if s.ramp and self.dimmers[s.ramp].owner == s.owner:
            self.dimmers[s.ramp].ms = 0
        s.pulse = s.ramp = None

    def cancel(self, key):
        s = self.sequences.get(key)
        if s is None:
            return
        if s.running:
            self.release(s)
            self.trace.append((self.clock, f"Rule {logic.label(self.d, key)} cancelled"))
        if self.rest and self.rest[1] == key:
            self.rest = None
        s.running, s.queued = 0, None

    def start(self, r, branch):
        s = self.sequences[r["id"]]
        if not r[branch]:
            return
        if s.running:
            if r["policy"] == "Ignore":
                self.trace.append((self.clock, f"Rule {r['name']} is already running, ignored"))
                return
            if r["policy"] == "Queue":
                s.queued = branch
                return
            self.cancel(r["id"])
        s.branch, s.step, s.loops, s.running, s.resting = branch, 0, 0, 1, False
        s.begun, s.asking = self.clock, False
        self.record("run", r["id"], branch, text=f"Rule {r['name']} runs {branch}")
        self.run(r)

    def run(self, r):
        s = self.sequences[r["id"]]
        self.steps(r, s)
        if not s.running and s.queued:
            s.branch, s.queued, s.step, s.loops, s.running, s.resting = s.queued, None, 0, 0, 1, False
            s.begun, s.asking = self.clock, False
            self.steps(r, s)

    def pause(self, s, ms):
        s.at, s.wait = self.clock, ms
        s.step += 1

    def steps(self, r, s):
        self.release(s)
        while s.running:
            items = r[s.branch]
            if s.step >= len(items):
                s.running = 0
                return
            step = items[s.step]
            do = step["do"]
            if do == "Output":
                self.put(step["target"], step["value"])
            elif do == "Pulse":
                self.put(step["target"], "On")
                s.pulse, s.owner = step["target"], self.outputs[step["target"]].owner
                return self.pause(s, step["ms"])
            elif do == "PWM":
                key = step["target"]
                shown = f"{step['value']} us" if step["unit"] == "us" else None
                self.dim(key, self.plans[key].counts(step["value"], step["unit"]), step["ms"], shown)
                if step["ms"]:
                    s.ramp, s.owner = key, self.dimmers[key].owner
                    return self.pause(s, step["ms"])
            elif do == "Wait":
                return self.pause(s, step["ms"])
            elif do == "Check":
                result = self.test(step["when"])
                if result == 2 and r["unavailable"] and s.branch != "unavailable":
                    self.trace.append((self.clock, f"Rule {r['name']} check is unavailable"))
                    s.branch, s.step, s.loops = "unavailable", 0, 0
                    continue
                if result != 1:
                    self.trace.append((self.clock, f"Rule {r['name']} stops at its check"))
                    s.running = 0
                    return
            elif do == "Variable":
                self.change(step)
            elif do == "Callback":
                self.record("action", step["id"], text=f"Callback {step['name']}")
            elif do == "Cancel":
                self.cancel(step["target"])
                if step["target"] == r["id"]:
                    return
            elif do == "Call":
                target = step["target"]
                if not s.asking:
                    for key, value in step["give"]:
                        known, number = self.read(value) if isinstance(value, str) else (1, value)
                        if not known or not self.set(key, number):
                            self.invalidate(key)
                    if len(self.queue) < logic.capacity(self.d):
                        self.called.add(target)
                    self.emit("rule", target, 0, 0)
                    if step["wait"]:
                        s.asking, s.asked = True, self.clock
                        s.at, s.wait = self.clock, 0
                        return
                elif target in self.called or self.sequences[target].running:
                    if step["ms"] and elapsed(self.clock, s.asked) >= step["ms"]:
                        self.cancel(target)
                        s.running = 0
                        self.record("late", target, text=f"Rule {logic.label(self.d, target)} took too long")
                        return
                    s.at, s.wait = self.clock, 0
                    return
                s.asking = False
            elif do == "Transmit":
                i, item = mcu_link.target(self.d, step["target"])
                self.ports[i].transmit(item)
            elif do == "Send":
                known, value = self.read(step["source"]) if step["source"] else (1, None)
                text = step["text"] + (" unknown" if not known else "" if value is None else f" {value}")
                self.record("send", text, text=f'Send "{text}"')
            elif do == "Save":
                self.commit()
            elif do == "Sleep":
                if not s.resting:
                    s.resting = True
                    if not self.rest:
                        self.rest = step, r["id"], self.clock
                if self.rest:
                    s.at, s.wait = self.clock, 0
                    return
                s.resting = False
            elif do == "Repeat":
                s.loops += 1
                if not step["count"] or s.loops < step["count"]:
                    s.step = 0
                    continue
            s.step += 1

    def change(self, step):
        key, value = step["target"], step["value"]
        v = self.variables[key]
        if step["op"] == "Set":
            self.set(key, value)
        elif v.known:
            self.set(key, max(v.low, min(v.high, v.value + value)))

    # ---- main loop

    def cross(self, r):
        t = r["trigger"]
        known, value = self.read(t["source"])
        state = self.crossing[r["id"]]
        if not known:
            state[0] = 0
            return
        compare = OPS[t["op"]]
        shift = t["hysteresis"] if t["op"][0] == ">" else -t["hysteresis"]
        active, rearm = compare(value, t["level"]), not compare(value + shift, t["level"])
        if not state[0]:
            state[0] = 3 if active and not t["first"] else 1
        if state[0] == 1 and active:
            state[:] = 2, self.clock
        if state[0] == 2:
            if not active:
                state[0] = 1
            elif elapsed(self.clock, state[1]) >= t["dwell"]:
                state[0] = 3
                self.emit("rule", r["id"], 0, 0)
        elif state[0] == 3 and rearm:
            state[0] = 1

    def matches(self, r, source, event, state):
        t = r["trigger"]
        if t["type"] == "Button":
            return isinstance(source, int) and self.inputs[source][1]["id"] == t["source"] and event == t["event"]
        if t["type"] == "Variable":
            return source == t["source"]
        if t["type"] == "State" and t["event"] != "After":
            return source == t["event"].lower() and event == t["source"] and state == t["value"]
        found = source == "rule" and event == self.leader[r["id"]]
        return found and (t["type"] != "State" or self.stayed(t))

    def stayed(self, t):
        v = self.variables[t["source"]]
        return bool(
            v.known and v.value == t["value"] and elapsed(self.clock, self.entered[t["source"]]) >= t["ms"]
        )

    def dispatch(self, item):
        source, event, state, ms = item
        if source == "rule":
            self.called.discard(event)
        # Every rule is evaluated on the same values before any of them acts.
        go = [
            (r, ("else", "then", "unavailable")[self.test(r["when"])])
            for r in self.rules
            if self.matches(r, source, event, state)
        ]
        if isinstance(source, int):
            pin, c, _ = self.inputs[source]
            self.record("event", c["id"], event, state, ms, text=f"{c['label'] or pin}: {event.lower()}")
        for r, branch in go:
            self.start(r, branch)

    def poll(self, now=None):
        if self.asleep:
            self.wake(self.clock if now is None else now % WRAP)
            return
        if now is not None:
            self.clock = now % WRAP
        if not self.started:
            self.timers = {r["id"]: self.clock for r in self.first if r["trigger"]["type"] == "Timer"}
            for v in self.variables.values():
                v.at = self.clock
            for key in self.keep:
                v = self.variables[key]
                if key in self.stored and v.low <= self.stored[key] <= v.high:
                    v.value, v.known = self.stored[key], 1
            for key, v in self.variables.items():
                self.entered[key] = self.clock
                if key in self.watched and v.known:
                    self.emit("enter", key, v.value, 0)
            self.sample_at = (self.clock - logic.SAMPLE_MS) % WRAP
            self.metered = {k: (self.clock - x.m["every"]) % WRAP for k, x in self.meters.items()}
            for r in self.first:
                if r["trigger"]["type"] == "Start":
                    self.emit("rule", r["id"], 0, 0)
            self.started = True
        for v in self.variables.values():
            if v.known and v.age and elapsed(self.clock, v.at) > v.age and v not in [self.variables[x] for x in self.held]:
                v.known = 0
        if elapsed(self.clock, self.sample_at) >= logic.SAMPLE_MS:
            self.sample_at = self.clock
            for key, p in self.analog.items():
                self.sampled[key] = self.readings.get(p)
            for i, touch in self.touches.items():
                touch.felt = touch.feel(self.readings.get(self.inputs[i][0], 0))
        for port in self.ports:
            if mcu_link.states(port.k):
                port.change()
        for port in self.ports:
            port.poll()
        self.controls.poll()
        for key, calc in self.calculated:
            if key in self.meters:
                self.measure(key)
                continue
            value = mcu_expr.value(calc, lambda i: (lambda known, x: x if known else None)(*self.read(i)))
            if value is None or not self.set(key, value):
                self.invalidate(key)
        for i, (p, c, b) in enumerate(self.inputs):
            if i in self.touches:
                if self.touches[i].felt != 2:
                    self.buttons[i].poll(self.touches[i].felt)
            else:
                self.buttons[i].poll(int(self.levels[p] == (b["active"] == "HIGH")))
        for r in self.first:
            if r["trigger"]["type"] == "Threshold":
                self.cross(r)
        for r in self.first:
            if r["trigger"]["type"] == "State" and r["trigger"]["event"] == "After":
                stayed = self.stayed(r["trigger"])
                if stayed and not self.stays.get(r["id"]):
                    self.emit("rule", r["id"], 0, 0)
                self.stays[r["id"]] = stayed
        for r in self.first:
            if r["trigger"]["type"] == "Timer":
                late, ms = elapsed(self.clock, self.timers[r["id"]]), r["trigger"]["ms"]
                if late >= ms:
                    self.timers[r["id"]] = (self.timers[r["id"]] + late // ms * ms) % WRAP
                    self.emit("rule", r["id"], 0, 0)
        for key in self.dimmers:
            self.ramp(key)
        for r in self.rules:
            s = self.sequences[r["id"]]
            if s.running and elapsed(self.clock, s.at) >= s.wait:
                self.run(r)
        for r in self.rules:
            s = self.sequences[r["id"]]
            if r["limit"] and s.running and elapsed(self.clock, s.begun) >= r["limit"]:
                self.cancel(r["id"])
                self.record("late", r["id"], text=f"Rule {r['name']} took too long")
        for _ in range(len(self.queue)):
            self.dispatch(self.queue.pop(0))
        if self.lost:
            self.lost = False
            self.record("overflow", text="Event queue full, events were lost")
        if self.keep:
            self.store()
        if self.rest:
            self.restful()


# ---- scripted preview ------------------------------------------------------------------------------

HELP = (
    "One line per change: time in ms, name, value. Buttons take press or release, ADC and touch inputs a "
    "number, variables a value or unknown, protocols received bytes such as AA 55 01, or for CAN and networks a "
    "message and its content. up and down connect and unplug a protocol. message is received text. An input or variable also takes "
    "'hold 90 for 2000' to stay at 90 for 2000 ms. An ADC input takes 'noise 5' for random changes up to 5, and unknown for a missing sensor. "
    "A knob takes turn 3 or turn -3, a keypad press 5 and release 5, a slider touch 50 (percent) and touch none. "
    "Example:\n0 LAMP_BUTTON press\n120 LAMP_BUTTON release\n500 temperature 41"
)


def parse(d, text):
    """Read a script into (time, target ID, value) tuples. Raises ValueError with the line number."""
    names = {}
    for p, c, _ in logic.buttons(d):
        names[p.lower()] = names[(c["label"] or p).lower()] = c["id"]
    for p in logic.analog(d):
        c = d["pins"][p]
        names[p.lower()] = names[(c["label"] or p).lower()] = c["id"]
    for v in logic.variables(d):
        if not logic.derived(v):
            names[v["name"].lower()] = v["id"]
    for k in mcu_link.links(d):
        names[k["name"].lower()] = k["id"]
    out = []
    for n, line in enumerate(text.splitlines(), 1):
        words = line.split("#")[0].split(None, 2)
        if not words:
            continue
        try:
            when = int(words[0])
            if words[1].lower() == "message" and "message" not in names:
                target, value = "message", words[2].strip()
            else:
                target, value = names[words[1].lower()], words[2].strip().lower()
        except (ValueError, IndexError, KeyError):
            raise ValueError(f"Line {n}: use a time in ms, a known name and a value.") from None
        if not 0 <= when <= 3600000:
            raise ValueError(f"Line {n}: use a time from 0 to 3600000 ms.")
        out.append((when, target, value if target == "message" else _value(d, target, value, n)))
    return sorted(out, key=lambda x: x[0])


@dataclass(frozen=True)
class Hold:
    value: object
    ms: int


@dataclass(frozen=True)
class Noise:
    size: int


@dataclass(frozen=True)
class Gesture:
    what: str
    number: int


def packet(k, text, where):
    """(code, data, kept) for a line such as "speed 12 00", "speed 5, 6" or "speed 5 kept"."""
    name, _, rest = text.strip().partition(" ")
    m = next((m for m in mcu_link.items(k) if not m["send"] and m["name"].lower() == name.lower()), None)
    try:
        code = m["code"] if m else int(name, 0)
        kept = rest.lower().endswith("kept") and k["kind"] == "MQTT"
        rest = rest[: -4 * kept or None].strip()
        return code, rest.encode("ascii") if k["kind"] in mcu_link.TEXT else bytes.fromhex(rest), kept
    except ValueError:
        example = "5, 6" if k["kind"] in mcu_link.TEXT else "0C 00"
        raise ValueError(f"{where}: use the name of a received message and its content, such as speed {example}.") from None


def _value(d, target, value, n):
    kind, key = mcu_project.ids(d)[target]
    if kind == "variable" and d["variables"][key].get("input") is not None:
        found = mcu_inputs.gesture(mcu_inputs.full(d["variables"][key]["input"]), value, f"Line {n}")
        if found:
            return Gesture(*found)
    if kind in ("signal", "variable") and value.startswith("hold "):
        what, _, time = value[5:].rpartition(" for ")
        if not re.fullmatch(r"[0-9]{1,7}", time) or not 1 <= int(time) <= 3600000 or what.startswith(("hold", "noise")):
            raise ValueError(f"Line {n}: use hold, a value, for and a time in ms, such as hold 90 for 2000.")
        kept = _value(d, target, what.strip(), n)
        if isinstance(kept, Gesture):
            raise ValueError(f"Line {n}: only a value can be held.")
        return Hold(kept, int(time))
    if kind == "signal" and value.startswith("noise "):
        if d["pins"][key]["mode"] == "Input" or not re.fullmatch(r"[0-9]{1,6}", value[6:]):
            raise ValueError(f"Line {n}: noise needs a whole number and an analog or touch input.")
        return Noise(int(value[6:]))
    if kind == "signal" and d["pins"][key]["mode"] == "Input":
        if value in ("press", "on", "1"):
            return 1
        if value in ("release", "off", "0"):
            return 0
        raise ValueError(f"Line {n}: use press or release.")
    if kind == "link":
        k = mcu_link.links(d)[key]
        if value in ("up", "down"):
            return value == "up"
        if mcu_link.packets(k):
            return packet(k, value, f"Line {n}")
        try:
            return bytes.fromhex(value)
        except ValueError:
            raise ValueError(f"Line {n}: use bytes such as AA 55 01.") from None
    if value == "unknown":
        return None
    if kind == "variable":
        v = logic.full(d["variables"][key], logic.VARIABLE)
        choices = [c.lower() for c in v.get("choices", [])]
        if v["type"] == "State" and value in choices:
            return choices.index(value)
        if v["type"] == "Yes / No" and value in ("yes", "no"):
            return int(value == "yes")
    try:
        return int(value)
    except ValueError:
        raise ValueError(f"Line {n}: {value} is not a whole number.") from None


def play(d, script, length):
    """Play a script one millisecond at a time. Yields the engine now and then, so a window can stay alive."""
    engine = Engine(d)
    ids = mcu_project.ids(d)
    active = {p: b["active"] == "HIGH" for p, _, b in logic.buttons(d)}
    waiting = list(script)
    ends, noise = {}, {}  # Held targets with their end, readings with their noise.
    base = {}  # What each input has without a hold and without noise.
    top = (1 << (d.get("adc_bits") or 12)) - 1

    def show(key):
        """Give an input to the engine as the script wants it now."""
        value = base.get(key)
        if d["pins"][key]["mode"] == "Input":
            engine.levels[key] = int(active[key] == bool(value))
            return
        if value is not None and key in noise:
            rng, size = noise[key]
            value = max(0, value + rng.randint(-size, size))
            value = min(value, top) if d["pins"][key]["mode"] == "ADC" else value
        engine.readings[key] = value

    def put(key, value):
        if key in player_pins:
            engine.levels[key] = value
        else:
            engine.readings[key] = value

    player_pins = {p for _, x, pins, limits, _ in engine.controls.items if not limits for p in pins}
    player = mcu_inputs.Player(engine, d, put)
    for target in dict.fromkeys(x for _, x, value in waiting if isinstance(value, Gesture) and value.what == "touch"):
        player.rest(target)
    for now in range(length + 1):
        if not engine.asleep:
            engine.clock = now
        for target in [x for x, (end, _) in ends.items() if end <= now]:
            _, before = ends.pop(target)
            engine.held.discard(target)
            if ids[target][0] == "signal":
                base[ids[target][1]] = before
                show(ids[target][1])
            engine.trace.append((now, f"{logic.label(d, target)} is no longer held"))
        while waiting and waiting[0][0] <= now:
            _, target, value = waiting.pop(0)
            if target == "message":
                engine.trace.append((now, f'Message "{value}"' + (" lost during sleep" if engine.asleep else "")))
                if not engine.asleep:
                    engine.receive(value + "\n")
                continue
            kind, key = ids[target]
            if kind == "link":
                port = engine.ports[key]
                if isinstance(value, bool):
                    port.up = value
                elif isinstance(value, tuple):
                    port.arriving.append(value)
                else:
                    port.waiting += value
                continue
            if isinstance(value, Gesture):
                player.play(target, value.what, value.number, now)
                continue
            if isinstance(value, Noise):
                noise[key] = random.Random(f"{key} {now} {value.size}"), value.size
                continue
            if isinstance(value, Hold):
                before = ends[target][1] if target in ends else base.get(key, 0 if d["pins"][key]["mode"] == "Input" else None) if kind == "signal" else None
                ends[target] = now + value.ms, before
                engine.trace.append((now, f"{logic.label(d, target)} is held for {logic.duration(value.ms)}"))
                engine.held.discard(target)
                value = value.value
            elif target in ends:
                if kind == "signal":
                    ends[target] = ends[target][0], value  # Takes effect after the hold.
                continue
            if kind == "variable":
                if value is None:
                    engine.invalidate(target)
                elif not engine.set(target, value):
                    engine.trace.append((now, f"{logic.label(d, target)}: {value} is out of range, ignored"))
                if target in ends:
                    engine.held.add(target)
            else:
                base[key] = value
                show(key)
        for key in noise:
            show(key)
        player.poll(now)
        engine.poll(now)
        if now % 500 == 499:
            yield engine
    yield engine


def run(d, script, length):
    for engine in play(d, script, length):
        pass
    return engine
