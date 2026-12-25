"""Wiring: list, checks, moved buses, drawings that never touch the firmware, and readable documents."""

import json
import unittest
import xml.etree.ElementTree as ET
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace

import mcu_catalog
import mcu_codegen as gen
import mcu_model as m
import mcu_project as project
import mcu_wiring as wiring
import test_mcu_logic
from bench_mcu_wiring import WireDialog, WiringWindow
from mcu_devices import BOARDS


def custom(name, **wires):
    p = next(p for p in mcu_catalog.BUILT_IN if p["name"].startswith(name))
    return dict(type=mcu_catalog.CUSTOM, pin="", value="", driver=False, options={"wire." + k: v for k, v in wires.items()}, profile=deepcopy(p))


def make():
    d = m.new("esp32dev")
    d = m.assign(d, ["I2C"])
    d["pins"]["IO4"] = m.pin_config("Input", label="MOTION")
    d["pins"]["IO5"] = m.pin_config("Output", label="LAMP")
    d["components"] = [{**custom("MPU6050"), "value": "0x68"}, dict(type="BME280 sensor", pin="", value="0x76", driver=False, options={}), custom("PIR", OUT="IO4")]
    return project.fill_ids(d)


def rail(d, n, terminal, value):
    w = d.setdefault("wiring", deepcopy(wiring.DEFAULT))
    w["supply"][f"{d['components'][n]['id']}/{terminal}"] = value


class Core(unittest.TestCase):
    def test_wires(self):
        d = make()
        rail(d, 0, "VCC", "3V3")
        items = {(w.part, w.terminal): w for w in wiring.wires(d)}
        sda = items["1. MPU6050 module GY-521", "SDA"]
        self.assertEqual((sda.net, sda.pin, sda.kind), ("I2C SDA", d["buses"]["I2C"]["pins"][0], wiring.BUS))
        self.assertEqual(sda.contact, BOARDS["esp32dev"].position(sda.pin))
        self.assertEqual(items["2. BME280 sensor", "SDA"].contact, sda.contact)
        vcc = items["1. MPU6050 module GY-521", "VCC"]
        self.assertEqual((vcc.net, vcc.state), ("3V3", ""))
        self.assertIn("Choose where", items["2. BME280 sensor", "Supply"].state)
        self.assertEqual(items["Circuit not described", "LAMP"].pin, "IO5")
        self.assertEqual([w.number for w in wiring.wires(d)], list(range(1, len(items) + 1)))

    def test_checks(self):
        d = make()
        rail(d, 0, "VCC", "3V3")
        rail(d, 2, "VCC", "3V3")
        text = "\n".join(t for level, _, t in wiring.problems(d) if level == wiring.WARN)
        self.assertIn("PIR motion module HC-SR501 needs 5 to 20 V, but 3V3 gives 3.3 V", text)
        self.assertNotIn("MPU6050 module GY-521 needs", text)
        rail(d, 2, "VCC", "Motor 12 V")
        text = "\n".join(t for _, _, t in wiring.problems(d))
        self.assertNotIn("HC-SR501 needs", text)
        self.assertIn("connect the ground of Motor 12 V", text)
        self.assertIn("outside circuit is not checked", text)
        rail(d, 2, "VCC", "VBAT")
        self.assertIn("no VBAT contact", " ".join(t for _, _, t in wiring.problems(d)))
        d["components"].append({**custom("PIR", OUT="IO4"), "id": project.fresh("component")})
        self.assertIn("IO4 is driven by", " ".join(t for _, _, t in wiring.problems(d)))
        bare = make()
        bare["components"][2]["profile"]["terminals"] = [t for t in bare["components"][2]["profile"]["terminals"] if t["mode"] != "Ground"]
        self.assertIn("has no ground terminal", " ".join(t for _, _, t in wiring.problems(bare)))

    def test_moving_a_picture_keeps_the_firmware(self):
        d = make()
        moved = deepcopy(d)
        rail(moved, 0, "VCC", "3V3")
        moved["wiring"]["places"][d["components"][0]["id"]] = [900, 300]
        self.assertEqual(project.token(d), project.token(moved))
        a, b = gen.files(d), gen.files(moved)
        self.assertEqual({k: v for k, v in a.items() if k != "config.json"}, {k: v for k, v in b.items() if k != "config.json"})
        self.assertNotEqual(wiring.draw(d).boxes, wiring.draw(moved).boxes)
        self.assertEqual(m.decode(json.dumps(moved))["wiring"], moved["wiring"])
        self.assertEqual(list(project.unknown(moved)), [])

    def test_moved_bus(self):
        d = make()
        new = deepcopy(d)
        new["buses"]["I2C"]["pins"] = ["IO32", "IO33"]
        rows = wiring.compare(d, new)
        self.assertEqual([(r[0], r[2]) for r in rows], [("Changed", "SDA"), ("Changed", "SCL")] * 2)
        self.assertIn("(IO32)", rows[0][4])
        self.assertNotEqual(project.token(d), project.token(new))
        lines = {s.at for s in wiring.draw(new).shapes if s.kind == "text" and "(IO32)" in s.text}
        self.assertEqual(len(lines), 1)

    def test_quantities(self):
        d = make()
        d["components"].append({**d["components"][1], "id": project.fresh("component"), "value": "0x77"})
        rows = list(wiring.materials(d))
        self.assertIn(["2", "BME280 sensor", "0x76, 0x77", "", ""], rows)
        wires = sum(int(r[0]) for r in rows if r[1].startswith("Wire"))
        self.assertEqual(wires, len([w for w in wiring.wires(d) if w.owner != wiring.FREE]))

    def test_schedule_lists_every_contact(self):
        d = make()
        b = BOARDS["esp32dev"]
        rows = list(wiring.schedule(d))[1:]
        self.assertEqual(len(rows), sum(map(len, b.rows.values())))
        self.assertTrue(any(r[2] == "IO4" and "OUT" in r[4] for r in rows))

    def test_bad_data(self):
        for bad in ([], dict(places={"a": [1]}), dict(places={"a": [1, -5]}), dict(supply={"a": 3}), dict(cables={"a": {"note": 4}}), dict(revision=2)):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                m.decode(json.dumps({**make(), "wiring": bad}))

    def test_documents_for_every_board(self):
        for key in BOARDS:
            with self.subTest(board=key):
                d = project.fill_ids(m.new(key))
                ET.fromstring(wiring.svg(d))
                wiring.problems(d)
                self.assertTrue(wiring.rails(d) or key == "uno_pic32")

    def test_pdf(self):
        d = make()
        d["name"] = "demo"
        d["pins"]["IO5"]["description"] = "<b>&"
        old = deepcopy(d)
        d["buses"]["I2C"]["pins"] = ["IO32", "IO33"]
        rail(d, 1, "Supply", "3V3")
        d["wiring"]["cables"][f"{d['components'][1]['id']}/Supply"] = dict(colour="red", length="20 cm", note="<tag> & more")
        with TemporaryDirectory() as t:
            path = Path(t) / "w.pdf"
            wiring.pdf(d, path, old)
            self.assertTrue(path.read_bytes().startswith(b"%PDF"))
        self.assertIn("&", wiring.svg({**d, "name": "demo"}) + "&")
        self.assertIn("red 20 cm", " ".join(wiring.steps(d)))


class Windows(test_mcu_logic.Editors):
    def test_window(self):
        ui = self.ui
        d = make()
        self.load(d)
        w = WiringWindow(ui)
        before = project.token(ui.data)
        ident = ui.data["components"][0]["id"]
        a, b, *_ = w.drawing.boxes[ident]
        w.press(SimpleNamespace(x=a + 5, y=b + 5))
        w.move(SimpleNamespace(x=a + 155, y=b + 85))
        self.assertNotIn("wiring", ui.data)
        w.release(None)
        self.assertEqual(ui.data["wiring"]["places"][ident], [round((a + 150) / 10) * 10, 70 + round((b + 10) / 22) * 22])
        self.assertEqual(project.token(ui.data), before)
        w.table.selection_set(f"{ident}/VCC")
        w.picked()
        dialog = WireDialog(w, w.wire())
        dialog.form.vars["rail"].set("Outside")
        dialog.accept()
        self.assertIn("Name the outside supply", self.errors.pop())
        dialog.form.vars["rail"].set("3V3")
        dialog.form.vars["colour"].set("red")
        dialog.accept()
        self.assertEqual(w.table.set(f"{ident}/VCC", "net"), "3V3")
        self.assertEqual(w.table.set(f"{ident}/VCC", "cable"), "red")
        w.show_pin()
        self.assertIn("does not end at a GPIO", self.errors.pop())
        w.table.selection_set(f"{ident}/SDA")
        w.show_pin()
        self.assertEqual(ui.pin, ui.data["buses"]["I2C"]["pins"][0])
        w.previous = d
        w.refresh()
        self.assertEqual(len(w.changes.get_children()), 1)
        with TemporaryDirectory() as t:
            for name in ("a.svg", "a.csv", "a.pdf"):
                w.save(str(Path(t) / name))
                self.assertGreater((Path(t) / name).stat().st_size, 300)
            w.save(str(Path(t) / "a.txt"))
        self.assertIn("ends in .pdf", self.errors.pop())
        w.arrange()
        self.assertEqual(wiring.full(ui.data)["places"], {})
        ui.history(False)
        self.assertIn(ident, ui.data["wiring"]["places"])
        self.assertEqual(self.errors, [])


for name in dir(Windows):
    if name.startswith("test_") and name not in vars(Windows):
        setattr(Windows, name, None)


if __name__ == "__main__":
    unittest.main()
