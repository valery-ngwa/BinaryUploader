import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from test_bench_flasher import make_app, close_window


class NavigationTests(unittest.TestCase):
    def setUp(self):
        self.root, self.app = make_app()
        self.addCleanup(close_window, self.root)
        self.projects = self.app.projects

    @patch("bench_flasher.save_settings")
    def test_saved_folders_and_environments(self, persist):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "My project"
            folder.mkdir()
            ini = folder / "platformio.ini"
            ini.write_text("[env:usb]\n[env:ota]\n")
            self.assertTrue(self.app.set_project(folder))
            self.app.environment.set("ota")
            self.projects.save_current()
            self.projects.save(folder)
            self.assertEqual(len(self.projects.folders), 1)
            saved = persist.call_args.args[0]
            self.assertEqual(saved["projects"][str(folder)], "ota")
            other = Path(tmp)/"second"
            other.mkdir()
            (other/"platformio.ini").write_text("[env:other]\n")
            self.app.set_project(other)
            self.projects.restore(saved["projects"])
            self.app.select_tab(self.projects.frame)
            self.projects.list.selection_set(self.projects.list.get_children()[0])
            self.projects.open()
            self.assertEqual(self.app.notebook.index("current"), 0)
            self.assertEqual(self.app.environment.get(), "ota")
            self.app.select_tab(self.projects.frame)
            with patch("bench_projects.messagebox.askyesno", return_value=True):
                self.projects.remove()
            self.assertTrue(ini.exists())
            self.assertFalse(self.projects.folders)

    def test_output_actions_and_activity(self):
        app=self.app
        app.clear_log()
        app.append_log("Build complete\n")
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/"output.log"
            with patch("bench_flasher.filedialog.asksaveasfilename",return_value=str(path)):
                app.output_actions["Save"].invoke()
            self.assertEqual(path.read_text(),"Build complete\n")
        with patch.object(self.root,"clipboard_clear"), patch.object(self.root,"clipboard_append") as copy:
            app.output_actions["Copy"].invoke()
            copy.assert_called_once_with("Build complete\n")
        app.set_busy(True)
        self.assertEqual(app.activity.winfo_manager(),"pack")
        app.set_busy(False)
        self.assertFalse(app.activity.winfo_manager())
        app.output_actions["Clear"].invoke()
        self.assertEqual(app.log.get("1.0","end-1c"),"")

    def test_device_controls_stay_in_header(self):
        app = self.app
        bar = app.port.master
        self.assertIs(bar.master, app.header)
        self.root.attributes("-alpha", 0)
        self.root.minsize(750, 820)
        self.root.deiconify()
        for width in (1917, 1220, 1100, 750, 1917):
            self.root.geometry(f"{width}x900")
            self.root.update()
            if width == 1917:
                self.assertEqual(bar.grid_info()["row"], 0)
            if width == 750:
                self.assertEqual(bar.grid_info()["row"], 1)
            for widget in (app.port, app.refresh_button, app.chip, app.flash_baud):
                self.assertIs(widget.master, bar)
                self.assertGreater(widget.winfo_width(), 20)
                self.assertLessEqual(widget.winfo_x()+widget.winfo_width(), bar.winfo_width())
            self.assertLessEqual(bar.winfo_x()+bar.winfo_width(), app.header.winfo_width())
            app.set_theme(not app.dark.get())

    @patch("bench_targets.detect", return_value=([], []))
    @patch("bench_tools.locate", return_value=None)
    @patch("bench_tools.portable", return_value=None)
    def test_tools_open_independent_windows(self, *_):
        app = self.app
        app.updater.auto_check.set(False)
        app.select_tab(app.flash_tab)
        nav = app.navigation
        self.assertEqual(nav.headings[-1].cget("text"), "TOOLS")
        self.assertEqual([b.cget("text").replace("\n", " ") for b in nav.tool_buttons],
                         ["MCU Configurator", "PowerShell", "Programming tools", "Controllers and OTA packages"])
        for button in nav.tool_buttons:
            button.invoke()
        windows = [app.shell_window.win, *nav.windows.values()]
        self.assertEqual(len(set(windows)), 4)
        for button in nav.tool_buttons:
            button.invoke()
        self.assertEqual(windows, [app.shell_window.win, *nav.windows.values()])
        self.assertEqual(app.notebook.select(), str(app.flash_tab))
        windows[-1].destroy()
        nav.tool_buttons[-1].invoke()
        self.assertTrue(all(w.winfo_exists() for w in nav.windows.values()))
        app.shell_window.close()

    def test_sidebar_fits_short_window(self):
        self.root.attributes("-alpha", 0)
        self.root.minsize(1100, 650)
        self.root.deiconify()
        nav = self.app.navigation
        for height in (820, 680, 960):
            self.root.geometry(f"1100x{height}")
            self.root.update()
            last = nav.tool_buttons[-1]
            self.assertTrue(last.winfo_ismapped())
            self.assertEqual(last.winfo_height(), last.winfo_reqheight())
            self.assertLessEqual(last.winfo_y()+last.winfo_height(), nav.frame.winfo_height())

    def test_collapsed_icons_and_restored_preference(self):
        self.root.attributes("-alpha", 0)
        self.root.deiconify()
        self.root.update()
        nav = self.app.navigation
        original = self.app.workspace.winfo_width()
        nav.toggle_button.invoke()
        self.root.update()
        self.assertGreater(self.app.workspace.winfo_width(), original)
        self.assertTrue(all(not h.winfo_ismapped() for h in nav.headings))
        self.assertEqual(len(nav.items), 15)
        for dark in (True, False):
            self.app.set_theme(dark)
            for item in nav.items:
                self.assertTrue(item.cget("image"))
                self.assertEqual(str(item.cget("compound")), "image")
            nav.buttons[0].invoke()
            self.assertTrue(nav.buttons[0].instate(["selected"]))
            nav.buttons[0].event_generate("<Enter>")
            self.assertIsNotNone(nav.tip)
            nav.buttons[0].event_generate("<Leave>")
            self.assertIsNone(nav.tip)
        saved = self.app.current_settings()
        nav.toggle_button.invoke()
        self.root.update()
        self.assertEqual(self.app.workspace.winfo_width(), original)
        self.assertTrue(all(h.winfo_ismapped() for h in nav.headings))
        self.assertTrue(nav.buttons[0].instate(["selected"]))
        nav.restore(saved["sidebar"])
        self.assertTrue(nav.collapsed)

    def test_layout_selection(self):
        nav = self.app.navigation
        for dark in (False, True):
            self.app.set_theme(dark)
            self.assertEqual(nav.frame.pack_info()["side"], "left")
            self.assertEqual(len(nav.buttons), 11)
            self.assertTrue(all(button.pack_info()["fill"] == "x" for button in nav.buttons))
            for button in nav.buttons:
                button.invoke()
                self.assertEqual(self.app.notebook.select(), str(button.cget("value")))
                self.assertEqual(sum(b.instate(["selected"]) for b in nav.buttons), 1)
        self.app.select_tab(self.app.monitor_tab)
        self.assertEqual(nav.value.get(), str(self.app.monitor_tab))
