"""Exercise a real local PowerShell process without programming devices."""
import os
import time
import unittest

from test_bench_flasher import make_app, close_window


@unittest.skipUnless(os.name == "nt", "Windows PowerShell")
class ShellTests(unittest.TestCase):
    def setUp(self):
        self.root, self.app = make_app()
        self.addCleanup(close_window, self.root)
        self.app.open_shell()
        self.shell = self.app.shell_window
        self.addCleanup(self.shell.reset)

    def command(self, text):
        self.shell.run(text)
        deadline = time.monotonic() + 15
        while self.shell.pending and time.monotonic() < deadline:
            self.root.update()
            time.sleep(0.02)
        self.assertFalse(self.shell.pending)
        return self.shell.output.get("1.0", "end")

    def test_session(self):
        self.command("$value = 40")
        self.assertIn("\n42\n", self.command("$value + 2"))
        self.assertIn("example error", self.command("throw 'example error'"))
        self.assertIn("\n43\n", self.command("$value + 3"))
        self.shell.recall(-1)
        self.assertEqual(self.shell.entry.get(), "$value + 3")
        self.shell.clear()
        self.assertEqual(self.shell.output.get("1.0", "end").strip(), "")

    def test_stop_restart(self):
        self.shell.run("Start-Sleep -Seconds 30")
        proc = self.shell.process
        self.shell.reset()
        proc.wait(timeout=5)
        self.assertIn("\n12\n", self.command("6 * 2"))
        self.assertTrue(self.shell.close())
        self.assertIsNone(self.app.shell_window)
