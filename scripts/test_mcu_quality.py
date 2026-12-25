"""Release checks: coverage, speed, endurance, keyboard and contrast, and recovery from failures."""

import errno
import json
import os
import subprocess
import sys
import threading
import unittest
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch

import bench_flasher as flasher
import mcu_codegen as gen
import mcu_logic as logic
import mcu_model as m
import mcu_project as project
import mcu_qualify as qualify
import mcu_store as store
import test_mcu_logic
import test_mcu_project
from mcu_devices import BOARDS


class Coverage(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.found = qualify.inventory()

    def test_nothing_fails_and_nothing_physical_is_claimed(self):
        self.assertEqual([(k, v) for k, v in self.found.items() if v[0] == qualify.FAIL], [])
        self.assertEqual({v[0] for k, v in self.found.items() if k.endswith(("Programming", "Physical"))}, {qualify.BLOCKED, qualify.NONE})
        self.assertEqual({k.split("|")[0] for k in self.found}, set(BOARDS))
        for key, (result, why) in self.found.items():
            self.assertTrue(result == qualify.PASS or why, key)

    def test_compared_with_the_previous_release(self):
        new = dict(self.found)
        a, b, c = list(new)[:3]
        old = dict(new)
        old["gone|Arduino|x|Catalogue"] = (qualify.PASS, "")
        del old[b]
        old[c] = (qualify.FAIL, "")
        kinds = [(row[0], row[1]) for row in qualify.compare(old, new)]
        self.assertEqual(kinds, [("Missing", "gone|Arduino|x|Catalogue"), ("New", b), ("Changed", c)])

    def test_repeated_generation_is_equal(self):
        for board in ("uno", "esp32dev", "pico"):
            d = qualify.rules(board, BOARDS[board].frameworks[0])
            self.assertEqual(gen.files(d), gen.files(m.decode(json.dumps(d))))


class Speed(unittest.TestCase):
    def test_budgets(self):
        for step, took in qualify.speed().items():
            self.assertLess(took, qualify.BUDGETS[step], step)

    def test_memory_does_not_grow(self):
        self.assertLess(qualify.endurance(40), 200 * 1024)


class Recovery(test_mcu_project.Folder):
    def project(self):
        d = qualify.rules("uno", "Arduino")
        path = self.tmp / "p.json"
        m.save(path, d)
        return d, path, path.read_bytes()

    def test_disk_full_and_no_permission(self):
        d, path, before = self.project()
        changed = dict(deepcopy(d), name="Changed")
        for target in ("os.fsync", "os.replace"):
            for code in (errno.ENOSPC, errno.EACCES):
                with self.subTest(target=target, code=code), patch(target, side_effect=OSError(code, os.strerror(code))):
                    with self.assertRaises(OSError):
                        m.save(path, changed)
                self.assertEqual(path.read_bytes(), before)
        self.assertEqual([p.name for p in self.tmp.glob(".bench-*")], [])

    def test_disk_full_while_exporting_restores_every_file(self):
        d, *_ = self.project()
        folder = self.tmp / "out"
        folder.mkdir()
        gen.export(d, folder)
        (folder / "src" / "user.h").write_text("// mine\n")
        before = self.snapshot(folder)
        d["pins"][next(iter(d["pins"]))]["label"] = "OTHER"
        real, calls = store.write_atomic, []

        def failing(path, data):
            if Path(path).is_relative_to(folder):
                calls.append(path)
                if len(calls) == 2:
                    raise OSError(errno.ENOSPC, "No space left on device")
            return real(path, data)

        with patch("mcu_store.write_atomic", failing), self.assertRaises((OSError, ValueError)):
            gen.export(d, folder)
        if store.pending(folder):
            store.roll_back(store.pending(folder))
        self.assertGreaterEqual(len(calls), 2)
        self.assertEqual(self.snapshot(folder), before)

    def test_lock_of_a_killed_process_is_free_again(self):
        folder = self.tmp / "locked"
        folder.mkdir()
        code = "import sys, time; sys.path.insert(0, sys.argv[1]); import mcu_store\nwith mcu_store.lock(sys.argv[2]): print('held', flush=True); time.sleep(60)"
        child = subprocess.Popen([sys.executable, "-c", code, str(Path(__file__).parent), str(folder)], stdout=subprocess.PIPE, text=True)
        try:
            self.assertEqual(child.stdout.readline().strip(), "held")
            with self.assertRaises(store.Busy), store.lock(folder):
                pass
        finally:
            child.kill()
            child.wait()
            child.stdout.close()
        with store.lock(folder):
            pass

    def test_settings(self):
        path = self.tmp / "app" / "settings.json"
        path.parent.mkdir()
        with patch("bench_flasher.settings_path", return_value=path):
            self.assertEqual(flasher.load_settings(), {})
            for raw in (b"{\"dark\": tr", b"[]", b"\xff\xfe\x00", b"null"):
                path.write_bytes(raw)
                self.assertEqual(flasher.load_settings(), {})
                self.assertEqual(path.with_suffix(".damaged.json").read_bytes(), raw)
            flasher.save_settings({"dark": True})
            with patch("os.replace", side_effect=OSError(errno.ENOSPC, "full")):
                flasher.save_settings({"dark": False})
            self.assertEqual(flasher.load_settings(), {"dark": True})

    def test_wrong_types_in_settings_still_start(self):
        app = test_mcu_logic.make_app({k: 7 for k in ("profiles", "command_history", "sidebar", "ota", "mcu_recent", "mcu_editor", "project", "port", "text_size", "dark")})
        try:
            self.assertEqual(app[1].text_size.get(), 100)
        finally:
            test_mcu_logic.close_window(app[0])


def luminance(color):
    parts = [int(color[i : i + 2], 16) / 255 for i in (1, 3, 5)]
    r, g, b = (x / 12.92 if x <= 0.04045 else ((x + 0.055) / 1.055) ** 2.4 for x in parts)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast(a, b):
    a, b = sorted((luminance(a), luminance(b)), reverse=True)
    return (a + 0.05) / (b + 0.05)


class Access(test_mcu_logic.Editors):
    KINDS = ("TButton", "TEntry", "TCombobox", "TCheckbutton", "Treeview", "Text", "Listbox")

    def everything(self, widget):
        for w in widget.winfo_children():
            if w.winfo_class() not in ("Menu", "Toplevel"):
                yield w
                yield from self.everything(w)

    def windows(self):
        """Every tool window of the menu, opened one after the other."""
        menu = self.ui.win.nametowidget(self.ui.win.cget("menu"))
        for i in range(menu.index("end") + 1):
            if menu.type(i) == "command":
                before = set(self.ui.win.winfo_children())
                menu.invoke(i)
                for win in set(self.ui.win.winfo_children()) - before:
                    if win.winfo_class() == "Toplevel":
                        yield menu.entrycget(i, "label"), win

    def test_contrast(self):
        for name, p in (("light", flasher.LIGHT), ("dark", flasher.DARK)):
            for text, back in (("text", "bg"), ("text", "field"), ("text", "button"), ("text", "selected"), ("text", "heading"), ("text", "hover"), ("muted", "bg"), ("accent", "bg")):
                self.assertGreaterEqual(contrast(p[text], p[back]), 4.5, (name, text, back))

    def test_keyboard_in_every_window(self):
        self.load(qualify.rules("uno", "Arduino"))
        self.ui.win.geometry("+6000+6000")  # A tool window is only shown when its owner is.
        self.ui.win.deiconify()
        for dark in (False, True):
            self.app.set_theme(dark)
            seen = 0
            for label, win in self.windows():
                win.geometry("+6000+6000")
                win.update()
                wanted = [w for w in self.everything(win) if w.winfo_class() in self.KINDS and w.winfo_viewable() and "disabled" not in str(w.cget("state") if "state" in w.keys() else "") and not (hasattr(w, "instate") and w.instate(["disabled"]))]
                reached, at = set(), win
                for _ in range(400):
                    at = at.tk_focusNext()
                    if at is None or str(at) in reached:
                        break
                    reached.add(str(at))
                with self.subTest(window=label, dark=dark):
                    self.assertEqual([(w.winfo_class(), str(w)) for w in wanted if str(w) not in reached], [])
                    self.assertTrue(win.title())
                    for w in wanted:
                        if w.winfo_class() == "TButton":
                            self.assertTrue(w.cget("text"), str(w))
                self.assertTrue(wanted, label)
                win.focus_force()
                win.update()
                win.event_generate("<Escape>")
                win.update()
                self.assertFalse(win.winfo_exists(), f"{label} stays open after Escape")
                seen += 1
            self.assertGreaterEqual(seen, 8)

    def test_windows_are_released(self):
        self.load(qualify.rules("uno", "Arduino"))
        count = lambda: (len(list(self.everything(self.ui.win))), len(self.ui.win.winfo_children()), threading.active_count())
        for _, win in self.windows():
            win.destroy()
        before = count()
        for _ in range(4):
            for _, win in self.windows():
                win.destroy()
        self.root.update()
        self.assertEqual(count(), before)

    def test_large_text(self):
        root, app = test_mcu_logic.make_app({"text_size": 150})
        try:
            self.assertAlmostEqual(float(root.tk.call("tk", "scaling")), app.base_scaling * 1.5, places=2)
            self.assertEqual(app.current_settings()["text_size"], 150)
        finally:
            test_mcu_logic.close_window(root)

    def test_project_switching(self):
        a, b = qualify.rules("uno", "Arduino"), qualify.rules("esp32dev", "ESP-IDF")
        for _ in range(15):
            self.load(deepcopy(a))
            self.load(deepcopy(b))
        self.assertEqual(self.ui.data["board"], "esp32dev")
        self.assertEqual(self.errors, [])


for cls, base in ((Recovery, test_mcu_project.Folder), (Access, test_mcu_logic.Editors)):
    for name in dir(base):
        if name.startswith("test_") and name not in vars(cls):
            setattr(cls, name, None)
del cls, base


if __name__ == "__main__":
    unittest.main()
