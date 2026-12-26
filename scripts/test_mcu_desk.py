"""Editor integration, history, templates and board migration. No editor is started."""

import json
import os
import subprocess
import sys
import time
import unittest
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from test_bench_flasher import close_window, make_app
import bench_mcu_desk as desk
import mcu_codegen as gen
import mcu_editor as editor
import mcu_history as history
import mcu_logic as logic
import mcu_migrate as migrate
import mcu_model as m
import mcu_project as project
import mcu_templates as templates
from bench_mcu import Configurator


def fan(board="esp32dev"):
    """A button that toggles a fan, a display on I2C and an analog input."""
    d = m.new(board, "Fan")
    key, out, light = {"esp32dev": ("IO18", "IO23", "IO34"), "uno": ("D2", "D5", "A0")}[board]
    d["pins"] = {
        key: m.pin_config("Input", label="KEY", pull="Up", active="LOW", button={"events": []}),
        out: m.pin_config("PWM", label="FAN", duty=0),
        light: m.pin_config("ADC", label="LIGHT"),
    }
    d["pins"][key]["button"] = dict(events=["Long"])
    d["buses"]["I2C"] = dict(pins=["IO21", "IO22"] if board == "esp32dev" else ["A4", "A5"], rate=100000)
    project.fill_ids(d)
    d["variables"] = [logic.fresh_variable(d, "limit")]
    rule = dict(logic.fresh_rule(d, "hold"), enabled=True)
    rule["trigger"] = dict(type="Button", source=d["pins"][key]["id"], event="Long")
    rule["then"] = [dict(do="PWM", target=d["pins"][out]["id"], value=500, unit="percent", ms=0), dict(do="Callback", id=project.fresh("action"), name="held")]
    d["rules"] = [rule]
    return project.fill_ids(d)


def errors(d):
    return [i for i in m.validate(d) if i[0] == "Error"]


class State(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.tmp = Path(temp.name)
        env = patch.dict(os.environ, {"BENCH_FLASHER_STATE": str(self.tmp / "state")})
        env.start()
        self.addCleanup(env.stop)


class Editor(State):
    def program(self, name="Code.exe"):
        path = self.tmp / "My Editor é" / name
        path.parent.mkdir(exist_ok=True)
        path.write_bytes(b"")
        return str(path)

    def test_arguments_stay_separate(self):
        folder = self.tmp / "a & b ^ (é) %PATH%"
        args = editor.command(self.program(), folder, folder / "x;y.c", 12, 3)
        self.assertEqual(args[1:], [str(folder), "--goto", f"{folder / 'x;y.c'}:12:3"])
        self.assertEqual(editor.command(self.program("other.exe"), folder, folder / "x.c", 12)[1:], [str(folder / "x.c")])
        with self.assertRaises(ValueError):
            editor.command("code", folder)
        with self.assertRaises(ValueError):
            editor.command(str(self.tmp / "gone.exe"), folder)
        if os.name == "nt":
            with self.assertRaises(ValueError):
                editor.command(self.program("code.cmd"), folder)

    def test_launch_passes_paths_intact(self):
        out = self.tmp / "out.json"
        script = self.tmp / "show.py"
        script.write_text("import json,sys,pathlib;pathlib.Path(sys.argv[1]).write_text(json.dumps(sys.argv[2:]))")
        odd = str(self.tmp / 'a & b "c" %TEMP% é')
        editor.launch([sys.executable, str(script), str(out), odd])
        end = time.time() + 20
        while not (out.exists() and out.read_text()) and time.time() < end:
            time.sleep(0.05)
        self.assertEqual(json.loads(out.read_text()), [odd])

    def test_places_and_diagnostics(self):
        d = fan()
        folder = gen.export(d, self.tmp / "p")
        rule, key = d["rules"][0]["id"], d["pins"]["IO18"]["id"]
        first = editor.locate(folder, d, rule)[0]
        self.assertEqual((first.kind, first.path), ("Your code", "src/user.h"))
        self.assertIn("held", first.text)
        kinds = {p.kind for p in editor.locate(folder, d, key)}
        self.assertLessEqual({"Your code", "Definition"}, kinds)
        self.assertEqual(editor.objects_on(d, "constexpr int BF_FAN = 23;"), [d["pins"]["IO23"]["id"]])
        main = folder / "src/main.cpp"
        self.assertEqual(editor.diagnostic("src/main.cpp:7:3: error: x", folder)[1:], (7, 3))
        self.assertEqual(editor.diagnostic(f"{main}:9: warning: x", folder)[1:], (9, 0))
        (self.tmp / "other.c").write_text("")
        for text in ("../other.c:3:1: error: x", f"{self.tmp / 'other.c'}:3:1: error: x", "command:run.c:1:1: x", "RAM: 12.3% (used 1:2)", "src/gone.cpp:1:1: error"):
            self.assertIsNone(editor.diagnostic(text, folder), text)

    def test_watch(self):
        folder = gen.export(fan(), self.tmp / "p")
        watch = editor.Watch(folder)
        self.assertEqual(watch.changed(), [])
        (folder / ".pio").mkdir()
        (folder / ".pio/x.c").write_text("")
        os.utime(folder / "src/main.cpp", (1, 1))  # Touched, not changed.
        self.assertEqual(watch.changed(), [])
        (folder / "src/user.h").write_text("// mine")
        (folder / "src/more.cpp").write_text("")
        names = watch.changed()
        self.assertEqual(names, ["src/more.cpp", "src/user.h"])
        self.assertTrue(watch.fresh(names))
        watch.put_off(names)
        self.assertFalse(watch.fresh(watch.changed()))
        (folder / "src/user.h").write_text("// mine too")
        self.assertTrue(watch.fresh(watch.changed()))
        folder.rename(self.tmp / "moved")
        self.assertIsNone(watch.changed())

    def test_snapshots_are_private_copies(self):
        a, b = editor.snapshots("src/main.cpp", [("old", "1"), ("new", "2")])
        self.assertEqual((a.name, a.read_text(), b.read_text()), ("main.cpp", "1", "2"))
        editor.snapshots("src/main.cpp", [("old", "1")])
        self.assertFalse(a.exists())


class History(State):
    def test_records_and_integrity(self):
        d = fan()
        history.record(d)
        history.record(dict(d, modified="later"))
        self.assertEqual(len(history.entries(d["project_id"])), 1)
        history.record(d, history.SNAPSHOT, "First")
        e = deepcopy(d)
        e["pins"]["IO23"]["duty"] = 9
        history.record(e)
        found = history.entries(d["project_id"])
        self.assertEqual([x.kind for x in found], ["Saved", "Snapshot", "Saved"])
        self.assertEqual(found[0].parent, found[1].digest)
        item = json.loads(found[0].path.read_text())
        item["data"]["pins"]["IO23"]["duty"] = 10
        found[0].path.write_text(json.dumps(item))
        found[1].path.write_text("{")
        bad = history.entries(d["project_id"])
        self.assertTrue(bad[0].problem and bad[1].problem and bad[0].data is None)

    def test_cleanup_keeps_snapshots(self):
        d = fan()
        history.record(d, history.SNAPSHOT, "Keep")
        for duty in range(6):
            d = deepcopy(d)
            d["pins"]["IO23"]["duty"] = duty + 1
            history.record(d)
        old = history.expired(d["project_id"], 2)
        self.assertEqual(len(old), 4)
        self.assertNotIn("Keep", [e.label for e in old])

    def test_rename_and_move_are_not_removals(self):
        a = fan()
        b = project.move(a, "IO18", "IO19")
        b["pins"]["IO19"]["label"] = "BUTTON"
        b["rules"] = []
        rows = history.differences(a, b)
        self.assertIn(("Wiring", "BUTTON", "Pin", "IO18", "IO19"), rows)
        self.assertIn(("Wiring", "BUTTON", "Name", "KEY", "BUTTON"), rows)
        self.assertEqual([r[1] for r in rows if r[2] == "Removed"], ["hold"])
        self.assertEqual([r[0] for r in history.wiring(a, b)], ["BUTTON"])


class Migrate(State):
    def test_same_ids_and_rules_on_another_board(self):
        for source, board, fw in (("esp32dev", "esp32-s3-devkitc-1", "Arduino"), ("esp32dev", "uno", "Arduino"), ("uno", "esp32dev", "Arduino"), ("uno", "pico", "Pico SDK")):
            d = fan(source)
            before = json.dumps(d)
            r = migrate.migrate(d, board, fw)
            with self.subTest(source=source, board=board):
                self.assertEqual(r.problems, [])
                self.assertEqual(json.dumps(d), before)
                self.assertNotEqual(r.draft["project_id"], d["project_id"])
                self.assertEqual({c["id"] for c in r.draft["pins"].values()}, {c["id"] for c in d["pins"].values()})
                self.assertEqual(r.draft["rules"], d["rules"])
                self.assertEqual(r.draft["pins"][next(i.new for i in r.items if i.name == "KEY")]["button"], dict(events=["Long"]))
                gen.files(r.draft)
                self.assertIn("## Wiring", migrate.report(r))

    def test_lock_and_conflict(self):
        d = fan("uno")
        key = d["pins"]["D2"]["id"]
        r = migrate.migrate(d, "nanoatmega328", "Arduino", {key: "D7"})
        self.assertEqual(next(i.new for i in r.items if i.ident == key), "D7")
        r = migrate.migrate(d, "nanoatmega328", "Arduino", {key: "A4"})
        self.assertEqual(next(i.new for i in r.items if i.ident == key), "A4")
        self.assertEqual(next(i.status for i in r.items if i.name == "I2C"), migrate.BLOCKED)

    def test_lost_touch_is_not_replaced(self):
        d = m.new("esp32dev", "Pad")
        d["pins"]["IO4"] = m.pin_config("Touch", label="PAD")
        project.fill_ids(d)
        r = migrate.migrate(d, "esp32-c3-devkitm-1", "Arduino")
        self.assertEqual([i.name for i in migrate.unresolved(r)], ["PAD"])
        self.assertEqual([c["mode"] for c in r.draft["pins"].values()], ["Touch"])
        self.assertTrue(r.problems)
        with self.assertRaises(ValueError):
            gen.files(r.draft)

    def test_voltage_is_flagged(self):
        r = migrate.migrate(fan("uno"), "esp32dev", "Arduino")
        self.assertIn(("Logic voltage", migrate.ADAPT), [(i.name, i.status) for i in r.items])


class Templates(State):
    def test_insert_twice(self):
        d = fan()
        t = templates.create(d, "Fan control", chosen={d["rules"][0]["id"]})
        self.assertEqual((len(t["data"]["pins"]), t["data"]["buses"]), (2, {}))  # Only what the rule needs.
        templates.keep(t)
        stored = templates.stored()[0][0]
        n = m.new("esp32-s3-devkitc-1", "Two")
        for pins in (("IO4", "IO5"), ("IO6", "IO7")):
            n = templates.insert(n, stored, dict(zip([i for i, _, _ in templates.inputs(stored)], pins)))
        self.assertEqual(errors(n), [])
        self.assertEqual([r["name"] for r in n["rules"]], ["hold", "hold_2"])
        self.assertEqual(n["rules"][1]["trigger"]["source"], n["pins"]["IO6"]["id"])
        self.assertFalse(project.references(d) & project.references(n))
        self.assertEqual([c["label"] for c in n["pins"].values()], ["KEY", "FAN", "KEY_2", "FAN_2"])

    def test_reuse_and_missing_pin(self):
        d = fan()
        t = templates.create(d, "x", chosen={d["rules"][0]["id"]})
        key, out = (i for i, _, _ in templates.inputs(t))
        with self.assertRaisesRegex(ValueError, "FAN"):
            templates.insert(d, t, {key: "IO19"})
        e = templates.insert(d, t, {key: "IO19", out: "IO23"})
        self.assertEqual(len(e["pins"]), 4)
        self.assertEqual(e["rules"][1]["then"][0]["target"], d["pins"]["IO23"]["id"])

    def test_template_updates_keep_own_changes(self):
        d = fan()
        t = templates.keep(templates.create(d, "Fan", chosen={d["rules"][0]["id"]}))
        names = [i for i, _, _ in templates.inputs(t)]
        free = {i: next(p for p in templates.choices(d, t, i) if p not in d["pins"]) for i in names[:1]}
        for i in names[1:]:
            free[i] = next(p for p in templates.choices(d, t, i) if p not in d["pins"] and p not in free.values())
        own = templates.insert(d, t, free)  # Into the project it came from, which holds the same IDs.
        self.assertEqual(errors(own), [])
        self.assertEqual(len(own["rules"]), len(d["rules"]) + 1)
        self.assertEqual(own["rules"][: len(d["rules"])], d["rules"])
        record = own["templates"][0]
        self.assertEqual(templates.compare(own, record, t), [])
        self.assertEqual(project.identity(templates.detach(own, 0)), project.identity(own))
        self.assertNotIn("templates", templates.detach(own, 0))
        # The template and the project change different settings, and one setting differently.
        newer = json.loads(json.dumps(t))
        rule, mine = newer["data"]["rules"][0], own["rules"][-1]
        rule["priority"], rule["enabled"], mine["enabled"] = 70, False, True
        rule["limit"], mine["limit"] = 1000, 2000
        newer = templates.keep(newer)
        self.assertEqual(newer["version"], 2)
        copy = project.duplicate(own, "Copy")
        for x in (own, copy, json.loads(json.dumps(copy))):
            rows = templates.compare(x, x["templates"][0], newer)
            self.assertEqual({(r[0], r[3]) for r in rows}, {("new", "priority"), ("new", "enabled"), ("both", "limit")})
            out = templates.update(x, 0, newer, [r for r in rows if r[0] == "new"])
            last = out["rules"][-1]
            self.assertEqual((last["priority"], last["enabled"], last["limit"], last["trigger"]), (70, False, 2000, x["rules"][-1]["trigger"]))
            self.assertEqual(out["templates"][0]["version"], 2)
            self.assertEqual({(r[0], r[3]) for r in templates.compare(out, out["templates"][0], newer)}, {("own", "limit")})
            self.assertEqual(errors(out), [])
        own["templates"][0]["data"] = {}
        with self.assertRaises(ValueError):
            m.decode(json.dumps(own))

    def test_versions_and_bad_files(self):
        t = templates.keep(templates.create(fan(), "x"))
        self.assertEqual(templates.keep(dict(t, description="new"))["version"], 2)
        s = templates.start(t, "Again")
        self.assertEqual((errors(s), s["name"]), ([], "Again"))
        for change in (dict(format=2), dict(board="none"), dict(name="../x"), dict(id="../../x"), dict(data=dict(t["data"], scripts=[])), dict(data=dict(t["data"], pins={}))):
            with self.assertRaises(ValueError, msg=str(change)[:60]):
                templates.check({**t, **change})


class Windows(State):
    def setUp(self):
        super().setUp()
        self.root, self.app = make_app()
        self.addCleanup(close_window, self.root)
        self.ui = Configurator(self.app)
        self.ui.win.withdraw()
        self.addCleanup(self.ui.end_draft)
        self.ui.load(fan(), None)

    def test_outside_change_and_editor(self):
        ui = self.ui
        with patch("bench_mcu.filedialog.askdirectory", return_value=str(self.tmp)):
            folder = ui.export(True)
        ui.desk.look()
        self.assertEqual(ui.desk.names, [])
        main = folder / "src/main.cpp"
        main.write_text(main.read_text().replace("BF_FAN = 23", "BF_FAN = 19"))
        ui.desk.look()
        self.assertEqual(ui.desk.names, ["src/main.cpp"])
        self.assertIn("src/main.cpp", ui.desk.text.cget("text"))
        ui.desk.put_off()
        self.assertIn("wait for your review", ui.desk.text.cget("text"))
        exe = self.tmp / "Code.exe"
        exe.write_bytes(b"")
        self.app.mcu_editor_path = str(exe)
        with patch("mcu_editor.launch") as launch:
            ui.desk.project()
            self.assertEqual(launch.call_args[0][0], [str(exe), str(folder), "--goto", str(folder / "src/user.h")])
            w = desk.PlacesWindow(ui.desk, folder, ui.data["rules"][0]["id"])
            w.win.withdraw()
            w.open()
            self.assertIn("user.h:", launch.call_args[0][0][-1])
            v = desk.VersionsWindow(ui.desk, folder)
            v.win.withdraw()
            v.open()
            self.assertEqual(launch.call_args[0][0][1], "--diff")
        with patch("bench_mcu_desk.messagebox.askyesnocancel", return_value=None) as ask:
            ui.commit(dict(ui.data, name="Fan", clock=80))
            self.assertIsNone(ui.desk.exported())
            ask.assert_called_once()

    def test_history_window(self):
        ui = self.ui
        with patch("bench_mcu.filedialog.asksaveasfilename", return_value=str(self.tmp / "c.json")):
            ui.save()
        before = ui.data
        d = deepcopy(before)
        d["pins"]["IO23"]["duty"] = 77
        ui.commit(d)
        w = desk.HistoryWindow(ui)
        w.win.withdraw()
        self.assertEqual(len(w.rows.get_children()), 1)
        w.restore()
        self.assertEqual(ui.data, before)
        self.assertEqual([e.kind for e in w.entries], [history.BEFORE, history.SAVED])
        ui.history(False)
        self.assertEqual(ui.data["pins"]["IO23"]["duty"], 77)

    def test_migration_and_template_windows(self):
        ui = self.ui
        source = ui.data
        w = desk.MigrateWindow(ui)
        w.win.withdraw()
        w.board.current(w.keys.index("uno"))
        w.changed(True)
        with patch("bench_mcu_desk.messagebox.askyesno", return_value=True), patch.object(ui, "discard", return_value=False):
            w.accept()
        self.assertIs(ui.data, source)
        with patch("bench_mcu_desk.messagebox.askyesno", return_value=True):
            w.accept()
        self.assertEqual((ui.data["board"], errors(ui.data)), ("uno", []))
        self.assertEqual(history.entries(source["project_id"])[0].kind, history.SNAPSHOT)
        t = desk.TemplateWindow(ui)
        t.win.withdraw()
        form = desk.TemplateForm(t)
        form.win.withdraw()
        form.name.insert(0, "All of it")
        form.accept()
        t.table.selection_set("0")
        ui.load(m.new("uno", "Blank"), None)
        b = desk.BindWindow(t, t.current())
        b.win.withdraw()
        b.accept()
        self.assertEqual((len(ui.data["pins"]), errors(ui.data)), (3, []))
        u = desk.UsedWindow(ui)
        u.win.withdraw()
        ui.win.update()
        self.assertIn("no newer version", u.note.cget("text"))
        self.assertIn("disabled", u.apply.state())
        newer = json.loads(json.dumps(templates.stored()[0][0]))
        newer["data"]["rules"][0]["priority"] = 71
        templates.keep(newer)
        u.fill()
        ui.win.update()
        self.assertEqual([r[0] for r in u.rows], ["new"])
        u.accept()
        self.assertEqual(ui.data["rules"][0]["priority"], 71)
        ui.win.update()
        u.detach()
        self.assertNotIn("templates", ui.data)


if __name__ == "__main__":
    unittest.main()
