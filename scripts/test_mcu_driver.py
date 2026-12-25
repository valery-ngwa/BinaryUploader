"""Driver packages: bad data is refused, nothing in them runs, projects survive without them, and the C code matches."""

import json
import random
import shutil
import subprocess
import unittest
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import mcu_codegen as gen
import mcu_driver as driver
import mcu_logic as logic
import mcu_model as m
import mcu_project as project
import test_mcu_logic
import test_mcu_project
from bench_mcu_driver import DriversWindow, PackageDialog, UseDialog
from mcu_devices import BOARDS

SHT = driver._built_in()[0]


def own():
    p = driver.new("own.probe", "Probe")
    p["parameters"] = [dict(name="gain", low=0, high=7, default=3, note="")]
    p["init"] = [["write", [1, "gain"]], ["wait", 5]]
    return driver.check(p)


def errors(d):
    return [t for level, _, t in m.validate(d) if level == "Error"]


class Packages(test_mcu_project.Folder):
    def test_built_in(self):
        for p in driver._built_in():
            driver.check(p)
            self.assertEqual(driver.decode(p, p["example"]["reads"]), (p["example"]["values"], ""))
        got, why = driver.decode(SHT, [[0x66, 0x66, 0x92, 0x80, 0, 0xA2]])
        self.assertEqual(got, dict(temperature=None, humidity=None))
        self.assertIn("checksum in byte 2", why)
        self.assertEqual(driver.crc8([0xBE, 0xEF]), 0x92)

    def test_bad_packages(self):
        def change(*path, value):
            p = own()
            at = p
            for k in path[:-1]:
                at = at[k]
            at[path[-1]] = value
            return p

        for p, text in (
            (change("interface", value=2), "needs driver interface 2"), (change("format", value=9), "format 1"), (change("script", value="import os"), "unknown field"),
            (change("init", 0, 1, value=[1, "speed"]), "no parameter speed"), (change("init", 0, 0, value="exec"), "use write, wait or read"),
            (change("read", 1, 1, value=99), "read 1 to 32"), (change("values", 0, "at", value=1), "outside the measurement"), (change("values", 0, "div", value=0), "divider"),
            (change("part", "addresses", value=[]), "at least one address"), (change("part", "library", value="a/b@1.0.0"), "cannot name a library"),
            (change("needs", "families", value=["Z80"]), "unknown board family"), (change("id", value="../../x"), "id:"), (change("version", value="1"), "version:"),
            (change("crc", value=driver.CRC[1]), "three bytes"), (change("example", value=dict(reads=[[0, 1]], values=dict(value=2))), "the bytes give"),
            (change("depends", value=[dict(id="own.probe", version="1.0.0")]), "another package"), ([], "must be an object"),
        ):
            with self.subTest(text=text), self.assertRaisesRegex(ValueError, text.replace(".", r"\.")):
                driver.check(p)

    def test_export_and_import_in_a_clean_workspace(self):
        p = own()
        driver.install(p)
        raw = driver.dump(p)
        with patch.dict("os.environ", BENCH_FLASHER_STATE=str(self.tmp / "other")):
            self.assertEqual(driver.versions("own.probe"), [])
            driver.install(driver.load(raw))
            self.assertEqual(driver.versions("own.probe"), [p])
            for board in ("uno", "esp32dev"):
                self.assertEqual(errors(driver.example(driver.versions("own.probe")[0], board)), [])
        with self.assertRaisesRegex(ValueError, "checksum"):
            driver.load(raw.replace(b'"Probe"', b'"Prob2"'))
        with self.assertRaisesRegex(ValueError, "not a driver package"):
            driver.load(b"print('hello')")

    def test_versions(self):
        a = own()
        b = {**own(), "version": "1.1.0", "every": 500}
        driver.install(a)
        d = driver.component(m.new("uno"), a)
        with self.assertRaisesRegex(ValueError, "other content"):
            driver.install({**a, "every": 700})
        driver.install(b)
        self.assertEqual(next(p for p in driver.known_packages() if p["id"] == "own.probe")["version"], "1.1.0")
        self.assertEqual(driver.users(d, "own.probe"), [("Probe", "1.0.0")])
        new = driver.update(d, "own.probe")
        self.assertEqual((driver.users(new, "own.probe"), new["components"][0]["options"]), ([("Probe", "1.1.0")], d["components"][0]["options"]))
        driver.use("own.probe", "1.0.0")
        self.assertEqual(driver.users(driver.update(new, "own.probe"), "own.probe"), [("Probe", "1.0.0")])
        with self.assertRaisesRegex(ValueError, "built-in"):
            driver.install({**SHT, "version": "9.0.0"})
        driver.remove("own.probe")
        self.assertEqual(driver.versions("own.probe"), [])
        self.assertEqual(len(list((driver._home() / "removed").iterdir())), 2)

    def test_missing_or_disabled(self):
        p = own()
        driver.install(p)
        d = driver.component(m.new("uno"), p)
        text = json.dumps(d)
        files = gen.files(d)
        driver.switch("own.probe", False)
        self.assertIn("switched off on this computer", errors(d)[0])
        self.assertEqual(m.decode(text), m.decode(json.dumps(d)))
        with self.assertRaises(ValueError):
            gen.files(d)
        inert = deepcopy(d)
        inert["components"][0]["driver"] = False
        self.assertEqual(errors(inert), [])
        driver.remove("own.probe")
        self.assertEqual(errors(d), [])
        self.assertEqual(gen.files(d), files)
        newer = deepcopy(d)
        newer["components"][0]["package"]["interface"] = 2
        self.assertIn("needs driver interface 2", errors(m.decode(json.dumps(newer)))[0])

    def test_project_checks(self):
        d = driver.component(m.new("uno"), own())
        self.assertEqual(list(project.unknown(d)), [])
        for change, text in (
            (lambda c: c["options"].update({"param.gain": "9"}), "gain: use 0 to 7"), (lambda c: c["options"].update(interval="5"), "sampling interval"),
            (lambda c: c["options"].pop("value.value"), "at least one value"), (lambda c: c.update(value="0x41"), "uses address 0x40"),
            (lambda c: c["profile"].update(notes="x"), "differs from its driver package"),
        ):
            bad = deepcopy(d)
            change(bad["components"][0])
            with self.subTest(text=text):
                self.assertIn(text, " ".join(errors(bad)))
        bad = deepcopy(d)
        bad["buses"].clear()
        self.assertIn("enable I2C", " ".join(errors(bad)))
        warned = own()
        warned["depends"] = [dict(id="own.base", version="2.0.0")]
        self.assertIn("own.base 2.0.0 is not installed", " ".join(t for _, _, t in m.validate(driver.component(m.new("uno"), warned))))

    def test_text_forms(self):
        for p in (*driver._built_in(), own()):
            self.assertEqual(driver.parse_steps(driver.steps_text(p["read"]), "Read"), p["read"])
            self.assertEqual(driver.parse_steps(driver.steps_text(p["init"]), "Init"), p["init"])
            self.assertEqual(driver.parse_values(driver.values_text(p["values"])), p["values"])
        for bad in ("write 100000 zz", "jump 3", "wait"):
            with self.assertRaisesRegex(ValueError, "Init, line 1"):
                driver.parse_steps(bad, "Init")

    def test_every_board_is_reported(self):
        self.assertEqual(len(driver.matrix(SHT)), len(BOARDS))
        self.assertTrue(all(text for _, text in driver.matrix(SHT)))


STUB = r"""
#include <stdint.h>
#include <stdio.h>
#include <string.h>
static uint32_t now;
static uint32_t millis() { return now; }
static uint8_t replies[64], failing;
static int reply_at, left;
struct Bus {
  void beginTransmission(int a) { printf("W%02X", a); }
  size_t write(const uint8_t *b, size_t n) { for (size_t i = 0; i < n; i++) printf(" %02X", b[i]); return n; }
  uint8_t endTransmission() { printf(" %lu\n", (unsigned long)now); return failing; }
  uint8_t requestFrom(uint8_t, uint8_t n) { left = n; return n; }
  int read() { return replies[reply_at++]; }
} Wire;
static uint8_t bench_set(uint32_t id, int32_t v) { printf("S%08lX %ld\n", (unsigned long)id, (long)v); return 1; }
static uint8_t bench_invalidate(uint32_t id) { printf("I%08lX\n", (unsigned long)id); return 1; }
"""


@unittest.skipUnless(shutil.which("g++"), "needs g++")
class Firmware(unittest.TestCase):
    def package(self, rng):
        p = driver.new("own.random", "Random */ part")
        p["crc"] = rng.choice(driver.CRC)
        reads = [rng.choice((3, 6)) if p["crc"] != "None" else rng.randint(1, 8) for _ in range(rng.randint(1, 3))]
        p["init"] = rng.choice(([], [["write", [1, 2]], ["wait", 7]]))
        p["read"] = [s for n in reads for s in (["write", [rng.randrange(256)]], ["wait", rng.randint(1, 30)], ["read", n])]
        size, p["values"] = driver.payload(p), []
        for i in range(rng.randint(1, 5)):
            n = rng.randint(1, min(4, size))
            big = (1 << 30) - 1
            wide = rng.random() < 0.7
            p["values"].append(dict(
                name=f"v{i}", unit="", at=rng.randint(0, size - n), size=n, signed=rng.random() < 0.5, little=rng.random() < 0.5,
                mul=rng.choice((1, -1, 7, 1750, -90000)), div=rng.choice((1, 2, 3, 256, 65535, 1 << 20)), add=rng.choice((0, -450, 100000)),
                low=-big if wide else -300, high=big if wide else 300, digits=0,
            ))
        return driver.check(p), reads

    def test_matches_the_offline_test(self):
        lines, wanted = [], []
        with TemporaryDirectory() as tmp:
            source = STUB + "\n"
            body = ""
            for seed in range(40):
                rng = random.Random(seed)
                p, reads = self.package(rng)
                d = driver.component(m.new("uno"), p)
                self.assertEqual(errors(d), [])
                text, call = driver.generate(seed, d["components"][0])
                source += text + "\n"
                body += f"  now = 0; printf(\"#{seed}\\n\");\n"
                ids = [x[3] for x in driver.bound(d["components"][0])]
                for round_ in range(3):
                    answer = [[rng.randrange(256) for _ in range(n)] for n in reads]
                    if p["crc"] != "None":
                        for r in answer:
                            for i in range(0, len(r), 3):
                                r[i + 2] = driver.crc8(r[i : i + 2]) ^ (rng.random() < 0.1)
                    data = [b for r in answer for b in r]
                    body += "  { static const uint8_t r[] = {%s}; memcpy(replies, r, sizeof r); reply_at = 0; }\n" % ",".join(map(str, data))
                    got, _ = driver.decode(p, answer)
                    wanted.append((seed, [got[v["name"]] for v in p["values"]]))
                    body += f"  for (int k = 0; k < 400 && reply_at < {len(data)}; k++) {{ now += 5; {call} }}\n  now += 1000;\n"
                lines.append(ids)
            source += "int main() {\n" + body + "  return 0;\n}\n"
            path = Path(tmp) / "t.cpp"
            path.write_text(source, encoding="utf8")
            subprocess.run(["g++", "-Wall", "-Wextra", "-Werror", str(path), "-o", str(path.with_suffix(".exe"))], check=True, capture_output=True, text=True)
            out = subprocess.run([str(path.with_suffix(".exe"))], capture_output=True, text=True, check=True).stdout.splitlines()
        found, seed = {}, 0
        for line in out:
            if line[0] == "#":
                seed = int(line[1:])
                found[seed] = []
            elif line[0] == "S":
                found[seed].append(int(line.split()[1]))
            elif line[0] == "I":
                found[seed].append(None)
        for seed in found:
            self.assertEqual(found[seed], [x for s, row in wanted if s == seed for x in row], seed)

    def test_failed_device_starts_again(self):
        d = driver.component(m.new("uno"), own())
        text, call = driver.generate(0, d["components"][0])
        body = f"failing = 1; for (int k = 0; k < 3; k++) {{ {call} now += 1000; }} failing = 0; for (int k = 0; k < 20; k++) {{ {call} now += 10; }}"
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "t.cpp"
            path.write_text(STUB + text + "\nint main() { " + body + " return 0; }\n", encoding="utf8")
            subprocess.run(["g++", "-Wall", "-Wextra", "-Werror", str(path), "-o", str(path.with_suffix(".exe"))], check=True, capture_output=True)
            out = subprocess.run([str(path.with_suffix(".exe"))], capture_output=True, text=True).stdout.splitlines()
        self.assertEqual([x.split()[0] for x in out[:6]], ["W40", out[1], "W40", out[1], "W40", out[1]])
        self.assertTrue(all(x.startswith("W40 01 03") for x in out[:6:2]))
        self.assertTrue(out[1].startswith("I"))
        self.assertTrue(any(x.startswith("W40 00") for x in out[6:]))
        self.assertTrue(any(x.startswith("S") for x in out[6:]))


class Windows(test_mcu_logic.Editors):
    def test_window(self):
        ui = self.ui
        self.load(m.new("uno"))
        w = DriversWindow(ui)
        self.assertEqual(len(w.list.get_children()), 2)
        dialog = PackageDialog(w, driver.new())
        dialog.form.vars["id"].set("own.lux")
        dialog.form.vars["name"].set("Light sensor")
        dialog.boxes["read"].delete("1.0", "end")
        dialog.boxes["read"].insert("1.0", "write 88\nread nine")
        dialog.accept()
        self.assertIn("Measure, line 2", self.errors.pop())
        dialog.boxes["read"].delete("1.0", "end")
        dialog.boxes["read"].insert("1.0", "write 88\nread 2")
        dialog.reply.set("01 00")
        dialog.test()
        self.assertIn("value = 256", dialog.outcome.cget("text"))
        dialog.accept()
        self.assertEqual(self.errors, [])
        self.assertEqual(len(w.list.get_children()), 3)
        w.list.selection_set("own.lux")
        use = UseDialog(w, w.current())
        use.accept()
        self.assertEqual(driver.users(ui.data, "own.lux"), [("Light sensor", "1.0.0")])
        self.assertEqual(errors(ui.data), [])
        self.assertEqual([v["name"] for v in ui.data["variables"]], ["value"])
        ui.pin = None
        use = UseDialog(w, ui.data["components"][0]["package"], 0)
        use.form.vars["interval"].set("20")
        use.accept()
        self.assertIn("sampling interval", self.errors.pop())
        use.form.vars["interval"].set("2500")
        use.accept()
        self.assertEqual(ui.data["components"][0]["options"]["interval"], "2500")
        self.assertEqual(len(ui.data["variables"]), 1)
        w.switch()
        self.assertIn("switched off", errors(ui.data)[0])
        w.switch()
        w.save(str(self.tmp / "lux.json"))
        w.remove()
        self.assertEqual(w.list.set("own.lux", "state"), "Only in this project")
        w.list.selection_set("own.lux")
        w.inspect()
        w.bring(str(self.tmp / "lux.json"))
        self.assertEqual(w.list.set("own.lux", "state"), "In use")
        (self.tmp / "bad.json").write_text("{}")
        w.bring(str(self.tmp / "bad.json"))
        self.assertIn("not a driver package", self.errors.pop())
        self.assertEqual(self.errors, [])


for cls, base in ((Windows, test_mcu_logic.Editors), (Packages, test_mcu_project.Folder)):
    for name in dir(base):
        if name.startswith("test_") and name not in vars(cls):
            setattr(cls, name, None)
del cls, base  # Otherwise the last class is found and run twice.


if __name__ == "__main__":
    unittest.main()
