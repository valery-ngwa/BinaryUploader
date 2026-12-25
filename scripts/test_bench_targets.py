"""Offline controller tests. Never connect to a programmer."""
import struct
import tempfile
import unittest
import zipfile
import zlib
from pathlib import Path
from unittest.mock import Mock, patch

import bench_targets as t
from test_bench_flasher import make_app, close_window


class TargetTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.bin = self.file("raw.bin", b"firmware")
        self.key = self.file("test.pem", b"placeholder")

    def file(self, name, data):
        path = self.root / name
        path.write_bytes(data)
        return path

    def test_hex_checks(self):
        valid = b":020000040800F2\n:0400000001020304F2\n:00000001FF"
        path = self.file("app.hex", valid)
        self.assertIn("0x8000000", t.check_image(t.STM, path, []))
        for bad in (valid[:-1], valid.replace(b"0304", b"0305"), valid + b"\n" + valid):
            with self.assertRaises(ValueError):
                t.check_hex(bad)

    def test_elf(self):
        data = bytearray(85)
        data[:7] = b"\x7fELF\x01\x01\x01"
        struct.pack_into("<HH", data, 16, 2, 40)
        struct.pack_into("<I", data, 28, 52)
        struct.pack_into("<HH", data, 42, 32, 1)
        struct.pack_into("<5I", data, 52, 1, 84, 0, 0x08000000, 1)
        path = self.file("app.elf", data)
        self.assertIn("ARM", t.check_image(t.STM, path, []))
        data[18] = 3
        path.write_bytes(data)
        with self.assertRaises(ValueError):
            t.check_image(t.STM, path, [])

    def test_uf2_family(self):
        data = bytearray(512)
        struct.pack_into("<8I", data, 0, 0x0a324655, 0x9e5d5157, 8192, 0x10000000, 256, 0, 1, 0xe48bff56)
        struct.pack_into("<I", data, 508, 0x0ab16f30)
        path = self.file("flash.uf2", data)
        self.assertIn("RP2040", t.check_image(t.PICO, path, []))
        data[28] = 0
        path.write_bytes(data)
        with self.assertRaises(ValueError):
            t.check_image(t.PICO, path, [])

    def test_dfu_crc_and_ids(self):
        data = b"payload" + struct.pack("<4H", 1, 0xdf11, 0x483, 0x011a) + b"UFD\x10"
        path = self.file("app.dfu", data + struct.pack("<I", zlib.crc32(data) ^ 0xffffffff))
        self.assertIn("CRC", t.check_image(t.DFU, path, ["0483:df11"]))
        with self.assertRaises(ValueError):
            t.check_image(t.DFU, path, ["0483:df12"])
        path.write_bytes(data + bytes(4))
        with self.assertRaises(ValueError):
            t.check_image(t.DFU, path, ["0483:df11"])

    def test_stm_address(self):
        with self.assertRaises(ValueError):
            t.arguments(t.STM, self.bin, ["1234", ""])
        args = t.arguments(t.STM, self.bin, ["1234", "08000000"])
        self.assertEqual(args[-3:], ["0x8000000", "-v", "-rst"])

    def test_nordic_family(self):
        app = Mock()
        app.run_command.return_value = (0, "NRF52840_xxAA")
        t.check_nordic(app, "tool", ["123", "NRF52"])
        with self.assertRaises(ValueError):
            t.check_nordic(app, "tool", ["123", "NRF53"])
        with self.assertRaises(ValueError):
            t.check_image(t.NRF, self.bin, [])

    def test_imgtool(self):
        values = ["1.0.0+1", "0x200", "0x10000", "4", str(self.key)]
        args = t.arguments(t.MCU, self.bin, values, "out.bin")
        self.assertIn("--pad-header", args)
        values[2] = "512"
        with self.assertRaises(ValueError):
            t.arguments(t.MCU, self.bin, values, "out.bin")

    def test_sdk_package(self):
        values = ["2", "52", "0x100", str(self.key)]
        out = self.root / "update.zip"

        def generate(cmd):
            self.assertEqual(cmd[1:4], ["nrf5sdk-tools", "pkg", "generate"])
            with zipfile.ZipFile(cmd[-1], "w") as archive:
                archive.writestr("manifest.json", "{}")
            return 0, ""

        app = Mock()
        app.run_command.side_effect = generate
        t.package(app, t.SDK, "tool", self.bin, values, out)
        self.assertTrue(zipfile.is_zipfile(out))

    @patch("bench_targets.detect", return_value=([], []))
    def test_window(self, _):
        root, app = make_app()
        self.addCleanup(close_window, root)
        window = t.TargetWindow(app)
        for mode in t.TOOLS:
            window.mode.set(mode)
            window.refresh()
            self.assertEqual(len(window.values), len(t.FIELDS[mode]))
