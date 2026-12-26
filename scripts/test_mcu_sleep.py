"""Sleep on each board family, and waking from deep sleep with a pin."""

import unittest

import mcu_codegen as gen
import mcu_logic as logic
import mcu_model as m
import mcu_project as project
import mcu_sim
from mcu_devices import BOARDS


def resting(board, where, fw=None, **step):
    d = dict(m.new(board), framework=fw or BOARDS[board].frameworks[0], diagnostic=False)
    d["pins"][where] = dict(m.pin_config("Input"), button=dict(logic.BUTTON, active="HIGH", events=["Press"]))
    project.fill_ids(d)
    key = d["pins"][where]["id"]
    if step.get("pin"):
        step["pin"] = key
    d["variables"] = [logic.fresh_variable(d, "count")]
    then = [dict(do="Sleep", **step), dict(do="Variable", target=d["variables"][0]["id"], op="Add", value=1)]
    d["rules"] = [dict(logic.fresh_rule(d, "rest"), enabled=True, trigger=dict(type="Start"), then=then)]
    return project.fill_ids(d)


def errors(d):
    return " ".join(t for level, _, t in m.validate(d) if level == "Error")


class Sleep(unittest.TestCase):
    def test_light_sleep_everywhere(self):
        for board, b in BOARDS.items():
            pin = next(p for p in b.pins if p not in b.reserved and p not in b.warning and "Input" in b.modes(p, b.frameworks[0]))
            for fw in b.frameworks:
                with self.subTest(board=board, fw=fw):
                    d = resting(board, pin, fw, mode="Light", ms=100)
                    self.assertEqual(errors(d), "")
                    text = "\n".join(t for t in gen.files(d).values() if isinstance(t, str))
                    self.assertEqual(text.count("static uint8_t bf_sleep(uint8_t deep, uint32_t ms) {"), 1)

    def test_deep_sleep_is_checked(self):
        for board, pin, step, text in (
            ("uno", "D2", dict(ms=1000), "does not offer"), ("pico", "GP2", dict(ms=1000), "does not offer"), ("pico2", "GP2", dict(ms=1000), ""),
            ("pico2", "GP2", dict(ms=1000, pin=True), "cannot wake this board"), ("bluepill_f103c8", "PA0", dict(ms=0, pin=True), ""),
            ("bluepill_f103c8", "PA1", dict(ms=0, pin=True), "PA0"), ("esp32dev", "IO33", dict(ms=0, pin=True), ""), ("esp32dev", "IO19", dict(ms=0, pin=True), "stays off"),
            ("esp32-c3-devkitm-1", "IO3", dict(ms=0, pin=True), ""), ("esp32dev", "IO33", dict(ms=0), "sleep time from 10 ms"),
        ):
            with self.subTest(board=board, pin=pin, step=step):
                found = errors(resting(board, pin, mode="Deep", **step))
                self.assertIn(text, found) if text else self.assertEqual(found, "")
        d = resting("blackpill_f401cc", "PA0", "Arduino", mode="Deep", ms=0, pin=True)
        self.assertIn("PWR_WAKEUP_PIN1", gen.files(d)["src/main.cpp"])
        self.assertIn("until PA0 is on", logic.rule_text(d, d["rules"][0]))

    def test_simulation_wakes_with_the_pin(self):
        d = resting("esp32dev", "IO33", mode="Deep", ms=0, pin=True)
        log = [text for _, text in mcu_sim.run(d, mcu_sim.parse(d, "500 IO33 press\n900 IO33 release"), 2000).trace]
        self.assertEqual(log.count("Restart after deep sleep"), 1)
        self.assertEqual(log.count("Deep sleep"), 2)


if __name__ == "__main__":
    unittest.main()
