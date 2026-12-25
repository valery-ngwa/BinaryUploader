"""Mock tests for command construction, file checks, and serial handoff.

These tests do not erase or flash a connected board.
"""

import atexit
import os
import queue
import shutil
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))

import bench_flasher as flasher

# Locks, backups and drafts of the tests stay away from the real application data.
os.environ["BENCH_FLASHER_STATE"] = tempfile.mkdtemp(prefix="bench-state-")
atexit.register(shutil.rmtree, os.environ["BENCH_FLASHER_STATE"], True)


def close_window(root):
    """Cancel pending Tk timers at the Tcl level (keeps Python's command bookkeeping intact), then destroy."""
    for pending in root.tk.splitlist(root.tk.call("after", "info")):
        root.tk.call("after", "cancel", pending)
    root.destroy()


def make_app(settings=None):
    import tkinter as tk

    root = tk.Tk()
    root.withdraw()
    with patch("bench_flasher.load_settings", return_value=settings or {}):
        app = flasher.Flasher(root)
    return root, app


def merged_image(directory, name="image-serial.bin", size=0x10001):
    data = bytearray(size)
    data[0] = 0xE9
    data[0x8000:0x8002] = b"\xaa\x50"
    data[0x10000] = 0xE9
    path = Path(directory) / name
    path.write_bytes(data)
    return path


class FakeSerial:
    def __init__(self):
        self.closed = False
        self.written = []
        self.reads = queue.Queue()

    def readline(self):
        if self.closed:
            raise OSError("closed")
        try:
            return self.reads.get(timeout=0.02)
        except queue.Empty:
            return b""

    def write(self, data):
        self.written.append(bytes(data))
        return len(data)

    def close(self):
        self.closed = True
        self.reads.put(b"")


class CommandTests(unittest.TestCase):
    def test_backup_uses_detected_size(self):
        command = flasher.backup_command(sys.executable, "COM32", "auto", 8 * 1024 * 1024, Path("backup.bin"))
        size_argument = command[command.index("read-flash") + 2]
        self.assertEqual(size_argument, hex(8 * 1024 * 1024))
        self.assertNotEqual(size_argument, hex(16 * 1024 * 1024))
        self.assertEqual(command[command.index("--chip") + 1], "auto")
        self.assertEqual(command[command.index("--port") + 1], "COM32")

    def test_backup_refuses_unknown_size(self):
        with self.assertRaises(ValueError):
            flasher.backup_command(sys.executable, "COM32", "esp32s3", None, Path("backup.bin"))

    def test_packaged_esptool_is_called_directly(self):
        command = flasher.erase_command([r"C:\Bench Flasher\esptool.exe"], "COM32", "auto")
        self.assertEqual(command[0], r"C:\Bench Flasher\esptool.exe")
        self.assertNotIn("-m", command)
        self.assertEqual(command[-1], "erase-flash")

    def test_erase_is_separate_from_flash(self):
        erase = flasher.erase_command(sys.executable, "com5 — bridge", "esp32s3")
        self.assertEqual(erase[-1], "erase-flash")
        self.assertNotIn("write-flash", erase)
        self.assertEqual(erase[erase.index("--port") + 1], "COM5")

    def test_standalone_bin_keeps_its_address(self):
        with tempfile.TemporaryDirectory() as tmp:
            firmware = Path(tmp) / "firmware.bin"
            firmware.write_bytes(b"\xe9firmware")
            command = flasher.flash_parts_command(
                sys.executable, "COM32", "esp32s3", [(0x10000, firmware)]
            )
        addresses = [item for item in command if item.startswith("0x")]
        self.assertEqual(addresses, ["0x10000"])
        self.assertEqual(command[-2:], ["0x10000", str(firmware)])

    def test_parts_require_an_address_and_reject_duplicates(self):
        with tempfile.TemporaryDirectory() as tmp:
            firmware = Path(tmp) / "firmware.bin"
            firmware.write_bytes(b"abc")
            with self.assertRaises(ValueError):
                flasher.flash_parts_command(sys.executable, "COM32", "auto", [])
            with self.assertRaises(ValueError):
                flasher.flash_parts_command(
                    sys.executable,
                    "COM32",
                    "auto",
                    [(0x10000, firmware), (0x10000, firmware)],
                )

    def test_merged_image_is_written_at_zero(self):
        with tempfile.TemporaryDirectory() as tmp:
            image = merged_image(tmp)
            command = flasher.merged_flash_command(sys.executable, "COM32", "auto", image)
        self.assertEqual(command[-3:], ["write-flash", "0x0", str(image)])
        self.assertEqual(command[command.index("--baud") + 1], "921600")
        self.assertLess(command.index("--baud"), command.index("write-flash"))

    def test_backup_and_upload_use_the_flash_baud(self):
        command = flasher.backup_command(
            sys.executable, "COM32", "auto", 8 * 1024 * 1024, Path("backup.bin"), "460800"
        )
        self.assertEqual(command[command.index("--baud") + 1], "460800")
        self.assertLess(command.index("--baud"), command.index("read-flash"))
        upload = flasher.platformio_command(["pio"], Path("cold-room"), "cold-room", "COM32", "921600")
        self.assertEqual(upload[-2:], ["--upload-port", "COM32"])
        self.assertNotIn("-a", upload)  # -a is --program-arg in PlatformIO; it never set the upload speed
        with tempfile.TemporaryDirectory() as folder, patch.dict("os.environ", {"LOCALAPPDATA": folder}):
            env = flasher.platformio_environment("921600", base={"PLATFORMIO_EXTRA_SCRIPTS": "pre:mine.py"})
            self.assertEqual(env["BENCH_FLASHER_UPLOAD_SPEED"], "921600")
            scripts = env["PLATFORMIO_EXTRA_SCRIPTS"].split("\n")
            self.assertEqual(scripts[0], "pre:mine.py")
            script = Path(scripts[1])
            self.assertTrue(script.is_file())
            self.assertIn("env.Replace(UPLOAD_SPEED=", script.read_text(encoding="utf-8"))
        self.assertNotIn("PLATFORMIO_EXTRA_SCRIPTS", flasher.platformio_environment(None, base={}))
        with self.assertRaises(ValueError):
            flasher.transfer_baud("9600")

    def test_upload_speed_override_leaves_comma_separated_extra_scripts_alone(self):
        # Regression: PlatformIO appends PLATFORMIO_EXTRA_SCRIPTS with a newline and then reads a
        # comma-separated extra_scripts line as one file name ("missing SConscript file").
        cases = (
            ("[env:a]\nextra_scripts = pre:scripts/a.py, post:scripts/b.py\n", None, False),
            ("[env:a]\nextra_scripts =\n    pre:scripts/a.py\n    post:scripts/b.py\n", None, True),
            ("[env:a]\nextra_scripts = pre:scripts/a.py ; one, two\n", None, True),
            ("[env:a]\nboard = esp32dev\n", None, True),
            ("[platformio]\nextra_configs = config/*.ini\n[env:a]\n", "extra_scripts = a.py, b.py\n", False),
        )
        for ini, extra, safe in cases:
            with tempfile.TemporaryDirectory() as folder:
                project = Path(folder)
                (project / "platformio.ini").write_text(ini, encoding="utf-8")
                if extra:
                    (project / "config").mkdir()
                    (project / "config" / "common.ini").write_text("[env]\n" + extra, encoding="utf-8")
                ok, reason = flasher.upload_speed_override_safe(project)
                self.assertEqual(ok, safe, ini)
                self.assertEqual(bool(reason), not safe)
                with patch.dict("os.environ", {"LOCALAPPDATA": folder}):
                    env = flasher.platformio_environment("921600", base={}, project=project)
                self.assertEqual("PLATFORMIO_EXTRA_SCRIPTS" in env, safe, ini)

    def test_ordinary_bin_is_not_treated_as_merged(self):
        with tempfile.TemporaryDirectory() as tmp:
            firmware = Path(tmp) / "firmware.bin"
            firmware.write_bytes(b"\xe9" + b"\x00" * 200)
            with self.assertRaises(ValueError) as caught:
                flasher.merged_flash_command(sys.executable, "COM32", "auto", firmware)
        self.assertIn("explicit flash address", str(caught.exception))

    def test_two_projects_upload_to_the_same_port(self):
        cold = flasher.platformio_command(["pio"], Path("cold-room"), "cold-room", "COM32")
        drying = flasher.platformio_command(["pio"], Path("drying-room"), "drying-room", "COM32")
        build = flasher.platformio_command(["pio"], Path("cold-room"), "cold-room")
        self.assertEqual(cold[-2:], ["--upload-port", "COM32"])
        self.assertEqual(drying[-2:], ["--upload-port", "COM32"])
        self.assertIn(str(Path("cold-room")), cold)
        self.assertIn(str(Path("drying-room")), drying)
        self.assertNotIn("--upload-port", build)
        self.assertNotIn("-t", build)

    def test_platformio_envs_come_from_each_project(self):
        text = "[platformio]\n[env]\n[env:cold-room]\n[env:drying-room]\n; [env:ignored]\n"
        self.assertEqual(flasher.parse_platformio_envs(text), ["cold-room", "drying-room"])

    @patch("bench_flasher.bench_tools.portable", return_value=None)
    def test_find_platformio_reports_a_missing_tool(self, _portable):
        with patch("bench_flasher.platformio_candidates", return_value=[]):
            with patch("bench_flasher.importlib.util.find_spec", return_value=None):
                with self.assertRaises(FileNotFoundError) as caught:
                    flasher.find_platformio(None)
        self.assertIn("platformio.exe", str(caught.exception))

    def test_penv_install_is_preferred(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            penv = home / ".platformio" / "penv" / "Scripts" / "platformio.exe"
            penv.parent.mkdir(parents=True)
            penv.write_bytes(b"")
            other = home / "Scripts" / "platformio.exe"
            other.parent.mkdir()
            other.write_bytes(b"")
            with patch("bench_flasher.Path.home", return_value=home):
                with patch("bench_flasher.shutil.which", return_value=str(other)):
                    self.assertEqual(flasher.find_platformio(None), [str(penv)])

    def test_find_platformio_uses_an_explicit_executable(self):
        with tempfile.TemporaryDirectory() as tmp:
            exe = Path(tmp) / "platformio.exe"
            exe.write_bytes(b"")
            self.assertEqual(flasher.find_platformio(str(exe)), [str(exe)])
            with self.assertRaises(FileNotFoundError):
                flasher.find_platformio(str(Path(tmp) / "missing.exe"))


class FileValidationTests(unittest.TestCase):
    def test_flash_size_parser_prefers_the_detected_line(self):
        output = "Embedded Flash 8MB\nDetected flash size: 16MB\n"
        self.assertEqual(flasher.parse_flash_size(output), 16 * 1024 * 1024)
        self.assertEqual(flasher.parse_flash_size("Flash size: 4 MB"), 4 * 1024 * 1024)
        with self.assertRaises(ValueError):
            flasher.parse_flash_size("Chip is ESP32-S3")

    def test_address_is_required(self):
        self.assertEqual(flasher.parse_address("0x10000"), 0x10000)
        self.assertEqual(flasher.parse_address("0x0"), 0)
        with self.assertRaises(ValueError):
            flasher.parse_address("  ")
        with self.assertRaises(ValueError):
            flasher.parse_address("boot")

    def test_manifest_imports_addresses_and_resolves_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            bootloader = folder / "bootloader.bin"
            firmware = folder / "firmware.bin"
            bootloader.write_bytes(b"boot")
            firmware.write_bytes(b"app")
            manifest = folder / "flasher_args.json"
            manifest.write_text(
                '{"flash_files": {"0x10000": "firmware.bin", "0x0": "bootloader.bin"}}',
                encoding="utf-8",
            )
            parts = flasher.load_flash_manifest(manifest)
            self.assertEqual(parts, [(0, bootloader), (0x10000, firmware)])
            manifest.write_text('{"flash_files": {"0x10000": "missing.bin"}}', encoding="utf-8")
            with self.assertRaises(ValueError) as caught:
                flasher.load_flash_manifest(manifest)
        self.assertIn("missing", str(caught.exception))

    def test_restore_size_must_match_the_device(self):
        with tempfile.TemporaryDirectory() as tmp:
            backup = Path(tmp) / "controller-backup.bin"
            backup.write_bytes(b"\x00" * (8 * 1024 * 1024))
            flasher.check_backup(backup, 8 * 1024 * 1024)
            with self.assertRaises(ValueError) as caught:
                flasher.check_backup(backup, 16 * 1024 * 1024)
        self.assertIn("connected device", str(caught.exception))

    def test_merged_magic_and_oversize_image(self):
        with tempfile.TemporaryDirectory() as tmp:
            image = merged_image(tmp, size=0x10001)
            flasher.check_merged_image(image)
            with self.assertRaises(ValueError):
                flasher.check_merged_image(image, flash_size=0x8000)

    def test_tool_errors_are_actionable(self):
        missing = flasher.explain_tool_error("Erase", "No module named esptool", 1)
        busy = flasher.explain_tool_error("Upload", "Could not open port COM32: Access is denied", 2)
        build = flasher.explain_tool_error("Build", "error: unknown type", 1)
        self.assertIn("pip install esptool", missing)
        self.assertIn("serial port is in use", busy)
        self.assertIn("Build failed", build)

    def test_line_endings(self):
        self.assertEqual(flasher.line_ending_bytes("None"), b"")
        self.assertEqual(flasher.line_ending_bytes("LF"), b"\n")
        self.assertEqual(flasher.line_ending_bytes("CR"), b"\r")
        self.assertEqual(flasher.line_ending_bytes("CRLF"), b"\r\n")


class SerialHandoffTests(unittest.TestCase):
    def wait_for(self, events, kind, timeout=2):
        deadline = time.time() + timeout
        while time.time() < deadline:
            try:
                event = events.get(timeout=0.05)
            except queue.Empty:
                continue
            if event[0] == kind:
                return event
        self.fail(f"timed out waiting for {kind}")

    def test_operation_releases_the_monitor_and_restores_it(self):
        events = queue.Queue()
        opened = []

        def factory(port, baud):
            serial_port = FakeSerial()
            opened.append((port, baud, serial_port))
            return serial_port

        session = flasher.PortSession(flasher.Monitor(events, open_port=factory))
        session.connect_monitor("COM32", 115200, "CRLF", retry_delay=0.01)
        self.wait_for(events, "monitor-connected")
        self.assertTrue(opened[0][2].closed is False)

        resume = session.acquire()
        self.assertEqual(resume, ("COM32", 115200, "CRLF"))
        self.assertTrue(opened[0][2].closed)
        self.assertEqual(session.owner, "operation")
        with self.assertRaises(RuntimeError):
            session.acquire()
        with self.assertRaises(RuntimeError):
            session.monitor.send("hi", "LF")
        with self.assertRaises(RuntimeError):
            session.connect_monitor("COM32", 115200, "LF")

        session.release(resume)
        self.wait_for(events, "monitor-connected")
        self.assertEqual(session.monitor.settings, ("COM32", 115200, "CRLF"))
        self.assertFalse(opened[1][2].closed)
        session.monitor.send("status", "CRLF")
        deadline = time.time() + 2
        while time.time() < deadline and opened[1][2].written != [b"status\r\n"]:
            time.sleep(0.02)
        self.assertEqual(opened[1][2].written, [b"status\r\n"])
        session.disconnect_monitor()

    def test_acquire_without_a_monitor_does_not_reconnect(self):
        events = queue.Queue()
        session = flasher.PortSession(flasher.Monitor(events, open_port=FakeSerial))
        self.assertIsNone(session.acquire())
        self.assertEqual(session.owner, "operation")
        session.release(None)
        self.assertIsNone(session.owner)
        self.assertFalse(session.monitor.active)

    def test_open_retries_then_connects(self):
        events = queue.Queue()
        attempts = {"count": 0}

        def factory(port, baud):
            attempts["count"] += 1
            if attempts["count"] == 1:
                raise RuntimeError("could not open port COM32: Access is denied")
            return FakeSerial()

        monitor = flasher.Monitor(events, open_port=factory)
        monitor.connect("COM32", 115200, "LF", retries=2, retry_delay=0.01)
        self.wait_for(events, "monitor-connected")
        self.assertEqual(attempts["count"], 2)
        monitor.disconnect()


class ProcessStreamTests(unittest.TestCase):
    def test_stream_collects_output_without_touching_a_board(self):
        lines = []
        code = flasher.stream_process([sys.executable, "-c", "print('ready')"], lines.append)
        self.assertEqual(code, 0)
        self.assertEqual("".join(lines).strip(), "ready")


class WindowTests(unittest.TestCase):
    def test_window_builds_without_flashing(self):
        import tkinter as tk

        root = tk.Tk()
        root.withdraw()
        try:
            with patch("bench_flasher.load_settings", return_value={}):
                app = flasher.Flasher(root)
            root.update_idletasks()
            self.assertEqual(app.chip.get(), "auto")
            self.assertIn("Build", app.build_button.cget("text"))
            self.assertIn("Flash", app.flash_button.cget("text"))
            self.assertEqual(app.ending.get(), "LF")
            self.assertEqual(app.tool_frame.winfo_manager(), "pack")
            app.notebook.select(app.monitor_tab)
            root.update_idletasks()
            app.fit_notebook()
            self.assertEqual(app.tool_frame.winfo_manager(), "")
            app.notebook.select(app.notebook.tabs()[0])
            root.update_idletasks()
            app.fit_notebook()
            self.assertEqual(app.tool_frame.winfo_manager(), "pack")
        finally:
            close_window(root)

    def test_clear_output_empties_tool_output_even_while_busy(self):
        import tkinter as tk

        root = tk.Tk()
        root.withdraw()
        try:
            with patch("bench_flasher.load_settings", return_value={}):
                app = flasher.Flasher(root)
            app.append_log("pio run\nBuilding...\n")
            app.set_busy(True)
            self.assertEqual(str(app.clear_output_button.cget("state")), "normal")
            app.clear_output_button.invoke()
            self.assertEqual(app.log.get("1.0", "end-1c"), "")
            self.assertEqual(str(app.log.cget("state")), "disabled")
            app.set_busy(False)
        finally:
            close_window(root)


ESPTOOL5_OUTPUT = """esptool v5.6.0
Connected to ESP32-S3 on COM32:
Chip type:          ESP32-S3 (QFN56) (revision v0.2)
Features:           Wi-Fi, BT 5 (LE), Dual Core + LP Core, 240MHz
Crystal frequency:  40MHz
USB mode:           USB-Serial/JTAG
MAC:                f4:12:fa:aa:bb:cc

Detected flash size: 16MB
"""

ESPTOOL4_OUTPUT = """esptool.py v4.8.1
Chip is ESP32-D0WD-V3 (revision v3.1)
Crystal is 40MHz
MAC: 08:3a:f2:11:22:33
Detected flash size: 4MB
"""


class NewCommandTests(unittest.TestCase):
    def test_project_uploader_uses_environment_defaults(self):
        for build in (True, False):
            command = flasher.platformio_command(["pio"], "project", "probe", build=build, project_upload=True)
            targets = [] if build else ["-t", "nobuild"]
            self.assertEqual(command, ["pio", "run", "-d", "project", "-e", "probe", *targets, "-t", "upload"])

    def test_upload_without_build_uses_nobuild_target(self):
        command = flasher.platformio_command(["pio"], Path("cold"), "cold", "com5", "460800", build=False)
        self.assertEqual(
            command,
            ["pio", "run", "-d", "cold", "-e", "cold", "-t", "nobuild", "-t", "upload", "--upload-port", "COM5"],
        )
        with_build = flasher.platformio_command(["pio"], Path("cold"), "cold", "COM5")
        self.assertNotIn("nobuild", with_build)

    def test_erase_all_and_verify_commands(self):
        with tempfile.TemporaryDirectory() as folder:
            app = Path(folder) / "app.bin"
            boot = Path(folder) / "boot.bin"
            app.write_bytes(b"\xe9" * 16)
            boot.write_bytes(b"\xe9" * 16)
            parts = [(0x10000, app), (0x0, boot)]
            write = flasher.flash_parts_command(["esptool"], "COM3", "esp32", parts, "921600", erase_all=True)
            self.assertEqual(write[write.index("write-flash") + 1], "--erase-all")
            self.assertEqual(write[-4:], ["0x0", str(boot), "0x10000", str(app)])
            plain = flasher.flash_parts_command(["esptool"], "COM3", "esp32", parts)
            self.assertNotIn("--erase-all", plain)
            verify = flasher.verify_command(["esptool"], "COM3", "esp32", parts, "921600")
            self.assertEqual(verify[verify.index("verify-flash") + 1:], ["0x0", str(boot), "0x10000", str(app)])
            image = merged_image(folder)
            merged = flasher.merged_flash_command(["esptool"], "COM3", "auto", image, erase_all=True)
            self.assertEqual(merged[-3:], ["--erase-all", "0x0", str(image)])


class DeviceInfoTests(unittest.TestCase):
    def test_esptool5_output(self):
        info = flasher.parse_device_info(ESPTOOL5_OUTPUT)
        self.assertEqual(info["chip"], "ESP32-S3 (QFN56) (revision v0.2)")
        self.assertEqual(info["mac"], "f4:12:fa:aa:bb:cc")
        self.assertEqual(info["crystal"], "40 MHz")
        self.assertEqual(info["flash_size"], 16 * 1024 * 1024)
        self.assertIn("MAC f4:12:fa:aa:bb:cc", flasher.describe_device(info))

    def test_esptool4_output(self):
        info = flasher.parse_device_info(ESPTOOL4_OUTPUT)
        self.assertEqual(info["chip"], "ESP32-D0WD-V3 (revision v3.1)")
        self.assertEqual(info["mac"], "08:3a:f2:11:22:33")
        self.assertEqual(info["flash_size"], 4 * 1024 * 1024)

    def test_missing_values_are_none(self):
        info = flasher.parse_device_info("A fatal error occurred: Failed to connect")
        self.assertEqual(info, {"chip": None, "mac": None, "crystal": None, "flash_size": None})
        self.assertEqual(flasher.describe_device(info), "Not detected")


class MonitorHelperTests(unittest.TestCase):
    def test_timestamps_follow_line_starts_across_chunks(self):
        text, start = flasher.timestamp_lines("boot\nrea", True, "[T] ")
        self.assertEqual(text, "[T] boot\n[T] rea")
        self.assertFalse(start)
        text, start = flasher.timestamp_lines("dy\nok\n", start, "[T] ")
        self.assertEqual(text, "dy\n[T] ok\n")
        self.assertTrue(start)

    def test_classify_line(self):
        self.assertEqual(flasher.classify_line("E (123) wifi: connect failed"), "error")
        self.assertEqual(flasher.classify_line("Guru Meditation Error: Core 0 panic'ed"), "error")
        self.assertEqual(flasher.classify_line("W (55) sensor: slow response"), "warn")
        self.assertIsNone(flasher.classify_line("I (10) main: temperature 4.2 C"))

    def test_xtensa_backtrace_uses_the_last_crash(self):
        text = (
            "Backtrace: 0x40081111:0x3ffb0000 0x40082222:0x3ffb0010\n"
            "rebooting\n"
            "Backtrace: 0x400d1234:0x3ffb1f50 0x400d5678:0x3ffb1f70 |<-CORRUPTED\n"
        )
        self.assertEqual(flasher.crash_addresses(text), ["0x400d1234", "0x400d5678"])

    def test_riscv_registers(self):
        text = "MEPC    : 0x42001234  RA      : 0x42005678  SP      : 0x3fc8f000\n"
        self.assertEqual(flasher.crash_addresses(text), ["0x42001234", "0x42005678"])
        self.assertEqual(flasher.crash_addresses("all good"), [])

    def test_find_addr2line_matches_elf_architecture(self):
        with tempfile.TemporaryDirectory() as folder:
            packages = Path(folder)
            for tool in (
                "toolchain-xtensa-esp-elf/bin/xtensa-esp32-elf-addr2line.exe",
                "toolchain-xtensa-esp-elf/bin/xtensa-esp32s3-elf-addr2line.exe",
                "toolchain-riscv32-esp/bin/riscv32-esp-elf-addr2line.exe",
            ):
                (packages / tool).parent.mkdir(parents=True, exist_ok=True)
                (packages / tool).write_bytes(b"")
            xtensa = packages / "x.elf"
            xtensa.write_bytes(b"\x7fELF" + bytes(14) + (94).to_bytes(2, "little"))
            riscv = packages / "r.elf"
            riscv.write_bytes(b"\x7fELF" + bytes(14) + (243).to_bytes(2, "little"))
            self.assertEqual(flasher.elf_architecture(xtensa), "xtensa")
            self.assertEqual(
                flasher.find_addr2line(xtensa, "esp32s3", packages).name, "xtensa-esp32s3-elf-addr2line.exe"
            )
            self.assertEqual(flasher.find_addr2line(riscv, "auto", packages).name, "riscv32-esp-elf-addr2line.exe")
            not_elf = packages / "firmware.bin"
            not_elf.write_bytes(b"\xe9" * 32)
            with self.assertRaises(ValueError):
                flasher.find_addr2line(not_elf, "auto", packages)

    def test_command_history(self):
        history = flasher.push_history([], "status")
        history = flasher.push_history(history, "reboot")
        history = flasher.push_history(history, "status")
        self.assertEqual(history, ["reboot", "status"])
        self.assertEqual(flasher.push_history(history, ""), history)
        self.assertEqual(len(flasher.push_history([str(i) for i in range(60)], "x")), 50)


class HistoryTests(unittest.TestCase):
    def test_history_csv_has_one_header(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "sub" / "history.csv"
            self.assertTrue(flasher.append_history({"action": "Flash", "result": "ok", "mac": "aa"}, path))
            self.assertTrue(flasher.append_history({"action": "Erase", "result": "failed"}, path))
            lines = path.read_text(encoding="utf-8").splitlines()
            self.assertEqual(lines[0], ",".join(flasher.HISTORY_FIELDS))
            self.assertEqual(len(lines), 3)
            self.assertIn("Flash", lines[1])


class CancelTests(unittest.TestCase):
    def test_cancel_stops_a_running_process(self):
        job = flasher.Job("Flash")
        lines = []
        command = [sys.executable, "-u", "-c", "import time\nprint('started')\ntime.sleep(30)"]
        timer = None

        def on_line(line):
            lines.append(line)
            nonlocal timer
            if timer is None:
                import threading

                timer = threading.Timer(0.1, job.cancel)
                timer.start()

        began = time.monotonic()
        code = flasher.stream_process(command, on_line, on_start=job.started)
        self.assertLess(time.monotonic() - began, 10)
        self.assertNotEqual(code, 0)
        self.assertTrue(job.cancelled)
        with self.assertRaises(flasher.Cancelled):
            job.check()


class WindowFeatureTests(unittest.TestCase):
    def setUp(self):
        import tkinter as tk

        self.root = tk.Tk()
        self.root.withdraw()
        with patch("bench_flasher.load_settings", return_value={}):
            self.app = flasher.Flasher(self.root)

    def tearDown(self):
        close_window(self.root)

    def pump_until_idle(self, timeout=15):
        deadline = time.monotonic() + timeout
        while self.app.busy and time.monotonic() < deadline:
            self.root.update()
            time.sleep(0.02)
        self.root.update()
        self.assertFalse(self.app.busy)

    def test_nested_ota_choice(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            image = folder / "release" / "custom.BIN"
            image.parent.mkdir()
            image.write_bytes(b"app")
            other = folder / "custom.bin"
            other.touch()
            (folder / "debug.elf").touch()
            self.assertCountEqual(flasher.bin_files(folder), [image, other])
            with patch.object(self.app, "pick_file", return_value=image):
                self.app.choose_bin(folder, ota_only=True)
            self.assertEqual(self.app.ota_tab.image_path(), image)
            self.assertEqual(self.app.notebook.select(), str(self.app.ota_tab.frame))

    def test_new_controls_exist(self):
        app = self.app
        self.assertEqual(app.upload_only_button.cget("text"), "Upload")
        self.assertEqual(str(app.cancel_button.cget("state")), "disabled")
        self.assertIn(flasher.APP_VERSION, self.root.title())
        self.assertTrue(app.verify_after_flash.get())
        self.assertFalse(app.erase_before_flash.get())

    def test_cancel_button_stops_operation_and_reports_cancelled(self):
        app = self.app
        succeeded = []
        command = [sys.executable, "-u", "-c", "import time\nprint('working')\ntime.sleep(30)"]

        def work():
            code, output = app.run_command(command)
            return "finished"

        app.begin("Upload", "\nUpload\n", work, uses_port=False, on_success=lambda: succeeded.append(1))
        self.assertEqual(str(app.cancel_button.cget("state")), "normal")
        deadline = time.monotonic() + 5
        while "working" not in app.log.get("1.0", "end") and time.monotonic() < deadline:
            self.root.update()
            time.sleep(0.02)
        app.cancel_operation(confirm=False)
        self.pump_until_idle()
        self.assertIn("Upload cancelled.", app.status.cget("text"))
        self.assertEqual(succeeded, [])
        self.assertEqual(str(app.cancel_button.cget("state")), "disabled")

    def test_success_runs_hook_and_records_history(self):
        app = self.app
        succeeded = []
        with tempfile.TemporaryDirectory() as folder:
            history = Path(folder) / "history.csv"
            command = [sys.executable, "-c", f"print({ESPTOOL5_OUTPUT!r})"]

            def work():
                app.run_command(command)
                return "Flash completed."

            with patch("bench_flasher.history_path", return_value=history):
                app.begin(
                    "Flash", "\nFlash\n", work, uses_port=False,
                    record={"action": "Flash", "firmware": "app.bin"},
                    on_success=lambda: succeeded.append(1),
                )
                self.pump_until_idle()
            self.assertEqual(succeeded, [1])
            row = history.read_text(encoding="utf-8").splitlines()[1]
            self.assertIn("f4:12:fa:aa:bb:cc", row)
            self.assertIn(",ok,", row)
            self.assertIn("f4:12:fa:aa:bb:cc", app.flash_size_value.cget("text"))

    def test_monitor_timestamps_highlight_and_find(self):
        app = self.app
        app.timestamps.set(True)
        app.append_monitor("I (1) boot ok\nE (2) sensor failed\n")
        text = app.monitor_log.get("1.0", "end-1c")
        self.assertRegex(text.splitlines()[0], r"^\[\d\d:\d\d:\d\d\.\d{3}\] I \(1\) boot ok$")
        self.assertTrue(app.monitor_log.tag_ranges("error"))
        app.find_entry.insert(0, "SENSOR")
        self.assertTrue(app.find_next())
        self.assertEqual(app.monitor_log.get("sel.first", "sel.last"), "sensor")
        self.assertFalse(app.autoscroll.get())
        app.find_entry.delete(0, "end")
        app.find_entry.insert(0, "missing")
        self.assertFalse(app.find_next())

    def test_command_history_recall(self):
        app = self.app
        app.command_history = ["one", "two"]
        app.recall_command(-1)
        self.assertEqual(app.command.get(), "two")
        app.recall_command(-1)
        app.recall_command(-1)
        self.assertEqual(app.command.get(), "one")
        app.recall_command(1)
        self.assertEqual(app.command.get(), "two")
        app.recall_command(1)
        self.assertEqual(app.command.get(), "")

    def test_profiles_save_and_apply(self):
        app = self.app
        with tempfile.TemporaryDirectory() as folder:
            cold = Path(folder) / "cold-room"
            cold.mkdir()
            (cold / "platformio.ini").write_text("[env:cold]\n[env:cold-debug]\n", encoding="utf-8")
            app.project_path.insert(0, str(cold))
            app.environment.configure(values=["cold", "cold-debug"])
            app.environment.set("cold-debug")
            app.chip.set("esp32s3")
            with patch("bench_flasher.simpledialog.askstring", return_value="Cold room"), patch(
                "bench_flasher.save_settings"
            ) as saved:
                app.save_profile()
            self.assertTrue(saved.called)
            self.assertEqual(app.profile.get(), "Cold room")
            self.assertEqual(app.current_settings()["profiles"]["Cold room"]["env"], "cold-debug")
            app.project_path.delete(0, "end")
            app.chip.set("auto")
            app.apply_profile("Cold room")
            self.assertEqual(app.project_path.get(), str(cold))
            self.assertEqual(app.environment.get(), "cold-debug")
            self.assertEqual(app.chip.get(), "esp32s3")


if __name__ == "__main__":
    unittest.main()
