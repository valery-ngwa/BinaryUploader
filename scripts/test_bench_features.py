"""Tests for the feature modules: graph, bench tests, partitions, library, NVS, OTA, device, batch.

Nothing here opens a real serial port, erases, or flashes a board.
"""

import hashlib
import importlib.util
import json
import queue
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))

import bench_flasher as flasher
import bench_library as library
import bench_nvs as nvs
import bench_ota as ota
import bench_partitions as parts
import bench_plot as plot
import bench_tests as btests
from bench_device import map_rows, parse_efuse_summary, security_overview
from test_bench_flasher import FakeSerial, close_window, make_app, merged_image


def partition_table(*entries):
    data = b"".join(parts.build_partition_entry(*entry) for entry in entries)
    return data + b"\xff" * (parts.PARTITION_TABLE_SIZE - len(data))


DEFAULT_TABLE = (
    ("nvs", 0x01, 0x02, 0x9000, 0x5000),
    ("otadata", 0x01, 0x00, 0xE000, 0x2000),
    ("app0", 0x00, 0x10, 0x10000, 0x140000),
    ("app1", 0x00, 0x11, 0x150000, 0x140000),
    ("spiffs", 0x01, 0x82, 0x290000, 0x170000),
)


class PartitionTests(unittest.TestCase):
    def test_parse_table(self):
        table = parts.parse_partition_table(partition_table(*DEFAULT_TABLE))
        self.assertEqual([p.label for p in table], ["nvs", "otadata", "app0", "app1", "spiffs"])
        self.assertEqual(table[0].subtype_name, "nvs")
        self.assertEqual(table[2].subtype_name, "ota_0")
        self.assertEqual(parts.nvs_partition(table).offset, 0x9000)
        with self.assertRaises(ValueError):
            parts.parse_partition_table(b"\xff" * 64)
        with self.assertRaises(ValueError):
            parts.parse_partition_table(b"\x00" * 64)

    def test_running_partition_follows_otadata(self):
        table = parts.parse_partition_table(partition_table(*DEFAULT_TABLE))
        self.assertEqual(parts.running_app_partition(table, None).label, "app0")
        otadata = parts.build_ota_entry(1) + b"\xff" * (0x1000 - 32) + parts.build_ota_entry(2)
        seq = parts.parse_otadata(otadata)
        self.assertEqual(seq, 2)
        self.assertEqual(parts.running_app_partition(table, seq).label, "app1")
        # An entry marked invalid (rolled back) is ignored.
        rolled_back = parts.build_ota_entry(1) + b"\xff" * (0x1000 - 32) + parts.build_ota_entry(2, state=3)
        self.assertEqual(parts.parse_otadata(rolled_back), 1)
        self.assertIsNone(parts.parse_otadata(b"\xff" * 0x2000))

    def test_app_description_and_versions(self):
        desc = parts.parse_app_description(parts.build_app_image("v1.4.2", "cold-room"))
        self.assertEqual(desc["version"], "v1.4.2")
        self.assertEqual(desc["project"], "cold-room")
        self.assertFalse(desc["generic"])
        self.assertEqual(parts.app_version(desc), "v1.4.2")
        self.assertIsNone(parts.parse_app_description(b"\x00" * 256))
        self.assertEqual(parts.compare_versions("1.10.0", "1.9.9"), 1)
        self.assertEqual(parts.compare_versions("v2.0", "2.0.0"), 0)
        self.assertEqual(parts.compare_versions("1.2", "1.2.1"), -1)
        self.assertIsNone(parts.compare_versions("dev", "1.0"))
        arduino = parts.parse_app_description(parts.build_app_image("esp-idf: v4.4.7 38eeba213a", "arduino-lib-builder"))
        self.assertTrue(arduino["generic"])
        self.assertIsNone(parts.app_version(arduino))

    def test_app_description_from_merged_image(self):
        with tempfile.TemporaryDirectory() as folder:
            image = bytearray(b"\xff" * 0x20000)
            image[0] = 0xE9
            table = partition_table(("app0", 0x00, 0x10, 0x10000, 0x10000))
            image[0x8000:0x8000 + len(table)] = table
            app = parts.build_app_image("3.1.0", "drying-room")
            image[0x10000:0x10000 + len(app)] = app
            path = Path(folder) / "merged.bin"
            path.write_bytes(image)
            desc = parts.app_description_from_parts([(0, path)])
            self.assertEqual(desc["version"], "3.1.0")


class PlotTests(unittest.TestCase):
    def test_parse_values(self):
        self.assertEqual(plot.parse_values("temp=4.2 hum=81"), {"temp": 4.2, "hum": 81.0})
        self.assertEqual(plot.parse_values("temp: -3.5, door: 1"), {"temp": -3.5, "door": 1.0})
        self.assertEqual(plot.parse_values("I (1234) main: temp=4.5"), {"temp": 4.5})
        self.assertEqual(plot.parse_values("1.5, 2.5 3"), {"field1": 1.5, "field2": 2.5, "field3": 3.0})
        self.assertEqual(plot.parse_values("Connecting to wifi"), {})
        self.assertEqual(plot.parse_values("version=1.2.3"), {})

    def test_splitter_and_store(self):
        splitter = plot.LineSplitter()
        self.assertEqual(splitter.feed("temp=1\ntem"), ["temp=1"])
        self.assertEqual(splitter.feed("p=2\r\n"), ["temp=2"])
        store = plot.SeriesStore()
        store.add(100.0, {"temp": 1.0})
        store.add(101.0, {"temp": 3.0, "hum": 50.0})
        self.assertEqual(store.names(), ["temp", "hum"])
        self.assertEqual(store.stats("temp")["avg"], 2.0)
        self.assertEqual(store.stats("temp", since=100.5)["min"], 3.0)
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "graph.csv"
            self.assertEqual(store.export_csv(path), 2)
            lines = path.read_text(encoding="utf-8").splitlines()
            self.assertEqual(lines[0], "time,seconds,temp,hum")
            self.assertTrue(lines[1].endswith(",0.000,1,"))

    def test_axes_and_decimation(self):
        ticks = plot.nice_ticks(-3.2, 17.9)
        self.assertLessEqual(ticks[0], -3.2)
        self.assertGreaterEqual(ticks[-1], 17.9)
        samples = [(float(i), float(i % 7)) for i in range(10000)]
        reduced = plot.decimate(samples, 100)
        self.assertLessEqual(len(reduced), 200)
        self.assertEqual(min(v for _t, v in reduced), 0.0)
        self.assertEqual(max(v for _t, v in reduced), 6.0)


class FakeBoard:
    """Answers commands the way firmware would, for the test runner."""

    def __init__(self, runner, replies):
        self.runner = runner
        self.replies = replies
        self.sent = []
        self.resets = 0

    def send(self, text):
        self.sent.append(text)
        for line in self.replies.get(text, []):
            threading.Timer(0.02, self.runner.feed_line, args=(line,)).start()

    def reset(self):
        self.resets += 1
        threading.Timer(0.02, self.runner.feed_line, args=("rst:0x1 boot ok",)).start()
        threading.Timer(0.05, self.runner.feed_line, args=("READY",)).start()


class BenchTestTests(unittest.TestCase):
    PLAN = {
        "name": "Smoke",
        "fail_on": ["Guru Meditation"],
        "steps": [
            {"name": "Boot", "reset": True, "expect": "READY", "timeout": 2},
            {"send": "status", "expect": "re:STATUS\\s+OK", "timeout": 1},
            {"send": "read", "expect_value": "temp", "min": -30, "max": 10, "timeout": 1},
            {"wait": 0.1},
        ],
    }

    def run_plan(self, plan_data, replies):
        plan = btests.parse_plan(plan_data)
        runner = btests.TestRunner(plan, send=lambda text: None)
        board = FakeBoard(runner, replies)
        runner.send = board.send
        runner.reset = board.reset
        runner.run()
        return runner, board

    def test_passing_plan(self):
        runner, board = self.run_plan(self.PLAN, {"status": ["STATUS  OK"], "read": ["temp=4.5 hum=80"]})
        self.assertTrue(runner.passed, [r.detail for r in runner.results])
        self.assertEqual(board.sent, ["status", "read"])
        self.assertEqual(board.resets, 1)
        self.assertIn("temp = 4.5", runner.results[2].detail)

    def test_value_out_of_range_fails_and_skips_the_rest(self):
        runner, _board = self.run_plan(self.PLAN, {"status": ["STATUS OK"], "read": ["temp=25"]})
        self.assertFalse(runner.passed)
        self.assertEqual([r.status for r in runner.results], ["pass", "pass", "fail", "skip"])
        self.assertIn("25", runner.results[2].detail)

    def test_fail_on_text_fails_the_step(self):
        runner, _board = self.run_plan(self.PLAN, {"status": ["Guru Meditation Error: Core 0 panic'ed"]})
        self.assertEqual(runner.results[1].status, "fail")
        self.assertIn("Guru Meditation", runner.results[1].detail)

    def test_timeout(self):
        runner, _board = self.run_plan({"steps": [{"send": "x", "expect": "never", "timeout": 0.2}]}, {})
        self.assertEqual(runner.results[0].status, "fail")
        self.assertIn("within 0.2 s", runner.results[0].detail)

    def test_plan_errors(self):
        for data, message in (
            ({}, "steps"),
            ({"steps": [{}]}, "does nothing"),
            ({"steps": [{"expect": "a", "wait": 1}]}, "only one"),
            ({"steps": [{"expect": "re:("}]}, "regular expression"),
            ({"steps": [{"sned": "x"}]}, "unknown fields"),
            ({"steps": [{"min": 1, "send": "x"}]}, "need expect_value"),
        ):
            with self.assertRaises(btests.PlanError) as caught:
                btests.parse_plan(data)
            self.assertIn(message, str(caught.exception))

    def test_report(self):
        runner, _board = self.run_plan(self.PLAN, {"status": ["STATUS OK"], "read": ["temp=1"]})
        report = btests.format_report(runner.plan, runner.results, device="ESP32 · MAC aa")
        self.assertIn("Result: PASS", report)
        self.assertIn("[PASS] Boot", report)


class NvsTests(unittest.TestCase):
    ROWS = [
        {"namespace": "config", "key": "room", "encoding": "string", "value": "Cold room {n}"},
        {"namespace": "config", "key": "id", "encoding": "u32", "value": "{n}"},
        {"namespace": "net", "key": "host", "encoding": "string", "value": "bench-{mac_short}"},
    ]

    def test_substitution(self):
        now = __import__("datetime").datetime(2026, 11, 18, 9, 5, 0)
        self.assertEqual(nvs.substitute("ID-{n:04d}", 7), "ID-0007")
        self.assertEqual(nvs.substitute("{mac_short}", 0, "F4:12:FA:AA:BB:CC"), "aabbcc")
        self.assertEqual(nvs.substitute("{date}", now=now), "2026-11-18")
        with self.assertRaises(nvs.ConfigError):
            nvs.substitute("{mac}", 0, None)

    def test_validation(self):
        bad = (
            {"namespace": "config", "key": "a" * 16, "encoding": "string", "value": "x"},
            {"namespace": "config", "key": "n", "encoding": "u8", "value": "300"},
            {"namespace": "config", "key": "n", "encoding": "i8", "value": "abc"},
            {"namespace": "", "key": "n", "encoding": "string", "value": "x"},
            {"namespace": "config", "key": "h", "encoding": "hex2bin", "value": "abc"},
        )
        for row in bad:
            with self.assertRaises(nvs.ConfigError):
                nvs.validate_row(row)
        with self.assertRaises(nvs.ConfigError):
            nvs.resolve_rows(self.ROWS + [dict(self.ROWS[0])], 1, "aa:bb:cc:dd:ee:ff")

    @unittest.skipIf(importlib.util.find_spec("esp_idf_nvs_partition_gen") is None, "NVS generator not installed")
    def test_generate_image(self):
        rows = nvs.resolve_rows(self.ROWS, 12, "f4:12:fa:aa:bb:cc")
        image = nvs.generate_nvs(rows, 0x5000)
        self.assertEqual(len(image), 0x5000)
        for text in (b"config", b"room", b"Cold room 12", b"bench-aabbcc"):
            self.assertIn(text, image)
        with self.assertRaises(nvs.ConfigError):
            nvs.generate_nvs(rows, 0x2000)

    def test_csv_round_trip(self):
        text = nvs.rows_to_csv(self.ROWS)
        self.assertTrue(text.startswith("key,type,encoding,value\nconfig,namespace,,\n"))
        self.assertEqual(nvs.rows_from_csv(text), self.ROWS)
        with self.assertRaises(nvs.ConfigError):
            nvs.rows_from_csv("key,type,encoding,value\nroom,data,string,x\n")


class FakeOtaDevice:
    """A minimal ArduinoOTA responder on localhost."""

    def __init__(self, password=""):
        self.password = password
        self.udp = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.udp.bind(("127.0.0.1", 0))
        self.port = self.udp.getsockname()[1]
        self.received = b""
        self.error = None
        self.thread = threading.Thread(target=self.run, daemon=True)
        self.thread.start()

    def run(self):
        try:
            self.udp.settimeout(5)
            data, peer = self.udp.recvfrom(256)
            command, local_port, size, md5 = data.decode().split()
            nonce = "abc123"
            if self.password:
                self.udp.sendto(f"AUTH {nonce}".encode(), peer)
                reply, peer = self.udp.recvfrom(256)
                _auth, cnonce, result = reply.decode().split()
                passmd5 = hashlib.md5(self.password.encode()).hexdigest()
                expected = hashlib.md5(f"{passmd5}:{nonce}:{cnonce}".encode()).hexdigest()
                if result != expected:
                    self.udp.sendto(b"Authentication Failed", peer)
                    return
            self.udp.sendto(b"OK", peer)
            connection = socket.create_connection(("127.0.0.1", int(local_port)), timeout=5)
            with connection:
                while len(self.received) < int(size):
                    chunk = connection.recv(4096)
                    if not chunk:
                        break
                    self.received += chunk
                    connection.sendall(str(len(chunk)).encode())
                ok = hashlib.md5(self.received).hexdigest() == md5
                connection.sendall(b"OK" if ok else b"ERROR")
        except Exception as exc:  # surfaced through the test assertions
            self.error = exc
        finally:
            self.udp.close()


class OtaTests(unittest.TestCase):
    def image(self, folder, size=5000):
        path = Path(folder) / "firmware.bin"
        path.write_bytes(bytes(range(256)) * (size // 256) + b"\xe9" * (size % 256))
        return path

    def test_upload_without_password(self):
        with tempfile.TemporaryDirectory() as folder:
            path = self.image(folder)
            device = FakeOtaDevice()
            progress = []
            sent = ota.upload("127.0.0.1", path, device.port, on_progress=lambda d, t: progress.append(d))
            device.thread.join(5)
            self.assertIsNone(device.error)
            self.assertEqual(sent, path.stat().st_size)
            self.assertEqual(device.received, path.read_bytes())
            self.assertEqual(progress[-1], path.stat().st_size)

    def test_upload_with_password(self):
        with tempfile.TemporaryDirectory() as folder:
            path = self.image(folder)
            device = FakeOtaDevice(password="s3cret")
            ota.upload("127.0.0.1", path, device.port, password="s3cret")
            device.thread.join(5)
            self.assertEqual(device.received, path.read_bytes())

    def test_wrong_password_and_no_answer(self):
        with tempfile.TemporaryDirectory() as folder:
            path = self.image(folder)
            device = FakeOtaDevice(password="right")
            with self.assertRaises(ota.OtaError) as caught:
                ota.upload("127.0.0.1", path, device.port, password="wrong")
            self.assertIn("refused", str(caught.exception))
            silent = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            silent.bind(("127.0.0.1", 0))
            try:
                with self.assertRaises(ota.OtaError) as caught:
                    ota.upload("127.0.0.1", path, silent.getsockname()[1], invite_timeout=0.1, invite_tries=2)
                self.assertIn("did not answer", str(caught.exception))
            finally:
                silent.close()


class LibraryTests(unittest.TestCase):
    def test_add_list_find_and_tamper(self):
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            app_bin = folder / "firmware.bin"
            image = bytearray(parts.build_app_image("esp-idf: v4.4.7", "arduino-lib-builder"))
            sha_offset = parts.APP_DESC_OFFSET + 16 + 128
            image[sha_offset:sha_offset + 32] = hashlib.sha256(b"build-1").digest()
            app_bin.write_bytes(bytes(image))
            boot = folder / "bootloader.bin"
            boot.write_bytes(b"\xe9" + b"\x00" * 100)
            root = folder / "library"
            entry = library.add_entry(root, "Cold room", "1.2.0", [(0x10000, app_bin), (0x1000, boot)], "first")
            listed = library.list_entries(root)
            self.assertEqual([e["id"] for e in listed], [entry["id"]])
            self.assertEqual([a for a, _p in library.entry_parts(root, listed[0])], [0x1000, 0x10000])
            # Arduino builds are matched by fingerprint, so their version comes from the library.
            board_desc = parts.parse_app_description(bytes(image))
            self.assertIsNone(parts.app_version(board_desc))
            self.assertEqual(library.effective_version(board_desc, listed), "1.2.0")
            self.assertIn("older version 1.1.0", library.downgrade_warning("1.1.0", "1.2.0"))
            self.assertIsNone(library.downgrade_warning("1.3.0", "1.2.0"))
            self.assertIsNone(library.downgrade_warning("1.3.0", None))
            library.update_entry(root, entry["id"], notes="changed")
            self.assertEqual(library.list_entries(root)[0]["notes"], "changed")
            stored = root / entry["id"] / "firmware.bin"
            stored.write_bytes(b"tampered")
            with self.assertRaises(ValueError):
                library.entry_parts(root, library.list_entries(root)[0])
            library.delete_entry(root, entry["id"])
            self.assertEqual(library.list_entries(root), [])


class SecurityTests(unittest.TestCase):
    def virtual_summary(self, chip):
        if importlib.util.find_spec("espefuse") is None:
            self.skipTest("espefuse is not installed")
        result = subprocess.run(
            [sys.executable, "-m", "espefuse", "--chip", chip, "--virt", "summary"],
            capture_output=True, text=True, timeout=120,
        )
        return result.stdout

    def test_virtual_chips_report_everything_off(self):
        for chip in ("esp32", "esp32s3"):
            fuses = parse_efuse_summary(self.virtual_summary(chip))
            self.assertGreater(len(fuses), 20, chip)
            rows = {feature: state for feature, state, _meaning in security_overview(fuses)}
            self.assertEqual(rows["Flash encryption"], "off", chip)
            self.assertEqual(rows["Secure boot"], "off", chip)
            self.assertEqual(rows["Download mode disabled"], "off", chip)

    def test_enabled_fuses(self):
        text = (
            "SPI_BOOT_CRYPT_CNT (BLOCK0)    Enables flash encryption      = Enable R/W (0b001)\n"
            "SECURE_BOOT_EN (BLOCK0)        Set this bit                  = True R/W (0b1)\n"
            "DIS_PAD_JTAG (BLOCK0)          Set this bit                  = True R/W (0b1)\n"
        )
        rows = {feature: state for feature, state, _ in security_overview(parse_efuse_summary(text))}
        self.assertEqual(rows["Flash encryption"], "on")
        self.assertEqual(rows["Secure boot"], "on")
        self.assertEqual(rows["JTAG disabled"], "on")
        # Two bits set means encryption was turned off again.
        rows = dict((f, s) for f, s, _ in security_overview(parse_efuse_summary(text.replace("0b001", "0b011"))))
        self.assertEqual(rows["Flash encryption"], "off")

    def test_map_rows_include_boot_areas(self):
        table = parts.parse_partition_table(partition_table(*DEFAULT_TABLE))
        rows, total = map_rows(table, 4 * 1024 * 1024)
        self.assertEqual(rows[0].label, "bootloader")
        self.assertEqual(rows[1].label, "partition table")
        self.assertEqual(total, 4 * 1024 * 1024)


FAKE_ESPTOOL = """
import sys
args = sys.argv[1:]
port = args[args.index("--port") + 1]
print("Chip type:          ESP32-S3 (QFN56) (revision v0.2)")
print("MAC:                f4:12:fa:00:00:" + port[3:].zfill(2))
if "verify-flash" in args and port == "COM9":
    print("Verification failed (digest mismatch).")
    sys.exit(2)
print("Hash of data verified.")
"""


class BatchTests(unittest.TestCase):
    def test_flash_one_reports_mac_and_verify_failure(self):
        from bench_batch import flash_one

        with tempfile.TemporaryDirectory() as folder:
            script = Path(folder) / "fake_esptool.py"
            script.write_text(FAKE_ESPTOOL, encoding="utf-8")
            app_bin = Path(folder) / "app.bin"
            app_bin.write_bytes(b"\xe9" * 64)
            runner = [sys.executable, str(script)]
            lines = []
            job = flasher.Job("Batch")
            ok, message, info = flash_one(
                flasher, job, runner, "COM5", "auto", [(0x10000, app_bin)], "921600", False, True, lines.append
            )
            self.assertTrue(ok, message)
            self.assertEqual(info["mac"], "f4:12:fa:00:00:05")
            self.assertTrue(all(line.startswith("[COM5] ") for line in lines))
            ok, message, _info = flash_one(
                flasher, job, runner, "COM9", "auto", [(0x10000, app_bin)], "921600", False, True, lines.append
            )
            self.assertFalse(ok)
            self.assertIn("Verification failed", message)


class MonitorFeatureTests(unittest.TestCase):
    def wait_for(self, events, kind, timeout=3):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            try:
                event = events.get(timeout=0.05)
            except queue.Empty:
                continue
            if event[0] == kind:
                return event
        self.fail(f"No {kind} event")

    def test_reset_pulses_rts(self):
        events = queue.Queue()
        port = FakeSerial()
        monitor = flasher.Monitor(events, open_port=lambda _p, _b: port)
        monitor.connect("COM3", 115200, "LF")
        self.wait_for(events, "monitor-connected")
        monitor.reset_board()
        deadline = time.monotonic() + 2
        while getattr(port, "rts", None) is not False and time.monotonic() < deadline:
            time.sleep(0.02)
        self.assertIs(port.dtr, False)
        self.assertIs(port.rts, False)
        monitor.disconnect()

    def test_auto_reconnect_after_unplug(self):
        events = queue.Queue()
        ports = [FakeSerial(), FakeSerial()]
        opened = []

        def factory(_port, _baud):
            if not ports:
                raise OSError("not there yet")
            opened.append(ports.pop(0))
            return opened[-1]

        monitor = flasher.Monitor(events, open_port=factory)
        monitor.auto_reconnect = True
        monitor.connect("COM3", 115200, "LF")
        self.wait_for(events, "monitor-connected")
        opened[0].closed = True  # the board is unplugged: reads now fail
        self.wait_for(events, "monitor-waiting")
        connected = self.wait_for(events, "monitor-connected", timeout=4)
        self.assertIn("reconnected", connected[1])
        self.assertTrue(monitor.active)
        monitor.disconnect()
        self.assertFalse(monitor.waiting)


class AppFeatureTests(unittest.TestCase):
    def setUp(self):
        self.root, self.app = make_app()

    def tearDown(self):
        close_window(self.root)

    def test_all_tabs_exist(self):
        titles = [self.app.notebook.tab(tab, "text") for tab in self.app.notebook.tabs()]
        self.assertEqual(
            titles,
            ["Build & Upload", "Flash from Files", "Serial Monitor", "Live Graph", "Bench Tests",
             "Batch Flash", "Board Config", "Wi-Fi OTA", "Library", "Device", "Projects"],
        )

    def test_monitor_data_reaches_graph(self):
        self.app.events.put(("monitor", "temp=4.5 hum=80\n"))
        self.app.poll()
        self.assertEqual(self.app.graph_tab.store.names(), ["temp", "hum"])
        self.assertIn("temp=4.5", self.app.monitor_log.get("1.0", "end"))

    def test_pause_buffers_and_resume_flushes(self):
        app = self.app
        app.monitor_paused.set(True)
        app.append_monitor("hidden for now\n")
        self.assertNotIn("hidden", app.monitor_log.get("1.0", "end"))
        app.monitor_paused.set(False)
        app._pause_changed()
        self.assertIn("hidden for now", app.monitor_log.get("1.0", "end"))

    def test_theme_switch(self):
        self.app.set_theme(True)
        self.assertEqual(self.app.status.cget("bg"), flasher.DARK["status"])
        self.app.set_theme(False)
        self.assertEqual(self.app.status.cget("bg"), flasher.LIGHT["status"])

    def test_settings_round_trip(self):
        app = self.app
        app.dark.set(True)
        app.config_tab.rows = [{"namespace": "config", "key": "room", "encoding": "string", "value": "A"}]
        app.config_tab.counter.set(42)
        app.ota_tab.host.insert(0, "192.168.1.50")
        app.graph_tab.window.set("5 min")
        saved = json.loads(json.dumps(app.current_settings()))
        root, restored = make_app(saved)
        try:
            self.assertTrue(restored.dark.get())
            self.assertEqual(restored.config_tab.counter.get(), 42)
            self.assertEqual(restored.config_tab.rows[0]["value"], "A")
            self.assertEqual(restored.ota_tab.host.get(), "192.168.1.50")
            self.assertEqual(restored.graph_tab.window.get(), "5 min")
        finally:
            close_window(root)

    def test_dropped_files_go_to_the_right_place(self):
        app = self.app
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            image = merged_image(folder)
            app.handle_drop([str(image)])
            self.assertEqual(app.image_path.get(), str(image))
            self.assertEqual(app.flash_mode.get(), "merged")
            csv_path = folder / "config.csv"
            csv_path.write_text("key,type,encoding,value\nconfig,namespace,,\nroom,data,string,B\n", encoding="utf-8")
            app.handle_drop([str(csv_path)])
            self.assertEqual(app.config_tab.rows[0]["value"], "B")
            plan = folder / "plan.json"
            plan.write_text(json.dumps({"steps": [{"send": "status"}]}), encoding="utf-8")
            app.handle_drop([str(plan)])
            self.assertEqual(app.tests_tab.path.get(), str(plan))
            project = folder / "cold"
            project.mkdir()
            (project / "platformio.ini").write_text("[env:cold]\n", encoding="utf-8")
            app.handle_drop([str(project)])
            self.assertEqual(app.environment.get(), "cold")
            app_bin = folder / "app.bin"
            app_bin.write_bytes(b"\xe9" * 100)
            with patch("bench_flasher.simpledialog.askstring", return_value="0x10000"):
                app.handle_drop([str(app_bin)])
            self.assertIn((0x10000, app_bin), app.part_rows)

    def test_ask_from_worker(self):
        app = self.app
        answers = []
        with patch("bench_flasher.messagebox.askyesno", return_value=True):
            thread = threading.Thread(target=lambda: answers.append(app.ask_from_worker("T", "Q?")))
            thread.start()
            deadline = time.monotonic() + 3
            while thread.is_alive() and time.monotonic() < deadline:
                app.poll()
                self.root.update()
                time.sleep(0.02)
        self.assertEqual(answers, [True])

    def test_production_line_starts_when_board_is_plugged_in(self):
        batch = self.app.batch_tab
        batch.parts = [(0, Path("x.bin"))]
        batch.refresh_ports([("COM7", "COM7 — CP210x")])
        batch._set_checked("COM7", True)
        batch.mode.set("production")
        self.app.ports = []
        started = []
        with patch.object(batch, "flash_production", lambda: started.append(1)), patch.object(
            self.app, "guard_esptool", return_value=True
        ):
            batch.start()
            self.assertEqual(batch.production["state"], "wait-board")
            batch.ports_changed([("COM7", "COM7 — CP210x")])
            self.assertEqual(batch.production["state"], "flash")
            batch.production["state"] = "pass"
            batch.ports_changed([])
            self.assertEqual(batch.production["state"], "wait-board")
        batch.stop_production()
        self.assertIsNone(batch.production)


if __name__ == "__main__":
    unittest.main()
