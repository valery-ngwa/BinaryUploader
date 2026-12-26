"""Buttons, PWM timing and rules. The PC preview is checked against the plan, the firmware against the preview."""

import json
import random
import shutil
import subprocess
import tkinter as tk
import unittest
from types import SimpleNamespace
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import bench_mcu_logic
import mcu_codegen as gen
import mcu_expr
import mcu_link
import mcu_logic as logic
import mcu_logic_c
import mcu_model as m
import mcu_power
import mcu_project as project
import mcu_pwm
import mcu_sim
import mcu_tasks
from bench_mcu import Configurator
from bench_mcu_logic import ButtonDialog, CalibrateDialog, ConditionEditor, PowerDialog, PwmDialog, RuleDialog, StepDialog, VariableDialog
from bench_mcu_logic import LogicWindow, TaskDialog
from bench_mcu_logic import colour_steps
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


class Services(unittest.TestCase):
    """State machines, messages, stored variables, sleep and the power budget."""

    def machine(self):
        d = make("esp32dev", "Arduino", IO4=m.pin_config("Output"))
        mode = variable(d, "mode", type="State", choices=["idle", "run", "fault"])
        call = lambda name: [dict(do="Callback", id=project.fresh("action"), name=name)]
        for event, value in (("Enter", 0), ("Leave", 0), ("Enter", 1), ("Leave", 1)):
            name = f"{event}_{value}"
            rule(d, dict(type="State", source=mode, event=event, value=value), call(name), name=name)
        late = [dict(do="Variable", target=mode, op="Set", value=2)]
        rule(d, dict(type="State", source=mode, event="After", value=1, ms=100), late, name="late")
        return d, mode

    def test_state_machine_order_and_timeout(self):
        d, mode = self.machine()
        self.assertEqual(errors(d), [])
        found = mcu_sim.run(d, [(10, mode, 1)], 300)
        lines = [(t, x) for t, x in found.trace if x.startswith(("Callback", "mode"))]
        self.assertEqual(
            [f"{t} {x}" for t, x in lines],
            ["0 Callback Enter_0", "10 mode = run", "10 Callback Leave_0", "10 Callback Enter_1"]
            + ["110 mode = fault", "111 Callback Leave_1"],
        )

    def test_transition_wins_over_its_timeout(self):
        d, mode = self.machine()
        rule(d, dict(type="Message", text="stop"), [dict(do="Variable", target=mode, op="Set", value=0)], name="stop")
        found = mcu_sim.run(d, [(10, mode, 1), (110, "message", "stop")], 300)
        self.assertNotIn("mode = fault", [x for _, x in found.trace])

    def test_state_loops_are_found(self):
        d, mode = self.machine()
        for a, b in ((0, 1), (1, 0)):
            step = [dict(do="Variable", target=mode, op="Set", value=b)]
            rule(d, dict(type="State", source=mode, event="Enter", value=a), step, name=f"go{a}")
        self.assertTrue(any("without a delay" in e for e in errors(d)))

    def test_messages(self):
        d = make("esp32dev", "Arduino")
        level = variable(d, "level")
        rule(d, dict(type="Message", text="LEVEL", store=level), [dict(do="Send", text="now", source=level)])
        self.assertEqual(errors(d), [])
        engine = mcu_sim.Engine(d)
        engine.poll(0)
        for part in ("LEV", "EL 42\n", "LEVEL 4x\n", "level 9\n", "LEVEL 101\n", "x" * 60 + "LEVEL 5\n", "LEVEL\n"):
            engine.receive(part)
        engine.poll(1)
        self.assertEqual([e[2] for e in engine.log if e[1] == "send"], ["now 42"])
        for text in ("BF1 x", " a", "", "a" * 41, "\u00e9"):
            d["rules"][0]["trigger"]["text"] = text
            self.assertTrue(errors(d), text)
        for diagnostic in (False, True):
            d["rules"][0]["trigger"]["text"] = "LEVEL"
            code = gen.files(dict(d, diagnostic=diagnostic))["src/main.cpp"]
            self.assertEqual(code.count("Serial.begin"), 1)
            self.assertIn("bench_receive", code)

    def test_scenario_holds_noise_and_faults(self):
        d = make(A0=m.pin_config("ADC", label="SENSOR"), D2=button(("Press",), label="KEY"), D4=m.pin_config("Output"))
        v = variable(d, "speed", low=0, high=100)
        up = [dict(do="Variable", target=v, op="Add", value=1)]
        rule(d, dict(type="Timer", ms=100), up, name="tick")
        key = d["pins"]["A0"]["id"]
        rule(d, dict(type="Threshold", source=key, op=">", level=1000), up, name="high")
        rule(d, dict(type="Button", source=d["pins"]["D2"]["id"], event="Press"), up, name="press")
        self.assertEqual(errors(d), [])
        play = lambda text, length: mcu_sim.run(d, mcu_sim.parse(d, text), length)
        self.assertEqual(play("150 speed hold 50 for 400", 540).variables[v].value, 50)
        self.assertEqual(play("150 speed hold 50 for 400", 640).variables[v].value, 51)
        self.assertEqual([play("0 SENSOR 300\n100 SENSOR hold 900 for 200\n150 SENSOR 310", t).sampled[key] for t in (90, 250, 400)], [300, 900, 310])
        seen = {play("0 SENSOR 300\n1 SENSOR noise 5", t).sampled[key] for t in range(100, 1000, 100)}
        self.assertTrue(len(seen) > 2 and min(seen) >= 295 and max(seen) <= 305, seen)
        self.assertEqual(play("0 SENSOR 300\n1 SENSOR noise 5", 700).sampled, play("0 SENSOR 300\n1 SENSOR noise 5", 700).sampled)
        self.assertIsNone(play("0 SENSOR 300\n50 SENSOR unknown", 200).sampled[key])
        self.assertEqual([play("100 KEY hold press for 200", t).levels["D2"] for t in (90, 250, 400)], [1, 0, 1])
        for text in ("0 speed hold 5", "0 speed hold 5 for x", "0 KEY noise 5", "0 speed hold hold 1 for 2 for 3"):
            with self.assertRaises(ValueError):
                mcu_sim.parse(d, text)

    def test_deferred_save(self):
        d = make("esp32dev", "Arduino")
        v = variable(d, "speed", keep=True)
        engine = mcu_sim.Engine(d)
        for t in range(10000):
            engine.clock = t
            if t < 1000 and not t % 10:
                engine.set(v, 1 + t // 10)
            if t == 6000:
                engine.set(v, 100)
            engine.poll(t)
        self.assertEqual((engine.writes, engine.stored), (1, {v: 100}))
        again = mcu_sim.Engine(d, 0, engine.stored)
        again.poll(0)
        self.assertEqual(again.variables[v].value, 100)
        plain = make("due")
        variable(plain, "speed", keep=True)
        self.assertTrue(any("no safe place" in e for e in errors(plain)))

    def test_sleep(self):
        d = make("esp32dev", "Arduino", IO18=button(("Press",)), IO19=m.pin_config("Output"))
        key, out = (d["pins"][p]["id"] for p in ("IO18", "IO19"))
        steps = [dict(do="Pulse", target=out, ms=50), dict(do="Sleep", ms=5000), dict(do="Output", target=out, value="On")]
        r = rule(d, dict(type="Start"), steps, name="nap")
        self.assertEqual(errors(d), [])
        timed = mcu_sim.run(d, [], 7000)
        self.assertEqual([e[:3] for e in timed.log if e[1] in ("sleep", "wake")], [(50, "sleep"), (5050, "wake", 0)])
        pressed = mcu_sim.run(d, [(1000, key, 1), (1500, key, 0), (2000, key, 1)], 7000)
        self.assertEqual([e[:3] for e in pressed.log if e[1] == "wake"], [(1000, "wake", 1)])
        # The press that woke the chip is no gesture. The next one is.
        self.assertEqual([e[0] for e in pressed.log if e[1] == "event"], [2030])
        held = mcu_sim.run(d, [(20, key, 1)], 20000)
        self.assertEqual([e[:2] for e in held.log if e[1] in ("sleep", "blocked")], [(10050, "blocked")])
        r["then"][1]["mode"] = "Deep"
        deep = mcu_sim.run(d, [], 6000)
        self.assertEqual([t for t, x in deep.trace if x.startswith("Restart")], [5050])
        for change in (dict(diagnostic=True), dict(board="uno")):
            self.assertTrue(errors(dict(d, **change)))

    def test_calibration_numbers(self):
        idle = [1000 + i % 5 for i in range(40)]
        up = logic.calibrate(idle, [1102] * 40)
        self.assertEqual(up, dict(press=60, release=30, direction="Rising"))
        self.assertEqual(logic.calibrate(idle, [902] * 40)["direction"], "Falling")
        for touched in ([1008] * 40, [1102] * 5, idle):
            with self.assertRaises(ValueError):
                logic.calibrate(idle, touched)

    def test_power_numbers(self):
        states = [dict(name="on", ma=50, ms=100, source="Measured"), dict(name="idle", ma=1, ms=900, source="Measured")]
        b = mcu_power.budget(dict(states=states, battery=1000, usable=59))
        self.assertAlmostEqual(b["average"], 5.9)
        self.assertAlmostEqual(b["hours"], 100)
        states[1]["ma"] = None
        self.assertIsNone(mcu_power.budget(dict(states=states, battery=1000))["hours"])
        for bad in (dict(battery=float("nan")), dict(usable=0), dict(states=[dict(ma=-1)]), dict(states=[dict(ms=0)])):
            with self.assertRaises(ValueError):
                mcu_power.check(bad)

    def test_colours(self):
        steps = colour_steps((255, 255, 0), 100, ["r", "g", "b"])
        self.assertEqual([s["value"] for s in steps], [1000, 1000, 0])
        self.assertEqual([s["value"] for s in colour_steps((255, 255, 255), 100, list("rgbw"))], [0, 0, 0, 1000])


class Sensors(unittest.TestCase):
    def setUp(self):
        self.d = d = make("uno", D2=m.pin_config("Input"), D4=m.pin_config("Output"))
        d["buses"]["I2C"] = dict(pins=["A4", "A5"], rate=100000)
        self.t = variable(d, "temp", known=False)
        self.h = variable(d, "hum", known=False)
        d["components"] = [
            dict(type="DHT22 sensor", pin="D2", value="", driver=True, options=dict(temperature=self.t)),
            dict(type="I2C LCD", pin="I2C", value="0x27", driver=True, options=dict(line1=self.t)),
        ]
        project.fill_ids(d)

    def test_reading_reaches_variable_and_display(self):
        self.assertEqual(errors(self.d), [])
        code = gen.files(self.d)["src/main.cpp"]
        self.assertIn(f"bf_report({mcu_logic_c.number(self.t)}, (bf_part_0.readTemperature()) * 1)", code)
        self.assertIn("bf_show_1(); bench_poll();", code)
        self.assertEqual(logic.where_used(self.d, self.t), ["DHT22 sensor", "I2C LCD"])
        copy = project.duplicate(self.d, "Copy")
        self.assertEqual(copy["components"][0]["options"]["temperature"], copy["variables"][0]["id"])

    def test_wrong_links_are_blocked(self):
        sensor = self.d["components"][0]
        for change, text in (
            (dict(temperature="var_" + "0" * 16), "no longer exists"),
            (dict(temperature=""), "Choose a variable"),
            (dict(humidity=self.t), "separate variable"),
            (dict(interval="500"), "interval"),
            (dict(scale="3"), "Multiply"),
        ):
            trial = json.loads(json.dumps(self.d))
            trial["components"][0]["options"] = {**sensor["options"], **change}
            self.assertTrue(any(text in e for e in errors(trial)), (change, errors(trial)))
        bme = dict(sensor, type="BME280 sensor", pin="I2C", value="0x76", id=project.fresh("component"))
        self.d["components"].append(bme)
        self.assertTrue(any("same variable" in e for e in errors(self.d)))
        bme.update(options=dict(temperature=self.h), value="0x20")
        self.assertTrue(any("0x76" in e for e in errors(self.d)))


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
#include <stdlib.h>
#include <string.h>
#include <stdint.h>
static uint32_t clock_ms; static uint8_t level[8]; static int32_t reading[8], feeling[8];
static uint32_t bf_now(void) { return clock_ms; }
static uint8_t bf_level(uint8_t i) { return level[i]; }
static int32_t bf_sample(uint8_t i) { return reading[i]; }
static int32_t bf_touch_raw(uint8_t i) { return feeling[i]; }
static void bf_write(uint8_t i, uint8_t on) { printf("%lu out %u %u\\n", (unsigned long)clock_ms, i, on); }
static void bf_drive(uint8_t i, int32_t v) { printf("%lu pwm %u %ld\\n", (unsigned long)clock_ms, i, (long)v); }
static void bf_send(const char *t, uint8_t kind, int32_t v) {
  printf("%lu send %s", (unsigned long)clock_ms, t);
  if (kind == 1) printf(" %ld", (long)v);
  puts(kind == 2 ? " unknown" : "");
}
static uint8_t rom[2][268]; static long budget = -1;
static uint16_t bf_load(uint8_t slot, uint8_t *data, uint16_t size) { memcpy(data, rom[slot], size); return size; }
static void bf_save(uint8_t slot, const uint8_t *data, uint16_t size) {
  uint16_t i;
  for (i = 0; i < size; ++i) if (budget < 0 || budget-- > 0) rom[slot][i] = data[i]; else budget = 0;
}
static uint8_t bf_sleep(uint8_t deep, uint32_t ms);
static void bf_say(char kind, uint8_t i, int32_t v) { printf("%lu T %c %u %ld\\n", (unsigned long)clock_ms, kind, i, (long)v); }
#include "bench_logic.h"
static const char *const lines[] = {"go", "go ", "set 7", "set -3", "set", "set 7x", "set 99", "set 1234567890",
  "a line that is much too long to fit into the buffer of the firmware", "reset"};
static void user_event(const bench_event *e) {
  static const char *const extra[] = {"saved", "failed", "sleep", "blocked"};
  if (e->event == BENCH_EVENT_WAKE) { printf("%lu wake %u\\n", (unsigned long)clock_ms, e->state); return; }
  if (e->event > BENCH_EVENT_WAKE) { printf("%lu late %08lx\\n", (unsigned long)clock_ms, (unsigned long)e->id); return; }
  if (e->event > BENCH_EVENT_OVERFLOW) {
    printf("%lu %s\\n", (unsigned long)clock_ms, extra[e->event - BENCH_EVENT_SAVED]); return;
  }
  if (e->event == BENCH_EVENT_OVERFLOW) { printf("%lu overflow\\n", (unsigned long)clock_ms); return; }
  printf("%lu event %08lx %u %u %lu\\n", (unsigned long)clock_ms, (unsigned long)e->id, e->event, e->state,
         (unsigned long)e->ms);
}
static inline void user_action(uint32_t id) { printf("%lu action %08lx\\n", (unsigned long)clock_ms, (unsigned long)id); }
static void show(void) {
  for (unsigned i = 0; i < VARS; ++i) printf(" %ld/%u", (long)bf_variables[i].value, bf_variables[i].known);
  printf("\\n");
}
static int step(void) {
  char kind; unsigned long a; long b;
  if (scanf(" %c %lu %ld", &kind, &a, &b) != 3) return 0;
  {
    if (kind == 'l') level[a] = (uint8_t)b;
    if (kind == 'r') reading[a] = (int32_t)b;
    if (kind == 'f') feeling[a] = (int32_t)b;
    if (kind == 'c') clock_ms = (uint32_t)a;
    if (kind == 'v') bench_set((uint32_t)a, (int32_t)b);
    if (kind == 'x') bench_invalidate((uint32_t)a);
    if (kind == 'm') { const char *p = lines[a]; while (*p) bench_receive(*p++); bench_receive('\\n'); }
  }
  return kind == 'p' ? 2 : 1;
}
static uint8_t bf_sleep(uint8_t deep, uint32_t ms) {
  uint32_t since = clock_ms; uint8_t before[8]; int r;
  (void)deep; memcpy(before, level, 8); show();
  while ((r = step()) != 0) {
    if (r != 2) continue;
    if (memcmp(before, level, 8)) return 1;
    if (ms && clock_ms - since >= ms) return 0;
    show();
  }
  exit(0);
}
int main(void) {
  int r;
  while ((r = step()) != 0) if (r == 2) { bench_poll(); show(); }
  return 0;
}
"""


LINES = ["go", "go ", "set 7", "set -3", "set", "set 7x", "set 99", "set 1234567890"]
LINES += ["a line that is much too long to fit into the buffer of the firmware", "reset"]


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
    flag = variable(d, "flag", type="Yes / No", known=rng.random() < 0.5, keep=True)
    mode = variable(d, "mode", type="State", choices=["a", "b", "c"], keep=rng.random() < 0.5)
    rule(d, dict(type="Message", text="go"), [dict(do="Send", text="ok", source=flag)], id=project.fresh("rule"))
    d["rules"][0]["name"] = "message"
    ids = [project.fresh("rule") for _ in range(9)]
    functions = ids[:2]
    sources = [["ref", x] for x in (*numbers, flag, mode, pid("IO34"))]

    def calc(depth=0):
        if depth > 3 or rng.random() < 0.3:
            return rng.choice(sources + [rng.randint(-9, 99), 2000000000])
        op = rng.choice(list(mcu_expr.SIZES))
        return [op, *(calc(depth + 1) for _ in range(mcu_expr.SIZES[op]))]

    for i in range(2):
        numbers.append(variable(d, f"c{i}", low=-60, high=60, calc=calc()))
        sources.append(["ref", numbers[-1]])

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

    def step(inner=False):
        do = rng.choice([x for x in logic.STEPS[:-1] if x != "Transmit" and (not inner or x != "Call")])
        ms = rng.choice((1, 7, 40, 120))
        if do == "PWM":
            servo = rng.random() < 0.5
            value = rng.randint(1000, 2000) if servo else rng.randint(0, 1000)
            unit = "us" if servo else "percent"
            return dict(do=do, target=pid("IO22" if servo else "IO21"), value=value, unit=unit, ms=rng.choice((0, ms)))
        if do == "Variable":
            if rng.random() < 0.3:
                return dict(do=do, target=mode, op="Set", value=rng.randint(0, 2))
            if rng.random() < 0.3:
                return dict(do=do, target=flag, op="Set", value=rng.randint(0, 1))
            return dict(do=do, target=rng.choice(numbers[:3]), op=rng.choice(("Set", "Add")), value=rng.randint(-9, 9))
        return {
            "Output": dict(do=do, target=pid(rng.choice(digital)), value=rng.choice(("On", "Off", "Toggle"))),
            "Pulse": dict(do=do, target=pid(rng.choice(digital)), ms=ms),
            "Wait": dict(do=do, ms=ms),
            "Check": dict(do=do, when=condition()),
            "Send": dict(do=do, text='say "hi"?', source=rng.choice(["", flag, *numbers])),
            "Save": dict(do=do),
            "Sleep": dict(do=do, mode="Light", ms=rng.choice((0, 40, 300))),
            "Callback": dict(do=do, id=ids[0].replace("rul", "act"), name="shared"),
            "Cancel": dict(do=do, target=rng.choice(ids)),
            "Call": dict(
                do=do, target=rng.choice(functions), wait=rng.random() < 0.7, ms=rng.choice((0, 20, 90)),
                give=[[numbers[0], rng.choice((3, numbers[1], numbers[4]))]] if rng.random() < 0.5 else [],
            ),
        }[do]

    def trigger():
        kind = rng.choice([x for x in logic.TRIGGERS if x not in ("Frame", "Connection")])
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
            "Function": dict(type=kind),
            "State": dict(
                type=kind,
                source=mode,
                event=rng.choice(logic.MOVES),
                value=rng.randint(0, 2),
                ms=rng.choice((1, 60, 200)),
            ),
            "Message": rng.choice((dict(type=kind, text="go"), dict(type=kind, text="set", store=numbers[0]))),
            "Variable": dict(type=kind, source=rng.choice(numbers + [flag])),
        }[kind]

    for i, key in enumerate(ids):
        while True:
            steps = [step(key in functions) for _ in range(rng.randint(1, 5))]
            if logic.busy_steps(steps) and rng.random() < 0.4:
                steps.append(dict(do="Repeat", count=rng.choice((0, 2, 3))))
            r = dict(logic.fresh_rule(d, f"r{i}"), id=key, trigger=trigger(), then=steps, enabled=rng.random() < 0.9)
            if key in functions:
                r.update(trigger=dict(type="Function"), enabled=True)
            r["priority"] = rng.randint(0, 100)
            r["limit"] = rng.choice((0, 0, 60))
            r["policy"] = rng.choice(logic.POLICIES)
            if rng.random() < 0.6:
                r["when"] = condition()
                r["else"] = [step(key in functions) for _ in range(rng.randint(0, 2))]
                r["unavailable"] = [step(key in functions) for _ in range(rng.randint(0, 2))]
            trial = dict(d, rules=d.get("rules", []) + [r])
            # Later rules may be referenced before they exist, so only complete projects are validated.
            later = [
                dict(logic.fresh_rule(trial, x), id=x, **(dict(trigger=dict(type="Function"), enabled=True, then=[dict(do="Wait", ms=1)]) if x in functions else {}))
                for x in ids[i + 1 :]
            ]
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
    variables = [v["id"] for v in d["variables"] if "calc" not in v]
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
        if rng.random() < 0.02:
            yield ("m", rng.randint(0, len(LINES) - 1), 0)
        if rng.random() < 0.004:
            yield ("x", rng.choice(variables), 0)
        yield ("p", 0, 0)


def preview(d, trace):
    """Run a trace through the PC preview and print it like the harness does."""
    engine = mcu_sim.Engine(d)
    outs, dims = list(engine.outputs), list(engine.dimmers)
    pins = [p for p, _, _ in engine.inputs]
    order = mcu_logic_c.Writer(d).traced() if logic.tracing(d) else {}
    lines = []

    def say(t, kind, ident, value):
        if order:
            lines.append(f"{t} T {kind} {order[kind].index(ident)} {value}")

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
        if kind in "vm":
            engine.log.clear()
            engine.set(a, b) if kind == "v" else engine.receive(LINES[a] + "\n")
            for entry in engine.log:
                if entry[1] == "set":
                    say(pending, "V", *entry[2:])
        if kind == "x":
            engine.invalidate(a)
        if kind == "p":
            engine.log.clear()
            engine.poll(pending)
            for entry in engine.log:
                t, what, *rest = entry
                if what == "out":
                    lines.append(f"{t} out {outs.index(rest[0])} {rest[1]}")
                    say(t, "O", *rest)
                if what in ("aim", "set"):
                    say(t, {"aim": "P", "set": "V"}[what], *rest)
                if what == "run":
                    say(t, "R", rest[0], ("then", "else", "unavailable").index(rest[1]) + 1)
                if what == "pwm":
                    lines.append(f"{t} pwm {dims.index(rest[0])} {rest[1]}")
                if what == "event":
                    event = logic.EVENTS.index(rest[1]) + 1
                    lines.append(f"{t} event {rest[0][4:12]} {event} {rest[2]} {rest[3]}")
                    say(t, "E", rest[0], event)
                if what == "late":
                    lines.append(f"{t} late {rest[0][4:12]}")
                if what == "action":
                    lines.append(f"{t} action {rest[0][4:12]}")
                if what in ("overflow", "saved", "sleep", "blocked"):
                    lines.append(f"{t} {what}")
                if what in ("send", "wake"):
                    lines.append(f"{t} {what} {rest[0]}")
            lines.append("".join(f" {v.value}/{v.known}" for v in engine.variables.values()))
    return lines


STORAGE = """
static void user_event(const bench_event *e) { (void)e; }
static inline void user_action(uint32_t id) { (void)id; }
static void restart(void) {
  bf_started = 0; bf_slot = bf_locked = bf_dirty = bf_failed = 0; bf_generation = 0;
  for (int k = 0; k < 2; ++k) {
    bf_saves[k] = 0; bf_saved[k] = 0; bf_variables[bf_kept[k]].value = 0; bf_variables[bf_kept[k]].known = 1;
  }
  clock_ms += 5; bench_poll();
}
static int pair(int a, int b) { return bf_variables[0].value == a && bf_variables[1].value == b; }
static void put(int a, int b) { bf_set(0, a); bf_set(1, b); clock_ms += 3000; bench_poll(); }
int main(void) {
  int cut, bad = 0, complete = 0;
  uint8_t copy[2][268];
  memset(rom, 0xff, sizeof rom);
  restart(); bad += !pair(0, 0);
  put(1, 2); put(3, 4); put(5, 6);
  restart(); bad += !pair(5, 6);
  memcpy(copy, rom, sizeof rom);
  for (cut = 0; cut <= 28; ++cut) {
    memcpy(rom, copy, sizeof rom); restart();
    budget = cut; put(7, 8); budget = -1;
    restart();
    if (pair(7, 8)) ++complete; else bad += !pair(5, 6);
    put(9, 10); restart(); bad += !pair(9, 10);
  }
  bad += complete != 1;
  rom[0][2] = 9; memcpy(copy, rom, sizeof rom); /* A later version is left alone. */
  restart(); put(11, 12); bad += memcmp(copy, rom, sizeof rom) != 0;
  printf("%d", bad);
  return 0;
}
"""


@unittest.skipUnless(shutil.which("gcc") and shutil.which("g++"), "needs a host compiler")
class Firmware(unittest.TestCase):
    def test_matches_the_preview(self):
        with TemporaryDirectory() as tmp, ThreadPoolExecutor(4) as pool:
            seen = set().union(*pool.map(lambda seed: self.compare(seed, Path(tmp) / str(seed)), range(48)))
        self.assertLessEqual({"out", "pwm", "event", "action", "overflow", "saved", "sleep", "wake", "send", "T", "late"}, seen)

    def test_storage_survives_power_loss_at_every_byte(self):
        d = make("esp32dev", "Arduino")
        for name in "ab":
            variable(d, name, keep=True)
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            (folder / "bench_logic.h").write_text(mcu_logic_c.generate(d))
            head = HARNESS.split("static uint8_t bf_sleep")[0]
            (folder / "main.c").write_text(head + '#include "bench_logic.h"\n' + STORAGE)
            exe = folder / "run.exe"
            built = subprocess.run(
                [shutil.which("gcc"), "-Wall", "-o", str(exe), str(folder / "main.c")], capture_output=True, text=True
            )
            self.assertEqual(built.returncode, 0, built.stderr[:2000])
            self.assertEqual(subprocess.run([str(exe)], capture_output=True, text=True).stdout, "0")

    def compare(self, seed, folder):
        rng = random.Random(seed)
        d = random_project(rng)
        if seed % 3 == 0:
            d.update(trace=True, diagnostic=True)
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


class Shared(unittest.TestCase):
    """Phase 18: calculations, functions, time limits and tasks."""

    def calculate(self, text, **values):
        tree = mcu_expr.parse(text, {k: k for k in values})
        self.assertEqual(mcu_expr.parse(mcu_expr.text(tree, str), {k: k for k in values}), tree, text)
        return mcu_expr.value(tree, values.get)

    def test_calculations(self):
        for text, result in (
            ("2 + 3 * 4", 14), ("(2 + 3) * 4", 20), ("10 - (4 - 1)", 7), ("-7 / 2", -3), ("-7 % 2", -1), ("1 / 0", None),
            ("2000000000 * 2", None), ("map(a, 0, 1023, 0, 5000)", 2502), ("if(a > 500, 1, 2)", 1), ("not a", 0),
            ("u + 1", None), ("fallback(u, 9)", 9), ("known(u) or a", 1), ("0 and u", 0), ("min(a, 3) == 3 and max(1, 2) != 1", 1), ("-a", -512),
        ):
            self.assertEqual(self.calculate(text, a=512, u=None), result, text)
        for text in ("", "1 +", "(1", "min(1)", "b", "1 2", "a = 1", "99999999999"):
            with self.assertRaises(ValueError, msg=text):
                self.calculate(text, a=1)

    def test_rename_and_loops(self):
        d = make(D4=m.pin_config("Output"))
        a = variable(d, "raw")
        b = variable(d, "twice", high=300, calc=["*", 2, ["ref", a]])
        d["variables"][0]["name"] = "sensor"
        self.assertEqual(errors(d), [])
        self.assertEqual(logic.calculation(d, d["variables"][1]), "2 * sensor")
        self.assertEqual(logic.where_used(d, a), ["twice"])
        copy = project.duplicate(d, "copy")
        self.assertEqual(logic.calculation(copy, copy["variables"][1]), "2 * sensor")
        self.assertNotIn(a, project.references(copy))
        engine = mcu_sim.Engine(d)
        engine.set(a, 21)
        engine.poll(1)
        self.assertEqual(engine.read(b), (1, 42))
        engine.invalidate(a)
        engine.poll(2)
        self.assertEqual(engine.read(b)[0], 0)
        d["variables"][0]["calc"] = ["+", 1, ["ref", b]]
        self.assertIn("need each other", " ".join(errors(d)))

    def shared(self, wait=True, ms=0, limit=0):
        d = make(D2=button(("Press",)), D3=button(("Press",)), D4=m.pin_config("Output"))
        pin = lambda p: d["pins"][p]["id"]
        speed = variable(d, "speed")
        f = rule(d, dict(type="Function"), [dict(do="Pulse", target=pin("D4"), ms=500)], name="blink", policy="Queue", limit=limit)
        for p in ("D2", "D3"):
            call = dict(do="Call", target=f["id"], give=[[speed, 7]], wait=wait, ms=ms)
            rule(d, dict(type="Button", source=pin(p), event="Press"), [call, dict(do="Send", text=p)], name="on" + p)
        return d, f

    def lines(self, d, script, length=3000):
        return mcu_sim.run(d, mcu_sim.parse(d, script), length)

    def test_two_events_share_a_function(self):
        d, f = self.shared()
        self.assertEqual(errors(d), [])
        log = [e for e in self.lines(d, "10 D2 press\n900 D3 press").log if e[1] in ("out", "send")]
        self.assertEqual([(e[1], e[-1]) for e in log], [("out", 1), ("out", 0), ("send", "D2"), ("out", 1), ("out", 0), ("send", "D3")])

    def test_limits(self):
        d, f = self.shared(ms=200)
        log = self.lines(d, "10 D2 press").log
        self.assertEqual([e[0] for e in log if e[1] == "late"], [240])
        self.assertFalse(any(e[1] == "send" for e in log))
        self.assertEqual([e[-1] for e in log if e[1] == "out"], [1, 0])  # Cancelling ends the pulse.
        d, f = self.shared(wait=False, limit=100)
        self.assertEqual(sum(e[1] == "late" for e in self.lines(d, "10 D2 press").log), 1)
        self.assertIn("BENCH_EVENT_LATE", mcu_logic_c.generate(d))

    def test_call_mistakes(self):
        d, f = self.shared()
        f["then"].append(dict(do="Call", target=f["id"]))
        self.assertIn("Functions call each other", " ".join(errors(d)))
        d, f = self.shared()
        f["enabled"] = False
        self.assertIn("disabled", " ".join(errors(d)))

    def test_tasks(self):
        d = make()
        token = project.token(d)
        d["tasks"] = [dict(name="fast", ms=10, budget=2000), dict(name="slow", ms=100, budget=30000)]
        self.assertEqual(errors(d), [])
        self.assertNotEqual(project.token(d), token)
        self.assertIn("runs will be missed", " ".join(x[2] for x in m.validate(d)))
        self.assertAlmostEqual(mcu_tasks.load(d), 50)
        runs = mcu_tasks.planned(d, 200)
        self.assertTrue(all(a[2] <= b[1] for a, b in zip(runs, runs[1:])))
        files = gen.files(d)
        self.assertIn("BENCH_TASK_FAST", files["src/user.h"])
        self.assertNotIn("xTaskCreate", files["src/main.cpp"])
        d["tasks"][0]["core"] = 1
        self.assertIn("ESP32", " ".join(errors(d)))
        e = make("esp32dev", "Arduino")
        e["tasks"] = [dict(name="fast", ms=10, core=1, watchdog=True)]
        self.assertEqual(errors(e), [])
        self.assertIn("xTaskCreatePinnedToCore", gen.files(e)["src/main.cpp"])
        c3 = make("esp32-c3-devkitm-1", "ESP-IDF")
        c3["tasks"] = [dict(name="fast", ms=5, core=1)]
        self.assertEqual(sum("Task fast" in x for x in errors(c3)), 2)

    @unittest.skipUnless(shutil.which("gcc"), "needs a host compiler")
    def test_cooperative_tasks_across_the_clock_wrap(self):
        d = make()
        d["tasks"] = [dict(name="a", ms=10), dict(name="b", ms=25, once=True)]
        head, body = mcu_tasks.generate(d)
        body = body.replace("micros()", "clock_ms")
        with TemporaryDirectory() as tmp:
            source = Path(tmp) / "t.c"
            source.write_text(
                "#include <stdio.h>\n#include <stdint.h>\nstatic uint32_t clock_ms = 4294967290u; static int n[2];\n"
                "static uint32_t bf_now(void) { return clock_ms; }\n" + head + "\nstatic void user_task(uint8_t i) { ++n[i]; }\n" + body
                + "\nint main(void) { int i; for (i = 0; i <= 100; ++i) { bench_tasks(); ++clock_ms; } clock_ms += 34; bench_tasks();"
                ' printf("%d %d %u", n[0], n[1], (unsigned)bench_task_states[0].missed); return 0; }'
            )
            exe = Path(tmp) / "t.exe"
            subprocess.run([shutil.which("gcc"), "-Wall", "-Wextra", "-Werror", "-o", str(exe), str(source)], check=True)
            self.assertEqual(subprocess.run([str(exe)], capture_output=True, text=True).stdout, "11 1 2")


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
        variable(d, "mode", type="State", choices=["a", "b"])
        rule(d, dict(type="Start"), [dict(do="Wait", ms=5)], name="other")
        d["buses"]["UART2"] = dict(pins=["IO17", "IO16"], rate=9600, mode=0)
        d["links"] = [dict(mcu_link.fresh(d), messages=[dict(name="a"), dict(name="b", code=2, send=True)]), dict(mcu_link.fresh(d), name="net", kind="MQTT", bus="MQTT", messages=[])]
        project.fill_ids(d)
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
            if do == "Transmit":
                step["target"] = d["links"][0]["messages"][1]["id"]
            if do == "Call":
                step["target"] = rule(d, dict(type="Function"), [dict(do="Wait", ms=5)], name="shared")["id"]
            if do in ("Variable", "Cancel"):
                step["target"] = d["variables" if do == "Variable" else "rules"][0]["id"]
            with patch.object(tk.Misc, "grab_set"):
                dialog = StepDialog(editor, d, step)
            if do == "Callback":
                dialog.form.vars["name"].set("beep")
            dialog.accept()
            self.assertEqual(dialog.result["do"], do)
        self.assertEqual(self.errors, [])

    def test_calculation_and_task_editors(self):
        ui = self.ui
        d = make("uno", A0=m.pin_config("ADC", label="LIGHT"))
        variable(d, "level")
        self.load(d)
        dialog = VariableDialog(ui, logic.fresh_variable(ui.data, "scaled"))
        dialog.form.vars["calc"].set("map(light, 0, 1023, 0, nothing)")
        dialog.accept()
        self.assertIn("nothing", self.errors.pop())
        dialog.form.vars["calc"].set("map(light, 0, 1023, 0, 100) + level")
        dialog.form.vars["digits"].set("1")
        dialog.accept()
        v = ui.data["variables"][1]
        self.assertEqual(logic.calculation(ui.data, v), "map(LIGHT, 0, 1023, 0, 100) + level")
        self.assertEqual(logic.value_text(ui.data, v["id"], -5), "-0.5")
        view = LogicWindow(ui)
        dialog = TaskDialog(ui)
        dialog.form.vars["budget"].set("2000")
        dialog.accept()
        view.refresh()
        self.assertEqual(view.tasks.set("0", "name"), "task")
        view.tasks.selection_set("0")
        view.delete_task()
        self.assertNotIn("tasks", ui.data)
        self.assertEqual(self.errors, [])
        view.close()

    def test_touch_calibration(self):
        ui = self.ui
        self.load(dict(make("esp32dev", IO4=dict(m.pin_config("Touch"), button=dict(logic.BUTTON))), diagnostic=True))
        ui.select("IO4")
        dialog = CalibrateDialog(ui, "IO4")
        dialog.record("idle")
        self.assertIn("Live test", self.errors.pop())
        for state, values in (("idle", range(800, 804)), ("touched", range(400, 404))):
            dialog.state = state
            for i in range(40):
                dialog.take(f"BF1 IO4={values[i % 4]}")
            dialog.take("BF1 IO5=7")
        dialog.finish("")
        dialog.accept()
        self.assertEqual(ui.data["pins"]["IO4"]["touch"]["direction"], "Falling")
        self.assertEqual(errors(ui.data), [])
        self.assertIsNone(ui.calibration)

    def test_power_budget(self):
        self.load(make())
        token = gen.token(self.ui.data)
        dialog = PowerDialog(self.ui)
        for name, ma, ms in (("On", "50", "100"), ("Idle", "", "900")):
            for key, value in (("name", name), ("ma", ma), ("ms", ms)):
                dialog.vars[key].set(value)
            dialog.add()
        self.assertIn("Idle is unknown", dialog.note.cget("text"))
        dialog.view.selection_set("1")
        self.root.update()
        dialog.vars["ma"].set("1")
        dialog.update()
        self.assertIn("5.9 mA", dialog.note.cget("text"))
        dialog.accept()
        self.assertEqual(self.errors, [])
        self.assertEqual(gen.token(self.ui.data), token)
        self.assertEqual(m.decode(json.dumps(self.ui.data)), self.ui.data)

    def test_diagram(self):
        d = make(D2=button(), D4=m.pin_config("Output"))
        key, out = (d["pins"][p]["id"] for p in ("D2", "D4"))
        on, off = (dict(do="Output", target=out, value=x) for x in ("On", "Off"))
        when = dict(left=key, op="is", right=1)
        steps = [on, dict(do="Wait", ms=5), dict(do="Repeat", count=3)]
        rule(d, dict(type="Start"), steps, name="blink", when=when, **{"else": [off]})
        nodes, links = logic.diagram(d, d["rules"][0])
        self.assertEqual([n["at"][0] for n in nodes], ["trigger", "when", "then", "then", "then", "else"])
        self.assertEqual([x[2] for x in links if x[2]], ["True", "False"])
        self.assertIn((4, 2, ""), links)
        self.load(d)
        window = self.ui.rules()
        self.assertEqual({tuple(at) for at in window.boxes.values()}, {n["at"] for n in nodes})
        self.assertEqual(window.drawn.get(), "blink")
        window.close()

    def test_drawing(self):
        d = make(D2=button(), D4=m.pin_config("Output"))
        key, out = (d["pins"][p]["id"] for p in ("D2", "D4"))
        on, off = (dict(do="Output", target=out, value=x) for x in ("On", "Off"))
        wait = dict(do="Wait", ms=5)
        rule(d, dict(type="Start"), [on, wait], name="blink", when=dict(left=key, op="is", right=1))
        self.load(d)
        for win in (self.ui.app.root, self.ui.win):  # A tool window has a size only while its owner is shown.
            win.attributes("-alpha", 0)
            win.deiconify()
        view = self.ui.rules()
        view.tabs.select(1)
        view.win.update()
        c = view.diagram
        steps = lambda branch: [(s["do"], s.get("value", "")) for s in self.ui.data["rules"][0].get(branch, [])]

        def at(x, y):
            return SimpleNamespace(x=int(x - c.canvasx(0)), y=int(y), x_root=int(x - c.canvasx(0)) + c.winfo_rootx(), y_root=int(y) + c.winfo_rooty())

        def box(mark):
            x1, y1, x2, y2 = c.coords(next(i for i, a in view.boxes.items() if a == mark and c.type(i) == "rectangle"))
            return at((x1 + x2) / 2, (y1 + y2) / 2)

        def carry(start, slot):
            view.pick_box(box(start))
            x, y = next((x, y) for b, k, x, y in view.slots if (b, k) == slot)
            c.xview_moveto(max(0, x - 300) / float(c.cget("scrollregion").split()[2]))
            view.drag(at(x, y + 20))
            self.assertTrue(c.find_withtag("drop"), (c.winfo_width(), c.winfo_height(), c.canvasx(0), x, y, view.dragged, view.slots))
            view.drop(at(x, y + 20))

        self.assertEqual([x[:2] for x in view.slots], [("then", 0), ("then", 1), ("then", 2), ("else", 0), ("unavailable", 0)])
        carry(("then", 0), ("then", 2))
        self.assertEqual(steps("then"), [("Wait", ""), ("Output", "On")])
        carry(("then", 0), ("else", 0))
        self.assertEqual((steps("then"), steps("else")), ([("Output", "On")], [("Wait", "")]))
        self.assertEqual(view.marked, ("else", 0))
        view.pick_box(box(("else", 0)))  # A click without moving changes nothing.
        view.drop(box(("else", 0)))
        self.assertEqual(steps("else"), [("Wait", "")])
        result = {}
        view.win.wait_window = lambda win: (result.update(title=win.title()), win.children["!frame"].winfo_exists(), result["fn"](), None)[-1]
        opened = []
        real = bench_mcu_logic.StepDialog
        self.addCleanup(setattr, bench_mcu_logic, "StepDialog", real)
        bench_mcu_logic.StepDialog = lambda *a: opened.append(real(*a)) or opened[-1]
        result["fn"] = lambda: opened[-1].accept()
        view.dragged = ("new", "Output", -500, -500)
        x, y = next((x, y) for b, k, x, y in view.slots if (b, k) == ("else", 1))
        view.drop(at(x, y + 20))
        self.assertEqual([s[0] for s in steps("else")], ["Wait", "Output"])
        view.nudge(-1)
        self.assertEqual([s[0] for s in steps("else")], ["Output", "Wait"])
        view.climb(-1)
        self.assertEqual(view.marked, ("trigger", 0))
        view.walk(1)
        view.walk(1)
        self.assertEqual(view.marked, ("then", 0))
        view.delete_step()
        self.assertEqual((steps("then"), view.marked), ([], ("trigger", 0)))
        view.palette.activate(logic.STEPS.index("Transmit"))
        view.insert_step()
        self.assertIn("no message to send", self.errors.pop())
        view.marked = ("else", 0)
        view.palette.activate(logic.STEPS.index("Wait"))
        view.insert_step()
        self.assertEqual([s[0] for s in steps("else")], ["Output", "Wait", "Wait"])
        self.assertEqual(self.errors, [])
        self.ui.history(False)
        self.assertEqual([s[0] for s in steps("else")], ["Output", "Wait"])
        view.close()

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
