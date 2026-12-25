import tempfile
import time
import unittest
import zipfile
from pathlib import Path
from unittest.mock import Mock, patch

import bench_tools as tools
import bench_flasher
import bench_targets as targets
from test_bench_flasher import make_app, close_window


class PackTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        base = Path(folder.name)
        pack = base / "pack"
        archive = base / "pack.zip"
        settings = patch.multiple(tools, BASE=base, PACK=pack, ARCHIVE=archive, PYTHON=pack/"python.exe", EXTRAS=base/"extras")
        settings.start()
        self.addCleanup(settings.stop)
        with zipfile.ZipFile(archive, "w") as dest:
            dest.writestr("python.exe", "test")
            dest.writestr(tools.MARKER, "1")
            dest.writestr("Lib/site-packages/pyocd-0.38.0.dist-info/METADATA", "test")

    def test_cycle(self):
        tools.install()
        self.assertIn("0.38.0", tools.versions())
        self.assertEqual(tools.portable("pyocd")[1:], ["-m", "pyocd"])
        tools.remove()
        self.assertFalse(tools.PACK.exists())
        tools.install()
        self.assertTrue(tools.PYTHON.is_file())

    def test_unmanaged_folder(self):
        tools.PACK.mkdir()
        with self.assertRaises(ValueError):
            tools.remove()
        self.assertTrue(tools.PACK.exists())

    def test_failed_update_retains_pack(self):
        tools.install()
        app = Mock()
        app.run_command.side_effect = [(0, ""), (1, "failed")]
        with self.assertRaises(RuntimeError):
            tools.update_pack(app)
        self.assertIn("0.38.0", tools.versions())

    @patch.object(tools, "update_managed")
    def test_batch_continues_after_failed_tool(self, update):
        app = Mock(core=bench_flasher)
        update.side_effect = ["pack updated", RuntimeError("failed"), "Nordic updated"]
        with self.assertRaisesRegex(RuntimeError, "dfu-util"):
            tools.update_batch(app, tools.MANAGED)
        self.assertEqual([call.args[1] for call in update.call_args_list], list(tools.MANAGED))

    @patch.object(tools, "update_managed")
    def test_cancel_stops_batch(self, update):
        app = Mock(core=bench_flasher)
        update.side_effect = bench_flasher.Cancelled("stop")
        with self.assertRaises(bench_flasher.Cancelled):
            tools.update_batch(app, tools.MANAGED)
        update.assert_called_once_with(app, "Offline pack")

    @patch("bench_update.check", return_value={"version": "9.0.0"})
    @patch.object(tools, "available", return_value=True)
    @patch.object(tools, "locate", return_value="vendor.exe")
    @patch.object(tools, "managed_dfu", return_value="dfu-util.exe")
    def test_batch_only_updates_managed_tools(self, dfu, locate, probe, app_check):
        tools.install()
        root, app = make_app()
        self.addCleanup(close_window, root)
        extension = tools.BASE / "extension.exe"
        extension.touch()
        with patch.object(tools, "addon", return_value=extension), \
             patch.object(tools.messagebox, "askyesno", return_value=True) as confirm, \
             patch.object(tools.messagebox, "showinfo") as summary, \
             patch.object(tools.webbrowser, "open") as browser, \
             patch.object(tools, "update_managed", return_value="Updated.") as update:
            manager = tools.ToolManager(app)
            self.assertTrue(manager.all_button.instate(["disabled"]))
            self.wait_for_checks(root, manager)
            self.assertEqual(manager.all_button.cget("text"), "Update All (3)")
            probe.return_value = False
            manager.all_button.invoke()
            deadline = time.monotonic() + 5
            while manager.updating and time.monotonic() < deadline:
                root.update()
                time.sleep(0.01)
            self.assertFalse(manager.updating)
            self.wait_for_checks(root, manager)
            self.assertTrue(manager.all_button.instate(["disabled"]))
            confirm.assert_called_once()
            summary.assert_called_once()
            browser.assert_not_called()
            self.assertEqual([call.args[1] for call in update.call_args_list], list(tools.MANAGED))

    def wait_for_checks(self, root, manager):
        deadline = time.monotonic() + 5
        while manager.pending and time.monotonic() < deadline:
            root.update()
            time.sleep(0.01)
        self.assertFalse(manager.pending)

    @patch("bench_update.check", return_value=None)
    @patch.object(tools, "available", return_value=False)
    def test_manager(self, probe, app_check):
        root, app = make_app()
        self.addCleanup(close_window, root)
        manager = tools.ToolManager(app)
        self.wait_for_checks(root, manager)
        tools.install()
        manager.refresh()
        self.wait_for_checks(root, manager)
        self.assertTrue(app_check.called)
        self.assertTrue(probe.called)
        self.assertIn(str(tools.EXTRAS), tools.dfu_command("update"))
        window = targets.TargetWindow(app)
        window.mode.set(targets.ARM)
        window.refresh()
        self.assertEqual(window.executable(), tools.portable("pyocd"))
        command = targets.arguments(targets.ARM, Path("app.hex"), ["1234", "nrf52840", ""])
        self.assertIn("nrf52840", command)
        self.assertIn("sector", command)

    @patch("bench_update.check", return_value=None)
    @patch.object(tools, "locate", return_value="tool.exe")
    @patch.object(tools, "managed_dfu", return_value="dfu-util.exe")
    def test_automatic_checks_and_retry(self, dfu, locate, app_check):
        tools.install()
        root, app = make_app()
        self.addCleanup(close_window, root)
        extension = tools.BASE / "extension.exe"
        extension.touch()

        def result(runner, title):
            if title == "dfu-util":
                raise RuntimeError("offline")
            return title == "Offline pack"

        with patch.object(tools, "addon", return_value=extension), patch.object(tools, "available", side_effect=result) as probe:
            manager = tools.ToolManager(app)
            self.assertEqual(manager.pending, {"Offline pack", "dfu-util", "nrf5sdk-tools", "Bench Flasher"})
            self.assertFalse(app.busy)
            self.wait_for_checks(root, manager)
            buttons = {w.cget("text"): w for w in manager.body.winfo_children()}
            self.assertIn("Update", buttons)
            self.assertIn("Up to date", buttons)
            self.assertEqual(probe.call_count, 3)
            probe.side_effect = None
            probe.return_value = False
            buttons["Retry check"].invoke()
            self.wait_for_checks(root, manager)
            self.assertEqual(buttons["Retry check"].cget("text"), "Up to date")
            app.updater.auto_check.set(False)
            buttons["Refresh"].invoke()
            self.wait_for_checks(root, manager)
            self.assertEqual(probe.call_count, 7)
            app_check.assert_called_once()
            self.assertNotIn("Update", [w.cget("text") for w in manager.body.winfo_children()])

    def test_pip_dry_run(self):
        tools.install()
        app = Mock()
        def report(command):
            self.assertIn("--dry-run", command)
            Path(command[command.index("--report")+1]).write_text(data)
            return 0, output

        app.run_command.side_effect = report
        output = ""
        data = '{"install":[{"metadata":{"name":"pip"}}]}'
        self.assertFalse(tools.available(app, "Offline pack"))
        data = '{"install":[{"metadata":{"name":"pyOCD"}}]}'
        self.assertTrue(tools.available(app, "Offline pack"))
        output = "WARNING: Retrying connection"
        with self.assertRaises(RuntimeError):
            tools.available(app, "Offline pack")

    @patch.object(tools, "locate", return_value="nrfutil.exe")
    def test_addon_results(self, _):
        app = Mock()
        for title, result, expected in [
            ("dfu-util", "DFU_CURRENT", False), ("dfu-util", "DFU_NEW", True),
            ("nrf5sdk-tools", "Found 0 upgradeable command(s)", False),
            ("nrf5sdk-tools", "Found 1 upgradeable command(s)", True),
        ]:
            app.run_command.return_value = (0, result)
            self.assertEqual(tools.available(app, title), expected)
        app.run_command.return_value = (0, "")
        with self.assertRaises(RuntimeError):
            tools.available(app, "nrf5sdk-tools")
