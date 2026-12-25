"""Measurements: known reference values, filters, quality, records, and generated C against the Python version."""

import random
import shutil
import subprocess
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory

import mcu_logic as logic
import mcu_logic_c
import mcu_measure as measure
import mcu_model as m
import mcu_project as project
import mcu_sim
import test_mcu_logic
from bench_mcu_measure import MeasureDialog, ThermistorDialog
from test_mcu_link import errors, make, rule, variable, warnings


def run(settings, readings):
    meter = measure.Meter(settings)
    out = []
    for x in readings:
        keep, value = meter.feed(x)
        out.append("keep" if keep else value)
    return out, meter


def sensor(**settings):
    d = make(IO34=m.pin_config("ADC"))
    del d["links"]
    source = d["pins"]["IO34"]["id"]
    v = variable(d, "temperature", -400, 1250, measure=dict(measure.MEASURE, source=source, **settings))
    return d, v


class Curves(unittest.TestCase):
    def test_reference_points_and_between(self):
        points = [[100, 0], [200, 1000], [400, 1500]]
        for x, y in ((100, 0), (150, 500), (200, 1000), (333, 1333), (400, 1500), (99, None), (401, None)):
            self.assertEqual(measure.curve(points, "Unknown", x), y)
        self.assertEqual(measure.curve(points, "Hold the end", 9), 0)
        self.assertEqual(measure.curve(points, "Extend the line", 50), -500)
        self.assertEqual(measure.curve([[0, 0], [3, -2]], "Unknown", 1), -1)  # -0.67 is nearest to -1.

    def test_fit_and_residuals(self):
        samples = [(100, 10), (200, 20), (300, 33), (400, 40)]
        points = measure.fit(samples)
        self.assertTrue(all(abs(r[3]) <= 2 for r in measure.residuals(samples, points)))
        self.assertEqual(measure.fit([(1, 10), (1, 20), (5, 30)], 3), [[1, 15], [5, 30]])
        with self.assertRaises(ValueError):
            measure.fit([(1, 2), (1, 3)])

    def test_thermistor(self):
        points = measure.thermistor(4095, 10000, 10000, 3950, -20, 100)
        self.assertLess(abs(measure.curve(points, "Unknown", 2048) - 250), 6)  # Half the supply is 25 degrees.
        self.assertEqual(list(measure.problems(dict(points=points))), [])

    def test_mistakes(self):
        for change, text in (
            (dict(points=[[1, 2], [1, 3]]), "same raw value"), (dict(points=[[5, 2], [1, 3]]), "rising order"), (dict(points=[[1, 2]]), "2 to 16"),
            (dict(filter="Median", size=4), "odd size"), (dict(low=5, high=5), "plausible range"),
        ):
            self.assertIn(text, " ".join(measure.problems(change)))
            self.assertIn(text, " ".join(errors(sensor(**change)[0])))
        self.assertIn("always rise", warnings(sensor(points=[[0, 1], [5, 9], [4095, 2]])[0]))


class Filters(unittest.TestCase):
    def test_filters(self):
        self.assertEqual(run(dict(filter="Average", size=4), [10, 20, 30, 41, 41])[0], [None, None, None, 25, 33])
        self.assertEqual(run(dict(filter="Median", size=3), [10, 900, 11, 12, 13])[0], [None, None, 11, 12, 12])
        slow = run(dict(filter="Low-pass", size=8), [0] + [800] * 60)[0]
        self.assertEqual((slow[0], slow[1], slow == sorted(slow)), (0, 100, True))
        self.assertGreater(slow[-1], 795)

    def test_sensor_loss_and_saturation(self):
        out, meter = run(dict(low=10, high=4000), [None, 5, 4095, 100])
        self.assertEqual((out, meter.quality), ([None, None, None, 100], 0))
        # After a loss the filter starts again instead of mixing old and new readings.
        out, _ = run(dict(filter="Average", size=2, high=4000), [10, 10, 4095, 50, 60])
        self.assertEqual(out, [None, 10, None, None, 55])

    def test_jumps(self):
        out, _ = run(dict(jump=50), [100, 900, 101, 900, 900, 900, 905])
        self.assertEqual(out, [100, "keep", 101, "keep", "keep", 900, 905])

    def test_order_matters_for_a_bent_curve(self):
        points = [[0, 0], [100, 0], [200, 1000]]
        readings = [0, 200]
        one = run(dict(points=points, filter="Average", size=2), readings)[0][-1]
        two = run(dict(points=points, filter="Average", size=2, order=measure.ORDERS[1]), readings)[0][-1]
        self.assertEqual((one, two), (0, 500))


class Project(unittest.TestCase):
    def test_unknown_reaches_rules_and_calculations(self):
        d, v = sensor(low=100, high=4000, points=[[0, 0], [4000, 400]], every=20)
        twice = variable(d, "twice", calc=["*", 2, ["ref", v]])
        d["pins"]["IO18"] = m.pin_config("Output")
        project.fill_ids(d)
        r = rule(d, dict(type="Threshold", source=twice, op=">", level=100, hysteresis=0, dwell=0, first=True), [dict(do="Output", target=d["pins"]["IO18"]["id"])])
        self.assertEqual(errors(d), [])
        e = mcu_sim.run(d, mcu_sim.parse(d, "0 IO34 0\n100 IO34 2000"), 300)
        self.assertEqual([x[0] for x in e.log if x[1] == "out"], [100])
        self.assertIn((0, "temperature: below the plausible range"), e.trace)
        self.assertEqual(e.read(twice), (1, 400))
        with self.assertRaises(ValueError):
            mcu_sim.parse(d, "0 temperature 5")
        r["then"] = [dict(do="Variable", target=v)]
        self.assertIn("calculated or measured", " ".join(errors(d)))

    def test_records_do_not_change_the_firmware(self):
        d, v = sensor()
        token = project.token(d)
        d["calibrations"] = [dict(measure.RECORD, variable=v, instance="S/N 1", points=[[0, 1], [5, 6]], valid=False)]
        self.assertEqual(project.token(d), token)
        self.assertIn("Calibrate it again", warnings(d))
        self.assertEqual(list(project.unknown(d)), [])
        d["calibrations"][0]["points"] = [[1]]
        with self.assertRaises(ValueError):
            logic.check(d)

    def test_loop(self):
        d, v = sensor()
        d["variables"][0]["measure"]["source"] = variable(d, "x", calc=["ref", v])
        self.assertIn("need each other", " ".join(errors(d)))


MAIN = r"""
#include <stdio.h>
#include <stdint.h>
static uint32_t clock_ms; static int32_t reading = -1;
static uint32_t bf_now(void) { return clock_ms; }
static int32_t bf_sample(uint8_t i) { (void)i; return reading; }
#include "bench_logic.h"
static void user_event(const bench_event *e) { (void)e; }
static inline void user_action(uint32_t id) { (void)id; }
int main(void) {
  unsigned long a; long b; unsigned i;
  while (scanf("%lu %ld", &a, &b) == 2) {
    clock_ms = (uint32_t)a; reading = (int32_t)b; bench_poll();
    for (i = 0; i < VARS; ++i) printf(" %ld/%u", (long)bf_variables[i].value, bf_variables[i].known);
    for (i = 0; i < BF_METERS; ++i) printf(" %u", bench_quality[i]);
    puts("");
  }
  return 0;
}
"""


@unittest.skipUnless(shutil.which("gcc") and shutil.which("g++"), "needs a host compiler")
class Firmware(unittest.TestCase):
    def test_matches_the_preview(self):
        seen = set()
        with TemporaryDirectory() as tmp, ThreadPoolExecutor(4) as pool:
            for found in pool.map(lambda seed: self.compare(seed, Path(tmp) / str(seed)), range(24)):
                seen |= found
        self.assertEqual(seen, set(range(7)))

    def compare(self, seed, folder):
        rng = random.Random(seed)
        d, _ = sensor()
        source = d["variables"].pop()["measure"]["source"]
        for i in range(rng.randint(1, 5)):
            raw = sorted(rng.sample(range(0, 4096), rng.choice((2, 3, 9, 16))))
            scale = rng.choice((100, 30000, 1 << 29))
            kind = rng.choice(measure.FILTERS)
            settings = dict(
                source=source, every=rng.choice((10, 20, 50, 70)), low=rng.choice((0, 50)), high=rng.choice((4095, 3900)), jump=rng.choice((0, 0, 300)),
                filter=kind, size=rng.choice((3, 5, 15)), order=rng.choice(measure.ORDERS), outside=rng.choice(measure.OUTSIDE),
                points=[[x, rng.randint(-scale, scale)] for x in raw] if rng.random() < 0.8 else [],
            )
            wide = rng.random() < 0.8
            source = variable(d, f"m{i}", -(1 << 30) + 1 if wide else -90, (1 << 30) - 1 if wide else 90, measure=settings)
            if rng.random() < 0.5:
                source = d["pins"]["IO34"]["id"]
            elif rng.random() < 0.5:
                source = variable(d, f"c{i}", calc=["/", ["ref", source], 7])
        self.assertEqual(errors(d), [])
        folder.mkdir()
        (folder / "bench_logic.h").write_text(mcu_logic_c.generate(d))
        plus = seed % 2
        file = folder / ("main.cpp" if plus else "main.c")
        file.write_text(f"#define VARS {len(d['variables'])}\n" + MAIN)
        exe = folder / "run.exe"
        flags = ["-Wall", "-Wextra", "-Werror", "-Wno-unused-function", "-O1"] + ([] if plus else ["-std=c99"])
        built = subprocess.run([shutil.which("g++" if plus else "gcc"), *flags, "-o", str(exe), str(file)], capture_output=True, text=True)
        self.assertEqual(built.returncode, 0, built.stderr[:3000])
        now = rng.choice((0, (1 << 32) - 3000))
        engine = mcu_sim.Engine(d, now)
        lines, expected, seen, x = [], [], set(), 2000
        for _ in range(3000):
            now = (now + rng.choice((1, 7, 20))) % (1 << 32)
            roll = rng.random()
            x = -1 if roll < 0.01 else rng.randint(0, 4095) if roll < 0.04 else x if roll < 0.4 else max(0, min(4095, max(x, 0) + rng.randint(-40, 40)))
            engine.readings["IO34"] = None if x < 0 else x
            engine.poll(now)
            lines.append(f"{now} {x}")
            quality = [engine.meters[engine.calculated[i][0]].quality for i in range(len(engine.calculated)) if engine.calculated[i][0] in engine.meters]
            seen |= set(quality)
            expected.append("".join(f" {v.value}/{int(v.known)}" for v in engine.variables.values()) + "".join(f" {q}" for q in quality))
        actual = subprocess.run([str(exe)], input="\n".join(lines), capture_output=True, text=True, check=True).stdout.splitlines()
        for n, (a, b) in enumerate(zip(actual, expected)):
            self.assertEqual(a, b, f"seed {seed} line {n}: {actual[max(0, n - 3):n]}")
        self.assertEqual(len(actual), len(expected))
        return seen


class Editors(test_mcu_logic.Editors):
    """The window. The base class only provides the open configurator."""

    def test_window(self):
        ui = self.ui
        d, v = sensor()
        del d["variables"][0]["measure"]
        self.load(d)
        dialog = MeasureDialog(ui, v)
        dialog.read()
        self.assertIn("Connect to matching firmware", self.errors.pop())
        dialog.pin, dialog.taken = "IO34", []
        dialog.take("BF1 IO34=77")
        self.assertEqual(dialog.taken, [77])
        dialog.write("samples", [[500, 100], [1500, 310], [3000, 600]])
        dialog.fit(3)
        self.assertEqual(dialog.read_box("points"), [[500, 100], [1500, 310], [3000, 600]])
        self.assertIn("Largest difference from the samples: +0", dialog.fitted.cget("text"))
        dialog.keep()
        self.assertIn("Name the sensor", self.errors.pop())
        dialog.details.vars["instance"].set("probe 1")
        dialog.keep()
        dialog.fit(2)
        dialog.compare()
        self.assertIn("differs from this record by at most", dialog.compared.cget("text"))
        dialog.toggle()
        dialog.restore()
        self.assertIn("marked invalid", self.errors.pop())
        dialog.toggle()
        dialog.restore()
        self.assertEqual(len(dialog.read_box("points")), 3)
        dialog.readings.set("500 - 1500 4095")
        dialog.calculate()
        rows = [dialog.stages.item(i, "values")[4:] for i in dialog.stages.get_children()]
        self.assertEqual([r[0] for r in rows], ["100", "unknown", "310", "unknown"])
        dialog.boxes["points"].insert("end", "x")
        dialog.accept()
        self.assertIn("Curve, line 4", self.errors.pop())
        dialog.restore()
        dialog.accept()
        self.assertEqual(ui.data["variables"][0]["measure"]["points"][0], [500, 100])
        self.assertEqual(len(ui.data["calibrations"]), 1)
        dialog = MeasureDialog(ui, v)
        ThermistorDialog(dialog).accept()
        self.assertGreater(len(dialog.read_box("points")), 10)
        dialog.remove()
        self.assertNotIn("measure", ui.data["variables"][0])
        self.assertEqual(self.errors, [])


for name in dir(Editors):  # Only the setup of the base class is wanted, not its tests again.
    if name.startswith("test_") and name not in vars(Editors):
        setattr(Editors, name, None)


if __name__ == "__main__":
    unittest.main()
