"""Recordings, playback, scenarios and their checks."""

import json
import time
import unittest
from unittest.mock import patch

import mcu_history as history
import mcu_logic as logic
import mcu_logic_c
import mcu_project as project
import mcu_track as track
from bench_mcu import Configurator
from test_bench_flasher import close_window, make_app
from test_mcu_logic import button, errors, make, rule, variable
from test_mcu_project import Folder
import mcu_model as m


def fan(trace=False):
    d = make(D2=button(("Press", "Release", "Long"), label="OVERRIDE", long=1000), D4=m.pin_config("Output", label="FAN"))
    if trace:
        d.update(trace=True, diagnostic=True)
    pin = lambda p: d["pins"][p]["id"]
    temperature = variable(d, "temperature", known=False, low=-40, high=125)
    rule(d, dict(type="Button", source=pin("D2"), event="Long"), [dict(do="Output", target=pin("D4"), value="Toggle")], name="override")
    rule(
        d, dict(type="Threshold", source=temperature, op=">=", level=40, hysteresis=2, dwell=0, first=True),
        [dict(do="Output", target=pin("D4"), value="On"), dict(do="Callback", id=project.fresh("action"), name="notify")], name="hot",
    )
    return d


class Simulated(unittest.TestCase):
    def test_hold_at_the_boundary(self):
        d = fan()
        self.assertEqual(errors(d), [])
        # The hold is measured between accepted edges, so equal debounce on both keeps the length.
        for hold, times in ((999, 0), (1000, 1), (1001, 1), (4000, 1)):
            t = track.simulate(d, f"100 OVERRIDE press\n{100 + hold} OVERRIDE release", 6000)
            result = track.check(t, dict(kind=track.COUNT, target="FAN", count=times))
            self.assertEqual(result.status, track.PASS, (hold, result))

    def test_checks(self):
        t = track.simulate(fan(), "500 temperature 39\n900 temperature 41\n2000 temperature unknown", 3000)
        check = lambda **c: track.check(t, c).status
        self.assertEqual(check(kind=track.VALUE, target="FAN", what="off", at=899), track.PASS)
        self.assertEqual(check(kind=track.VALUE, target="FAN", what="on", at=950), track.PASS)
        self.assertEqual(check(kind=track.VALUE, target="FAN", what="off", at=950), track.FAIL)
        self.assertEqual(check(kind=track.FIRST, target="hot", what="then", at=890, to=910), track.PASS)
        self.assertEqual(check(kind=track.NEVER, target="override"), track.PASS)
        self.assertEqual(check(kind=track.NEVER, target="hot"), track.FAIL)
        # Missing evidence is never a pass.
        self.assertEqual(check(kind=track.VALUE, target="temperature", what="0", at=10), track.OPEN)
        self.assertEqual(check(kind=track.VALUE, target="FAN", what="on", at=9000), track.OPEN)
        self.assertEqual(check(kind=track.NEVER, target="override", to=9000), track.OPEN)
        self.assertEqual(check(kind=track.VALUE, target="nothing", what="on"), track.OPEN)
        self.assertIn("notify", t.notes[0])

    def test_runs_to_a_condition(self):
        t = track.simulate(fan(), "500 temperature 41\n900 temperature 20\n1500 temperature 50", 3000)
        self.assertEqual([track.next_stop(t, at, "temperature", "") for at in (-1, 500, 900, 1500)], [500, 900, 1500, None])
        self.assertEqual(track.next_stop(t, 0, "hot", "then"), 500)
        self.assertEqual(track.next_stop(t, 500, "temperature", "50"), 1500)
        with self.assertRaises(ValueError):
            track.next_stop(t, 0, "nothing", "")

    def test_repeats_and_compares(self):
        script = "500 temperature 41"
        a, b = fan(), fan()
        b = json.loads(json.dumps(a))
        b["rules"][1]["trigger"]["level"] = 45
        x, y = track.simulate(a, script, 2000), track.simulate(b, script, 2000)
        self.assertEqual(x.rows, track.simulate(a, script, 2000).rows)
        self.assertIsNone(track.first_difference(x, track.simulate(a, script, 2000)))
        when, text = track.first_difference(x, y)
        self.assertEqual(when, 500)
        self.assertIn("nothing in the second", text)

    def test_no_transport(self):
        with patch("serial.Serial", side_effect=AssertionError):
            track.simulate(fan(), "", 100)


class Recorded(Folder):
    def recorder(self):
        d = fan(trace=True)
        return d, track.Recorder(d, 100.0)

    def test_reports(self):
        d, r = self.recorder()
        event = logic.EVENTS.index("Press") + 1
        self.assertTrue(r.take(f"BF1 T 0 5000 E 0 {event}", 101.0))
        self.assertTrue(r.take("BF1 T 1 5040 O 0 1", 101.2))
        self.assertTrue(r.take("BF1 D4=1", 102.0))
        self.assertFalse(r.take("BF1 T 1 5040 O 9 1", 102.0))
        self.assertFalse(r.take("hello", 102.0))
        t = r.finish()
        self.assertEqual([(x[0], x[2], x[3], x[4]) for x in t.rows], [(1000, "E", event - 1, ""), (1040, "O", 1, ""), (2000, "I", 1, track.HOST)])
        self.assertEqual(t.text(t.rows[0]), "press")

    def test_gaps_and_resets(self):
        _, r = self.recorder()
        for number, ms, now in ((0, 5000, 101), (4, 5100, 101.1), (0, 20, 103)):
            r.take(f"BF1 T {number} {ms} O 0 1", now)
        t = r.finish()
        self.assertEqual([x[4] for x in t.rows if x[2] == "G"], [track.LOST, track.RESET])
        self.assertIn("3 reports", t.notes[0])
        self.assertEqual(track.check(t, dict(kind=track.NEVER, target="hot")).status, track.OPEN)
        self.assertIn(track.LOST, t.csv())

    def test_file(self):
        t = track.simulate(fan(), "500 temperature 41", 1000)
        path = self.tmp / "run.json"
        t.save(path)
        again = track.load(path.read_text("utf8"))
        self.assertEqual(again.dump(), t.dump())
        item = t.dump()
        for change in (dict(format=9), dict(rows=[[0, "x", "O", 1, ""]]), dict(rows=[[-1, "", "G", None, ""]]), dict(source="?")):
            with self.assertRaises(ValueError):
                track.load(json.dumps({**item, **change}))

    def test_replay_inputs(self):
        d = fan()
        t = track.simulate(d, "100 OVERRIDE press\n1300 OVERRIDE release\n2000 temperature 50", 3000)
        script, notes = track.to_script(t)
        self.assertEqual(track.simulate(d, script, 3000).rows, t.rows)
        self.assertTrue(any("long" in n for n in notes))

    def test_scenarios_are_kept(self):
        with patch.dict("os.environ", BENCH_FLASHER_STATE=str(self.tmp)):
            item = track.scenario("Hot", "500 temperature 41", 1000, [dict(target="FAN", what="on", at=600)])
            track.keep_scenarios("p1", [item])
            self.assertEqual(track.scenarios("p1"), [item])
            with self.assertRaises(ValueError):
                track.keep_scenarios("p1", [dict(item, length=0)])


class Firmware(unittest.TestCase):
    def test_reports_only_when_asked_for(self):
        plain = fan()
        plain["diagnostic"] = True
        token = project.token(plain)
        plain["trace"] = False
        self.assertEqual(project.token(plain), token)
        self.assertNotIn("bf_say", mcu_logic_c.generate(plain))
        self.assertNotEqual(project.token(dict(plain, trace=True)), token)
        self.assertEqual(mcu_logic_c.generate(dict(plain, trace=True)).count("bf_say("), 4)


class Window(Folder):
    def setUp(self):
        super().setUp()
        patcher = patch.dict("os.environ", BENCH_FLASHER_STATE=str(self.tmp / "state"))
        patcher.start()
        self.addCleanup(patcher.stop)
        self.root, self.app = make_app()
        self.addCleanup(close_window, self.root)
        self.ui = ui = Configurator(self.app)
        ui.win.withdraw()
        self.addCleanup(ui.end_draft)
        self.errors = []
        ui.error = lambda text: self.errors.append(str(text))
        ui.ask = lambda title, text: True
        ui.load(fan(trace=True), None)
        self.view = ui.inspect()

    def finish(self):
        end = time.monotonic() + 15
        while self.view.job.stop and time.monotonic() < end:
            self.root.update()
            time.sleep(0.01)
        self.root.update()

    def test_scenario(self):
        v = self.view
        v.add()
        v.script.insert("end", "500 temperature 41")
        v.edit_checks(lambda items: items.append(dict(track.CHECK, target="FAN", what="on", at=600)))
        v.run()
        self.finish()
        self.assertEqual(v.verdict(v.current), track.PASS)
        self.assertEqual(v.track.source, track.SIMULATED)
        v.timeline.go(0)
        v.timeline.step(1)
        self.assertEqual(v.timeline.cursor, 500)
        self.assertEqual(track.scenarios(self.ui.data["project_id"])[0]["script"], "500 temperature 41")
        # A changed rule makes the result old, and the comparison names the first difference.
        history.record(self.ui.data, history.SNAPSHOT, "before")
        d = json.loads(json.dumps(self.ui.data))
        d["rules"][1]["trigger"]["level"] = 60
        self.ui.commit(d)
        v.watch()
        self.assertEqual(v.verdict(v.current), "Not run")
        v.compare_with(history.entries(d["project_id"])[0])
        self.finish()
        self.assertIn("First difference at 500 ms", v.message.cget("text"))
        self.assertEqual(self.errors, [])

    def test_recording(self):
        ui, sent = self.ui, []
        monitor = self.app.session.monitor
        ui.identity = lambda: (1, project.token(ui.data))
        with patch.object(monitor, "send", lambda text, end: sent.append(text)):
            self.view.record()
            self.assertIsNone(self.view.recorder)  # Nothing starts without a matched board.
            ui.pending_device = ui.identity()
            token = ui.pending_device[1]
            ui.feed(f"BF1 READY {token}\nBF1 CAPS TRACE\n")
            self.view.record()
            self.assertEqual(sent, [f"BF1 {token} TRACE"])
            ui.feed("BF1 T 0 10 O 0 1\nBF1 T 1 900 O 0 0\nBF1 D4=0\n")
            ui.stop_live()
            self.view.watch()
        t = self.view.track
        self.assertEqual([r[2] for r in t.rows], ["O", "I", "O"])
        self.assertIn("connection ended", " ".join(t.notes))
        self.view.take()
        self.assertEqual(self.view.current["name"], "From recording")
        self.view.unsaved = False


if __name__ == "__main__":
    unittest.main()
