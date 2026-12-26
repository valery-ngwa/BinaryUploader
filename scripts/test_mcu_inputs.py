"""Encoders, keypads and touch sliders: the C code compared with the simulation, and the editor."""

import json
import random
import shutil
import subprocess
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

import mcu_codegen as gen
import mcu_inputs as inputs
import mcu_logic as logic
import mcu_logic_c
import mcu_model as m
import mcu_project as project
import mcu_sim
import test_mcu_logic
from bench_mcu_inputs import InputDialog
from mcu_devices import BOARDS

TURN = (0, 1, 3, 2)


def knob(board="uno", fw="Arduino", pins=("D2", "D3"), **settings):
    d = dict(m.new(board), framework=fw)
    for p in pins:
        d["pins"][p] = m.pin_config("Input", pull="Up")
    project.fill_ids(d)
    x = dict(kind="Encoder", pins=[d["pins"][p]["id"] for p in pins], **settings)
    d["variables"] = [dict(logic.fresh_variable(d, "level"), high=12, input=x)]
    return project.fill_ids(d)


def keypad(board="uno", fw="Arduino", rows=("D2", "D3"), columns=("D4", "D5", "D6")):
    d = knob(board, fw, (*rows, *columns))
    d["variables"][0]["input"].update(kind="Keypad", rows=len(rows))
    return d


def strip(kind="Slider", board="esp32dev", pins=("IO4", "IO13", "IO14", "IO27"), direction="Falling", **settings):
    d = dict(m.new(board), framework="Arduino")
    for p in pins:
        d["pins"][p] = dict(m.pin_config("Touch"), touch=dict(press=20, release=8, direction=direction))
    project.fill_ids(d)
    x = dict(kind=kind, pins=[d["pins"][p]["id"] for p in pins], **settings)
    d["variables"] = [dict(logic.fresh_variable(d, "level"), input=x)]
    return project.fill_ids(d)


def errors(d):
    return [t for level, _, t in m.validate(d) if level == "Error"]


class Rules(unittest.TestCase):
    def test_preview_lines(self):
        def value(d, text, length=1500):
            e = mcu_sim.run(d, mcu_sim.parse(d, text), length)
            return next(iter(e.variables.values())).value

        for settings in ({}, dict(pulses=2), dict(pulses=1)):
            d = knob(**settings)
            self.assertEqual([value(d, x) for x in ("5 level turn 5", "5 level turn 5\n5 level turn -2", "5 level turn 5\n300 level turn 100")], [5, 3, 12], settings)
        self.assertEqual(value(knob(reverse=True, wrap=True), "5 level turn 1"), 12)
        d = keypad()
        self.assertEqual([value(d, "100 level press 5\n300 level release 5", t) for t in (250, 450)], [5, 0])
        for direction in ("Falling", "Rising"):
            for kind, wanted in (("Slider", (0, 50, 100)), ("Wheel", (0, 50, 0))):
                d = strip(kind, direction=direction, smooth=0)
                found = [value(d, f"700 level touch {n}") for n in (0, 50, 100)]
                high = d["variables"][0]["high"]
                for a, b in zip(found, wanted):
                    self.assertLessEqual(abs(a - b * high / 100), high / 50, (kind, direction, found))
        for d, text in ((knob(), "touch 5"), (knob(), "turn x"), (keypad(), "press 7"), (strip(), "touch 101"), (knob(), "hold turn 5 for 9")):
            with self.assertRaises(ValueError):
                mcu_sim.parse(d, "0 level " + text)

    def test_encoder(self):
        d = knob()
        self.assertEqual(errors(d), [])
        e, v = mcu_sim.Engine(d), d["variables"][0]["id"]
        now = 0

        def turn(steps):
            nonlocal now
            for _ in range(abs(steps)):
                state = next(i for i, s in enumerate(TURN) if s == e.levels["D2"] | e.levels["D3"] << 1)
                s = TURN[(state + (1 if steps > 0 else -1)) % 4]
                e.levels.update(D2=s & 1, D3=s >> 1)
                now += 1
                e.poll(now)
            return e.variables[v].value

        e.poll(0)
        self.assertEqual([turn(4), turn(4), turn(3), turn(-3), turn(-4)], [1, 2, 2, 2, 1])
        self.assertEqual((turn(-40), turn(80)), (0, 12))

    def test_keypad(self):
        d = keypad()
        self.assertEqual(errors(d), [])
        e, v = mcu_sim.Engine(d), d["variables"][0]["id"]
        seen = []
        for now in range(0, 700):
            e.keys = {(v, k) for k, a, b in ((2, 50, 300), (5, 150, 400), (1, 500, 510)) if a <= now < b}
            e.poll(now)
            if not seen or seen[-1] != e.variables[v].value:
                seen.append(e.variables[v].value)
        self.assertEqual(seen, [0, 2, 5, 0])  # The second key counts after the first was released. A short bounce does not.

    def test_wheel_wraps_and_two_fingers_are_unclear(self):
        d = strip("Wheel", smooth=0)
        e, v = mcu_sim.Engine(d), d["variables"][0]["id"]
        pads = ("IO4", "IO13", "IO14", "IO27")

        def touch(*strength):
            for p, s in zip(pads, strength):
                e.readings[p] = 100 - s
            for _ in range(10):
                e.poll(e.clock + 20)
            return e.variables[v].value if e.variables[v].known else None

        touch(0, 0, 0, 0)
        self.assertEqual([touch(40, 0, 0, 0), touch(0, 40, 0, 0), touch(20, 0, 0, 40)], [0, 25, 84])
        self.assertIsNone(touch(40, 0, 40, 0))
        self.assertEqual(touch(0, 0, 40, 0), 50)
        self.assertEqual(touch(0, 0, 0, 0), 50)

    def test_checks(self):
        for d, text in (
            (knob(pins=("D2",)), "pins A and B"), (keypad(rows=()), "1 to 8 rows"), (strip("Wheel", pins=("IO4", "IO13")), "3 to 12 pads"),
            (knob(step=99), "step inside the range"), (knob(pulses=3), "1, 2 or 4 pulses"),
        ):
            self.assertIn(text, " ".join(errors(d)))
        d = keypad()
        d["variables"][0]["high"] = 5
        self.assertIn("the 6 keys", " ".join(errors(d)))
        d = knob()
        d["pins"]["D2"]["button"] = dict(logic.BUTTON)
        self.assertIn("cannot share this pin", " ".join(errors(d)))
        d["pins"].pop("D2")
        self.assertIn("choose a pin for A", " ".join(errors(d)))
        with self.assertRaises(ValueError):
            m.decode(json.dumps({**knob(), "variables": [dict(knob()["variables"][0], input=dict(kind="Lever"))]}))

    def test_every_framework_writes_it(self):
        for board, b in BOARDS.items():
            for fw in b.frameworks:
                free = [p for p in b.pins if p not in b.reserved and "Input" in b.modes(p, fw) and p not in b.input_only and p not in b.warning][:5]
                d = keypad(board, fw, free[:2], free[2:])
                for p in free:
                    d["pins"][p]["pull"] = "Up" if "Up" in m.pulls(b, p) else "Floating"
                with self.subTest(board=board, fw=fw):
                    self.assertEqual(errors(d), [])
                    self.assertIn("bf_keys(0, 0, 0, 2, 3, 0);", gen.files(d)["src/bench_logic.h"])


HARNESS = r"""
#include <stdio.h>
#include <stdint.h>
static uint32_t clock_ms; static int32_t pin[16]; static uint8_t keys[8][8], driven[8];
static uint8_t bf_rows_used, bf_row_first;
static uint32_t bf_now(void) { return clock_ms; }
static int32_t bf_pin(uint8_t i);
static void bf_row(uint8_t i, uint8_t on) { driven[i] = on; }
static void bf_settle(void) {}
#include "bench_logic.h"
static void user_event(const bench_event *e) { (void)e; }
static inline void user_action(uint32_t id) { (void)id; }
static int32_t bf_pin(uint8_t i) {
  if (!ROWS) return pin[i];
  for (int r = 0; r < ROWS; ++r) if (driven[r] && keys[r][i - ROWS]) return 0;
  return 1;
}
int main(void) {
  char k; long a, b;
  (void)bf_rows_used; (void)bf_row_first;
  while (scanf(" %c %ld %ld", &k, &a, &b) == 3) {
    if (k == 'p') pin[a] = (int32_t)b;
    if (k == 'k') keys[(a - 1) / COLUMNS][(a - 1) % COLUMNS] = (uint8_t)b;
    if (k == 'c') { clock_ms = (uint32_t)a; bench_poll(); printf("%ld %u\n", (long)bf_variables[0].value, bf_variables[0].known); }
  }
  return 0;
}
"""


@unittest.skipUnless(shutil.which("g++"), "needs g++")
class Firmware(unittest.TestCase):
    def compare(self, d, seed):
        rng = random.Random(seed)
        x = inputs.full(d["variables"][0]["input"])
        kind, n, v = x["kind"], len(x["pins"]), d["variables"][0]["id"]
        self.assertEqual(errors(d), [])
        e = mcu_sim.Engine(d)
        pins = {c["id"]: p for p, c in d["pins"].items()}
        own = [pins[p] for p in x["pins"]]
        script, wanted, now, state = [], [], 4294960000, 0
        for i in range(n):
            script.append(f"p {i} {1 if kind == 'Encoder' else 500}")
            e.readings[own[i]] = 500
        for _ in range(4000):
            now = (now + rng.choice((1, 3, 7))) % (1 << 32)
            if kind == "Encoder" and rng.random() < 0.6:
                state = (state + rng.choice((1, 1, 1, -1, 2) if now // 3000 % 2 else (-1, -1, -1, 1))) % 4
                for i, value in enumerate((TURN[state] & 1, TURN[state] >> 1)):
                    script.append(f"p {i} {value}")
                    e.levels[own[i]] = value
            elif kind == "Keypad" and rng.random() < 0.05:
                down = sorted(k for _, k in e.keys)
                key = rng.choice(down) if down and rng.random() < 0.7 else rng.randint(1, x["rows"] * (n - x["rows"]))
                e.keys ^= {(v, key)}
                script.append(f"k {key} {int((v, key) in e.keys)}")
            elif kind in ("Slider", "Wheel") and rng.random() < 0.05:
                spot = rng.uniform(-1, n) if rng.random() < 0.7 else None
                for i in range(n):
                    push = 0 if spot is None else max(0, int(60 * (1 - abs(i - spot))))
                    push = push if rng.random() < 0.95 else 45
                    value = 500 + rng.randint(-3, 3) + (push if d["pins"][own[i]]["touch"]["direction"] == "Rising" else -push)
                    script.append(f"p {i} {value}")
                    e.readings[own[i]] = value
            script.append(f"c {now} 0")
            e.poll(now)
            wanted.append(f"{e.variables[v].value} {e.variables[v].known}")
        with TemporaryDirectory() as tmp:
            Path(tmp, "bench_logic.h").write_text(mcu_logic_c.generate(d), encoding="utf8")
            source = Path(tmp, "t.cpp")
            row = x["rows"] if kind == "Keypad" else 0
            source.write_text(f"#define ROWS {row}\n#define COLUMNS {max(1, n - row)}\n" + HARNESS, encoding="utf8")
            exe = str(source.with_suffix(".exe"))
            built = subprocess.run(["g++", "-Wall", "-Wextra", "-Werror", "-Wno-unused-function", str(source), "-o", exe], capture_output=True, text=True)
            self.assertEqual(built.returncode, 0, built.stderr[:3000])
            out = subprocess.run([exe], input="\n".join(script), capture_output=True, text=True).stdout.splitlines()
        for i, (a, b) in enumerate(zip(out, wanted)):
            self.assertEqual(a, b, (seed, i))
        self.assertEqual(len(out), len(wanted))
        self.assertGreater(len(set(wanted)), 3)

    def test_encoder(self):
        for seed, extra in enumerate((dict(), dict(wrap=True, pulses=2), dict(reverse=True, step=3, pulses=1))):
            self.compare(knob(**extra), seed)

    def test_keypad(self):
        self.compare(keypad(), 1)
        self.compare(keypad(rows=("D2", "D3", "D4", "D5"), columns=("D6", "D7", "D8")), 2)

    def test_touch(self):
        self.compare(strip(), 1)
        self.compare(strip("Wheel", reverse=True, smooth=2, move=3), 2)
        self.compare(strip("Wheel", board="esp32-s3-devkitc-1", pins=("IO4", "IO5", "IO6"), direction="Rising", smooth=0, release="Unknown"), 3)


class Window(test_mcu_logic.Editors):
    def test_dialog(self):
        ui = self.ui
        d = knob()
        del d["variables"][0]["input"]
        self.load(d)
        ident = d["variables"][0]["id"]
        dialog = InputDialog(ui, ident)
        dialog.form.vars["pins"].set("D2, nine")
        dialog.accept()
        self.assertIn("nine", self.errors.pop())
        dialog.form.vars["pins"].set("D2, D3")
        dialog.form.vars["reverse"].set(True)
        dialog.accept()
        self.assertEqual(self.errors, [])
        self.assertEqual(ui.data["variables"][0]["input"], dict(kind="Encoder", pins=[d["pins"][p]["id"] for p in ("D2", "D3")], reverse=True))
        dialog = InputDialog(ui, ident)
        self.assertEqual(dialog.form.vars["pins"].get(), "D2, D3")
        dialog.remove()
        self.assertNotIn("input", ui.data["variables"][0])
        self.assertEqual(self.errors, [])


for name in dir(test_mcu_logic.Editors):
    if name.startswith("test_") and name not in vars(Window):
        setattr(Window, name, None)


if __name__ == "__main__":
    unittest.main()
