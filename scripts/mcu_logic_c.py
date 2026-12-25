"""Writes src/bench_logic.h, the event runtime for buttons, variables and rules, and its board functions.

The header is plain C99 that also compiles as C++. It reaches the hardware only through the bf_ functions
that attach() writes into the main file, so test_mcu_logic.py can run it on the PC. mcu_sim.py has the
same behaviour in Python. Change both together.
"""

import mcu_logic as logic
import mcu_project
import mcu_pwm
from mcu_devices import BOARDS

HEADER = "src/bench_logic.h"
UNUSED = "/* Not used by this configuration. */\n#pragma once\n"

EVENT_NAMES = [e.upper().replace(" ", "_") for e in logic.EVENTS] + ["OVERFLOW"]

CORE = r"""
typedef struct { uint32_t ms; uint8_t source, event, state; } bf_item;
static bf_item bf_queue[BF_QUEUE];
static uint8_t bf_head, bf_count, bf_lost, bf_started;
static uint32_t bf_clock;
static inline void bf_emit(uint8_t source, uint8_t event, uint8_t state, uint32_t ms) {
  bf_item *e;
  if (bf_count >= BF_QUEUE) { bf_lost = 1; return; }
  e = &bf_queue[(uint8_t)((bf_head + bf_count) % BF_QUEUE)];
  e->ms = ms; e->source = source; e->event = event; e->state = state;
  ++bf_count;
}
static inline uint8_t bf_and(uint8_t a, uint8_t b) { return !a || !b ? 0 : a == 1 && b == 1 ? 1 : 2; }
static inline uint8_t bf_or(uint8_t a, uint8_t b) { return a == 1 || b == 1 ? 1 : a == 2 || b == 2 ? 2 : 0; }
static inline uint8_t bf_not(uint8_t a) { return a == 2 ? 2 : !a; }
"""

BUTTON = r"""
typedef struct {
  uint32_t edge, pressed, released, repeated;
  uint8_t ready, raw, stable, armed, clicks, held, on;
} bf_button;
static bf_button bf_buttons[%d];
static void bf_clicks(bf_button *b, uint8_t i, uint16_t mask) {
  uint8_t event = (uint8_t)(BENCH_EVENT_SINGLE + b->clicks - 1);
  b->clicks = 0;
  if (mask & (1u << event)) bf_emit(i, event, b->on, 0);
}
/* mode 0 momentary, 1 toggle, 2 latching. A zero hold, very or repeat time turns that feature off. */
static void bf_button_poll(uint8_t i, uint8_t raw, uint8_t mode, uint16_t mask, uint8_t most, uint32_t debounce,
                           uint32_t window, uint32_t hold, uint32_t very, uint32_t repeat) {
  bf_button *b = &bf_buttons[i];
  uint32_t held;
  if (!b->ready) {
    b->ready = 1; b->raw = b->stable = raw; b->edge = bf_clock; b->armed = !raw;
    b->on = mode == 1 ? 0 : raw;
    return;
  }
  if (raw != b->raw) { b->raw = raw; b->edge = bf_clock; }
  if (b->clicks && !b->stable && bf_clock - b->released >= window) bf_clicks(b, i, mask);
  held = bf_clock - b->pressed;
  if (mode == 0 && b->stable && b->armed) {
    if (hold && !b->held && held >= hold) {
      b->held = 1; b->clicks = 0; b->repeated = b->pressed + hold;
      if (!very && (mask & (1u << BENCH_EVENT_LONG))) bf_emit(i, BENCH_EVENT_LONG, 1, held);
    }
    if (very && b->held < 2 && held >= very) {
      b->held = 2; b->clicks = 0;
      bf_emit(i, BENCH_EVENT_VERY_LONG, 1, held);
    }
  }
  if (raw != b->stable && bf_clock - b->edge >= debounce) {
    b->stable = raw;
    if (mode == 2) {
      b->on = raw;
      bf_emit(i, raw ? BENCH_EVENT_ON : BENCH_EVENT_OFF, raw, 0);
    } else if (raw) {
      b->pressed = bf_clock; b->held = 0; b->armed = 1;
      if (mode == 1) {
        b->on = !b->on;
        bf_emit(i, b->on ? BENCH_EVENT_ON : BENCH_EVENT_OFF, b->on, 0);
      } else {
        b->on = 1;
        if (mask & (1u << BENCH_EVENT_PRESS)) bf_emit(i, BENCH_EVENT_PRESS, 1, 0);
      }
    } else if (mode == 0) {
      b->on = 0;
      if (b->armed) {
        if (mask & (1u << BENCH_EVENT_RELEASE)) bf_emit(i, BENCH_EVENT_RELEASE, 0, held);
        if (b->held == 1 && very && (mask & (1u << BENCH_EVENT_LONG))) bf_emit(i, BENCH_EVENT_LONG, 0, held);
        if (!b->held && most) {
          b->released = bf_clock;
          if (++b->clicks >= most) bf_clicks(b, i, mask);
        }
      }
      b->armed = 1;
    }
  }
  if (mode == 0 && repeat && b->stable && b->armed && b->held && bf_clock - b->repeated >= repeat) {
    b->repeated += (bf_clock - b->repeated) / repeat * repeat;
    bf_emit(i, BENCH_EVENT_REPEAT, 1, bf_clock - b->pressed);
  }
}
"""

TOUCH = r"""
typedef struct { int32_t sum; uint8_t count, on; } bf_touch;
static bf_touch bf_touches[%d];
/* Returns 0 idle, 1 touched, 2 measuring the baseline. The baseline is kept in sixteenths. */
static uint8_t bf_feel(uint8_t i, int32_t raw, int32_t press, int32_t release, uint8_t rising) {
  bf_touch *t = &bf_touches[i];
  int32_t strength;
  if (t->count < 8) {
    t->sum += raw;
    if (++t->count == 8) t->sum *= 2;
    return 2;
  }
  strength = rising ? raw - t->sum / 16 : t->sum / 16 - raw;
  if (t->on) { if (strength <= release) t->on = 0; }
  else if (strength >= press) t->on = 1;
  if (!t->on && strength <= release) {
    if (strength < -press) t->sum = raw * 16; /* Covered during start-up and now released. */
    else t->sum += raw - t->sum / 16;
  }
  return t->on;
}
"""

VARIABLES = r"""
typedef struct { int32_t value; uint32_t at; uint8_t known; } bf_variable;
static uint8_t bf_set(uint8_t i, int32_t value) {
  bf_variable *v = &bf_variables[i];
  uint8_t changed = !v->known || v->value != value;
  if (value < bf_low[i] || value > bf_high[i]) return 0;
  v->value = value; v->at = bf_clock; v->known = 1;
  if (changed) bf_emit((uint8_t)(0x80 | i), 0, 0, 0);
  return 1;
}
static inline void bf_add(uint8_t i, int32_t change) {
  int32_t value = bf_variables[i].value + change;
  if (!bf_variables[i].known) return;
  bf_set(i, value < bf_low[i] ? bf_low[i] : value > bf_high[i] ? bf_high[i] : value);
}
"""

ANALOG = r"""
typedef struct { int32_t value; uint8_t known; } bf_reading;
static bf_reading bf_readings[%d];
"""

CROSS = r"""
typedef struct { uint32_t since; uint8_t state; } bf_threshold;
static bf_threshold bf_thresholds[%d];
/* state 0 no valid reading yet, 1 waiting, 2 crossed but dwelling, 3 reported until it returns. */
static void bf_cross(uint8_t k, uint8_t rule, uint8_t known, uint8_t active, uint8_t rearm, uint32_t dwell,
                     uint8_t first) {
  bf_threshold *t = &bf_thresholds[k];
  if (!known) { t->state = 0; return; }
  if (!t->state) t->state = active && !first ? 3 : 1;
  if (t->state == 1 && active) { t->state = 2; t->since = bf_clock; }
  if (t->state == 2) {
    if (!active) t->state = 1;
    else if (bf_clock - t->since >= dwell) { t->state = 3; bf_emit(0xff, rule, 0, 0); }
  } else if (t->state == 3 && rearm) t->state = 1;
}
"""

OUTPUT = r"""
typedef struct { uint16_t owner; uint8_t on; } bf_output;
static void bf_put(uint8_t o, uint8_t value) {
  bf_output *x = &bf_outputs[o];
  x->on = value == 2 ? !x->on : value;
  ++x->owner;
  bf_write(o, x->on);
}
"""

DIM = r"""
typedef struct { int32_t value, from, to; uint32_t since; uint16_t ms, owner; } bf_dimmer;
static void bf_dim(uint8_t o, int32_t to, uint16_t ms) {
  bf_dimmer *x = &bf_dimmers[o];
  x->from = x->value; x->to = to; x->since = bf_clock; x->ms = ms;
  ++x->owner;
  if (!ms) { x->value = to; bf_drive(o, to); }
}
static void bf_ramp(uint8_t o) {
  bf_dimmer *x = &bf_dimmers[o];
  uint32_t elapsed = bf_clock - x->since;
  int32_t value = x->to;
  if (!x->ms) return;
  if (elapsed >= x->ms) x->ms = 0;
  else if (x->to >= x->from) value = x->from + (int32_t)((uint32_t)(x->to - x->from) * elapsed / x->ms);
  else value = x->from - (int32_t)((uint32_t)(x->from - x->to) * elapsed / x->ms);
  if (value != x->value) { x->value = value; bf_drive(o, value); }
}
"""

SEQUENCE = r"""
typedef struct { uint32_t at, wait; uint16_t loops, owner; uint8_t step, running, queued, pulse, ramp; } bf_sequence;
static bf_sequence bf_sequences[BF_RULES];
static void bf_steps(uint8_t i);
static inline void bf_wait(bf_sequence *s, uint32_t ms, uint8_t step) {
  s->at = bf_clock; s->wait = ms; s->step = step;
}
/* Ends a pulse or ramp. An output that another command took over in the meantime is left alone. */
static void bf_release(bf_sequence *s) {
#ifdef BF_OUTPUTS
  if (s->pulse && bf_outputs[s->pulse - 1].owner == s->owner) bf_put((uint8_t)(s->pulse - 1), 0);
#endif
#ifdef BF_DIMMERS
  if (s->ramp && bf_dimmers[s->ramp - 1].owner == s->owner) bf_dimmers[s->ramp - 1].ms = 0;
#endif
  s->pulse = s->ramp = 0;
}
static void bf_cancel(uint8_t i) {
  bf_sequence *s = &bf_sequences[i];
  if (s->running) bf_release(s);
  s->running = s->queued = 0;
}
static void bf_run(uint8_t i) {
  bf_sequence *s = &bf_sequences[i];
  bf_steps(i);
  if (!s->running && s->queued) {
    s->step = s->queued; s->queued = 0; s->loops = 0; s->running = 1;
    bf_steps(i);
  }
}
static void bf_start(uint8_t i, uint8_t branch) {
  bf_sequence *s = &bf_sequences[i];
  uint8_t step = bf_entry[i][branch - 1];
  if (!step) return;
  if (s->running) {
    if (!bf_policy[i]) return;
    if (bf_policy[i] == 2) { s->queued = step; return; }
    bf_cancel(i);
  }
  s->step = step; s->loops = 0; s->running = 1;
  bf_run(i);
}
static inline uint8_t bf_branch(uint8_t condition) { return condition == 1 ? 1 : condition ? 3 : 2; }
"""


def number(value):
    return f"0x{value[4:12]}UL"


def constant(value):
    return f"BENCH_{value[:3].upper()}_{value[4:12]}"


class Writer:
    def __init__(self, d):
        self.d = d
        self.ids = mcu_project.ids(d)
        self.buttons = logic.buttons(d)
        self.variables = logic.variables(d)
        self.rules = logic.rules(d)
        self.analog = logic.analog(d)
        self.digital, self.dimmed = logic.outputs(d)
        self.input = {c["id"]: i for i, (_, c, _) in enumerate(self.buttons)}
        self.variable = {v["id"]: i for i, v in enumerate(self.variables)}
        self.leader = logic.leaders(self.rules)
        self.first = [(i, r) for i, r in enumerate(self.rules) if self.leader[i] == i]
        self.rule = {r["id"]: i for i, r in enumerate(self.rules)}
        pin_id = lambda p: d["pins"][p]["id"]
        self.reading = {pin_id(p): i for i, p in enumerate(self.analog)}
        self.output = {pin_id(p): i for i, p in enumerate(self.digital)}
        self.dimmer = {pin_id(p): i for i, p in enumerate(self.dimmed)}

    # ---- expressions

    def condition(self, c):
        if c is None:
            return "1"
        for key in ("all", "any"):
            if key in c:
                text = self.condition(c[key][0])
                for item in c[key][1:]:
                    text = f"bf_{'and' if key == 'all' else 'or'}({text}, {self.condition(item)})"
                return text
        if "not" in c:
            return f"bf_not({self.condition(c['not'])})"
        left, right = c["left"], c["right"]
        if c["op"] == "is":
            if left in self.input:
                i = self.input[left]
                return f"(!bf_buttons[{i}].ready ? 2 : bf_buttons[{i}].on == {right})"
            if left in self.output:
                return f"(bf_outputs[{self.output[left]}].on == {right})"
            if left in self.rule:
                return f"(bf_sequences[{self.rule[left]}].running == {right})"
            return str(int(not right))  # A disabled rule is never running.
        known, value = self.value(left)
        return f"(!{known} ? 2 : {value} {c['op']} {right}L)"

    def value(self, source):
        if source in self.variable:
            name = f"bf_variables[{self.variable[source]}]"
        else:
            name = f"bf_readings[{self.reading[source]}]"
        return name + ".known", name + ".value"

    # ---- parts

    def constants(self):
        lines = []
        for _, c, _ in self.buttons:
            lines.append((c["id"], "PIN", c["label"] or self.ids[c["id"]][1]))
        for v in self.variables:
            lines.append((v["id"], "VAR", v["name"]))
        seen = set()
        for r in self.rules:
            for _, _, s in logic.steps(r):
                if s["do"] == "Callback" and s["id"] not in seen:
                    seen.add(s["id"])
                    lines.append((s["id"], "DO", s["name"]))
        for value, kind, name in lines:
            yield f"#define {constant(value)} {number(value)}"
            yield f"#define BENCH_{kind}_{name.upper()} {constant(value)}"

    def declarations(self):
        yield f"#define BF_QUEUE {logic.capacity(self.d)}"
        yield CORE
        if self.buttons:
            yield BUTTON % len(self.buttons)
        touches = [c for _, c, _ in self.buttons if c["mode"] == "Touch"]
        if touches:
            yield TOUCH % len(touches)
        if self.variables:
            low, high = zip(*map(logic.bounds, self.variables))
            count = len(self.variables)
            head, tail = VARIABLES.split("static uint8_t bf_set", 1)
            yield head
            values = ", ".join(
                f"{{{v['initial']}L, 0, {int(v['known'])}}}" for v in self.variables
            )
            yield f"static bf_variable bf_variables[{count}] = {{{values}}};"
            for name, items in (("low", low), ("high", high)):
                yield f"static const int32_t bf_{name}[{count}] = {{{', '.join(f'{x}L' for x in items)}}};"
            yield "static uint8_t bf_set" + tail
            yield self.access()
        if self.analog:
            yield ANALOG % len(self.analog)
        crossing = [r for _, r in self.first if r["trigger"]["type"] == "Threshold"]
        if crossing:
            yield CROSS % len(crossing)
        if self.digital:
            head, tail = OUTPUT.split("static void bf_put", 1)
            yield f"#define BF_OUTPUTS {len(self.digital)}" + head
            on = [int(c["initial"] == c["active"]) for c in map(self.d["pins"].get, self.digital)]
            yield "static bf_output bf_outputs[BF_OUTPUTS] = {" + ", ".join(f"{{0, {x}}}" for x in on) + "};"
            yield "static void bf_put" + tail
        if self.dimmed:
            head, tail = DIM.split("static void bf_dim", 1)
            yield f"#define BF_DIMMERS {len(self.dimmed)}" + head
            counts = [mcu_pwm.plan(self.d, p).count for p in self.dimmed]
            values = ", ".join(f"{{{x}L, 0, 0, 0, 0, 0}}" for x in counts)
            yield f"static bf_dimmer bf_dimmers[BF_DIMMERS] = {{{values}}};"
            yield "static void bf_dim" + tail
        if self.rules:
            yield from self.sequences()

    def access(self):
        cases = {
            "bench_set(uint32_t id, int32_t value)": ("return bf_set({i}, value);", "0"),
            "bench_get(uint32_t id, int32_t *value)": (
                "*value = bf_variables[{i}].value; return bf_variables[{i}].known;",
                "0",
            ),
            "bench_invalidate(uint32_t id)": ("bf_variables[{i}].known = 0; return 1;", "0"),
        }
        out = [
            "/* For user.h. bench_set returns 0 when the value is out of range, bench_get when it is unknown.",
            "   Call them from the main loop only, not from an interrupt. */",
        ]
        for name, (body, other) in cases.items():
            out.append(f"static inline uint8_t {name} {{\n  switch (id) {{")
            for i, v in enumerate(self.variables):
                out.append(f"    case {constant(v['id'])}: " + body.replace("{i}", str(i)))
            out.append(f"    default: return {other};\n  }}\n}}")
        return "\n".join(out)

    def sequences(self):
        yield f"#define BF_RULES {len(self.rules)}"
        bodies, entries = zip(*(self.body(i, r) for i, r in enumerate(self.rules)))
        rows = ", ".join("{" + ", ".join(map(str, e)) + "}" for e in entries)
        yield f"static const uint8_t bf_entry[BF_RULES][3] = {{{rows}}};"
        policy = ", ".join(str(logic.POLICIES.index(r["policy"])) for r in self.rules)
        yield f"static const uint8_t bf_policy[BF_RULES] = {{{policy}}};"
        yield SEQUENCE
        yield from bodies
        yield "static void bf_steps(uint8_t i) {\n  switch (i) {"
        yield from (f"    case {i}: bf_rule_{i}(); break;" for i in range(len(self.rules)))
        yield "    default: break;\n  }\n}"

    def body(self, index, r):
        """C function of one rule and the first step number of each branch."""
        entries, blocks, n = [], [], 1
        for branch in logic.BRANCHES:
            entries.append(n if r[branch] else 0)
            n += sum(1 + logic.busy_steps([s]) for s in r[branch]) + bool(r[branch])
        for branch, entry in zip(logic.BRANCHES, entries):
            if not entry:
                continue
            n = entry
            lines = [f"      case {n}: /* {branch} */"]
            for i, s in enumerate(r[branch]):
                n += logic.busy_steps([s])
                source = f"/* {r['id'][4:12]} {branch} {i+1} */"
                lines += [f"        {x}" for x in self.step(index, s, n, entry, branch, entries[2])]
                lines[-1] += " " + source
            blocks.append("\n".join(lines) + "\n        s->running = 0; return;")
        text = (
            f"static void bf_rule_{index}(void) {{\n  bf_sequence *s = &bf_sequences[{index}];\n"
            "  for (;;) {\n    switch (s->step) {\n"
            + "\n".join(blocks)
            + "\n      default: s->running = 0; return;\n    }\n  }\n}"
        )
        return text, entries

    def step(self, index, s, n, entry, branch, fallback):
        do = s["do"]
        if do == "Output":
            return [f"bf_put({self.output[s['target']]}, {dict(On=1, Off=0, Toggle=2)[s['value']]});"]
        if do == "Pulse":
            o = self.output[s["target"]]
            return [
                f"bf_put({o}, 1); s->pulse = {o+1}; s->owner = bf_outputs[{o}].owner;",
                f"bf_wait(s, {s['ms']}UL, {n}); return;",
                f"case {n}: bf_release(s);",
            ]
        if do == "PWM":
            o = self.dimmer[s["target"]]
            count = mcu_pwm.plan(self.d, self.dimmed[o]).counts(s["value"], s["unit"])
            if not s["ms"]:
                return [f"bf_dim({o}, {count}L, 0);"]
            return [
                f"bf_dim({o}, {count}L, {s['ms']}u); s->ramp = {o+1}; s->owner = bf_dimmers[{o}].owner;",
                f"bf_wait(s, {s['ms']}UL, {n}); return;",
                f"case {n}: bf_release(s);",
            ]
        if do == "Wait":
            return [f"bf_wait(s, {s['ms']}UL, {n}); return;", f"case {n}:;"]
        if do == "Check":
            other = "s->running = 0; return;"
            if fallback and branch != "unavailable":
                other = f"s->step = {fallback}; s->loops = 0; continue;"
            return [
                f"{{ uint8_t ok = {self.condition(s['when'])};",
                f"  if (ok == 2) {{ {other} }}",
                "  if (!ok) { s->running = 0; return; } }",
            ]
        if do == "Variable":
            i = self.variable[s["target"]]
            return [f"bf_{s['op'].lower()}({i}, {s['value']}L);"]
        if do == "Callback":
            return [f"user_action({constant(s['id'])});"]
        if do == "Cancel":
            if s["target"] == self.rules[index]["id"]:
                return [f"bf_cancel({index}); return;"]
            return [f"bf_cancel({self.rule[s['target']]});"] if s["target"] in self.rule else [";"]
        again = f"s->step = {entry}; continue;"
        if not s["count"]:
            return [again]
        return [f"if (++s->loops < {s['count']}u) {{ {again} }}"]

    def poll(self):
        out = ["static void bench_poll(void) {", "  uint8_t n;", "  bf_clock = bf_now();"]
        timers = [(i, r) for i, r in self.first if r["trigger"]["type"] == "Timer"]
        starts = [i for i, r in self.first if r["trigger"]["type"] == "Start"]
        touches = [i for i, (_, c, _) in enumerate(self.buttons) if c["mode"] == "Touch"]
        sampled = bool(self.analog or touches)
        if timers:
            out.insert(0, f"static uint32_t bf_timers[{len(timers)}];")
        if sampled:
            out.insert(0, "static uint32_t bf_sampled;")
        if touches:
            out.insert(0, f"static uint8_t bf_felt[{len(touches)}];")
        out.append("  if (!bf_started) {")
        if timers:
            out.append(f"    for (n = 0; n < {len(timers)}; ++n) bf_timers[n] = bf_clock;")
        for i, v in enumerate(self.variables):
            out.append(f"    bf_variables[{i}].at = bf_clock;")
        if sampled:
            out.append(f"    bf_sampled = bf_clock - {logic.SAMPLE_MS};")
        out += [f"    bf_emit(0xff, {i}, 0, 0);" for i in starts]
        out += ["    bf_started = 1;", "  }"]
        for i, v in enumerate(self.variables):
            if v["age"]:
                out.append(
                    f"  if (bf_variables[{i}].known && bf_clock - bf_variables[{i}].at > {v['age']}UL) "
                    f"bf_variables[{i}].known = 0;"
                )
        if sampled:
            out.append(f"  if (bf_clock - bf_sampled >= {logic.SAMPLE_MS}) {{\n    bf_sampled = bf_clock;")
            for i in range(len(self.analog)):
                out.append(
                    f"    {{ int32_t v = bf_sample({i}); bf_readings[{i}].known = v >= 0; "
                    f"bf_readings[{i}].value = v; }}"
                )
            for k, i in enumerate(touches):
                t = logic.full(self.buttons[i][1].get("touch", {}), logic.TOUCH)
                out.append(
                    f"    bf_felt[{k}] = bf_feel({k}, bf_touch_raw({i}), {t['press']}L, {t['release']}L, "
                    f"{int(t['direction'] == 'Rising')});"
                )
            out.append("  }")
        for i, (_, c, b) in enumerate(self.buttons):
            events = logic.subscribed(self.d, c, b)
            mask = sum(1 << (logic.EVENTS.index(e) + 1) for e in events)
            most = max([logic.CLICKS.get(e, 0) for e in events] or [0])
            hold = b["long"] if {"Long", "Repeat"} & set(events) else 0
            very = b["very"] if "Very long" in events else 0
            repeat = b["repeat"] if "Repeat" in events else 0
            level = f"bf_level({i})"
            guard = ""
            if i in touches:
                k = touches.index(i)
                level, guard = f"bf_felt[{k}]", f"if (bf_felt[{k}] != 2) "
            out.append(
                f"  {guard}bf_button_poll({i}, {level}, {logic.BEHAVIOURS.index(b['mode'])}, {mask}u, {most}, "
                f"{b['debounce']}UL, {b['window']}UL, {hold}UL, {very}UL, {repeat}UL);"
            )
        k = 0
        for i, r in self.first:
            t = r["trigger"]
            if t["type"] != "Threshold":
                continue
            known, value = self.value(t["source"])
            shifted = f"{value} {'+' if t['op'][0] == '>' else '-'} {t['hysteresis']}L"
            out.append(
                f"  bf_cross({k}, {i}, {known}, {value} {t['op']} {t['level']}L, "
                f"!({shifted} {t['op']} {t['level']}L), {t['dwell']}UL, {int(t['first'])});"
            )
            k += 1
        for k, (i, r) in enumerate(timers):
            ms = r["trigger"]["ms"]
            out.append(
                f"  if (bf_clock - bf_timers[{k}] >= {ms}UL) {{ "
                f"bf_timers[{k}] += (bf_clock - bf_timers[{k}]) / {ms}UL * {ms}UL; bf_emit(0xff, {i}, 0, 0); }}"
            )
        if self.dimmed:
            out.append("  for (n = 0; n < BF_DIMMERS; ++n) bf_ramp(n);")
        if self.rules:
            out.append(
                "  for (n = 0; n < BF_RULES; ++n)\n"
                "    if (bf_sequences[n].running && bf_clock - bf_sequences[n].at >= bf_sequences[n].wait) bf_run(n);"
            )
        out += [
            "  for (n = bf_count; n; --n) {",
            "    bf_item e = bf_queue[bf_head];",
            "    bf_head = (uint8_t)((bf_head + 1) % BF_QUEUE);",
            "    --bf_count;",
            "    bf_dispatch(&e);",
            "  }",
            "  if (bf_lost) {",
            "    bench_event e = {0, 0, BENCH_EVENT_OVERFLOW, 0};",
            "    bf_lost = 0;",
            "    user_event(&e);",
            "  }",
            "}",
        ]
        return "\n".join(out)

    def dispatch(self):
        out = ["static void bf_dispatch(const bf_item *e) {"]
        if self.rules:
            out.append("  uint8_t go[BF_RULES], n;")
        for i, r in enumerate(self.rules):
            t = r["trigger"]
            if t["type"] == "Button":
                event = logic.EVENTS.index(t["event"]) + 1
                match = f"e->source == {self.input[t['source']]} && e->event == {event}"
            elif t["type"] == "Variable":
                match = f"e->source == {0x80 | self.variable[t['source']]}"
            else:
                match = f"e->source == 0xff && e->event == {self.leader[i]}"
            out.append(f"  go[{i}] = {match} ? bf_branch({self.condition(r['when'])}) : 0;")
        if self.buttons:
            shown = [c["id"] for _, c, _ in self.buttons]
            table = ", ".join(map(constant, shown))
            out += [
                f"  if (e->source < {len(shown)}) {{",
                f"    static const uint32_t ids[{len(shown)}] = {{{table}}};",
                "    bench_event x;",
                "    x.id = ids[e->source]; x.ms = e->ms; x.event = e->event; x.state = e->state;",
                "    user_event(&x);",
                "  }",
            ]
        if self.rules:
            out.append("  for (n = 0; n < BF_RULES; ++n) if (go[n]) bf_start(n, go[n]);")
        out.append("  (void)e;\n}")
        return "\n".join(out)

    def header(self):
        names = ", ".join(f"BENCH_EVENT_{name}" for name in EVENT_NAMES)
        yield "/* Generated by Bench Flasher. Edit src/user.h instead. */"
        yield "#pragma once\n#include <stdint.h>\n#define BENCH_LOGIC 1"
        yield f"enum {{ BENCH_EVENT_NONE, {names} }};"
        yield "/* ms is the time the input was held. state is 1 while the input is on. */"
        yield "typedef struct { uint32_t id, ms; uint8_t event, state; } bench_event;"
        yield from self.constants()
        yield "static void user_event(const bench_event *e);"
        yield "static inline void user_action(uint32_t id);"
        yield from self.declarations()
        yield self.dispatch()
        yield self.poll()


def generate(d):
    return "\n".join(Writer(d).header()) + "\n"


def user_code(d):
    """Default src/user.h of a project with an event runtime."""
    w = Writer(d)
    lines = [
        "#pragma once",
        "static void user_setup(void) {}",
        "static void user_loop(void) {}",
        "",
        "#ifdef BENCH_LOGIC",
        "#define BENCH_EVENTS 1",
        "/* Runs in the main loop for each event selected on the GPIO page. Do not wait in here. */",
        "static void user_event(const bench_event *e) {",
        "  switch (e->id) {",
    ]
    for p, c, b in w.buttons:
        lines.append(f"    case {constant(c['id'])}: /* {c['label'] or p} */")
        for e in b["events"]:
            lines.append(f"      if (e->event == BENCH_EVENT_{e.upper().replace(' ', '_')}) {{}}")
        lines.append("      break;")
    lines += ["    default: break;", "  }", "}", "/* Runs for each Callback step of a rule. */"]
    lines += ["static inline void user_action(uint32_t id) {", "  switch (id) {"]
    seen = set()
    for r in w.rules:
        for _, _, s in logic.steps(r):
            if s["do"] == "Callback" and s["id"] not in seen:
                seen.add(s["id"])
                lines.append(f"    case {constant(s['id'])}: /* {s['name']} */ break;")
    return "\n".join(lines + ["    default: break;", "  }", "}", "#endif", ""])


FALLBACK = """#ifndef BENCH_EVENTS
#pragma message("src/user.h has no event functions. Copy user_event and user_action from src/events_example.h.")
static void user_event(const bench_event *e) { (void)e; }
static inline void user_action(uint32_t id) { (void)id; }
#endif"""
EXAMPLE = "src/events_example.h"


def attach(d, b, out, code, init, symbol):
    """Add the runtime to a project. Return the lines that belong after user.h and the loop call."""
    if not logic.used(d):
        return [], ""
    w = Writer(d)
    fw = d["framework"]
    out[HEADER] = generate(d)
    out[EXAMPLE] = "/* An example to copy from. This file is not compiled. */\n" + user_code(d)

    def switch(signature, items, other):
        code.append(f"static {signature} {{\n  switch (i) {{")
        code.extend(f"    case {i}: {text}" for i, text in enumerate(items))
        code.append(f"    default: {other}\n  }}\n}}")

    clock = {
        "Arduino": "return millis();",
        "ESP-IDF": "return (uint32_t)(esp_timer_get_time() / 1000);",
        "Pico SDK": "return to_ms_since_boot(get_absolute_time());",
        "STM32Cube": "return HAL_GetTick();",
        "AVR C": "uint8_t s = SREG; cli(); uint32_t t = bf_ms; SREG = s; return t;",
    }[fw]
    if fw == "ESP-IDF":
        code.append('#include "esp_timer.h"')
    if fw == "AVR C":
        code.append("static volatile uint32_t bf_ms;\nISR(TIMER0_COMPA_vect) { ++bf_ms; }")
        init.append("TCCR0A=_BV(WGM01); OCR0A=249; TCCR0B=_BV(CS01)|_BV(CS00); TIMSK0=_BV(OCIE0A); sei();")
    if fw != "Arduino":
        code.append("#include <stdint.h>")
    code.append(f"static uint32_t bf_now(void) {{ {clock} }}")

    def name(p):
        return symbol(p, d["pins"][p])

    def level(p):
        s = name(p)
        if fw == "STM32Cube" and d["ll_gpio"]:
            return f"LL_GPIO_IsInputPinSet({s}_PORT, {s}_PIN)"
        return {
            "Arduino": f"digitalRead({s})",
            "ESP-IDF": f"gpio_get_level({s})",
            "Pico SDK": f"gpio_get({s})",
            "STM32Cube": f"HAL_GPIO_ReadPin({s}_PORT, {s}_PIN) == GPIO_PIN_SET",
            "AVR C": f"({s}_INPUT & {s}_MASK) != 0",
        }[fw]

    def write(p):
        s, c = name(p), d["pins"][p]
        on = "on" if c["active"] == "HIGH" else "!on"
        if fw == "STM32Cube" and d["ll_gpio"]:
            return (
                f"if ({on}) LL_GPIO_SetOutputPin({s}_PORT, {s}_PIN); "
                f"else LL_GPIO_ResetOutputPin({s}_PORT, {s}_PIN); break;"
            )
        return {
            "Arduino": f"digitalWrite({s}, {on} ? HIGH : LOW); break;",
            "ESP-IDF": f"gpio_set_level({s}, {on}); break;",
            "Pico SDK": f"gpio_put({s}, {on}); break;",
            "STM32Cube": f"HAL_GPIO_WritePin({s}_PORT, {s}_PIN, {on} ? GPIO_PIN_SET : GPIO_PIN_RESET); break;",
            "AVR C": f"if ({on}) {s}_PORT |= {s}_MASK; else {s}_PORT &= (uint8_t)~{s}_MASK; break;",
        }[fw]

    def sample(p):
        if fw == "Arduino":
            return f"bf_read_{p}({name(p)})"
        if fw == "Pico SDK" and d["adc_dma"]:
            return "bf_samples[BF_ADC_COUNT-1]"
        if fw == "STM32Cube":
            return f"bf_samples[BF_ADC_INDEX_{p}]" if d["adc_dma"] else "bf_read_adc()"
        return f"bf_read_{p}()"

    def drive(p):
        s, c = name(p), d["pins"][p]
        timing = mcu_pwm.plan(d, p)
        value = f"{timing.full} - value" if c["invert"] else "value"
        if fw == "ESP-IDF":  # The LEDC driver inverts in hardware.
            return f"ledc_set_duty_and_update(LEDC_LOW_SPEED_MODE, LEDC_CHANNEL_{timing.channel}, value, 0); break;"
        if fw == "Pico SDK":
            return f"pwm_set_gpio_level({s}, (uint16_t)({value})); break;"
        if b.family == "ESP":
            return f"ledcWrite({timing.channel}, {value}); break;"
        return f"analogWrite({s}, {value}); break;"

    digital = [(i, p, x) for i, (p, c, x) in enumerate(w.buttons) if c["mode"] == "Input"]
    if digital:
        switch(
            "uint8_t bf_level(uint8_t i)",
            [
                f"return {'' if x['active'] == 'HIGH' else '!'}({level(p)});" if c["mode"] == "Input" else "return 0;"
                for p, c, x in w.buttons
            ],
            "return 0;",
        )
    if len(digital) < len(w.buttons):
        switch(
            "int32_t bf_touch_raw(uint8_t i)",
            [
                f"return (int32_t)touchRead({name(p)});" if c["mode"] == "Touch" else "return 0;"
                for p, c, _ in w.buttons
            ],
            "return 0;",
        )
    if w.analog:
        switch("int32_t bf_sample(uint8_t i)", [f"return {sample(p)};" for p in w.analog], "return -1;")
    if w.digital:
        switch("void bf_write(uint8_t i, uint8_t on)", [write(p) for p in w.digital], "break;")
    if w.dimmed:
        switch("void bf_drive(uint8_t i, int32_t value)", [drive(p) for p in w.dimmed], "break;")
    code.append('#include "bench_logic.h"')
    return [FALLBACK], "bench_poll(); "
