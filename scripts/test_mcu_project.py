"""Project identity, migration, protected writes and recovery. No serial port or board is used."""

import json
import os
import shutil
import subprocess
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from test_bench_flasher import close_window, make_app
import mcu_codegen as gen
import mcu_compat
import mcu_logic
import mcu_model as m
import mcu_project as project
import mcu_resources as resources
import mcu_store as store
import mcu_timing as timing
from bench_mcu import Configurator
from bench_mcu_dialogs import CompatibilityWindow, MoveDialog, ReviewDialog, comparison

# (board, framework, diagnostics, ID)
GOLDEN = (
    ("uno", "Arduino", True, "74da0fc9d6978353"),
    ("esp32dev", "ESP-IDF", True, "30eaa80e0bc00d54"),
    ("esp32-s3-devkitc-1-n16r8", "Arduino", False, "fb54e73cec41af9b"),
    ("bluepill_f103c8", "STM32Cube", False, "6dd0eb0e711345de"),
    ("pico2", "Pico SDK", True, "b0d76b4b128b5ac5"),
)

# Written the way version 1.21 did, with one field that no version defines.
LEGACY = json.dumps(
    {
        "schema": 1,
        "board": "uno",
        "name": "Fan",
        "framework": "Arduino",
        "pins": {
            "D4": {"mode": "Output", "label": "CS", "initial": "HIGH"},
            "D7": {"mode": "Output", "label": "DC"},
            "A0": {"mode": "ADC", "label": "TEMP"},
        },
        "buses": {"SPI": {"pins": ["D11", "D12", "D13"], "rate": 1000000, "mode": 0}},
        "components": [
            {
                "type": "SPI TFT display",
                "pin": "D4",
                "value": "",
                "options": {"DC": "D7", "width": "240", "height": "320"},
            }
        ],
        "diagnostic": True,
        "note_from_elsewhere": {"keep": [1, 2]},
    },
    indent=1,
)


def legacy(**changes):
    return m.decode(json.dumps(dict(json.loads(LEGACY), **changes)))


def rule_for(d, signal):
    step = {"do": "Output", "target": signal, "value": "Toggle"}
    when = {"left": signal, "op": "is", "right": 1}
    return dict(mcu_logic.fresh_rule(d), when=when, then=[step], enabled=True)


class Identity(unittest.TestCase):
    def test_known_diagnostic_ids(self):
        # Recorded with version 1.21.0. Firmware in the field answers with these.
        for board, fw, diagnostic, expected in GOLDEN:
            d = m.decode(
                json.dumps(
                    dict(
                        schema=1,
                        board=board,
                        framework=fw,
                        name="Golden",
                        diagnostic=diagnostic,
                        pins={},
                    )
                )
            )
            self.assertEqual(gen.token(d), expected)
            self.assertEqual(gen.token(project.migrate(d)), expected)

    def test_upgrade_keeps_everything(self):
        d = legacy()
        before = json.dumps(d)
        new = project.migrate(d)
        self.assertEqual(json.dumps(d), before)
        self.assertEqual(new["schema"], project.SCHEMA)
        self.assertEqual(new["note_from_elsewhere"], {"keep": [1, 2]})
        self.assertEqual(gen.token(new), gen.token(d))
        old_files, new_files = gen.files(d), gen.files(new)
        old_files.pop("config.json")
        new_files.pop("config.json")
        self.assertEqual(old_files, new_files)
        # Opening the same file twice must not invent different IDs.
        self.assertEqual(project.migrate(d), new)
        self.assertEqual(m.decode(json.dumps(new)), new)

    def test_foreign_id_fields_survive(self):
        d = legacy(project_id="mine")
        d["buses"]["SPI"]["id"] = "custom"
        new = project.migrate(d)
        self.assertEqual(new["legacy_project_id"], "mine")
        self.assertEqual(new["buses"]["SPI"]["legacy_id"], "custom")
        self.assertEqual(gen.token(new), gen.token(d))

    def test_unknown_fields(self):
        d = m.new()
        d["pins"]["D2"] = dict(m.pin_config(), gesture={"long": 700})
        d["tim2"]["later"] = 1
        d["advanced"]["later"] = 2
        d = m.decode(json.dumps(d))
        self.assertEqual(d["pins"]["D2"]["gesture"], {"long": 700})
        self.assertEqual(set(project.unknown(d)), {"pins.D2.gesture", "tim2.later", "advanced.later"})
        issues = m.validate(d)
        self.assertEqual([i for i in issues if i[0] == "Error"], [])
        self.assertTrue(any("pins.D2.gesture" in msg for _, _, msg in issues))

    def test_newer_and_broken_schemas(self):
        with self.assertRaises(project.NewerSchema):
            m.decode(json.dumps(dict(m.new(), schema=3)))
        for schema in (0, True, "2", None):
            with self.assertRaises(ValueError):
                m.decode(json.dumps(dict(m.new(), schema=schema)))
        d = project.fill_ids(dict(m.new(), pins={"D2": m.pin_config(), "D3": m.pin_config()}))
        d["pins"]["D3"]["id"] = d["pins"]["D2"]["id"]
        with self.assertRaises(ValueError):
            m.decode(json.dumps(d))
        d["pins"]["D3"]["id"] = "sig_nope"
        with self.assertRaises(ValueError):
            m.decode(json.dumps(d))

    def test_rename_and_move_keep_references(self):
        d = project.migrate(legacy())
        signal = d["pins"]["D7"]["id"]
        d["rules"] = [rule_for(d, signal)]
        d["pins"]["D7"]["label"] = "DATA_COMMAND"
        moved = project.move(d, "D7", "D8")
        self.assertEqual(moved["pins"]["D8"]["id"], signal)
        self.assertEqual(moved["pins"]["D8"]["label"], "DATA_COMMAND")
        self.assertNotIn("D7", moved["pins"])
        self.assertEqual(moved["components"][0]["options"]["DC"], "D8")
        self.assertEqual(moved["rules"][0]["when"]["left"], signal)
        self.assertIn(signal, project.ids(moved))
        self.assertIn("D7", d["pins"])
        self.assertEqual(project.move(moved, "D8", "D7"), d)

    def test_rejected_moves(self):
        d = project.migrate(legacy())
        options = dict(project.move_options(d, "A0"))
        self.assertEqual(options["A1"], "")
        self.assertIn("Unsupported function", options["D8"])
        self.assertIn("SPI", options["D11"])
        self.assertIn("CS", options["D4"])
        for source, target in (("A0", "D8"), ("A0", "D4"), ("D9", "D8")):
            with self.assertRaises(ValueError):
                project.move(d, source, target)
        d["pins"]["A0"]["locked"] = True
        with self.assertRaises(ValueError):
            project.move(d, "A0", "A1")

    def test_duplicate_rewrites_references(self):
        d = project.migrate(legacy())
        d["rules"] = [rule_for(d, d["pins"]["D7"]["id"])]
        copy = project.duplicate(d, "Fan_copy")
        self.assertFalse(project.references(d) & project.references(copy))
        self.assertEqual(copy["rules"][0]["when"]["left"], copy["pins"]["D7"]["id"])
        self.assertEqual(m.decode(json.dumps(copy)), copy)


class Resources(unittest.TestCase):
    def test_pin_conflicts_match_validation(self):
        for board, b in m.BOARDS.items():
            for fw in b.frameworks:
                d = dict(m.new(board), framework=fw)
                buses = [k for k in m.bus_names(d) if k != "I2S"][:1]
                if not buses:
                    continue
                d = m.assign(d, buses)
                self.assertEqual(resources.conflicts(d), [], (board, fw))
                pin = d["buses"][buses[0]]["pins"][0]
                d["pins"][pin] = m.pin_config("Output")
                clash = {claim.name for claim, _ in resources.conflicts(d)}
                errors = {p for level, p, _ in m.validate(d) if level == "Error"}
                self.assertEqual(clash, {pin}, (board, fw))
                self.assertIn(pin, errors, (board, fw))

    def test_shared_hardware(self):
        d = dict(m.new("pico"), framework="Pico SDK")
        d["pins"] = {"GP0": m.pin_config("PWM"), "GP16": m.pin_config("PWM")}
        clash = resources.conflicts(d)
        self.assertEqual(clash[0][0].name, "PWM slice 0 channel A")
        self.assertTrue(any("CONFLICT" in line for line in resources.table(d)))
        d = m.assign(dict(m.new("blackpill_f401cc"), framework="STM32Cube"), ["SPI"])
        d["pins"]["PA0"] = m.pin_config("ADC")
        d.update(adc_dma=True, ports={"spi_tx": 1, "spi_rx": 1})
        clash = {claim.name for claim, _ in resources.conflicts(d)}
        self.assertEqual(clash, {"DMA2_Stream0"})
        self.assertTrue(any("DMA2_Stream0" in msg for _, _, msg in m.validate(d)))


class Timing(unittest.TestCase):
    def test_rules(self):
        self.assertTrue(timing.reached(5, timing.WRAP - 5, 10))
        self.assertFalse(timing.reached(4, timing.WRAP - 5, 10))
        self.assertEqual([timing.scale(p, 100, 255) for p in (0, 50, 100)], [0, 128, 255])
        with self.assertRaises(ValueError):
            timing.scale(101, 100, 255)
        events = [(5, 1, 0, "b"), (5, 0, 1, "a"), (4, 9, 2, "first")]
        self.assertEqual([e[3] for e in timing.in_order(events)], ["first", "a", "b"])

    def test_scenarios(self):
        for name, times, debounce, expected in timing.SCENARIOS:
            self.assertEqual(timing.debounced_edges(times, debounce), expected, name)

    @unittest.skipUnless(shutil.which("g++"), "needs a host compiler")
    def test_generated_handler_matches(self):
        source = ["#include <stdint.h>", "#include <stdio.h>", "static uint32_t clock_ms;"]
        source.append("static uint32_t millis() { return clock_ms; }")
        body = []
        for i, (_, times, debounce, _) in enumerate(timing.SCENARIOS):
            d = m.new()
            d["pins"]["D2"] = m.pin_config("Input", irq="CHANGE", debounce=debounce)
            text = gen.files(d)["src/main.cpp"]
            start = text.index("volatile uint32_t edges_D2")
            handler = text[start : text.index("\n}", start) + 2]
            source.append(f"namespace s{i} {{\n{handler}\n}}")
            for t in times:
                body.append(f"clock_ms = {t % timing.WRAP}u; s{i}::edge_D2();")
            body.append(f'printf("%u\\n", (unsigned)s{i}::edges_D2);')
        source.append("int main() {\n" + "\n".join(body) + "\n}")
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "handler.cpp"
            path.write_text("\n".join(source))
            exe = Path(tmp) / "handler.exe"
            subprocess.run([shutil.which("g++"), "-o", str(exe), str(path)], check=True)
            output = subprocess.run([str(exe)], capture_output=True, text=True, check=True).stdout
        self.assertEqual([int(x) for x in output.split()], [case[3] for case in timing.SCENARIOS])


class Folder(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        env = patch.dict(os.environ, {"BENCH_FLASHER_STATE": str(self.tmp / "state")})
        env.start()
        self.addCleanup(env.stop)

    def snapshot(self, folder):
        return {
            str(p.relative_to(folder)): p.read_bytes() for p in Path(folder).rglob("*") if p.is_file()
        }


class Store(Folder):
    def test_save_detects_other_edits(self):
        path = self.tmp / "fan.json"
        d = m.new()
        digest = m.save(path, d)
        self.assertEqual(digest, store.file_digest(path))
        path.write_text("changed elsewhere")
        with self.assertRaises(store.Stale):
            m.save(path, d, digest)
        self.assertEqual(path.read_text(), "changed elsewhere")
        m.save(path, d)
        journal, record = store.backups(self.tmp)[0]
        self.assertEqual((journal.parent / "old/fan.json").read_text(), "changed elsewhere")
        store.roll_back(journal)
        self.assertEqual(path.read_text(), "changed elsewhere")

    def test_interrupted_save_keeps_the_old_file(self):
        path = self.tmp / "fan.json"
        d = m.new()
        digest = m.save(path, d)
        before = path.read_bytes()
        d["name"] = "Changed"
        real = os.replace

        def fail(source, target):
            if Path(target) == path:
                raise OSError("disk removed")
            return real(source, target)

        with patch("mcu_store.os.replace", fail), self.assertRaises(OSError):
            m.save(path, d, digest)
        self.assertEqual(path.read_bytes(), before)
        self.assertEqual(sorted(p.name for p in self.tmp.iterdir()), ["fan.json", "state"])
        self.assertIsNone(store.pending(self.tmp))

    def test_second_process_is_refused(self):
        script = (
            "import sys, mcu_store as s\n"
            "with s.lock(sys.argv[1]):\n"
            "    print('held', flush=True); sys.stdin.read()\n"
        )
        child = subprocess.Popen(
            [sys.executable, "-c", script, str(self.tmp)],
            cwd=Path(__file__).parent,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            text=True,
        )
        try:
            self.assertEqual(child.stdout.readline().strip(), "held")
            # Another spelling of the same folder must find the same lock.
            with self.assertRaises(store.Busy) as caught:
                m.save(Path(str(self.tmp).upper()) / "fan.json", m.new())
            self.assertIn(str(child.pid), str(caught.exception))
        finally:
            child.kill()
            child.communicate()
        # The killed process never released its lock. Windows did.
        m.save(self.tmp / "fan.json", m.new())

    def test_failed_write_restores_all_files(self):
        folder = self.tmp / "p"
        d = m.new()
        gen.export(d, folder)
        before = self.snapshot(folder)
        d["pins"]["D2"] = m.pin_config("Output")
        d["name"] = "Other"
        real = store.write_atomic

        def fail(path, data):
            if Path(path).name == store_last:
                raise OSError("disk full")
            real(path, data)

        for store_last in ("platformio.ini", "main.cpp", gen.MANIFEST):
            todo = gen.plan(d, folder)
            if store_last == "platformio.ini":
                next(c for c in todo.changes if c.name == "platformio.ini").action = "update"
            with patch("mcu_store.write_atomic", fail), self.assertRaises(OSError):
                gen.apply(todo)
            self.assertEqual(self.snapshot(folder), before, store_last)
        with patch("mcu_store.write_atomic", fail), self.assertRaises(OSError):
            gen.export(d, self.tmp / "new")
        self.assertFalse((self.tmp / "new").exists())

    def test_crash_is_found_and_undone(self):
        folder = self.tmp / "p"
        d = m.new()
        gen.export(d, folder)
        before = self.snapshot(folder)
        d["pins"]["D2"] = m.pin_config("Output")
        real = store.write_atomic

        class Crash(BaseException):
            pass

        def crash(path, data):
            if Path(path).name == "main.cpp":
                raise Crash
            real(path, data)

        with patch("mcu_store.write_atomic", crash), self.assertRaises(Crash):
            gen.export(d, folder)
        self.assertNotEqual(self.snapshot(folder), before)
        with self.assertRaises(store.Interrupted):
            gen.export(json.loads(before["config.json"]), folder)
        # The user edits a file before the recovery. That edit has to survive.
        readme = folder / "README.md"
        readme.write_text("my notes")
        self.assertEqual(store.roll_back(store.pending(folder)), [])
        after = self.snapshot(folder)
        self.assertEqual(after.pop("README.md"), b"my notes")
        before.pop("README.md")
        self.assertEqual(after, before)

    def test_rollback_keeps_later_edits(self):
        folder = self.tmp / "p"
        d = m.new()
        gen.export(d, folder)
        d["pins"]["D2"] = m.pin_config("Output")
        gen.export(d, folder)
        main = folder / "src/main.cpp"
        main.write_text("// edited later")
        self.assertEqual(
            store.roll_back(store.backups(folder)[0][0]), [str(Path("src/main.cpp")).replace("\\", "/")]
        )
        self.assertEqual(main.read_text(), "// edited later")
        self.assertNotIn("D2", json.loads((folder / "config.json").read_text())["pins"])

    def test_backups_are_limited(self):
        path = self.tmp / "fan.json"
        for i in range(store.KEEP + 3):
            store.save(path, str(i))
        self.assertEqual(len(store.backups(self.tmp)), store.KEEP)

    def test_drafts(self):
        draft = store.Draft()
        draft.write(m.new(), "", "")
        self.assertEqual(store.abandoned(), [])
        draft.held.release()  # What Windows does when the process ends.
        [(path, record)] = store.abandoned()
        self.assertEqual(record["data"]["board"], "uno")
        store.discard(path)
        self.assertEqual(store.abandoned(), [])


class Regenerate(Folder):
    def setUp(self):
        super().setUp()
        self.d = m.new()
        self.d["pins"]["D2"] = m.pin_config("Output")
        self.folder = gen.export(self.d, self.tmp / "p")

    def actions(self, d):
        return {c.name: c.action for c in gen.plan(d, self.folder).changes}

    def test_plan_is_read_only(self):
        before = self.snapshot(self.tmp)
        self.d["pins"]["D3"] = m.pin_config("Output")
        actions = self.actions(self.d)
        self.assertEqual(actions["src/main.cpp"], "update")
        self.assertEqual(actions["src/user.h"], "keep")
        self.assertEqual(actions["platformio.ini"], "same")
        self.assertEqual(self.snapshot(self.tmp), before)

    def test_unchanged_project_writes_nothing(self):
        before = {p: p.stat().st_mtime_ns for p in self.folder.rglob("*")}
        self.d["modified"] = "2030-01-01T00:00:00+00:00"
        gen.export(self.d, self.folder)
        self.assertEqual({p: p.stat().st_mtime_ns for p in self.folder.rglob("*")}, before)

    def test_edits_after_the_preview(self):
        self.d["pins"]["D3"] = m.pin_config("Output")
        for name in ("src/main.cpp", "src/user.h", "platformio.ini", gen.MANIFEST):
            todo = gen.plan(self.d, self.folder)
            path = self.folder / name
            original = path.read_bytes()
            path.write_bytes(original + b"\n// late edit\n")
            before = self.snapshot(self.folder)
            with self.assertRaises(store.Stale):
                gen.apply(todo)
            self.assertEqual(self.snapshot(self.folder), before)
            path.write_bytes(original)

    def test_manifest_alone_grants_nothing(self):
        other = m.new()  # Same default name and board, a different project.
        with self.assertRaisesRegex(ValueError, "different project"):
            gen.export(other, self.folder)
        with self.assertRaisesRegex(ValueError, "different project"):
            gen.export(project.duplicate(self.d, self.d["name"]), self.folder)
        # A manifest that lists a file does not make a changed file replaceable.
        (self.folder / "src/main.cpp").write_text("// mine")
        self.d["pins"]["D3"] = m.pin_config("Output")
        todo = gen.plan(self.d, self.folder)
        self.assertEqual(self.actions(self.d)["src/main.cpp"], "blocked")
        with self.assertRaises(ValueError):
            gen.apply(todo)
        self.assertEqual((self.folder / "src/main.cpp").read_text(), "// mine")

    def test_legacy_folder_is_upgraded_after_review(self):
        old = legacy(components=[], diagnostic=False)
        folder = gen.export(old, self.tmp / "legacy")
        (folder / "src/user.h").write_text("// my callbacks")
        self.assertEqual(json.loads((folder / "config.json").read_text())["schema"], 1)
        todo = gen.plan(project.migrate(old), folder)
        self.assertEqual([c.name for c in todo.updates], ["config.json"])
        self.assertIn('"schema": 2', todo.updates[0].diff())
        gen.apply(todo)
        self.assertEqual((folder / "src/user.h").read_text(), "// my callbacks")
        self.assertEqual(json.loads((folder / "config.json").read_text())["schema"], 2)


class Window(Folder):
    def setUp(self):
        super().setUp()
        self.root, self.app = make_app()
        self.addCleanup(close_window, self.root)
        self.ui = self.open_window()

    def open_window(self):
        ui = Configurator(self.app)
        ui.win.withdraw()
        self.addCleanup(ui.end_draft)
        return ui

    def test_legacy_file_round_trip(self):
        path = self.tmp / "fan.json"
        path.write_text(LEGACY)
        raw = path.read_bytes()
        ui = self.ui
        ui.open(str(path))
        self.assertTrue(ui.legacy)
        self.assertEqual(ui.data, ui.clean)
        with patch("bench_mcu.messagebox.askyesnocancel", return_value=None):
            self.assertFalse(ui.save())
        self.assertEqual(path.read_bytes(), raw)
        copy = self.tmp / "copy.json"
        with patch("bench_mcu.messagebox.askyesnocancel", return_value=False), patch(
            "bench_mcu.filedialog.asksaveasfilename", return_value=str(copy)
        ):
            self.assertTrue(ui.save())
        self.assertEqual(path.read_bytes(), raw)
        self.assertEqual(json.loads(copy.read_text())["schema"], 2)
        ui.open(str(path))
        with patch("bench_mcu.messagebox.askyesnocancel", return_value=True):
            self.assertTrue(ui.save())
        self.assertEqual((self.tmp / "fan.format1.json").read_bytes(), raw)
        self.assertEqual(json.loads(path.read_text())["note_from_elsewhere"], {"keep": [1, 2]})
        self.assertFalse(ui.legacy)

    def test_newer_file_is_shown_only(self):
        path = self.tmp / "new.json"
        path.write_text(json.dumps(dict(m.new(), schema=9)))
        before = self.ui.data
        self.ui.open(str(path))
        self.assertIs(self.ui.data, before)
        self.assertIsNone(self.ui.path)

    def test_two_windows_compete(self):
        path = self.tmp / "fan.json"
        m.save(path, m.new())
        first, second = self.ui, self.open_window()
        for ui, label in ((first, "FIRST"), (second, "SECOND")):
            ui.open(str(path))
            d = json.loads(json.dumps(ui.data))
            d["pins"]["D2"] = m.pin_config("Output", label=label)
            ui.commit(d)
        self.assertTrue(first.save())
        with patch("bench_mcu.messagebox.askyesno", return_value=False) as ask:
            self.assertFalse(second.save())
        ask.assert_called_once()
        self.assertEqual(json.loads(path.read_text())["pins"]["D2"]["label"], "FIRST")
        self.assertNotEqual(second.data, second.clean)
        with patch("bench_mcu.messagebox.askyesno", return_value=True), patch(
            "bench_mcu.filedialog.asksaveasfilename", return_value=str(self.tmp / "b.json")
        ):
            self.assertTrue(second.save())
        self.assertEqual(json.loads((self.tmp / "b.json").read_text())["pins"]["D2"]["label"], "SECOND")

    def test_draft_recovery(self):
        path = self.tmp / "fan.json"
        m.save(path, m.new())
        self.ui.open(str(path))
        self.ui.commit(dict(self.ui.data, pins={"D2": m.pin_config("Output")}))
        self.ui.write_draft()
        lost = self.ui.data
        self.ui.draft.held.release()
        path.write_text(path.read_text() + "\n")  # Someone else touched the project meanwhile.
        on_disk = path.read_bytes()

        ui = self.open_window()
        ui.offer_recovery()
        ui.recovery.win.withdraw()
        [record] = ui.recovery.found.values()
        text = comparison(record)
        self.assertIn("changed after this draft", text)
        self.assertIn('+    "D2": {', text)
        ui.recovery.recover()
        self.assertEqual(ui.data, lost)
        self.assertIsNone(ui.path)
        self.assertNotEqual(ui.data, ui.clean)
        self.assertEqual(path.read_bytes(), on_disk)
        self.assertEqual(store.abandoned(), [])
        self.assertTrue(ui.draft.path.exists())
        with patch("bench_mcu.messagebox.askyesnocancel", return_value=False):
            ui.close()
        self.assertEqual(list((self.tmp / "state/drafts").glob("*.json")), [])

    def test_move_is_one_undo_step(self):
        ui = self.ui
        ui.load(project.migrate(legacy()), None)
        before = ui.data
        dialog = MoveDialog(ui, "D7")
        self.assertTrue(dialog.pins.set("D8", "note").startswith("Available"))
        dialog.pins.selection_set("D8")
        dialog.accept()
        self.assertEqual(ui.data["components"][0]["options"]["DC"], "D8")
        self.assertIn("D8", ui.data["pins"])
        self.assertEqual(len(ui.undo), 1)
        ui.history(False)
        self.assertEqual(ui.data, before)

    def test_editing_keeps_ids_and_unknown_fields(self):
        ui = self.ui
        d = m.assign(m.new(), ["I2C"])
        d["pins"]["D2"] = dict(m.pin_config("Output"), later=1)
        d["buses"]["I2C"]["later"] = 2
        ui.load(project.fill_ids(d), None)
        signal, bus = ui.data["pins"]["D2"]["id"], ui.data["buses"]["I2C"]["id"]
        ui.select("D2")
        ui.bus = "I2C"
        ui.bus_editor()
        from tkinter import ttk

        def press(parent, text):
            for w in parent.winfo_children():
                if isinstance(w, ttk.Button) and w.cget("text") == text:
                    w.invoke()
                    return True
                if press(w, text):
                    return True

        ui.properties.winfo_children()  # The GPIO form rebuilds after each commit.
        self.assertTrue(press(ui.properties, "Apply"))
        self.assertTrue(press(ui.bus_page, "Enable"))
        self.assertEqual((ui.data["pins"]["D2"]["id"], ui.data["pins"]["D2"]["later"]), (signal, 1))
        self.assertEqual((ui.data["buses"]["I2C"]["id"], ui.data["buses"]["I2C"]["later"]), (bus, 2))

    def test_export_review(self):
        ui = self.ui
        with patch("bench_mcu.filedialog.askdirectory", return_value=str(self.tmp)), patch(
            "bench_mcu.review_changes", return_value=False
        ) as review:
            folder = ui.export(True)
            review.assert_not_called()
            before = self.snapshot(folder)
            ui.commit(dict(ui.data, pins={"D2": m.pin_config("Output")}))
            self.assertIsNone(ui.export())
            review.assert_called_once()
            self.assertEqual(self.snapshot(folder), before)
            review.return_value = True
            self.assertEqual(ui.export(), folder)
        self.assertNotEqual(self.snapshot(folder), before)
        with patch("bench_mcu.filedialog.askdirectory", return_value=str(folder)), patch(
            "bench_mcu.messagebox.askyesno", return_value=True
        ):
            ui.restore_export()
        self.assertEqual(self.snapshot(folder), before)

    def test_review_dialog(self):
        folder = gen.export(self.ui.data, self.tmp / "p")
        changed = project.fill_ids(dict(self.ui.data, pins={"D2": m.pin_config("Output")}))
        dialog = ReviewDialog(self.ui, gen.plan(changed, folder))
        dialog.win.withdraw()
        self.assertIn("--- on disk", dialog.box.get("1.0", "end"))
        dialog.accept()
        self.assertTrue(dialog.accepted)
        (folder / "src/main.cpp").write_text("// mine")
        dialog = ReviewDialog(self.ui, gen.plan(changed, folder))
        self.assertTrue(dialog.apply_button.instate(["disabled"]))
        dialog.win.destroy()
        self.assertFalse(dialog.accepted)

    def test_late_build_output(self):
        ui = self.ui
        line = "RAM:   [=]  10.0% (used 100 bytes from 1000 bytes)\n"
        self.app.busy, self.app.job = True, object()
        ui.load(m.new("uno", "Second"), None)
        ui.log(line)
        self.assertEqual(ui.usage["RAM"][0].cget("text"), "RAM  -")
        self.assertIn("Project changed", ui.console.get("1.0", "end"))
        self.app.set_busy(False)
        self.app.job = None
        ui.built = gen.token(ui.data)
        ui.log(line)
        self.assertIn("10.0%", ui.usage["RAM"][0].cget("text"))
        ui.commit(dict(ui.data, pins={"D2": m.pin_config("Output")}))
        ui.log(line)
        self.assertIn("before last edit", ui.usage["RAM"][0].cget("text"))

    def test_compatibility_window(self):
        window = CompatibilityWindow(self.ui)
        window.win.withdraw()
        total = sum(len(b.frameworks) for b in m.BOARDS.values())
        self.assertEqual(len(window.view.get_children()), total)
        window.query.set("n16r8 idf")
        self.assertEqual(len(window.view.get_children()), 1)
        for row in mcu_compat.rows():
            self.assertEqual(row["Compilation"] == mcu_compat.COMPILED, bool(row["Evidence date"]))


if __name__ == "__main__":
    unittest.main()
