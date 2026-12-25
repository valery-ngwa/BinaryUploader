"""Import, comparison, modular export, libraries and part profiles. No build tool or board is used."""

import json
import os
import subprocess
import time
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from test_bench_flasher import close_window, make_app
import bench_mcu_project as windows
import mcu_catalog as catalog
import mcu_codegen as gen
import mcu_csource
import mcu_export
import mcu_import as imp
import mcu_logic
import mcu_model as m
import mcu_project as project
import mcu_store as store
import mcu_sync as sync
from bench_mcu import Configurator
from bench_mcu_dialogs import ReviewDialog

INI = """
[env]
framework = arduino
lib_deps =
  adafruit/Adafruit SSD1306@^2.5

[common]
flags = -D FAN=5

[env:dev]
platform = espressif32
board = esp32dev
build_flags = ${common.flags} -DDEV

[env:prod]
extends = env:dev
build_flags = ${common.flags} -DAPI_TOKEN=\\"abc123\\" -DMISSING=${sysenv.SECRET_THING}
"""
MAIN = """#include <Wire.h>
#include <Adafruit_SSD1306.h>
#include <DHT.h>
#include "board.h"
const char *password = "hunter2";
Adafruit_SSD1306 display(128, 64, &Wire, -1);
const int LED = 2;
int level = 0;
void onKey() {}
void blink(int pin) { digitalWrite(pin, HIGH); }
void setup() {
  Wire.begin(BUS_SDA, BUS_SCL);
  Wire.setClock(400000);
  display.begin(SSD1306_SWITCHCAPVCC, 0x3C);
  pinMode(LED, OUTPUT);
  blink(LED);
  pinMode(KEY, INPUT_PULLUP);
  attachInterrupt(digitalPinToInterrupt(KEY), onKey, FALLING);
  ledcSetup(0, 25000, 10);
  ledcAttachPin(FAN, 0);
  level = analogRead(34);
}
void loop() { ledcWrite(0, level); }
"""
BOARD = """#pragma once
#include "pins.h"
#ifdef DEV
#define BUS_SDA 21
#define BUS_SCL 22
#else
#define BUS_SDA SDA_PIN
#define BUS_SCL (SDA_PIN + 1)
#endif
"""


def memory(content, kind=None):
    files = imp.Files(content)
    roots = imp.discover(files)
    return files, next(r for r in roots if kind in (None, r.kind))


def scan(content, target="", board="", kind=None):
    files, root = memory(content, kind)
    return imp.scan(files, root, target or root.targets[0], board)


def sketch(code, board="uno"):
    files = imp.Files({"a/a.ino": code})
    return imp.scan(files, imp.Root("Arduino sketch", "a", [""]), "", board)


PROJECT = {"platformio.ini": INI, "src/main.cpp": MAIN, "include/board.h": BOARD, "include/pins.h": "#define SDA_PIN 18\n#define KEY 4\n"}


class Source(unittest.TestCase):
    def unit(self, text, **files):
        u = mcu_csource.Unit({"a.c": text, **{k + ".h": v for k, v in files.items()}}.get)
        u.add("a.c")
        u.scan()
        return u

    def value(self, u, text):
        return u.value(mcu_csource.tokens(text))[0]

    def test_values(self):
        u = self.unit('#include "x.h"\nenum { A, B = 4, C };\nstatic const int P = (X << 1) | 1;\nint moving = 1;\nvoid f() { moving = 2; }\n', x="#define X 0x04 // four\n")
        for text, value in (("P", 9), ("C", 5), ("A", 0), ("(gpio_num_t)(X + 3)", 7), ("X > 3 ? 10 : 20", 10), ("-7 / 2", -3), ("012", 10), ("1ULL << 5", 32), ("~0 & 0xF", 15)):
            self.assertEqual(self.value(u, text), value, text)
        self.assertEqual(self.value(u, "GPIO_NUM_5"), "GPIO_NUM_5")
        for text in ("moving", "read()", "table[2]", "1 / 0", "OTHER + 1", "1 << 99"):
            with self.assertRaises(mcu_csource.Unresolved, msg=text):
                self.value(u, text)
        with self.assertRaises(mcu_csource.Unresolved):
            self.value(self.unit("#define A B\n#define B A\n"), "A")

    def test_conditions(self):
        text = "#if defined(ON) && LEVEL >= 2\n#define P 1\n#elif ESP_IDF_VERSION > 5\n#define P 2\n#else\n#define P 3\n#endif\nf(P);\n"
        self.assertEqual(self.value(self.unit("#define ON\n#define LEVEL 2\n" + text), "P"), 1)
        u = self.unit("#if ESP_X\nf(1);\n#else\nf(2);\n#endif\n#if 0\nf(3);\n#endif\nf(4);\n")
        calls = [(u.text(e.args[0]), bool(e.at.when)) for e in u.events if e.kind == "call"]
        self.assertEqual(calls, [("1", True), ("2", True), ("4", False)])

    def test_loops_and_comments(self):
        u = self.unit('#include "x.h"\n/* f(1);\n*/ f("//", 2); // f(3)\n', x='#include "y.h"\n', y='#include "x.h"\n')
        self.assertTrue(u.limits)
        self.assertEqual([e.at.line for e in u.events if e.kind == "call"], [3])


class Import(unittest.TestCase):
    def test_targets_stay_apart(self):
        dev, prod = scan(PROJECT, "dev"), scan(PROJECT, "prod")
        self.assertEqual(dev.get("bus:I2C").value["pins"], ["IO21", "IO22"])
        bus = prod.get("bus:I2C")
        self.assertEqual((bus.value["pins"], bus.value["rate"], bus.status), (["IO18", "IO19"], 400000, imp.CONFIRMED))
        places = {(p, n) for p, n, _ in bus.where}
        self.assertLessEqual({("src/main.cpp", 12), ("include/board.h", 7), ("include/pins.h", 1)}, places)
        self.assertFalse([f for s in (dev, prod) for f in s.findings if f.status == imp.CONFLICT])

    def test_findings(self):
        s = scan(PROJECT, "prod")
        key, led, fan = s.get("pin:KEY"), s.get("pin:LED"), s.get("pin:FAN")
        self.assertEqual((key.value["pull"], key.value["irq"]), ("Up", "FALLING"))
        self.assertIn("onKey", key.note)
        self.assertEqual((led.value["pin"], led.value["initial"]), ("IO2", "HIGH"))  # Through the helper.
        self.assertEqual((fan.value["pin"], fan.value["pwm"]["hz"], fan.value["pwm"]["bits"]), ("IO5", 25000, 10))
        self.assertEqual(s.get("duty:FAN").status, imp.UNRESOLVED)
        self.assertEqual(s.get("pin:IO34").status, imp.INFERRED)
        self.assertEqual(s.get("part:OLED display:display").value["value"], "0x3c")
        dht = s.get("include:DHT.h")
        self.assertIn("No DHT sensor was found", dht.note)
        self.assertFalse(imp.selectable(dht))
        self.assertTrue(any("sysenv" in g for g in s.gaps))
        d = imp.draft(s, {f.key for f in s.findings if imp.selectable(f)})
        self.assertEqual([i for i in m.validate(d) if i[0] == "Error"], [])
        self.assertIn("adafruit/Adafruit SSD1306@^2.5", gen.files(d)["platformio.ini"])
        self.assertNotIn("2.5.13", gen.files(d)["platformio.ini"])

    def test_secrets_are_redacted(self):
        code = MAIN.replace("pinMode(KEY", 'connect("x", password = "hunter2"); pinMode(KEY')
        text = imp.report(scan({**PROJECT, "src/main.cpp": code}, "prod"))
        self.assertNotIn("hunter2", text)
        self.assertNotIn("abc123", text)

    def test_conflicts_and_conditions(self):
        both = sketch("void setup() { pinMode(3, INPUT); pinMode(3, OUTPUT); }")
        self.assertEqual(both.get("pin:D3").status, imp.CONFLICT)
        self.assertEqual(len(both.get("pin:D3").where), 2)
        apart = sketch("void setup() {\n#if ARDUINO_X\n pinMode(3, INPUT);\n#else\n pinMode(3, OUTPUT);\n#endif\n}")
        self.assertEqual(apart.get("pin:D3").status, imp.INFERRED)
        self.assertIn("ARDUINO_X", apart.get("pin:D3").note)

    def test_unknown_board_is_not_guessed(self):
        s = sketch("void setup() { pinMode(3, OUTPUT); }", "")
        self.assertEqual((s.board, [f.key for f in s.findings]), ("", ["setting:board"]))
        idf = {"CMakeLists.txt": "include($ENV{IDF_PATH}/tools/cmake/project.cmake)\nproject(x)", "main/main.c": "", "sdkconfig": 'CONFIG_IDF_TARGET="esp32s3"\n'}
        s = scan(idf)
        self.assertEqual(s.board, "")
        self.assertEqual(len(s.boards), 6)

    def test_active_and_default_settings(self):
        idf = {
            "CMakeLists.txt": "include($ENV{IDF_PATH}/tools/cmake/project.cmake)\nproject(x)",
            "main/main.c": '#include "driver/gpio.h"\n#define LED GPIO_NUM_4\nvoid app_main(void) {\n gpio_config_t io = { .pin_bit_mask = (1ULL << LED) | BIT64(5), .mode = GPIO_MODE_OUTPUT };\n gpio_config(&io);\n io.pin_bit_mask = BIT64(CONFIG_KEY);\n io.mode = GPIO_MODE_INPUT;\n io.pull_up_en = 1;\n gpio_config(&io);\n gpio_set_level(LED, 1);\n}\n',
            "sdkconfig": "CONFIG_ESP_DEFAULT_CPU_FREQ_MHZ=160\nCONFIG_KEY=14\n",
            "sdkconfig.defaults": "CONFIG_ESP_DEFAULT_CPU_FREQ_MHZ_80=y\n",
        }
        s = scan(idf, board="esp32dev")
        self.assertEqual(s.get("setting:clock").value, {"clock": 160})
        self.assertEqual(s.get("setting:clock").place, "sdkconfig:1")
        self.assertEqual(s.get("pin:LED").value["initial"], "HIGH")
        self.assertEqual(s.get("pin:IO5").value["mode"], "Output")
        self.assertEqual(s.get("pin:CONFIG_KEY").value["pull"], "Up")

    def test_cube_and_pico(self):
        ioc = "Mcu.UserName=STM32F103C8Tx\nPA5.Signal=GPIO_Output\nPA5.GPIO_Label=LAMP\nPA5.PinState=GPIO_PIN_SET\nPB7.Signal=I2C1_SDA\nPB6.Signal=I2C1_SCL\nPA1.Signal=GPIO_Input\n"
        code = "void MX_GPIO_Init(void) { GPIO_InitTypeDef g = {0}; g.Pin = GPIO_PIN_1; g.Mode = GPIO_MODE_OUTPUT_PP; HAL_GPIO_Init(GPIOA, &g); }"
        s = scan({"x.ioc": ioc, "Core/Src/main.c": code}, board="bluepill_f103c8")
        self.assertEqual(s.boards, ["bluepill_f103c8"])
        self.assertEqual((s.get("pin:LAMP").value["pin"], s.get("pin:LAMP").value["initial"]), ("PA5", "HIGH"))
        self.assertEqual(s.get("bus:I2C").value["pins"], ["PB7", "PB6"])
        self.assertEqual({w[0] for w in s.get("pin:PA1").where}, {"x.ioc", "Core/Src/main.c"})
        self.assertEqual(s.get("pin:PA1").status, imp.CONFLICT)
        cmake = "set(PICO_BOARD pico2)\npico_sdk_init()\nadd_executable(x main.c ${MORE})\n"
        s = scan({"CMakeLists.txt": cmake, "main.c": "int main() { gpio_init(3); gpio_set_dir(3, GPIO_OUT); gpio_set_function(4, GPIO_FUNC_I2C); gpio_set_function(5, GPIO_FUNC_I2C); i2c_init(i2c0, 400000); }", "old.c": "int main() { gpio_set_dir(9, 1); }"})
        self.assertEqual((s.board, s.get("pin:GP3").value["mode"], s.get("pin:GP9")), ("pico2", "Output", None))
        self.assertEqual(s.get("bus:I2C").value["rate"], 400000)
        self.assertTrue(any("${MORE}" in g for g in s.gaps))

    def test_source_filter_and_local_libraries(self):
        content = {**PROJECT, "src/old/test.cpp": "void setup() { pinMode(12, OUTPUT); }", "lib/mine/a.cpp": "void f() { pinMode(13, OUTPUT); }"}
        self.assertIsNotNone(scan(content, "dev").get("pin:IO12"))
        content["platformio.ini"] = INI.replace("[env:dev]", "[env:dev]\nbuild_src_filter = +<*> -<old/>")
        s = scan(content, "dev")
        self.assertIsNone(s.get("pin:IO12"))
        self.assertIsNone(s.get("pin:IO13"))
        self.assertTrue(any("mine" in g for g in s.gaps))

    def test_folder_access(self):
        with TemporaryDirectory() as temp:
            root = Path(temp) / "repo"
            for base in ("one", "two"):
                (root / base / "src").mkdir(parents=True)
                (root / base / "platformio.ini").write_text(INI)
                (root / base / "src/main.cpp").write_text("void setup() { pinMode(LED, OUTPUT); }")
            (root / "one/.pio").mkdir()
            (root / "one/.pio/platformio.ini").write_text(INI)
            (Path(temp) / "secret.h").write_text("#define LED 2")
            (root / "one/src/main.cpp").write_text('#include "../../../secret.h"\nvoid setup() { pinMode(LED, OUTPUT); }')
            (root / "one/src/huge.h").write_text(" " * (imp.FILE_LIMIT + 1))
            if os.name == "nt":
                subprocess.run(["cmd", "/c", "mklink", "/J", str(root / "two/loop"), str(root)], capture_output=True, check=True)
            before = {p: p.read_bytes() for p in root.glob("*/src/*")}
            folder = imp.Folder(root)
            roots = imp.discover(folder)
            self.assertEqual([(r.path, r.targets) for r in roots], [("one", ["dev", "prod"]), ("two", ["dev", "prod"])])
            s = imp.scan(folder, roots[0], "dev")
            self.assertIsNone(s.get("pin:LED"))
            self.assertTrue(any("secret.h" in g for g in s.gaps))
            if os.name == "nt":
                self.assertTrue(any("loop: link" in g for g in folder.gaps))
            self.assertEqual(before, {p: p.read_bytes() for p in root.glob("*/src/*")})
            with self.assertRaises(imp.Cancelled):
                imp.Folder(root, lambda: True)
            if os.name == "nt":
                os.rmdir(root / "two/loop")

    def test_own_exports_are_recovered(self):
        for board, fw, pins in (("uno", "Arduino", "D3 D4 A0"), ("esp32dev", "Arduino", "IO18 IO19 IO34"), ("esp32-c3-devkitm-1", "ESP-IDF", "IO5 IO6 IO1"),
                                ("bluepill_f103c8", "STM32Cube", "PB0 PB1 PA4"), ("pico", "Pico SDK", "GP2 GP3 GP26")):
            for layout in ("", "Modules"):
                key, lamp, light = pins.split()
                d = dict(m.new(board), framework=fw)
                d["pins"] = {key: m.pin_config("Input", label="KEY", pull="Up"), lamp: m.pin_config("Output", label="LAMP", initial="HIGH"), light: m.pin_config("ADC", label="LIGHT")}
                if layout:
                    d["layout"] = layout
                project.fill_ids(d)
                s = scan({**gen.files(d), gen.MANIFEST: "{}"})
                self.assertEqual(s.config["project_id"], d["project_id"])
                with self.subTest(board=board, layout=layout):
                    self.assertEqual((s.get("pin:KEY").value["pin"], s.get("pin:KEY").value["pull"]), (key, "Up"))
                    self.assertEqual(s.get("pin:LAMP").value["initial"], "HIGH")
                    self.assertTrue(any(f.value.get("pin") == light and f.value.get("mode") == "ADC" for f in s.findings))


class Sync(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.tmp = Path(temp.name)
        env = patch.dict(os.environ, {"BENCH_FLASHER_STATE": str(self.tmp / "state")})
        env.start()
        self.addCleanup(env.stop)
        d = m.new("esp32dev", "Fan")
        d["pins"] = {"IO18": m.pin_config("PWM", label="FAN", duty=102), "IO19": m.pin_config("Output", label="LAMP")}
        self.d = project.fill_ids(d)
        self.folder = gen.export(self.d, self.tmp / "p")
        self.main = self.folder / "src/main.cpp"

    def edit(self, *pairs):
        text = self.main.read_text()
        for a, b in pairs:
            self.assertEqual(text.count(a), 1, a)
            text = text.replace(a, b)
        self.main.write_text(text)

    def test_nothing_changed(self):
        stamp = self.main.stat().st_mtime_ns
        rows, _ = sync.compare_export(self.folder, self.d)
        self.assertEqual(rows, [])
        gen.apply(gen.plan(self.d, self.folder))
        self.assertEqual(self.main.stat().st_mtime_ns, stamp)

    def test_pin_on_disk_and_duty_here(self):
        self.edit(("BF_FAN = 18", "BF_FAN = 23"), ("void loop() {", "// mine\nvoid loop() {"))
        draft = json.loads(json.dumps(self.d))
        draft["pins"]["IO18"]["duty"] = 153
        rows, _ = sync.compare_export(self.folder, draft)
        self.assertEqual({(r.name, r.field, r.state) for r in rows}, {("FAN", "pin", sync.DISK), ("FAN", "duty", sync.HERE)})
        new = sync.take(draft, [r for r in rows if r.state == sync.DISK])
        self.assertEqual((new["pins"]["IO23"]["id"], new["pins"]["IO23"]["duty"]), (self.d["pins"]["IO18"]["id"], 153))
        todo = gen.plan(new, self.folder)
        blocked = next(c for c in todo.changes if c.action == "blocked")
        self.assertEqual(blocked.name, "src/main.cpp")
        with self.assertRaises(ValueError):
            gen.apply(todo)
        todo = gen.plan(new, self.folder, {"src/main.cpp": "combine"})
        self.assertEqual(todo.problems, [])
        gen.apply(todo)
        text = self.main.read_text()
        self.assertIn("// mine", text)
        self.assertIn("BF_FAN = 23", text)
        self.assertIn("ledcWrite(0, 153)", text)
        self.assertEqual(sync.compare_export(self.folder, new)[0], [])
        # The accepted edit survives the next exports without another question.
        again = gen.plan(new, self.folder)
        self.assertEqual((again.problems, again.updates), ([], []))
        new["pins"]["IO23"]["duty"] = 10
        gen.apply(gen.plan(new, self.folder))
        self.assertIn("// mine", self.main.read_text())
        self.assertIn("ledcWrite(0, 10)", self.main.read_text())

    def test_same_setting_on_both_sides(self):
        self.edit(("ledcWrite(0, 102)", "ledcWrite(0, 128)"))
        draft = json.loads(json.dumps(self.d))
        draft["pins"]["IO18"]["duty"] = 153
        row = next(r for r in sync.compare_export(self.folder, draft)[0] if r.field == "duty")
        self.assertEqual((row.agreed, row.disk, row.here, row.state), (102, 128, 153, sync.BOTH))
        change = next(c for c in gen.plan(draft, self.folder).changes if c.name == "src/main.cpp")
        self.assertEqual((change.action, change.combined), ("blocked", None))
        draft["pins"]["IO18"]["duty"] = 128
        self.assertEqual({r.state for r in sync.compare_export(self.folder, draft)[0] if r.field == "duty"}, {sync.ALIGNED})
        journal_before = len(store.backups(self.folder))
        gen.apply(gen.plan(self.d, self.folder, {"src/main.cpp": "replace"}))
        self.assertEqual(len(store.backups(self.folder)), journal_before + 1)
        self.assertIn("ledcWrite(0, 102)", self.main.read_text())

    def test_removed_definition_is_not_deleted(self):
        self.edit(("  pinMode(BF_LAMP, OUTPUT);\n", ""), ("  digitalWrite(BF_LAMP, LOW);\n", ""))
        rows, _ = sync.compare_export(self.folder, self.d)
        self.assertEqual([(r.name, r.state) for r in rows], [("LAMP", sync.MISSING)])
        self.assertIn("IO19", sync.take(self.d, [])["pins"])
        self.assertNotIn("IO19", sync.take(self.d, rows)["pins"])

    def test_swapped_pins(self):
        self.edit(("BF_FAN = 18", "BF_FAN = 19"), ("BF_LAMP = 19", "BF_LAMP = 23"))
        new = sync.take(self.d, sync.compare_export(self.folder, self.d)[0])
        self.assertEqual({p: c["label"] for p, c in new["pins"].items()}, {"IO19": "FAN", "IO23": "LAMP"})

    def test_links_are_refused(self):
        if os.name != "nt":
            self.skipTest("Junctions are a Windows feature")
        outside = self.tmp / "outside"
        outside.mkdir()
        (self.main).unlink()
        for p in list((self.folder / "src").iterdir()):
            p.unlink()
        (self.folder / "src").rmdir()
        subprocess.run(["cmd", "/c", "mklink", "/J", str(self.folder / "src"), str(outside)], capture_output=True, check=True)
        todo = gen.plan(self.d, self.folder)
        self.assertTrue(todo.problems)
        self.assertEqual(list(outside.iterdir()), [])
        os.rmdir(self.folder / "src")

    def test_imported_project_rescan(self):
        source = self.tmp / "theirs"
        for name, text in PROJECT.items():
            (source / name).parent.mkdir(parents=True, exist_ok=True)
            (source / name).write_text(text)
        folder = imp.Folder(source)
        s = imp.scan(folder, imp.discover(folder)[0], "prod")
        d = imp.draft(s, {f.key for f in s.findings if imp.selectable(f)})
        record = sync.remember(d, s, source)
        self.assertNotIn(str(source), json.dumps(gen.files(d)))
        self.assertEqual(sync.compare_import(sync.recall(d), d)[0], [])
        (source / "src/main.cpp").write_text("\n\n" + MAIN)  # Lines move, nothing else.
        self.assertEqual(sync.compare_import(record, d)[0], [])
        (source / "include/pins.h").write_text("#define SDA_PIN 26\n#define KEY 13\n")
        rows, now = sync.compare_import(record, d)
        self.assertEqual({(r.name, r.field) for r in rows}, {("I2C", "pins"), ("KEY", "pin")})
        first = [r for r in rows if r.name == "KEY"]
        d = sync.take(d, first)
        record = sync.advance(record, now, first, d)
        rows, _ = sync.compare_import(record, d)
        self.assertEqual({(r.name, r.state) for r in rows}, {("I2C", sync.DISK)})

    def test_merge(self):
        base = "".join(f"{i}\n" for i in range(9))
        self.assertEqual(sync.merge(base, base.replace("1\n", "x\n"), base.replace("7\n", "y\nz\n")), base.replace("1\n", "x\n").replace("7\n", "y\nz\n"))
        self.assertEqual(sync.merge(base, base.replace("1\n", "x\n"), base.replace("1\n", "x\n")), base.replace("1\n", "x\n"))
        self.assertIsNone(sync.merge(base, base.replace("1\n", "x\n"), base.replace("1\n", "y\n")))
        self.assertEqual(sync.merge(base, base, base + "end\n"), base + "end\n")


class Export(unittest.TestCase):
    def bench(self):
        d = m.new("uno", "Bench")
        d["pins"] = {"D2": m.pin_config("Input", label="DHT"), "D4": m.pin_config("Output", label="FAN"), "D7": m.pin_config("Input", label="KEY", pull="Up")}
        d["buses"]["I2C"] = dict(pins=["A4", "A5"], rate=100000)
        d["variables"] = []
        project.fill_ids(d)
        v = dict(mcu_logic.fresh_variable(d, "temp"), known=False)
        d["variables"].append(v)
        d["components"] = [
            dict(type="DHT22 sensor", pin="D2", value="", driver=True, options=dict(temperature=v["id"])),
            dict(type="I2C LCD", pin="I2C", value="0x27", driver=True, options=dict(line1=v["id"])),
        ]
        return project.fill_ids(d)

    def test_modules_have_one_entry_and_one_bus(self):
        plain = self.bench()
        d = dict(plain, layout="Modules")
        out = gen.files(d)
        code = "".join(t for n, t in out.items() if n.endswith((".cpp", ".h")))
        self.assertEqual((code.count("void setup()"), code.count("Wire.begin();")), (1, 1))
        self.assertEqual(project.token(d), project.token(plain))
        self.assertNotIn("Servo", code)

    def test_layout_keeps_user_files(self):
        with TemporaryDirectory() as temp, patch.dict(os.environ, {"BENCH_FLASHER_STATE": temp + "/state"}):
            d = dict(self.bench(), layout="Modules")
            folder = gen.export(d, Path(temp) / "p")
            for name in ("src/main.cpp", "src/user/user.h"):
                path = folder / name
                path.write_bytes(path.read_bytes() + b"\r\n// mine\n")
            mine = {n: (folder / n).read_bytes() for n in ("src/main.cpp", "src/user/user.h")}
            stamps = {p: p.stat().st_mtime_ns for p in folder.rglob("*") if p.is_file()}
            time.sleep(0.02)
            gen.export(d, folder)
            self.assertEqual(stamps, {p: p.stat().st_mtime_ns for p in folder.rglob("*") if p.is_file()})
            d["pins"]["D7"]["pull"] = "Floating"
            gen.export(d, folder)
            self.assertEqual(mine, {n: (folder / n).read_bytes() for n in mine})
            wiring = (folder / "docs/wiring.csv").read_text()
            self.assertIn("DHT22 sensor,Signal,D2", wiring)
            self.assertTrue((folder / "docs/pinout.pdf").read_bytes().startswith(b"%PDF"))

    def test_library_and_selection(self):
        d = self.bench()
        out = mcu_export.library(d)
        self.assertNotIn("src/main.cpp", out)
        self.assertIn("lib_deps", out["INTEGRATION.md"])
        lcd = d["components"][1]["id"]
        less, gone = mcu_export.without(d, {lcd})
        self.assertEqual((gone, "I2C" in less["buses"]), ({lcd}, True))
        less, gone = mcu_export.without(d, {d["variables"][0]["id"]})
        self.assertEqual((less["components"], len(gone)), ([], 3))
        self.assertIn("Bench.ino", mcu_export.sketch(d))
        with self.assertRaises(ValueError):
            mcu_export.library(dict(m.new("pico")))

    def test_documents_of_an_incomplete_draft(self):
        d = self.bench()
        d["components"].append(dict(type="Custom part", pin="", value="", profile=catalog.BUILT_IN[0], options={}))
        self.assertTrue(any("Choose a pin for OUT" in e[2] for e in m.validate(d)))
        self.assertIn("OUT,,,Input,Not assigned", mcu_export.documents(project.fill_ids(d))["docs/wiring.csv"])


class Catalog(unittest.TestCase):
    def test_built_in_profiles(self):
        for p in catalog.BUILT_IN:
            catalog.check_profile(json.loads(json.dumps(p)))

    def test_bad_profiles_name_the_field(self):
        good = catalog.BUILT_IN[1]
        for change, field in ((dict(script="x"), "script"), (dict(name=""), "name"), (dict(addresses=["0x99"]), "addresses"), (dict(format=2), "format"),
                              (dict(library="a\nb"), "library"), (dict(terminals=[dict(name="A B", mode="Input", optional=False)]), "terminals"),
                              (dict(terminals=[dict(name="A", mode="run", optional=False)]), "terminals"), (dict(supply=[5, 3]), "supply")):
            with self.assertRaisesRegex(ValueError, field):
                catalog.check_profile({**good, **change})

    def test_custom_part(self):
        d = m.new("esp32dev")
        d["buses"]["I2C"] = dict(pins=["IO21", "IO22"], rate=100000)
        part = lambda a, **o: dict(type="Custom part", pin="", value=a, profile=catalog.BUILT_IN[1], options=o)
        d = project.fill_ids(catalog.connect(d, part("0x68", **{"wire.INT": "IO18"})))
        self.assertEqual([i for i in m.validate(d) if i[0] == "Error"], [])
        self.assertEqual(d["pins"]["IO18"]["mode"], "Input")
        self.assertEqual(project.move(d, "IO18", "IO19")["components"][0]["options"]["wire.INT"], "IO19")
        twice = project.fill_ids(catalog.connect(d, part("0x68")))
        self.assertTrue(any("another part uses address" in i[2] for i in m.validate(twice)))
        self.assertFalse(any("another part" in i[2] for i in m.validate(project.fill_ids(catalog.connect(d, part("0x69"))))))
        uno = m.new()
        uno["buses"]["I2C"] = dict(pins=["A4", "A5"], rate=100000)
        self.assertTrue(any("level conversion" in i[2] for i in m.validate(project.fill_ids(catalog.connect(uno, part("0x68"))))))
        idf = dict(d, framework="ESP-IDF")
        self.assertEqual([i for i in m.validate(idf) if i[0] == "Error"], [])

    def test_libraries(self):
        self.assertEqual(catalog.package("https://github.com/x/Some-Lib.git#v2"), "some-lib")
        d = Export().bench()
        d["libraries"] = ["someone/DHT sensor library@1.4.4", "bblanchon/ArduinoJson@^7"]
        found = {t: (by, others) for t, by, others in catalog.requirements(d, m.BOARDS["uno"])}
        self.assertEqual(found["someone/DHT sensor library@1.4.4"], (["Project", "DHT22 sensor"], ["adafruit/DHT sensor library@1.4.6"]))
        self.assertIn("bblanchon/ArduinoJson@^7", gen.files(d)["platformio.ini"])
        self.assertTrue(any("was requested" in i[2] for i in m.validate(d)))
        with self.assertRaises(ValueError):
            m.decode(json.dumps(dict(d, libraries=["x\nextra_scripts = pre:evil.py"])))


class Windows(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.tmp = Path(temp.name)
        env = patch.dict(os.environ, {"BENCH_FLASHER_STATE": str(self.tmp / "state")})
        env.start()
        self.addCleanup(env.stop)
        self.root, self.app = make_app()
        self.addCleanup(close_window, self.root)
        self.ui = Configurator(self.app)
        self.ui.win.withdraw()

    def wait(self, window):
        end = time.time() + 20
        while window.job.stop and time.time() < end:
            self.root.update()
            time.sleep(0.01)
        self.assertIsNone(window.job.stop)

    def test_import_review_and_rescan(self):
        source = self.tmp / "theirs"
        for name, text in PROJECT.items():
            (source / name).parent.mkdir(parents=True, exist_ok=True)
            (source / name).write_text(text)
        w = windows.ImportWindow(self.ui, source)
        w.win.withdraw()
        self.wait(w)
        self.assertEqual(w.target.get(), "dev")
        w.target.set("prod")
        w.changed(type("E", (), {"widget": w.target})())
        self.wait(w)
        self.assertEqual(w.board.get(), "ESP32 DevKitC V4")
        bus = w.scan.get("bus:I2C")
        w.table.selection_set(str(w.scan.findings.index(bus)))
        w.detail()
        self.assertIn("include/pins.h:1", w.box.get("1.0", "end"))
        w.toggle()
        self.assertNotIn("part:OLED display:display", w.chosen)  # It needs the bus.
        w.toggle()
        w.table.selection_set(str(w.scan.findings.index(w.scan.get("part:OLED display:display"))))
        w.toggle()
        duty = w.scan.get("duty:FAN")
        w.table.selection_set(str(w.scan.findings.index(duty)))
        with patch("bench_mcu_project.simpledialog.askinteger", return_value=40):
            w.correct()
        w.accept()
        self.wait(w)
        d = self.ui.data
        self.assertEqual((d["name"], d["pins"]["IO5"]["pwm"]["permille"]), ("theirs", 400))
        self.assertNotEqual(self.ui.data, self.ui.clean)
        (source / "include/pins.h").write_text("#define SDA_PIN 18\n#define KEY 13\n")
        c = windows.CompareWindow(self.ui)
        c.win.withdraw()
        self.wait(c)
        c.accept()
        self.wait(c)
        self.assertEqual(self.ui.data["pins"]["IO13"]["label"], "KEY")
        self.assertEqual(c.rows, [])

    def test_changed_during_review(self):
        source = self.tmp / "s"
        source.mkdir()
        (source / "s.ino").write_text("void setup() { pinMode(3, OUTPUT); }")
        w = windows.ImportWindow(self.ui, source)
        w.win.withdraw()
        self.wait(w)
        self.assertFalse(w.board.get())
        w.board.set("Arduino Uno R3 / A000066")
        w.changed(type("E", (), {"widget": w.board})())
        self.wait(w)
        before = self.ui.data
        (source / "s.ino").write_text("void setup() { pinMode(5, OUTPUT); }")
        w.accept()
        self.wait(w)
        self.assertIs(self.ui.data, before)
        self.assertIsNotNone(w.scan.get("pin:D5"))

    def test_review_dialog_combines(self):
        self.ui.commit(dict(self.ui.data, pins={"D3": m.pin_config("Output", label="LAMP")}))
        folder = gen.export(self.ui.data, self.tmp / "p")
        main = folder / "src/main.cpp"
        main.write_text(main.read_text() + "// mine\n")
        changed = json.loads(json.dumps(self.ui.data))
        changed["pins"]["D3"]["initial"] = "HIGH"
        dialog = ReviewDialog(self.ui, gen.plan(changed, folder), lambda r: gen.plan(changed, folder, r))
        dialog.win.withdraw()
        self.assertTrue(dialog.apply_button.instate(["disabled"]))
        self.assertTrue(dialog.combine.instate(["!disabled"]), [(c.name, c.action, c.combined) for c in dialog.todo.changes])
        dialog.combine.invoke()
        self.assertEqual(dialog.todo.problems, [])
        self.assertFalse(dialog.apply_button.instate(["disabled"]))
        gen.apply(dialog.todo)
        self.assertIn("// mine", main.read_text())
        dialog.win.destroy()

    def test_export_library_and_part_windows(self):
        ui = self.ui
        ui.load(Export().bench(), None)
        w = windows.ExportWindow(ui)
        w.win.withdraw()
        w.mode.set("Library for another application")
        w.refresh()
        w.items.selection_set(ui.data["components"][1]["id"])
        w.toggle()
        self.assertNotIn("LiquidCrystal", w.output["src/generated/shared.h"])
        with patch("bench_mcu_project.filedialog.askdirectory", return_value=str(self.tmp)):
            w.accept()
        self.assertTrue((self.tmp / "Bench/INTEGRATION.md").exists())
        libs = windows.LibraryWindow(ui)
        libs.win.withdraw()
        libs.put(None, "bblanchon/ArduinoJson@^7")
        libs.put("bblanchon/ArduinoJson@^7", "")
        self.assertNotIn("libraries", ui.data)
        part = windows.CustomPart(ui)
        part.win.withdraw()
        form = windows.ProfileForm(part)
        form.win.withdraw()
        form.accept()
        self.assertEqual(catalog.own()[0]["name"], "PIR motion module HC-SR501 (own)")
        part.pins["OUT"].set("D9")
        part.accept()
        self.assertEqual(ui.data["pins"]["D9"]["mode"], "Input")
        self.assertEqual(len(ui.undo), 3)


if __name__ == "__main__":
    unittest.main()
