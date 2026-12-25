"""Buttons, PWM timing and rules. The PC preview is checked against the plan, the firmware against the preview."""

import json
import random
import shutil
import subprocess
import tkinter as tk
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import mcu_codegen as gen
import mcu_logic as logic
import mcu_logic_c
import mcu_model as m
import mcu_project as project
import mcu_pwm
import mcu_sim
from bench_mcu import Configurator
from bench_mcu_logic import ButtonDialog, ConditionEditor, PwmDialog, RuleDialog, StepDialog, VariableDialog
from test_bench_flasher import close_window, make_app
from test_mcu_project import Folder

WRAP = 1 << 32


def make(board="uno", framework="Arduino", **pins):
    d = dict(m.new(board), framework=framework)
    for p, c in pins.items():
        d["pins"][p] = c
    return project.fill_ids(d)


def button(events=("Single",), **values):
    c = m.pin_config("Input", pull=values.pop("pull", "Up"), label=values.pop("label", ""))
    return dict(c, button=dict(logic.BUTTON, events=list(events), **values))


def errors(d):
    return [msg for level, _, msg in m.validate(d) if level == "Error"]


def rule(d, trigger, then, **values):
    r = dict(logic.fresh_rule(d, values.pop("name", "rule")), trigger=trigger, then=then, enabled=True)
    r.update(values)
    d.setdefault("rules", []).append(r)
    return r


def variable(d, name, **values):
    v = dict(logic.fresh_variable(d, name), **values)
    d.setdefault("variables", []).append(v)
    return v["id"]


def play(d, presses, length, start=0, step=1):
    """presses is a list of (time, pin, pressed). Return (time, event) for every input event."""
    engine = mcu_sim.Engine(d, start)
    changes = sorted(presses)
    for t in range(0, length + 1, step):
        while changes and changes[0][0] <= t:
            _, p, pressed = changes.pop(0)
            engine.levels[p] = int(not pressed)
        engine.poll(start + t)
    names = {c["id"]: p for p, c in d["pins"].items()}
    return [((e[0] - start) % WRAP, names[e[2]], e[3]) for e in engine.log if e[1] == "event"]


CLICKS = ("Press", "Release", "Single", "Double", "Triple", "Long", "Very long")


class Buttons(unittest.TestCase):
    """The Phase 6 acceptance table. Accepted edges are 30 ms after the raw edge."""

    def events(self, presses, length, events=CLICKS, **options):
        d = make(D2=button(events))
        self.assertEqual(errors(d), [])
        return [(t, e) for t, _, e in play(d, [(t, "D2", on) for t, on in presses], length, **options)]

    def confirmed(self, *args, **options):
        return [x for x in self.events(*args, **options) if x[1] not in ("Press", "Release")]

    def test_bounce(self):
        bounce = [(100 + 4 * i, i % 2 == 0) for i in range(5)]  # Last edge at 116.
        self.assertEqual(self.events(bounce, 400), [(146, "Press")])

    def test_held_through_reset(self):
        found = self.events([(0, True), (6000, False), (7000, True), (7100, False)], 8000)
        self.assertEqual([e for _, e in found], ["Press", "Release", "Single"])
        self.assertEqual(found[0][0], 7030)

    def test_single_waits_for_the_window(self):
        # Accepted press at 30, accepted release at 130, window ends at 480.
        self.assertEqual(self.confirmed([(1, True), (100, False)], 1000), [(480, "Single")])
        self.assertEqual(self.confirmed([(1, True), (100, False)], 1000, ("Single",)), [(130, "Single")])

    def test_triple(self):
        presses = [(10 + 200 * i + 100 * k, k == 0) for i in range(3) for k in range(2)]
        self.assertEqual([e for _, e in self.confirmed(presses, 2000)], ["Triple"])
        self.assertEqual([e for _, e in self.confirmed(presses[:4], 2000)], ["Double"])
        self.assertEqual(self.confirmed(presses[:4], 2000, ("Single", "Triple")), [])

    def test_window_boundary(self):
        for gap, expected in ((349, ["Double"]), (350, ["Single", "Single"])):
            presses = [(10, True), (110, False), (110 + gap, True), (210 + gap, False)]
            self.assertEqual([e for _, e in self.confirmed(presses, 2000)], expected)

    def test_hold_boundaries(self):
        for held, expected in ((999, "Single"), (1000, "Long"), (4999, "Long"), (5000, "Very long")):
            found = self.confirmed([(10, True), (10 + held, False)], 7000)
            self.assertEqual([e for _, e in found], [expected], held)

    def test_long_alone_fires_at_its_threshold(self):
        self.assertEqual(self.confirmed([(10, True), (3000, False)], 5000, ("Single", "Long")), [(1040, "Long")])

    def test_click_then_hold(self):
        presses = [(10, True), (110, False), (300, True), (6300, False)]
        self.assertEqual(self.confirmed(presses, 8000), [(5330, "Very long")])

    def test_two_buttons_across_the_counter_wrap(self):
        d = make(D2=button(("Long",)), D3=button(("Double",)))
        presses = [(100, "D2", 1), (150, "D3", 1), (250, "D3", 0), (350, "D3", 1), (450, "D3", 0), (2000, "D2", 0)]
        expected = [(480, "D3", "Double"), (1130, "D2", "Long")]
        self.assertEqual(play(d, presses, 3000), expected)
        self.assertEqual(play(d, presses, 3000, start=WRAP - 400), expected)

    def test_repeat_without_backlog(self):
        found = self.confirmed([(10, True), (2000, False)], 4000, ("Repeat",))
        self.assertEqual([t for t, _ in found], [1290, 1540, 1790])
        late = self.confirmed([(10, True), (9000, False)], 9000, ("Repeat",), step=3000)
        self.assertEqual(len(late), 1)

    def test_toggle_and_latching(self):
        presses = [(100 * i, "D2", i % 2) for i in range(1, 5)]
        d = make(D2=button((), mode="Toggle on press"))
        d["pins"]["D2"]["button"]["events"] = ["On", "Off"]
        self.assertEqual([(t, e) for t, _, e in play(d, presses, 1000)], [(130, "On"), (330, "Off")])
        d["pins"]["D2"]["button"]["mode"] = "Latching switch"
        found = play(d, [(0, "D2", 1), (500, "D2", 0)], 1000)
        self.assertEqual(found, [(530, "D2", "Off")])

    def test_settings_are_checked(self):
        for change, text in (
            (dict(very=900), "Very long"),
            (dict(repeat=0), "Hold times"),
            (dict(debounce=-1), "debounce"),
            (dict(active="HIGH"), "pressed level"),
            (dict(mode="Other"), "behaviour"),
        ):
            d = make(D2=button(CLICKS + ("Repeat",), **change))
            self.assertTrue(any(text in e for e in errors(d)), (change, errors(d)))
        d = make(D2=button())
        d["pins"]["D2"].update(mode="Output", pull="Floating")
        self.assertTrue(errors(d))


class Pwm(unittest.TestCase):
    def test_waveform_numbers(self):
        plan = mcu_pwm.Plan(hz=1000, bits=10, full=1000, count=250, timer="ideal")
        self.assertEqual((plan.period_us, plan.active_us), (1000, 250))
        c = m.pin_config("PWM", invert=True)
        self.assertEqual(mcu_pwm.electrical(c, plan), 750)
        self.assertEqual([plan.counts(x, "percent") for x in (0, 1000, 333)], [0, 1000, 333])
        with self.assertRaises(ValueError):
            plan.counts(1001, "us")

    def test_servo_keeps_its_pulse(self):
        for board, fw, p in (("esp32dev", "Arduino", "IO18"), ("pico", "Pico SDK", "GP2")):
            d = make(board, fw, **{p: m.pin_config("PWM")})
            shares = []
            for hz in (50, 100):
                d = mcu_pwm.apply(d, p, dict(mcu_pwm.PRESETS["Servo, 50 Hz"], hz=hz))
                self.assertEqual(errors(d), [])
                plan = mcu_pwm.plan(d, p)
                self.assertAlmostEqual(plan.active_us, 1500, delta=1.3)
                shares.append(round(plan.count / plan.full, 3))
            self.assertEqual(shares, [0.075, 0.15])
            d = mcu_pwm.apply(d, p, dict(hz=600, bits=0))
            self.assertTrue(any("does not fit" in e for e in errors(d)))

    def test_shared_timers(self):
        d = make("pico", "Pico SDK", GP2=m.pin_config("PWM"), GP3=m.pin_config("PWM", locked=True))
        self.assertEqual(mcu_pwm.shared(d, "GP2"), ["GP3"])
        values = dict(mcu_pwm.PRESETS["LED"])
        self.assertTrue(any("Shares a PWM slice" in e for e in errors(mcu_pwm.apply(d, "GP2", values))))
        with self.assertRaises(ValueError):
            mcu_pwm.apply(d, "GP2", values, ["GP3"])
        d["pins"]["GP3"]["locked"] = False
        self.assertEqual(errors(mcu_pwm.apply(d, "GP2", values, ["GP3"])), [])

    def test_ledc_groups(self):
        names = ["IO4", "IO5", "IO6", "IO7", "IO8"]
        d = make("esp32-s3-devkitc-1", **{p: m.pin_config("PWM") for p in names})
        self.assertEqual(gen.pwm_channels(d), dict(zip(names, range(5))))
        for p, hz in zip(names, (50, 50, 1000, 2000, 3000)):
            d = mcu_pwm.apply(d, p, dict(hz=hz, bits=10))
        self.assertEqual([mcu_pwm.channels(d)[p] for p in names], [(0, 0), (1, 0), (2, 1), (4, 2), (6, 3)])
        self.assertEqual(errors(d), [])
        d = mcu_pwm.apply(d, "IO5", dict(hz=70, bits=10))
        self.assertTrue(any("Not enough PWM timers" in e for e in errors(d)))

    def test_managed_frameworks(self):
        d = make(D9=m.pin_config("PWM", duty=100))
        self.assertIn("Framework managed", mcu_pwm.describe(d, "D9")[0])
        self.assertTrue(errors(mcu_pwm.apply(d, "D9", dict(hz=50, bits=0))))


def run(engine, until, start=0):
    for t in range(start, until + 1):
        engine.poll(t)


class Rules(unittest.TestCase):
    """The Phase 8 acceptance table."""

    def changes(self, engine, p):
        key = engine.d["pins"][p]["id"]
        return [(e[0], e[3]) for e in engine.log if e[1] == "out" and e[2] == key]

    def test_short_press_and_hold(self):
        d = make(D2=button(("Release",)), D4=m.pin_config("Output"), D5=m.pin_config("Output"))
        key, led, beep = (d["pins"][p]["id"] for p in ("D2", "D4", "D5"))
        d["pins"]["D2"]["button"]["long"] = 3000
        rule(d, dict(type="Button", source=key, event="Single"), [dict(do="Output", target=led, value="Toggle")], name="light")
        pair = [dict(do="Callback", id=project.fresh("action"), name="start_pairing")]
        rule(d, dict(type="Button", source=key, event="Long"), pair, name="pair")
        steps = [dict(do="Pulse", target=beep, ms=50), dict(do="Wait", ms=50), dict(do="Repeat", count=0)]
        again = rule(d, dict(type="Button", source=key, event="Long"), steps, name="beep")
        rule(d, dict(type="Button", source=key, event="Release"), [dict(do="Cancel", target=again["id"])], name="stop")
        self.assertEqual(errors(d), [])
        engine = mcu_sim.Engine(d)
        for t in range(6000):
            engine.levels["D2"] = int(not (100 <= t < 200 or 1000 <= t < 4500))
            engine.poll(t)
        self.assertEqual(self.changes(engine, "D4"), [(230, 1)])
        self.assertEqual([e[0] for e in engine.log if e[1] == "action"], [4030])
        beeps = self.changes(engine, "D5")
        self.assertEqual(beeps[0], (4030, 1))
        self.assertEqual(beeps[-1], (4530, 0))

    def test_fan_hysteresis(self):
        d = make(D4=m.pin_config("Output"))
        fan = d["pins"]["D4"]["id"]
        t = variable(d, "temperature", known=False, low=-40, high=125)
        for op, level, value in ((">", 40, "On"), ("<", 35, "Off")):
            rule(
                d,
                dict(type="Threshold", source=t, op=op, level=level),
                [dict(do="Output", target=fan, value=value)],
                name="fan_" + value,
            )
        self.assertEqual(errors(d), [])
        engine = mcu_sim.Engine(d)
        for i, value in enumerate((38, 41, 40, 37, 35, 34)):
            engine.clock = i
            engine.set(t, value)
            engine.poll(i)
        self.assertEqual(self.changes(engine, "D4"), [(1, 1), (5, 0)])

    def test_stale_guard_and_motion_restart(self):
        d = make(D2=button(("Press",)), D4=m.pin_config("Output"), D5=m.pin_config("Output"))
        motion, lamp, fault = (d["pins"][p]["id"] for p in ("D2", "D4", "D5"))
        occupied = variable(d, "occupied", type="Yes / No", age=45000)
        rule(
            d,
            dict(type="Button", source=motion, event="Press"),
            [
                dict(do="Output", target=lamp, value="On"),
                dict(do="Wait", ms=30000),
                dict(do="Check", when=dict(left=occupied, op="==", right=0)),
                dict(do="Output", target=lamp, value="Off"),
            ],
            unavailable=[dict(do="Output", target=fault, value="On")],
            policy="Restart",
        )
        self.assertEqual(errors(d), [])
        for refresh, off, failed in ((40000, [(50030, 0)], []), (None, [], [(50030, 1)])):
            engine = mcu_sim.Engine(d)
            for t in range(0, 60001, 5):
                engine.clock = t
                if t == refresh:
                    engine.set(occupied, 0)
                engine.levels["D2"] = int(not (0 < t < 500 or 20000 <= t < 20500))
                engine.poll(t)
            self.assertEqual([x for x in self.changes(engine, "D4") if not x[1]], off)
            self.assertEqual(self.changes(engine, "D5"), failed)

    def test_cancelled_pulse_leaves_the_new_owner_alone(self):
        d = make(D4=m.pin_config("Output"))
        out = d["pins"]["D4"]["id"]
        pulse = rule(d, dict(type="Start"), [dict(do="Pulse", target=out, ms=100)], name="pulse")
        on = [dict(do="Output", target=out, value="On")]
        rule(d, dict(type="Timer", ms=50), on + [dict(do="Cancel", target=pulse["id"])], name="take")
        engine = mcu_sim.Engine(d)
        run(engine, 240)
        self.assertTrue(all(value for _, value in self.changes(engine, "D4")))

    def test_same_snapshot(self):
        d = make(D4=m.pin_config("Output"))
        out = d["pins"]["D4"]["id"]
        v = variable(d, "armed", type="Yes / No", initial=1)
        rule(d, dict(type="Start"), [dict(do="Variable", target=v, op="Set", value=0)], name="first")
        check = dict(left=v, op="==", right=1)
        rule(d, dict(type="Start"), [dict(do="Output", target=out, value="On")], when=check, name="second")
        act = project.fresh("action")
        rule(d, dict(type="Variable", source=v), [dict(do="Callback", id=act, name="changed")], name="third")
        engine = mcu_sim.Engine(d)
        engine.poll(0)
        self.assertEqual(self.changes(engine, "D4"), [(0, 1)])
        self.assertFalse([e for e in engine.log if e[1] == "action"])
        engine.poll(1)
        self.assertEqual([e[0] for e in engine.log if e[1] == "action"], [1])

    def test_unknown_logic(self):
        d = make(D4=m.pin_config("Output"))
        a, b = variable(d, "a", known=False), variable(d, "b", initial=1)
        engine = mcu_sim.Engine(d)
        unknown, true = dict(left=a, op=">", right=0), dict(left=b, op="==", right=1)
        false = {"not": true}
        for c, expected in (
            ({"all": [unknown, true]}, 2),
            ({"all": [unknown, false]}, 0),
            ({"any": [unknown, true]}, 1),
            ({"any": [unknown, false]}, 2),
            ({"not": unknown}, 2),
        ):
            self.assertEqual(engine.test(c), expected, c)

    def test_blocked_projects(self):
        d = make(D4=m.pin_config("Output"))
        out = d["pins"]["D4"]["id"]
        a, b = variable(d, "a"), variable(d, "b")
        for x, y, name in ((a, b, "one"), (b, a, "two")):
            rule(d, dict(type="Variable", source=x), [dict(do="Variable", target=y, op="Add", value=1)], name=name)
        self.assertTrue(any("one > two > one" in e for e in errors(d)))
        d["rules"][0]["then"].insert(0, dict(do="Wait", ms=10))
        self.assertEqual(errors(d), [])
        d["rules"] = []
        for value in ("On", "Off"):
            rule(d, dict(type="Start"), [dict(do="Output", target=out, value=value)], name=value)
        self.assertTrue(any("both control D4" in e for e in errors(d)))
        d["rules"][0]["priority"] = 60
        self.assertEqual(errors(d), [])
        self.assertEqual([r["name"] for r in logic.rules(d)], ["On", "Off"])
        del d["pins"]["D4"]
        self.assertTrue(any("no longer exists" in e for e in errors(d)))
        d["rules"][0]["enabled"] = d["rules"][1]["enabled"] = False
        self.assertEqual(errors(d), [])
        rule(d, dict(type="Start"), [dict(do="Repeat", count=0)], name="loop")
        self.assertTrue(any("without a wait" in e for e in errors(d)))

    def test_queue_is_bounded(self):
        d = make(D4=m.pin_config("Output"))
        items = [variable(d, f"v{i}") for i in range(12)]
        rule(d, dict(type="Start"), [dict(do="Variable", target=v, op="Set", value=1) for v in items])
        engine = mcu_sim.Engine(d)
        engine.poll(0)
        self.assertEqual(len(engine.queue), 8)
        self.assertTrue([e for e in engine.log if e[1] == "overflow"])

    def test_names_and_duplicates(self):
        d = make(D2=button(), D4=m.pin_config("Output"))
        out = d["pins"]["D4"]["id"]
        rule(d, dict(type="Button", source=d["pins"]["D2"]["id"], event="Single"), [dict(do="Output", target=out, value="On")])
        token = gen.token(d)
        copy = logic.duplicate_rule(d, 0)
        self.assertFalse(copy["enabled"])
        self.assertNotEqual((copy["id"], copy["name"]), (d["rules"][0]["id"], d["rules"][0]["name"]))
        d["rules"][0]["name"] = "renamed"
        d["rules"].append(copy)
        self.assertEqual(gen.token(d), token)
        self.assertEqual(logic.where_used(d, out), ["renamed", copy["name"]])
        moved = project.move(d, "D4", "D5")
        self.assertEqual(logic.rule_text(moved, moved["rules"][0]), "When D2: single, then turn D5 on.")
        self.assertEqual(m.decode(json.dumps(d)), d)

    def test_preview_script(self):
        d = make(D2=button(label="KEY"))
        mode = variable(d, "mode", type="State", choices=["idle", "busy"])
        script = mcu_sim.parse(d, "0 mode busy\n10 key press # comment\n90 D2 release\n")
        self.assertEqual(script[0], (0, mode, 1))
        trace = [text for _, text in mcu_sim.run(d, script, 300).trace]
        self.assertEqual(trace, ["mode = busy", "KEY: single"])
        for bad in ("x KEY press", "1 nobody 1", "1 KEY maybe", "1 mode"):
            with self.assertRaises(ValueError):
                mcu_sim.parse(d, bad)


class Touches(unittest.TestCase):
    def feel(self, direction, strengths, **values):
        t = mcu_sim.Touch(dict(logic.TOUCH, press=30, release=15, direction=direction, **values))
        sign = 1 if direction == "Rising" else -1
        for _ in range(8):
            self.assertEqual(t.feel(1000), 2)
        return [t.feel(1000 + sign * s) for s in strengths]

    def test_hysteresis_in_both_directions(self):
        for direction in ("Rising", "Falling"):
            self.assertEqual(self.feel(direction, [0, 32, 22, 14, 0]), [0, 1, 1, 0, 0])

    def test_hold_is_not_absorbed_and_drift_is(self):
        self.assertEqual(set(self.feel("Rising", [40] * 5000)), {1})
        self.assertEqual(set(self.feel("Rising", [i // 100 for i in range(20000)])), {0})

    def test_covered_at_start(self):
        t = mcu_sim.Touch(dict(logic.TOUCH, press=30, release=15, direction="Rising"))
        found = [t.feel(x) for x in [1100] * 20 + [1000] * 20 + [1040] * 3]
        self.assertEqual(found[8:], [0] * 32 + [1] * 3)


# ---- firmware against preview ----------------------------------------------------------------------

HARNESS = """
#include <stdio.h>
#include <stdint.h>
static uint32_t clock_ms; static uint8_t level[8]; static int32_t reading[8], feeling[8];
static uint32_t bf_now(void) { return clock_ms; }
static uint8_t bf_level(uint8_t i) { return level[i]; }
static int32_t bf_sample(uint8_t i) { return reading[i]; }
static int32_t bf_touch_raw(uint8_t i) { return feeling[i]; }
static void bf_write(uint8_t i, uint8_t on) { printf("%lu out %u %u\\n", (unsigned long)clock_ms, i, on); }
static void bf_drive(uint8_t i, int32_t v) { printf("%lu pwm %u %ld\\n", (unsigned long)clock_ms, i, (long)v); }
#include "bench_logic.h"
static void user_event(const bench_event *e) {
  if (e->event == BENCH_EVENT_OVERFLOW) { printf("%lu overflow\\n", (unsigned long)clock_ms); return; }
  printf("%lu event %08lx %u %u %lu\\n", (unsigned long)clock_ms, (unsigned long)e->id, e->event, e->state,
         (unsigned long)e->ms);
}
static inline void user_action(uint32_t id) { printf("%lu action %08lx\\n", (unsigned long)clock_ms, (unsigned long)id); }
int main(void) {
  char kind; unsigned long a; long b;
  while (scanf(" %c %lu %ld", &kind, &a, &b) == 3) {
    if (kind == 'l') level[a] = (uint8_t)b;
    if (kind == 'r') reading[a] = (int32_t)b;
    if (kind == 'f') feeling[a] = (int32_t)b;
    if (kind == 'c') clock_ms = (uint32_t)a;
    if (kind == 'v') bench_set((uint32_t)a, (int32_t)b);
    if (kind == 'x') bench_invalidate((uint32_t)a);
    if (kind == 'p') {
      bench_poll();
      for (unsigned i = 0; i < VARS; ++i) printf(" %ld/%u", (long)bf_variables[i].value, bf_variables[i].known);
      printf("\\n");
    }
  }
  return 0;
}
"""


def random_project(rng):
    """A valid random project with every kind of trigger, condition and step."""
    board = "esp32dev"
    d = make(
        board,
        IO13=button(rng.sample(CLICKS + ("Repeat",), 4), debounce=rng.choice((0, 5, 30)), long=300, very=900, repeat=70, window=150),
        IO14=button(rng.sample(CLICKS + ("Repeat",), 3), long=200, very=700, repeat=40),
        IO16=button((), mode=rng.choice(logic.BEHAVIOURS[1:])),
        IO4=dict(m.pin_config("Touch"), button=dict(logic.BUTTON, events=["Single", "Long"], long=300)),
        IO34=m.pin_config("ADC"),
        IO18=m.pin_config("Output"),
        IO19=m.pin_config("Output", active="LOW"),
        IO21=m.pin_config("PWM", duty=77),
        IO22=dict(m.pin_config("PWM"), pwm=dict(mcu_pwm.PRESETS["Servo, 50 Hz"])),
    )
    pid = lambda p: d["pins"][p]["id"]
    inputs, digital = ["IO13", "IO14", "IO16", "IO4"], ["IO18", "IO19"]
    numbers = [variable(d, f"n{i}", low=-20, high=20, age=rng.choice((0, 90))) for i in range(3)]
    flag = variable(d, "flag", type="Yes / No", known=rng.random() < 0.5)
    ids = [project.fresh("rule") for _ in range(8)]

    def condition(depth=0):
        k = rng.random()
        if depth < 3 and k < 0.35:
            return {rng.choice(("all", "any")): [condition(depth + 1) for _ in range(rng.randint(1, 3))]}
        if depth < 3 and k < 0.45:
            return {"not": condition(depth + 1)}
        if k < 0.6:
            return dict(left=pid(rng.choice(inputs + digital)), op="is", right=rng.randint(0, 1))
        if k < 0.68:
            return dict(left=rng.choice(ids), op="is", right=rng.randint(0, 1))
        if k < 0.8:
            return dict(left=pid("IO34"), op=rng.choice(logic.COMPARE), right=rng.randint(0, 40))
        return dict(left=rng.choice(numbers), op=rng.choice(logic.COMPARE), right=rng.randint(-9, 9))

    def step():
        do = rng.choice(logic.STEPS[:-1])
        ms = rng.choice((1, 7, 40, 120))
        if do == "PWM":
            servo = rng.random() < 0.5
            value = rng.randint(1000, 2000) if servo else rng.randint(0, 1000)
            unit = "us" if servo else "percent"
            return dict(do=do, target=pid("IO22" if servo else "IO21"), value=value, unit=unit, ms=rng.choice((0, ms)))
        if do == "Variable":
            if rng.random() < 0.3:
                return dict(do=do, target=flag, op="Set", value=rng.randint(0, 1))
            return dict(do=do, target=rng.choice(numbers), op=rng.choice(("Set", "Add")), value=rng.randint(-9, 9))
        return {
            "Output": dict(do=do, target=pid(rng.choice(digital)), value=rng.choice(("On", "Off", "Toggle"))),
            "Pulse": dict(do=do, target=pid(rng.choice(digital)), ms=ms),
            "Wait": dict(do=do, ms=ms),
            "Check": dict(do=do, when=condition()),
            "Callback": dict(do=do, id=ids[0].replace("rul", "act"), name="shared"),
            "Cancel": dict(do=do, target=rng.choice(ids)),
        }[do]

    def trigger():
        kind = rng.choice(logic.TRIGGERS)
        if kind == "Button":
            p = rng.choice(inputs)
            b = d["pins"][p]["button"]
            return dict(type=kind, source=pid(p), event=rng.choice(logic.available(b)))
        if kind == "Threshold":
            return dict(
                type=kind,
                source=rng.choice(numbers + [pid("IO34")]),
                op=rng.choice(logic.OPS),
                level=rng.randint(-5, 15),
                hysteresis=rng.randint(0, 4),
                dwell=rng.choice((0, 30)),
                first=rng.random() < 0.5,
            )
        return {
            "Timer": dict(type=kind, ms=rng.choice((3, 25, 110))),
            "Start": dict(type=kind),
            "Variable": dict(type=kind, source=rng.choice(numbers + [flag])),
        }[kind]

    for i, key in enumerate(ids):
        while True:
            steps = [step() for _ in range(rng.randint(1, 5))]
            if logic.busy_steps(steps) and rng.random() < 0.4:
                steps.append(dict(do="Repeat", count=rng.choice((0, 2, 3))))
            r = dict(logic.fresh_rule(d, f"r{i}"), id=key, trigger=trigger(), then=steps, enabled=rng.random() < 0.9)
            r["priority"] = rng.randint(0, 100)
            r["policy"] = rng.choice(logic.POLICIES)
            if rng.random() < 0.6:
                r["when"] = condition()
                r["else"] = [step() for _ in range(rng.randint(0, 2))]
                r["unavailable"] = [step() for _ in range(rng.randint(0, 2))]
            trial = dict(d, rules=d.get("rules", []) + [r])
            # Later rules may be referenced before they exist, so only complete projects are validated.
            later = [dict(logic.fresh_rule(trial, x), id=x) for x in ids[i + 1 :]]
            if not errors(dict(trial, rules=trial["rules"] + later)):
                d = trial
                break
    return d


def random_trace(rng, d, engine_ids, length=2500):
    """Yield commands for the harness, with the clock running through its wrap."""
    clock = (WRAP - rng.randint(0, 1500)) % WRAP
    yield from (("r", 0, 5), ("f", 3, 1000))
    for i in range(3):
        yield ("l", i, rng.randint(0, 1) if i else 0)
    variables = [v["id"] for v in d["variables"]]
    for _ in range(length):
        clock = (clock + (1 if rng.random() < 0.97 else rng.randint(2, 200))) % WRAP
        yield ("c", clock, 0)
        if rng.random() < 0.03:
            yield ("l", rng.randint(0, 2), rng.randint(0, 1))
        if rng.random() < 0.02:
            yield ("f", 3, rng.choice((1000, 1000, 960, 985, 1010)))
        if rng.random() < 0.03:
            yield ("r", 0, rng.choice((-1, 0, 3, 8, 12, 14, 16, 30)))
        if rng.random() < 0.03:
            yield ("v", rng.choice(variables), rng.randint(-25, 25))
        if rng.random() < 0.002:
            yield from (("v", variables[i % 3], i % 2 - (i // 3) % 3) for i in range(60))
        if rng.random() < 0.004:
            yield ("x", rng.choice(variables), 0)
        yield ("p", 0, 0)


def preview(d, trace):
    """Run a trace through the PC preview and print it like the harness does."""
    engine = mcu_sim.Engine(d)
    outs, dims = list(engine.outputs), list(engine.dimmers)
    pins = [p for p, _, _ in engine.inputs]
    lines = []
    for kind, a, b in trace:
        if kind == "l":
            engine.levels[pins[a]] = int(bool(b) == (engine.inputs[a][2]["active"] == "HIGH"))
        if kind == "r":
            engine.readings["IO34"] = None if b < 0 else b
        if kind == "f":
            engine.readings[pins[a]] = b
        if kind == "c":
            pending = a
        # The firmware reads the clock at the start of each poll, so earlier calls still see the old one.
        if kind == "v":
            engine.set(a, b)
        if kind == "x":
            engine.invalidate(a)
        if kind == "p":
            engine.log.clear()
            engine.poll(pending)
            for entry in engine.log:
                t, what, *rest = entry
                if what == "out":
                    lines.append(f"{t} out {outs.index(rest[0])} {rest[1]}")
                if what == "pwm":
                    lines.append(f"{t} pwm {dims.index(rest[0])} {rest[1]}")
                if what == "event":
                    event = logic.EVENTS.index(rest[1]) + 1
                    lines.append(f"{t} event {rest[0][4:12]} {event} {rest[2]} {rest[3]}")
                if what == "action":
                    lines.append(f"{t} action {rest[0][4:12]}")
                if what == "overflow":
                    lines.append(f"{t} overflow")
            lines.append("".join(f" {v.value}/{v.known}" for v in engine.variables.values()))
    return lines


@unittest.skipUnless(shutil.which("gcc") and shutil.which("g++"), "needs a host compiler")
class Firmware(unittest.TestCase):
    def test_matches_the_preview(self):
        with TemporaryDirectory() as tmp, ThreadPoolExecutor(4) as pool:
            seen = set().union(*pool.map(lambda seed: self.compare(seed, Path(tmp) / str(seed)), range(24)))
        self.assertLessEqual({"out", "pwm", "event", "action", "overflow"}, seen)

    def compare(self, seed, folder):
        rng = random.Random(seed)
        d = random_project(rng)
        folder.mkdir()
        (folder / "bench_logic.h").write_text(mcu_logic_c.generate(d))
        plus = seed % 2
        source = folder / ("main.cpp" if plus else "main.c")
        source.write_text(f"#define VARS {len(d['variables'])}\n" + HARNESS)
        flags = ["-Wall", "-Wextra", "-Werror", "-Wno-unused-function", "-O1"] + ([] if plus else ["-std=c99"])
        exe = folder / "run.exe"
        built = subprocess.run(
            [shutil.which("g++" if plus else "gcc"), *flags, "-o", str(exe), str(source)],
            capture_output=True,
            text=True,
        )
        self.assertEqual(built.returncode, 0, built.stderr[:3000])
        trace = list(random_trace(rng, d, None))
        text = "\n".join(
            f"{kind} {int(a[4:12], 16) if isinstance(a, str) else a} {b}" for kind, a, b in trace
        )
        output = subprocess.run([str(exe)], input=text, capture_output=True, text=True, check=True).stdout
        actual, expected = output.splitlines(), preview(d, trace)
        for i, (x, y) in enumerate(zip(actual, expected)):
            self.assertEqual(x, y, f"seed {seed} line {i}: {actual[max(0,i-3):i+1]}")
        self.assertEqual(len(actual), len(expected))
        return {line.split()[1] for line in expected if not line.startswith(" ")}


class Export(Folder):
    def names(self, folder):
        return (folder / "src/bench_logic.h").read_text()

    def test_plain_projects_stay_plain(self):
        d = make(D2=m.pin_config("Input", pull="Up"))
        self.assertFalse(any("bench_logic" in name or "bench_poll" in text for name, text in gen.files(d).items()))

    def test_first_and_last_button_keep_user_code(self):
        plain = make(D2=m.pin_config("Input", pull="Up"), D4=m.pin_config("Output"))
        folder = gen.export(plain, self.tmp / "app")
        user = folder / "src/user.h"
        user.write_bytes(user.read_bytes() + b"// mine\r\n")
        raw = user.read_bytes()
        d = json.loads(json.dumps(plain))
        d["pins"]["D2"]["button"] = dict(logic.BUTTON, events=["Single"], window=400)
        gen.apply(gen.plan(d, folder))
        self.assertIn("bench_poll", self.names(folder))
        d["pins"]["D2"]["label"] = "RENAMED"
        d["name"] = "Other_name"
        gen.apply(gen.plan(d, folder))
        self.assertEqual(user.read_bytes(), raw)
        path = self.tmp / "app.json"
        m.save(path, d)
        self.assertEqual(m.decode(path.read_text())["pins"]["D2"]["button"], d["pins"]["D2"]["button"])
        gen.apply(gen.plan(plain, folder))
        self.assertEqual(user.read_bytes(), raw)
        self.assertNotIn("bench_poll", self.names(folder) + (folder / "src/main.cpp").read_text())


class Editors(Folder):
    def setUp(self):
        super().setUp()
        self.root, self.app = make_app()
        self.addCleanup(close_window, self.root)
        self.ui = ui = Configurator(self.app)
        ui.win.withdraw()
        self.addCleanup(ui.end_draft)
        self.errors = []
        ui.error = lambda text: self.errors.append(str(text))
        ui.ask = lambda title, text: self.answer
        self.answer = True

    def load(self, d):
        self.ui.load(d, None)

    def buttons(self, widget=None):
        """Every button of the GPIO page."""
        out = {}
        for w in (widget or self.ui.win).winfo_children():
            if w.winfo_class() == "TButton":
                out[w.cget("text")] = w
            out.update(self.buttons(w))
        return out

    def test_button_behaviour(self):
        ui = self.ui
        self.load(make(D2=m.pin_config("Input", pull="Up", label="KEY")))
        ui.select("D2")
        self.assertIn("Button behaviour...", self.buttons())
        self.assertNotIn("Add rule...", self.buttons())
        dialog = ButtonDialog(ui, "D2")
        dialog.events["Single"][0].set(False)
        dialog.events["Double"][0].set(True)
        dialog.events["Long"][0].set(True)
        dialog.events["Very long"][0].set(True)
        dialog.form.vars["long"].set("6000")
        dialog.accept()
        self.assertIn("Very long", self.errors.pop())
        dialog.form.vars["long"].set("900")
        dialog.accept()
        self.assertEqual(self.errors, [])
        b = ui.data["pins"]["D2"]["button"]
        self.assertEqual((b["events"], b["long"], b["active"]), (["Double", "Long", "Very long"], 900, "LOW"))
        self.assertIn("Add rule...", self.buttons())
        ui.history(False)
        self.assertNotIn("button", ui.data["pins"]["D2"])

    def test_example_gestures(self):
        self.load(make(D2=button(CLICKS)))
        dialog = ButtonDialog(self.ui, "D2")
        for name in dialog.sample["values"]:
            dialog.sample.set(name)
            dialog.redraw()
            shown = [dialog.canvas.itemcget(i, "text") for i in dialog.canvas.find_all() if dialog.canvas.type(i) == "text"]
            event = {"Short click": "Single"}.get(name, name.replace(" click", "").replace(" press", ""))
            self.assertTrue(any(text.startswith(event + " ") for text in shown), (name, shown))

    def test_function_change_and_reset_ask_first(self):
        ui = self.ui
        d = make(D2=button(), D4=m.pin_config("Output"))
        on = [dict(do="Output", target=d["pins"]["D4"]["id"], value="On")]
        rule(d, dict(type="Button", source=d["pins"]["D2"]["id"], event="Single"), on, name="light")
        self.load(d)
        ui.select("D4")
        self.answer = False
        self.buttons()["Reset pin"].invoke()
        self.assertIn("D4", ui.data["pins"])
        self.answer = True
        self.buttons()["Reset pin"].invoke()
        self.assertNotIn("D4", ui.data["pins"])
        self.assertTrue(any("no longer exists" in e for e in errors(ui.data)))
        ui.history(False)
        self.assertEqual(errors(ui.data), [])

    def test_pwm_timing(self):
        ui = self.ui
        self.load(make("esp32dev", "Arduino", IO18=m.pin_config("PWM")))
        dialog = PwmDialog(ui, "IO18")
        dialog.form.vars["preset"].set("Servo, 50 Hz")
        self.assertEqual(dialog.form.vars["value"].get(), "1500")
        self.assertIn("20000", dialog.note.cget("text"))
        dialog.accept()
        self.assertEqual(self.errors, [])
        self.assertEqual(ui.data["pins"]["IO18"]["pwm"]["pulse"], 1500)
        dialog = PwmDialog(ui, "IO18")
        dialog.form.vars["value"].set("inf")
        dialog.accept()
        self.assertTrue(self.errors)
        dialog.remove()
        self.assertNotIn("pwm", ui.data["pins"]["IO18"])

    def test_rule_editor(self):
        ui = self.ui
        self.load(make(D2=button(label="KEY"), D4=m.pin_config("Output", label="LAMP")))
        window = ui.rules()
        window.add_rule()
        editor = window.editor
        editor.form.vars["name"].set("light")
        editor.form.vars["enabled"].set(True)
        editor.accept()
        self.assertTrue(self.errors)  # No action yet.
        self.errors.clear()
        editor.items().append(dict(do="Output", target=ui.data["pins"]["D4"]["id"], value="Toggle"))
        editor.accept()
        self.assertEqual(self.errors, [])
        key = ui.data["rules"][0]["id"]
        self.assertEqual(window.rules.set(key, "text"), "When KEY: single, then toggle LAMP.")
        window.rules.selection_set(key)
        window.copy_rule()
        self.assertEqual([r["enabled"] for r in ui.data["rules"]], [True, False])
        window.rules.selection_set(key)
        window.shift(1)
        self.assertEqual(ui.data["rules"][1]["id"], key)
        window.query.set(ui.data["rules"][0]["name"])
        self.assertEqual(len(window.rules.get_children()), 1)
        window.query.set("")
        window.rules.selection_set(key)
        window.delete("rules", window.rules)
        self.assertEqual(len(ui.data["rules"]), 1)
        for _ in range(4):
            ui.history(False)
        self.assertFalse(ui.data.get("rules"))
        window.close()

    def test_every_step_and_trigger_has_an_editor(self):
        ui = self.ui
        d = make("esp32dev", "Arduino", IO4=button(), IO18=m.pin_config("Output"), IO19=m.pin_config("PWM"))
        variable(d, "count")
        rule(d, dict(type="Start"), [dict(do="Wait", ms=5)], name="other")
        self.load(d)
        editor = RuleDialog(ui, logic.fresh_rule(d, "all"))
        for kind in logic.TRIGGERS:
            editor.kind.set(kind)
            editor.trigger_form({})
            self.assertEqual(editor.collect()["trigger"]["type"], kind)
        targets = dict(Output="IO18", Pulse="IO18", PWM="IO19")
        for do in logic.STEPS:
            if do == "Check":
                continue
            step = dict(do=do)
            if do in targets:
                step["target"] = d["pins"][targets[do]]["id"]
            if do in ("Variable", "Cancel"):
                step["target"] = d["variables" if do == "Variable" else "rules"][0]["id"]
            with patch.object(tk.Misc, "grab_set"):
                dialog = StepDialog(editor, d, step)
            if do == "Callback":
                dialog.form.vars["name"].set("beep")
            dialog.accept()
            self.assertEqual(dialog.result["do"], do)
        self.assertEqual(self.errors, [])

    def test_condition_tree(self):
        d = make(D2=button())
        a, b = (dict(left=d["pins"]["D2"]["id"], op="is", right=x) for x in (0, 1))
        self.load(d)
        owner = RuleDialog(self.ui, logic.fresh_rule(d))
        tree = ConditionEditor(owner, owner.win, d, None)
        tree.insert(a)
        tree.insert(b)
        self.assertEqual(tree.value, {"all": [a, b]})
        tree.negate()
        self.assertEqual(tree.value, {"all": [a, {"not": b}]})
        inner = next(i for i, n in tree.nodes.items() if n[0] is b)
        tree.view.selection_set(inner)
        tree.negate()
        self.assertEqual(tree.value, {"all": [a, {"not": {"not": b}}]})
        tree.view.selection_set(next(i for i, n in tree.nodes.items() if n[0] is b))
        tree.remove()
        self.assertEqual(tree.value, {"all": [a]})

    def test_variables_and_preview(self):
        ui = self.ui
        d = make(D2=button(label="KEY"), D4=m.pin_config("Output", label="LAMP"))
        on = [dict(do="Output", target=d["pins"]["D4"]["id"], value="On")]
        rule(d, dict(type="Button", source=d["pins"]["D2"]["id"], event="Single"), on, name="light")
        self.load(d)
        dialog = VariableDialog(ui, logic.fresh_variable(ui.data, "mode"))
        dialog.form.vars["type"].set("State")
        dialog.form.vars["choices"].set("idle, busy")
        dialog.accept()
        self.assertEqual(self.errors, [])
        self.assertEqual(ui.data["variables"][0]["choices"], ["idle", "busy"])
        window = ui.rules()
        window.run_preview()
        while window.job:
            self.root.update()
        self.assertIn("LAMP on", window.output.get("1.0", "end"))
        window.script.insert("end", "nonsense")
        window.run_preview()
        self.assertTrue(self.errors)
        window.close()


if __name__ == "__main__":
    unittest.main()
