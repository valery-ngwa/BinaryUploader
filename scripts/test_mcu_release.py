"""Releases stay unchanged, wrong devices and images are refused, and an interrupted batch repeats nothing."""

import json
import os
import struct
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import bench_partitions as partitions
import mcu_codegen as gen
import mcu_logic as logic
import mcu_model as m
import mcu_project as project
import mcu_release as release
import mcu_store
import test_mcu_logic
import test_mcu_project
from bench_mcu_release import CreateDialog, OtaDialog, ReleaseWindow, ResultDialog


def table(*sizes):
    out = partitions.build_partition_entry("nvs", 1, 2, 0x9000, 0x5000) + partitions.build_partition_entry("otadata", 1, 0, 0xE000, 0x2000)
    at = 0x10000
    for i, size in enumerate(sizes):
        out += partitions.build_partition_entry(f"app{i}", 0, 0x10 + i, at, size)
        at += size
    return out + b"\xff" * 32


def image(size=5000, chip=0):
    return b"\xe9" + bytes(11) + struct.pack("<H", chip) + bytes(size - 14)


def make(diagnostic=True, ota=True):
    d = m.new("esp32dev")
    d["framework"] = "Arduino"
    d["diagnostic"] = diagnostic
    d["system"]["ota"] = int(ota)
    d["pins"]["IO4"] = m.pin_config("Output", label="LAMP")
    return project.fill_ids(d)


class Folder(test_mcu_project.Folder):
    def build(self, d, app=None, sizes=(0x1F0000, 0x1F0000), boot=b"boot"):
        folder = self.tmp / "fw"
        gen.export(d, folder)
        out = folder / ".pio/build/esp32dev"
        out.mkdir(parents=True, exist_ok=True)
        core = self.tmp / "core/packages/framework-arduinoespressif32/tools/partitions"
        core.mkdir(parents=True, exist_ok=True)
        (core / "boot_app0.bin").write_bytes(b"select")
        (out / "bootloader.bin").write_bytes(boot)
        (out / "partitions.bin").write_bytes(table(*sizes))
        (out / "firmware.bin").write_bytes(app or image())
        elf = out / "firmware.elf"
        elf.write_bytes(b"\x7fELF" + project.token(d).encode())
        later = max(p.stat().st_mtime for p in folder.rglob("*") if p.is_file()) + 5
        os.utime(elf, (later, later))
        return folder, elf

    def release(self, d, version="1.0.0", floor="", **build):
        folder, elf = self.build(d, **build)
        return release.create(d, folder, elf, version, "first", floor, core=[self.tmp / "core"])


class Fake:
    """Devices behind ports. No hardware is used."""

    def __init__(self, **devices):
        self.devices, self.written, self.answers, self.bad = devices, [], {}, set()

    def identify(self, port):
        return dict(chip="ESP32-D0WD-V3", mac=self.devices[port], flash_size=4 << 20)

    def write(self, port, info):
        self.written.append(port)
        return (False, "The cable was removed.") if port in self.bad else (True, "Flashed and verified.")

    def started(self, port):
        return self.answers.get(port, True)


class Releases(Folder):
    def test_contents(self):
        d = make()
        r = self.release(d)
        self.assertEqual([(f["role"], f["address"]) for f in r["files"]], [
            (release.BOOT, 0x1000), (release.TABLE, 0x8000), (release.SELECT, 0xE000), (release.APP, 0x10000), (release.SYMBOLS, None),
        ])
        self.assertEqual((r["profile"], r["version"], release.verify(r)), ("Development", "1.0.0", []))
        self.assertEqual(self.release({**d, "diagnostic": False}, "1.1.0")["profile"], "Production")
        self.assertEqual(len(release.parts(r)), 4)
        self.assertTrue(all("elf" not in str(p) for _, p in release.parts(r)))

    def test_never_changes(self):
        d = make()
        r = self.release(d)
        with self.assertRaisesRegex(ValueError, "already exists"):
            self.release(d)
        path = r["folder"] / "firmware.bin"
        with self.assertRaises(PermissionError):
            path.write_bytes(b"x")
        os.chmod(path, 0o666)
        path.write_bytes(b"x")
        self.assertEqual(release.verify(r), ["firmware.bin"])
        with self.assertRaisesRegex(ValueError, "changed or is missing"):
            release.parts(r)
        note = r["folder"] / "release.json"
        os.chmod(note, 0o666)
        note.write_text(note.read_text().replace('"first"', '"other"'))
        found, bad = release.releases(d["project_id"])
        self.assertEqual(found, [])
        self.assertIn("was changed after it was made", bad[0])

    def test_refuses_an_old_build_and_secrets(self):
        d = make()
        folder, elf = self.build(d)
        core = [self.tmp / "core"]
        changed = json.loads(json.dumps(d))
        changed["pins"]["IO4"]["initial"] = "HIGH"
        with self.assertRaisesRegex(ValueError, "changed after the last export"):
            release.create(changed, folder, elf, "1.0", core=core)
        for version in ("", "one", "1", "../1.0", "1.0 "[:-1] + "/x"):
            with self.subTest(version=version), self.assertRaises(ValueError):
                release.create(d, folder, elf, version, core=core)
        key = "-----BEGIN EC " + "PRIVATE KEY-----"
        with self.assertRaisesRegex(ValueError, "private key"):
            release.create(d, folder, elf, "1.0", notes=key, core=core)
        (elf.parent / "firmware.bin").write_bytes(image() + key.encode())
        with self.assertRaisesRegex(ValueError, "private key"):
            release.create(d, folder, elf, "1.0", core=core)
        self.assertEqual(list((mcu_store.root() / "releases" / d["project_id"]).iterdir()), [])

    def test_ota(self):
        d = make()
        r = self.release(d)
        self.assertEqual(release.ota_problems(r, r), [])
        self.assertIn("not known", release.ota_problems(r)[0])
        wrong = self.tmp / "wrong.bin"
        for data, text in ((image(chip=9), "another chip"), (b"text" * 10, "not an application image"), (image(0x1F0001), "but a slot has")):
            wrong.write_bytes(data)
            self.assertIn(text, " ".join(release.ota_problems(r, r, wrong)))
        single = self.release(d, "1.1.0", sizes=(0x1F0000,))
        self.assertIn("no two OTA slots", " ".join(release.ota_problems(single, r)))
        boot = self.release(d, "1.2.0", boot=b"new")
        self.assertIn("bootloader differs", " ".join(release.ota_problems(boot, r)))

    def test_misfits(self):
        r = self.release(make())
        good = dict(chip="ESP32-D0WD-V3 (revision 3)", mac="aa", flash_size=4 << 20)
        self.assertEqual(release.misfits(r, good), [])
        for change, text in ((dict(chip="ESP32-S3 (QFN56)"), "device is esp32s3"), (dict(chip=None), "not identified"), (dict(flash_size=2 << 20), "2 MB of flash"), (dict(mac=None), "did not report")):
            self.assertIn(text, " ".join(release.misfits(r, {**good, **change})))

    def test_rollback(self):
        d = make()
        one = self.release(d)
        two = self.release(d, "1.1.0")
        self.assertEqual(release.rollback(two, [two, one])[0]["version"], "1.0.0")
        self.assertIsNone(release.rollback(one, [two, one])[0])
        strict = self.release(d, "1.2.0", floor="1.2.0")
        back, why = release.rollback(strict, [strict, two, one])
        self.assertIsNone(back)
        self.assertIn("does not allow versions before 1.2.0", why[0])
        kept = json.loads(json.dumps(d))
        kept["variables"] = [dict(logic.fresh_variable(d), name="hours", keep=True)]
        stored = self.release(project.fill_ids(kept), "1.3.0")
        self.assertIn("store their values differently", release.rollback(stored, [stored, one])[1][0])
        boot = self.release(d, "1.4.0", boot=b"new")
        self.assertIn("another bootloader", release.rollback(boot, [boot, one])[1][0])


class Batches(Folder):
    def test_pilot_then_the_rest(self):
        r = self.release(make())
        ops = Fake(COM1="aa", COM2="bb", COM3="cc")
        batch = release.new_batch(r, ["COM1", "COM2", "COM3"])
        with self.assertRaises(ValueError):
            release.approve(batch)
        self.assertIn("pilot device is finished", release.run(batch, r, ops))
        self.assertEqual(ops.written, ["COM1"])
        release.approve(batch)
        self.assertIn("All devices", release.run(batch, r, ops))
        self.assertEqual(ops.written, ["COM1", "COM2", "COM3"])
        self.assertEqual([x["result"] for x in release.records(r["project_id"])], [release.STARTED] * 3)

    def test_failed_pilot_stops(self):
        r = self.release(make())
        ops = Fake(COM1="aa", COM2="bb")
        ops.answers["COM1"] = False
        batch = release.new_batch(r, ["COM1", "COM2"])
        self.assertIn("pilot device failed", release.run(batch, r, ops))
        self.assertEqual(ops.written, ["COM1"])
        self.assertIn("did not answer", batch["devices"][0]["message"])
        self.assertEqual(release.installed(r["project_id"]), {})

    def test_stop_and_resume_without_repeats(self):
        r = self.release(make())
        ops = Fake(COM1="aa", COM2="bb", COM3="cc")
        ops.bad.add("COM2")
        batch = release.new_batch(r, ["COM1", "COM2", "COM3"], pilot=False)
        self.assertIn("Stopped after 1 failure.", release.run(batch, r, ops))
        self.assertEqual(ops.written, ["COM1", "COM2"])
        ops.bad.clear()
        again = release.batches(r["project_id"])[0]
        release.run(again, r, ops)
        self.assertEqual(ops.written, ["COM1", "COM2", "COM2", "COM3"])
        good = [x for x in release.records(r["project_id"]) if x["result"] in release.DONE]
        self.assertEqual([(x["device"], x["attempts"]) for x in good], [("aa", 1), ("bb", 2), ("cc", 1)])
        self.assertFalse(release.record(r, "AA", release.STARTED, batch=batch["id"]))

    def test_interrupted_process(self):
        r = self.release(make())
        ops = Fake(COM1="aa", COM2="bb")

        def crash(port, info):
            ops.written.append(port)
            if port == "COM2":
                raise KeyboardInterrupt
            return True, ""

        batch = release.new_batch(r, ["COM1", "COM2"], pilot=False)
        with patch.object(ops, "write", crash), self.assertRaises(KeyboardInterrupt):
            release.run(batch, r, ops)
        path = release._records(r["project_id"])
        with path.open("a") as f:
            f.write('{"device": "b')  # A line that was cut off.
        again = release.batches(r["project_id"])[0]
        self.assertIn("Interrupted", again["devices"][1]["message"])
        release.run(again, r, ops)
        self.assertEqual(ops.written, ["COM1", "COM2", "COM2"])
        self.assertEqual([x["device"] for x in release.records(r["project_id"])], ["aa", "bb"])

    def test_cancel_and_wrong_devices(self):
        r = self.release(make())
        ops = Fake(COM1="aa", COM2="aa", COM3="cc")
        batch = release.new_batch(r, ["COM1", "COM2", "COM3"], pilot=False, stop_after=0)
        self.assertIn("open devices", release.run(batch, r, ops))
        self.assertIn("already programmed", batch["devices"][1]["message"])
        self.assertEqual(ops.written, ["COM1", "COM3"])
        other = release.new_batch(r, ["COM1", "COM3"], pilot=False)
        self.assertIn("were not touched", release.run(other, r, ops, lambda: len(ops.written) >= 3))
        self.assertEqual(ops.written, ["COM1", "COM3", "COM1"])
        self.assertEqual(other["devices"][1]["state"], release.WAITING)
        ops.identify = lambda port: dict(chip="ESP32-C3", mac="dd", flash_size=4 << 20)
        third = release.new_batch(r, ["COM3"], pilot=False)
        release.run(third, r, ops)
        self.assertEqual((third["devices"][0]["state"], len(ops.written)), (release.FAILED, 3))

    def test_production_build_is_not_called_started(self):
        r = self.release(make(False))
        core = SimpleNamespace()
        device = release.Device(core, SimpleNamespace(cancelled=False), None, r, 921600, print)
        self.assertIsNone(device.started("COM1"))
        ops = Fake(COM1="aa")
        ops.answers["COM1"] = None
        batch = release.new_batch(r, ["COM1"])
        release.run(batch, r, ops)
        self.assertEqual(batch["devices"][0]["state"], release.WRITTEN)

    def test_startup_check(self):
        r = self.release(make())

        class Port:
            def __init__(self, text):
                self.text = text

            def __enter__(self):
                return self

            def __exit__(self, *_):
                pass

            def write(self, data):
                pass

            def read(self, n):
                return self.text

        for token, good in ((r["token"], True), ("0" * 16, False)):
            core = SimpleNamespace(open_serial=lambda port, baud: Port(f"BF1 READY {token}\n".encode()))
            device = release.Device(core, SimpleNamespace(cancelled=False), None, r, 921600, print)
            self.assertIs(device.started("COM1", 0.2), good)


REAL = Path(__file__).resolve().parent.parent / "build/p5a/logic/esp-20"


@unittest.skipUnless((REAL / ".pio/build/esp32dev/firmware.bin").exists() and (Path.home() / ".platformio/packages/framework-arduinoespressif32").exists(), "needs a built sample")
class RealBuild(Folder):
    def test_real_image(self):
        d = m.decode((REAL / "config.json").read_text(encoding="utf8"))
        with patch("mcu_debug.mismatches", return_value=[]):
            r = release.create(d, REAL, REAL / ".pio/build/esp32dev/firmware.elf", "1.0", core=[Path.home() / ".platformio"])
        self.assertEqual(release.pick(r, release.APP)["address"], 0x10000)
        self.assertNotIn("The file is not an application image for an ESP32.", release.ota_problems(r, r))
        self.assertNotIn("The image is for another chip.", release.ota_problems(r, r))


class Windows(test_mcu_logic.Editors):
    def test_window(self):
        d = make()
        helper = Folder()
        helper.tmp = self.tmp
        folder, elf = helper.build(d)
        self.load(d)
        self.ui.output = folder
        w = ReleaseWindow(self.ui, [self.tmp / "core"])
        w.check()
        self.assertIn("choose a release first", self.errors.pop())
        dialog = CreateDialog(w)
        dialog.accept()
        self.assertEqual(self.errors, [])
        dialog = CreateDialog(w)
        dialog.accept()
        self.assertIn("already exists", self.errors.pop())
        dialog.form.vars["version"].set("1.1.0")
        dialog.accept()
        self.assertEqual([r["version"] for r in w.found], ["1.1.0", "1.0.0"])
        self.assertEqual(len(w.files.get_children()), 5)
        ota = OtaDialog(w, w.found[0])
        self.assertIn("Do not send", ota.text.cget("text"))
        ota.now.set("1.0.0")
        ota.show()
        self.assertIn("rule fit", ota.text.cget("text"))
        w.start()
        self.assertIn("at least one port", self.errors.pop())
        w.list.selection_set(w.found[0]["id"])
        result = ResultDialog(w, w.found[0])
        result.accept()
        self.assertIn("serial number", self.errors.pop())
        result.form.vars["device"].set("SN-7")
        result.accept()
        self.assertEqual(w.log.item("0", "values")[1], "sn-7")
        w.log.selection_set("0")
        w.rollback()
        self.assertEqual(w.chosen()["version"], "1.0.0")
        batch = release.new_batch(w.found[0], ["COM1", "COM2"])
        release.run(batch, w.found[0], Fake(COM1="aa", COM2="bb"))
        w.refresh()
        w.old.selection_set("0")
        w.choose_batch()
        self.assertEqual(w.rows.item("COM1", "values")[2], release.STARTED)
        self.assertTrue(w.go_button.instate(["!disabled"]))
        launched = []
        w.launch = lambda r: launched.append(r["version"])
        with patch("bench_mcu_release.messagebox.askokcancel", return_value=False):
            w.go_on()
        self.assertEqual((launched, w.batch["approved"]), ([], False))
        with patch("bench_mcu_release.messagebox.askokcancel", return_value=True):
            w.go_on()
        self.assertEqual((launched, w.batch["approved"]), (["1.1.0"], True))
        w.send_ota()
        self.assertEqual(self.ui.app.ota_tab.source.get(), "file")
        self.assertEqual(self.errors, [])


for name in dir(Windows):
    if name.startswith("test_") and name not in vars(Windows):
        setattr(Windows, name, None)
for cls in (Releases, Batches, RealBuild):
    for name in dir(test_mcu_project.Folder):
        if name.startswith("test_") and name not in vars(cls):
            setattr(cls, name, None)
del cls  # Otherwise the last class is found and run twice.


if __name__ == "__main__":
    unittest.main()
