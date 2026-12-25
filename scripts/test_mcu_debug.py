"""Debugger hand-off: mismatches are refused, nothing resets or flashes, and symbols are read correctly."""

import json
import os
import re
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

import mcu_codegen as gen
import mcu_debug as debug
import mcu_logic as logic
import mcu_model as m
import mcu_project as project
import test_mcu_logic
from bench_mcu_debug import DebugWindow
from mcu_devices import BOARDS

FORBIDDEN = re.compile(r"\b(load|reset (?!cause)|flash|erase|program|restart|run)\b", re.I)


def make(board="bluepill_f103c8"):
    d = m.new(board)
    d["framework"] = "Arduino"
    d["diagnostic"] = True
    d["pins"]["PC13"] = m.pin_config("Output", label="LED")
    d["variables"] = [dict(logic.fresh_variable(d), name="count")]
    return project.fill_ids(d)


class Base(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)

    def export(self, d):
        gen.export(d, self.folder)
        elf = self.folder / ".pio/build/x/firmware.elf"
        elf.parent.mkdir(parents=True, exist_ok=True)
        elf.write_bytes(b"\x7fELF " + project.token(d).encode())
        later = max(p.stat().st_mtime for p in self.folder.rglob("*") if p.is_file()) + 5
        os.utime(elf, (later, later))
        return elf


class Core(Base):
    def test_refuses_a_mismatch(self):
        d = make()
        elf = self.export(d)
        self.assertEqual(debug.mismatches(d, self.folder, elf), [])
        self.assertEqual(debug.programs(self.folder), [elf])
        changed = json.loads(json.dumps(d))
        changed["pins"]["PC13"]["initial"] = "HIGH"
        self.assertIn("changed after the last export", debug.mismatches(changed, self.folder, elf)[0])
        self.assertIn("another project", debug.mismatches({**d, "project_id": "other"}, self.folder, elf)[0])
        self.assertIn("Build the project first", debug.mismatches(d, self.folder, None)[0])
        when = elf.stat().st_mtime + 10
        source = next(self.folder.glob("src/*.cpp"))
        os.utime(source, (when, when))
        self.assertIn("changed after the last build", debug.mismatches(d, self.folder, elf)[0])
        with self.assertRaises(ValueError):
            debug.write(d, self.folder, elf, "ST-LINK")
        self.assertFalse((self.folder / debug.FILE).exists())
        os.utime(source, (when - 20, when - 20))
        elf.write_bytes(b"\x7fELF other build")
        os.utime(elf, (when, when))
        self.assertIn("another build number", debug.mismatches(d, self.folder, elf)[0])

    def test_workspace_only_attaches(self):
        for board in debug.TARGETS:
            d = m.new(board)
            for probe in debug.probes(board):
                with self.subTest(board=board, probe=probe):
                    text = debug.workspace(d, self.folder, self.folder / "build/a.elf", probe, {"gdbPath": "C:/x/gdb.exe", "serverpath": "C:/x/openocd.exe"})
                    c = json.loads(text)["launch"]["configurations"][0]
                    self.assertEqual((c["request"], c["overrideAttachCommands"]), ("attach", ["monitor halt"]))
                    self.assertEqual(c["executable"], "${workspaceFolder}/build/a.elf")
                    self.assertEqual("serverpath" in c, c["servertype"] == "openocd")
                    commands = [*c["overrideAttachCommands"], *c["postAttachCommands"], *(x for x in debug.script(d).splitlines() if not x.strip().startswith(("#", "printf", "document", "define", "Show")))]
                    self.assertFalse([x for x in commands if FORBIDDEN.search(x)], commands)
        with self.assertRaises(ValueError):
            debug.workspace(m.new("uno"), self.folder, self.folder / "a.elf", "ST-LINK")
        with self.assertRaises(ValueError):
            debug.workspace(m.new("pico"), self.folder, self.folder / "a.elf", "ST-LINK")

    def test_keeps_files_of_the_user(self):
        d = make()
        elf = self.export(d)
        launch = self.folder / ".vscode/launch.json"
        launch.parent.mkdir()
        launch.write_text("mine")
        path = debug.write(d, self.folder, elf, "ST-LINK")
        debug.write(d, self.folder, elf, "J-Link")
        self.assertEqual(launch.read_text(), "mine")
        path.write_text("{}")
        with self.assertRaisesRegex(ValueError, "stays as it is"):
            debug.write(d, self.folder, elf, "ST-LINK")
        self.assertEqual(path.read_text(), "{}")

    def test_cautions(self):
        d = make()
        d["pins"]["PA13"] = m.pin_config("Output", label="MOTOR")
        text = " ".join(debug.cautions(d))
        for part in ("PA13 is used by this project", "MOTOR", "no reset, flash or erase"):
            self.assertIn(part, text)

    def test_every_board_is_listed(self):
        self.assertEqual(len(debug.matrix()), len(BOARDS))
        self.assertTrue(all(row[3] for row in debug.matrix()))
        self.assertTrue(all(debug.architecture(b) in debug.PREFIXES for b in BOARDS))

    def test_addresses(self):
        text = "PC 0x080012a4 LR 08001300 Backtrace: 0x400d1234:0x3ffb1f00 0x400d1234 err 12"
        self.assertEqual(debug.addresses(text), [0x080012A4, 0x08001300, 0x400D1234, 0x3FFB1F00])


ROOT = Path(__file__).resolve().parent.parent / "build"
BUILT = ROOT / "p5a/logic/u20-stm/.pio/build/bluepill_f103c8/firmware.elf"
CORE = [ROOT / "mcu-core"]


@unittest.skipUnless(BUILT.exists() and debug.tool("bluepill_f103c8", "nm", CORE), "needs a built sample")
class Symbols(unittest.TestCase):
    def test_real_program(self):
        nm, line = (debug.tool("bluepill_f103c8", n, CORE) for n in ("nm", "addr2line"))
        rows = debug.symbols(nm, BUILT, "main")
        main = next(r for r in rows if r[3] == "main")
        self.assertEqual((rows[0], main[2]), (main, "function"))
        self.assertEqual([(v, f) for v, f, _ in debug.places(line, BUILT, [main[0], 0x20])], [(main[0], "main")])


class Windows(test_mcu_logic.Editors):
    def test_window(self):
        d = make()
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        helper = Base()
        helper.folder = Path(temp.name) / "firmware"
        elf = helper.export(d)
        self.load(d)
        w = DebugWindow(self.ui, [])
        self.assertTrue(w.write.instate(["disabled"]))
        self.ui.output = helper.folder
        w.refresh()
        self.assertTrue(w.write.instate(["!disabled"]))
        self.assertTrue(w.open.instate(["disabled"]))
        w.save()
        self.assertTrue((helper.folder / debug.FILE).exists())
        started = []
        self.ui.desk.start = lambda path: started.append(path)
        w.show()
        self.assertEqual([p.name for p in started], [debug.FILE])
        w.decode()
        self.assertIn("no address", self.errors.pop())
        w.report.insert("end", "0x08001234")
        w.decode()
        self.assertIn("not installed", self.errors.pop())
        elf.unlink()
        w.refresh()
        self.assertTrue(w.write.instate(["disabled"]))
        w.save()
        self.assertIn("no built program", self.errors.pop())
        w.win.destroy()
        self.load(m.new("uno"))
        w = DebugWindow(self.ui, [])
        self.assertIn("No attach settings", w.state.cget("text"))
        self.assertEqual(self.errors, [])


for name in dir(Windows):
    if name.startswith("test_") and name not in vars(Windows):
        setattr(Windows, name, None)


if __name__ == "__main__":
    unittest.main()
