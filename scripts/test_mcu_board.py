"""Own boards: profiles, validation, use in projects and the designer."""

import unittest
from copy import deepcopy
from unittest.mock import patch

import mcu_board as boards
import mcu_codegen as gen
import mcu_history
import mcu_migrate
import mcu_model as m
import mcu_project as project
import mcu_reports
from bench_mcu import Configurator
from bench_mcu_board import BoardsWindow, Designer
from mcu_view import layout
from test_bench_flasher import close_window, make_app
from test_mcu_logic import errors, make
from test_mcu_project import Folder

S3 = "esp32-s3-devkitc-1-n16r8"


def custom():
    """The board of the acceptance test: IO4 on two headers and a display bus."""
    p = boards.new(S3, "Panel")
    p.update(supply="3V3_LCD 3.3 V 150 mA", sources="Schematic A")
    p["connectors"] = [
        dict(name="J1", side="Top", order=1, contacts=["3V3", "IO4", "IO5", "GND"]),
        dict(name="J2", side="Bottom", order=2, contacts=["3V3_LCD", "IO4", "IO6", "GND"]),
    ]
    p["fixed"] = [dict(pin=x, use="Display", kind="Display", state="Reserved") for x in ("IO10", "IO11", "IO12")]
    p["fixed"].append(dict(pin="IO7", use="User LED", kind="LED", state="Shared"))
    return p


class Profiles(Folder):
    def setUp(self):
        super().setUp()
        patcher = patch.dict("os.environ", BENCH_FLASHER_STATE=str(self.tmp / "state"))
        patcher.start()
        self.addCleanup(patcher.stop)

    def levels(self, p):
        return [text for level, text in boards.problems(p) if level == "Error"]

    def test_every_device_is_a_valid_start(self):
        for key in boards.BOARDS:
            self.assertEqual(self.levels(boards.check(boards.new(key))), [], key)

    def test_bad_wiring_is_refused(self):
        self.assertEqual(self.levels(custom()), [])
        for change, text in (
            (lambda p: p["connectors"][0]["contacts"].append("IO99"), "no signal IO99"),
            (lambda p: p["fixed"].append(dict(p["fixed"][0], use="Card")), "used for Display and for Card"),
            (lambda p: p["connectors"].append(deepcopy(p["connectors"][0])), "exists twice"),
            (lambda p: p["connectors"][1]["contacts"].pop(), "odd number"),
            (lambda p: p["fixed"].append(dict(p["fixed"][0], pin="GND")), "no usable signal GND"),
        ):
            p = custom()
            change(p)
            self.assertIn(text, " ".join(self.levels(p)))
            with self.assertRaises(ValueError):
                boards.keep(p)
        self.assertEqual(boards.stored(), ([], []))

    def test_revisions_and_transfer(self):
        a = boards.keep(custom())
        b = boards.keep(dict(deepcopy(a), notes="Second"))
        self.assertEqual((a["revision"], b["revision"], boards.latest(a["id"])), (1, 2, 2))
        again = boards.load(boards.dump(a))
        self.assertEqual(again, a)
        self.assertEqual(boards.bring(again)[0], a)
        with patch.dict("os.environ", BENCH_FLASHER_STATE=str(self.tmp / "other")):
            self.assertEqual(boards.bring(again)[0], a)
            self.assertEqual(boards.stored()[0], [a])
            changed = dict(deepcopy(a), notes="Same number, other content")
            self.assertNotEqual(boards.bring(changed)[0]["id"], a["id"])
        (boards.folder() / a["id"] / "7.json").write_text("{")
        self.assertEqual(boards.stored()[1], [a["id"] + "/7.json"])

    def test_project(self):
        d = make(S3, "Arduino", IO4=m.pin_config("Output", label="RELAY"))
        token, files = project.token(d), gen.files(d)
        used = boards.apply(d, custom())
        self.assertEqual(errors(used), [])
        self.assertEqual(project.token(used), token)
        self.assertEqual(gen.files(used)["src/main.cpp"], files["src/main.cpp"])
        self.assertEqual(gen.files(used)["platformio.ini"], files["platformio.ini"])
        b = boards.of(used)
        self.assertEqual(b.position("IO4"), "J1.2, J2.2")
        self.assertEqual(b.pins.count("IO4"), 1)
        self.assertEqual(b.modes("IO10", "Arduino"), [])
        self.assertEqual((b.flash, b.ram), (boards.BOARDS[S3].flash, boards.BOARDS[S3].ram))
        used["pins"]["IO10"] = m.pin_config("Output")
        project.fill_ids(used)
        self.assertIn("reserves this pin for Display", " ".join(errors(used)))
        self.assertTrue({"J1.2", "J2.2"} <= {str(r[0]) for r in mcu_reports.rows(used) if "IO4" in r})
        self.assertEqual(list(project.unknown(used)), [])
        self.assertIn("own board", " ".join(i.name for i in mcu_migrate.migrate(used, "esp32dev", "Arduino").items).lower())
        path = self.tmp / "x.json"
        m.save(path, used)
        self.assertEqual(m.decode(path.read_text("utf8"))[boards.KEY], used[boards.KEY])
        with self.assertRaises(ValueError):
            boards.apply(make("uno"), custom())
        rows = mcu_history.wiring(d, used)
        self.assertEqual([r[4] for r in rows if r[0] == "RELAY"], ["J1.2, J2.2"])

    def test_bottom_side_is_mirrored(self):
        points = {label: (x, y) for x, y, label, _ in layout(boards.of(boards.apply(make(S3), custom())), False)}
        self.assertGreater(points["J2.1"][0], points["J2.2"][0])
        self.assertEqual(len(points), 8)

    def test_differences(self):
        a, b = custom(), custom()
        b["id"] = a["id"]
        self.assertEqual(boards.differences(a, b), [])
        b["connectors"][0]["contacts"][1:3] = ["IO5", "IO4"]
        b["fixed"].pop()
        self.assertEqual(len(boards.differences(a, b)), 3)

    def test_windows(self):
        root, app = make_app()
        self.addCleanup(close_window, root)
        ui = Configurator(app)
        ui.win.withdraw()
        self.addCleanup(ui.end_draft)
        found = []
        ui.error, ui.ask = (lambda text: found.append(str(text))), lambda title, text: True
        ui.load(make(S3), None)
        view = BoardsWindow(ui)
        view.create()
        edit = Designer(view, custom())
        edit.contacts.insert("end", " IO77")
        edit.take()
        self.assertTrue(edit.save_button.instate(["disabled"]))
        edit.contacts.delete("1.0", "end")
        edit.contacts.insert("end", "3V3 IO4 IO5 GND")
        edit.take()
        edit.save()
        self.assertEqual(len(view.items), 1)
        view.use()
        self.assertEqual(ui.data[boards.KEY]["name"], "Panel")
        self.assertIn("Panel", ui.board.name)
        ui.view.draw()
        edit = Designer(view, deepcopy(view.items[0]))
        edit.p["fixed"].pop()
        edit.save()
        self.assertEqual(ui.data[boards.KEY]["revision"], 1)  # The project keeps its copy.
        self.assertIn("Newer", view.table.set("0", "state"))
        view.drop()
        self.assertNotIn(boards.KEY, ui.data)
        self.assertEqual(found, [])


if __name__ == "__main__":
    unittest.main()
