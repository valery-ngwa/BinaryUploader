"""Vendor integration tests with synthetic downloads. No system installer is run."""
import hashlib
import io
import os
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import Mock, patch

import bench_flasher
import bench_tools as tools
import bench_vendor as vendor
from test_bench_flasher import close_window, make_app


class VendorTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.extras = self.root / "addons"
        self.app = Mock(core=bench_flasher)
        self.app.run_command.return_value = (0, "STM32CubeProgrammer version: 2.24.0")
        self.app.job.cancelled = False

    def fake_download(self, name, content, digest=None):
        url = "https://example.invalid/test"
        stream = io.BytesIO(content)
        stream.geturl = lambda: url
        info = (url, digest or hashlib.sha256(content).hexdigest(), len(content))
        for change in (patch.dict(vendor.DOWNLOADS, {name: info}),
                       patch.object(vendor.urllib.request, "urlopen", return_value=stream)):
            change.start()
            self.addCleanup(change.stop)

    def fake_st(self):
        stream = io.BytesIO()
        with zipfile.ZipFile(stream, "w") as archive:
            archive.writestr("LICENSE", "test licence")
            archive.writestr("LICENSE.THIRDPARTY", "test terms")
            archive.writestr("bin/STM32_Programmer_CLI.exe", b"sample")
        self.fake_download(vendor.STM, stream.getvalue())

    @patch.object(vendor, "review_license", return_value=True)
    def test_st_install_detect_remove(self, licence):
        self.fake_st()
        with patch.object(tools, "EXTRAS", self.extras), patch.object(tools.shutil, "which", return_value=None):
            vendor.install_st(self.app, self.extras)
            licence.assert_called_once_with(self.app, "test licence\n\ntest terms")
            self.assertEqual(tools.locate(vendor.STM), str(vendor.stm_path(self.extras)))
            vendor.remove_st(self.extras)
            self.assertFalse(vendor.stm_path(self.extras).exists())

    @patch.object(vendor, "review_license", return_value=False)
    def test_decline_does_not_install(self, _):
        self.fake_st()
        with self.assertRaises(bench_flasher.Cancelled):
            vendor.install_st(self.app, self.extras)
        self.assertEqual(list(self.extras.iterdir()), [])
        self.app.run_command.assert_not_called()

    def test_invalid_download_never_launched(self):
        self.fake_download(vendor.NORDIC, b"wrong", "0"*64)
        with self.assertRaisesRegex(RuntimeError, "verification"):
            vendor.install(self.app, vendor.NORDIC, self.extras, lambda name: None)
        self.app.run_command.assert_not_called()

    def test_installed_tool_skipped(self):
        with self.assertRaisesRegex(RuntimeError, "already detected"):
            vendor.install(self.app, "JLink", self.extras, lambda name: "existing.exe")
        self.app.run_command.assert_not_called()

    def test_winget_exact_id_and_detection(self):
        exe = self.root/"Microsoft/WindowsApps/winget.exe"
        exe.parent.mkdir(parents=True)
        exe.touch()
        with patch.dict(os.environ, {"LOCALAPPDATA": str(self.root)}):
            for name, package in vendor.WINGET.items():
                found = Mock(side_effect=[None, "installed.exe"])
                vendor.install(self.app, name, self.extras, found)
                command = self.app.run_command.call_args.args[0]
                self.assertEqual(command[:7], [str(exe), "install", "--id", package, "--exact", "--source", "winget"])
                self.assertIn("--no-upgrade", command)
                self.assertNotIn("--accept-package-agreements", command)

    @patch.object(tools, "locate", return_value=None)
    @patch.object(tools, "portable", return_value=None)
    @patch.object(tools.messagebox, "askyesno", return_value=False)
    @patch.object(tools.webbrowser, "open")
    def test_install_controls_do_not_open_websites(self, browser, confirm, *_):
        root, app = make_app()
        self.addCleanup(close_window, root)
        app.updater.auto_check.set(False)
        manager = tools.ToolManager(app)
        buttons = [w for w in manager.body.winfo_children() if w.cget("text") == "Install"]
        self.assertEqual(len(buttons), 4)
        for button in buttons:
            button.invoke()
        self.assertEqual(confirm.call_count, 4)
        browser.assert_not_called()
