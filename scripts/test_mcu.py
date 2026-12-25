"""Configurator regression tests. No physical port access."""

import json
import unittest
from importlib.util import find_spec
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from test_bench_flasher import make_app, close_window
from bench_flasher import platformio_environment
from bench_mcu import Configurator
import mcu_codegen as gen
import mcu_model as m
import mcu_reports
from mcu_view import layout


class ExpandedTargets(unittest.TestCase):
    def test_due_pdc(self):
        d = m.new("due")
        d["ports"] = {"uart2_pdc": 3}
        with self.assertRaisesRegex(ValueError, "Enable UART2"):
            gen.files(d)
        d = m.assign(d, ["UART2"])
        self.assertEqual(d["buses"]["UART2"]["pins"], ["D16", "D17"])
        for mode in (1, 2, 3):
            d["ports"]["uart2_pdc"] = mode
            src = gen.files(d)["src/main.cpp"]
            self.assertEqual("USART1->US_TPR=" in src, bool(mode & 1))
            self.assertEqual("USART1->US_RPR=" in src, bool(mode & 2))
            self.assertIn("count>65535", src)
        d["diagnostic"] = True
        with self.assertRaisesRegex(ValueError, "Disable serial diagnostics"):
            gen.files(d)

    def test_avr_compare(self):
        import mcu_ports

        for key, pair in mcu_ports.AVR_COMPARE.items():
            for fw in m.BOARDS[key].frameworks:
                d = dict(m.new(key), framework=fw, ports={"compare": 1})
                with self.assertRaisesRegex(ValueError, "Enable Timer1"):
                    gen.files(d)
                d["system"] = {"timer_hz": 2000}
                for idx, pin in enumerate(pair, 1):
                    d["ports"]["compare"] = idx
                    self.assertIn(pin, m.signals(d))
                    self.assertIn(
                        "COM1" + ("A" if idx == 1 else "B") + "0",
                        gen.files(d)["src/main.c" if fw == "AVR C" else "src/main.cpp"],
                    )
                    self.assertIn("Timer1 output 1000 Hz", list(mcu_reports.notes(d)))
                    d["pins"][pin] = m.pin_config("Input")
                    with self.assertRaisesRegex(ValueError, "conflicts"):
                        gen.files(d)
                    d["pins"].clear()

    def test_dac_and_timer_ownership(self):
        for key, option, pin, phrase in (
            ("uno_r4_minima", "dac_dtc", "A0", "bf_dac.sine"),
            ("micro", "oc3", "D5", "COM3A0"),
            ("leonardo", "oc3", "D5", "COM3A0"),
        ):
            d = dict(m.new(key), ports={option: 1})
            self.assertIn(phrase, gen.files(d)["src/main.cpp"])
            d["pins"][pin] = m.pin_config("Input")
            with self.assertRaisesRegex(ValueError, "conflicts"):
                gen.files(d)

    def test_pic32_and_esp8266(self):
        d = m.assign(m.new("uno_pic32"), ["SPI"])
        self.assertIn("SPI.begin()", gen.files(d)["src/main.cpp"])
        d["buses"]["SPI"]["order"] = "LSBFIRST"
        with self.assertRaisesRegex(ValueError, "MSB first"):
            gen.files(d)
        d = m.assign(m.new("nodemcuv2"), ["UART"])
        d["buses"]["UART"]["pins"] = ["IO15", "IO3"]
        with self.assertRaisesRegex(ValueError, "UART requires"):
            gen.files(d)
        d["buses"]["UART"]["pins"] = ["IO15", "IO13"]
        self.assertIn("Serial.swap()", gen.files(d)["src/main.cpp"])
        with self.assertRaises(ValueError):
            m.assign(d, ["SPI"])

    def test_host_ports(self):
        for key, cfg, pin, phrase in [
            ("esp32dev", {"ethernet": 2, "sdio": 1}, "IO14", "phy_cfg.phy_addr=1"),
            ("esp32-s3-devkitc-1", {"usb": 1}, "IO19", "usb_host_install"),
        ]:
            d = m.new(key)
            d.update(framework="ESP-IDF", ports=cfg)
            code = gen.files(d)["src/main.c"]
            self.assertIn(phrase, code)
            if key == "esp32dev":
                self.assertIn("sdmmc_io_read_byte", code)
            self.assertIn(pin, m.signals(d))
            d["pins"][pin] = m.pin_config("Input")
            with self.assertRaisesRegex(ValueError, "GPIO conflicts"):
                gen.files(d)
            d["pins"].clear()
            d["framework"] = "Arduino"
            with self.assertRaisesRegex(ValueError, "Unsupported peripheral"):
                gen.files(d)

    def test_rtc_and_dma(self):
        d = m.new("pico")
        d.update(ports={"rtc": 1}, rtc_utc="2024-02-29T12:30:00")
        self.assertIn(".dotw=4", gen.files(d)["src/main.c"])
        d["rtc_utc"] = "2025-02-29T12:30:00"
        with self.assertRaisesRegex(ValueError, "Enter UTC"):
            gen.files(d)
        d["ports"] = {"adc_channel": 12}
        with self.assertRaisesRegex(ValueError, "Enable ADC DMA"):
            gen.files(d)
        d["pins"]["GP26"] = m.pin_config("ADC")
        d["adc_dma"] = True
        d["system"].update(adc_hz=20000, adc_count=256)
        self.assertIn("dma_channel_claim(11)", gen.files(d)["src/main.c"])
        d["ports"]["adc_channel"] = 13
        with self.assertRaisesRegex(ValueError, "Unsupported peripheral"):
            gen.files(d)

    def test_family_peripherals(self):
        import mcu_ports

        for k, phrase in (
            ("due", "RTC_SetDate"),
            ("uno_r4_minima", "CAN.begin"),
            ("leonardo", "wdt_reset"),
            ("micro", "wdt_enable"),
            ("adafruit_feather_nrf52840", "NRF_WDT"),
            ("uno_pic32", "readCoreTimer"),
            ("nodemcuv2", "attach_ms"),
            ("nucleo_f072rb", "TIM6"),
        ):
            d = m.new(k)
            if k == "due":
                d = m.assign(d, ["UART1", "UART2", "UART3"])
            if "spim" in mcu_ports.options(d):
                d = m.assign(d, ["SPI"])
            d["ports"] = {key: 1 for key in mcu_ports.options(d)}
            self.assertIn(phrase, gen.files(d)["src/main.cpp"])
        d = m.new("uno_r4_minima")
        d["ports"] = {"can": 1}
        d["pins"]["D4"] = m.pin_config("Output")
        with self.assertRaisesRegex(ValueError, "CAN TX"):
            gen.files(d)
        for board, num, alias in [
            ("micro", 8, "D17"),
            ("uno_r4_minima", 45, "D4"),
            ("nucleo_h743zi", 29, "A2"),
            ("nodemcuv2", 24, "IO5"),
        ]:
            self.assertEqual(m.BOARDS[board].pads.split()[num - 1], alias)

    def test_package_aliases(self):
        feather = {i: p for x, y, i, p in layout(m.BOARDS["adafruit_feather_nrf52840"], True)}
        self.assertEqual(feather["AC21"], "D0")
        self.assertEqual(feather["A12"], "A4")
        self.assertEqual(m.BOARDS["due"].pads.split().count("D4"), 2)
        self.assertEqual(len([b for b in m.BOARDS.values() if b.pads]), 30)

    def test_cube_routes(self):
        import mcu_ports

        for key in ("blackpill_f401cc", "bluepill_f103c8"):
            d = dict(m.new(key), framework="STM32Cube", pins={"PA9": m.pin_config("Input")})
            d = m.assign(d, ["UART", "I2C", "SPI"])
            self.assertNotIn("PA9", d["buses"]["UART"]["pins"])
            d["buses"]["I2C"].update(rate=400000)
            d["ports"] = dict(i2c_rx=1, i2c_tx=1, spi_tx=1, spi_rx=1, uart_tx=1, i2c_duty=1, i2c_bits=1)
            d["buses"]["UART"]["dma"] = True
            d["pins"]["PA0"] = m.pin_config("ADC")
            d["adc_dma"] = True
            if key.startswith("black"):
                with self.assertRaisesRegex(ValueError, "DMA2_Stream0 conflict"):
                    gen.files(d)
                d["ports"] = mcu_ports.resolve_dma(d)
                self.assertEqual(d["ports"]["adc_stream"], 1)
            src = gen.files(d)["src/main.c"]
            self.assertIn("I2C_DUTYCYCLE_16_9", src)
            self.assertIn("I2C_ADDRESSINGMODE_10BIT", src)
            self.assertIn("I2C1_EV_IRQHandler", src)
            self.assertIn("SPI1_IRQHandler", src)
            self.assertEqual(src.count("void USART1_IRQHandler"), 1)
            self.assertEqual(len(mcu_ports.dma_routes(d)), 7)
            if key.startswith("blue"):
                self.assertIn("REMAP_USART1_ENABLE", src)
                self.assertIn("REMAP_I2C1_ENABLE", src)
                d["buses"]["UART"]["pins"][1] = "PA10"
                with self.assertRaisesRegex(ValueError, "complete default"):
                    gen.files(d)
            else:
                d["ports"]["spi_tx"] = 0
                with self.assertRaisesRegex(ValueError, "requires TX"):
                    gen.files(d)
        d = dict(m.new("blackpill_f401cc"), framework="Arduino")
        d = m.assign(d, ["SPI"])
        d["buses"]["SPI"]["pins"][0] = "PB5"
        with self.assertRaisesRegex(ValueError, "Invalid SPI"):
            gen.files(d)

    def test_pico_flow_routes(self):
        for key in ("pico", "pico2"):
            d = m.assign(m.new(key), ["UART", "UART1"])
            d["buses"]["UART1"].update(RTS="GP27", CTS="GP26")
            src = gen.files(d)["src/main.c"]
            self.assertIn("uart_set_hw_flow(uart1,true,true)", src)
            d["buses"]["UART1"]["CTS"] = "GP14"
            with self.assertRaisesRegex(ValueError, "valid RTS"):
                gen.files(d)

    def test_shared_dma_channels(self):
        import mcu_ports

        for k in ("pico", "pico2"):
            d = m.assign(m.new(k), ["SPI", "SPI1", "UART", "UART1"])
            d["ports"] = {k: 1 for k in mcu_ports.PICO_TRANSFERS}
            d["ports"]["adc_channel"] = 1
            d["adc_dma"] = True
            d["pins"]["GP28"] = m.pin_config("ADC")
            d["system"].update(adc_hz=10000, adc_count=128)
            with self.assertRaisesRegex(ValueError, "DMA channel 0 conflict"):
                gen.files(d)
            d["ports"] = mcu_ports.pico_assign(d)
            self.assertEqual(len(set(d["ports"].values())), 9)
            d["buses"]["SPI1"]["width"] = 16
            src = gen.files(d)["src/main.c"]
            self.assertIn("bf_spi1_start(const uint16_t", src)
            self.assertIn("bf_uart1_rx_start", src)
            self.assertIn("dma_start_channel_mask", src)
            del d["ports"]["spi0_tx"]
            with self.assertRaisesRegex(ValueError, "both TX and RX"):
                gen.files(d)

    def test_new_route_options(self):
        for key in ("nucleo_h743zi", "nucleo_f767zi"):
            d = m.new(key)
            d["pins"]["D14"] = m.pin_config("Input")
            d = m.assign(d, ["I2C"])
            self.assertEqual(d["buses"]["I2C"]["pins"], ["D2", "D4"])
            self.assertIn("Wire.setSCL(4)", gen.files(d)["src/main.cpp"])
            d["buses"]["I2C"]["pins"][1] = "D15"
            with self.assertRaisesRegex(ValueError, "I2C4"):
                gen.files(d)
        d = m.assign(m.new("adafruit_feather_nrf52840"), ["SPI"])
        d["buses"]["SPI"]["pins"] = ["D11", "D12", "D6"]
        d["ports"] = {"spim": 1}
        self.assertIn("SPI.setPins(12, 6, 11)", gen.files(d)["src/main.cpp"])
        self.assertIn("SPI_32MHZ_INTERFACE=1", gen.files(d)["platformio.ini"])
        d = m.assign(dict(m.new("esp32dev"), framework="ESP-IDF"), ["SPI"])
        d["ports"] = {"spi_channel": 2}
        with self.assertRaisesRegex(ValueError, "Enable SPI DMA"):
            gen.files(d)
        d["buses"]["SPI"]["dma"] = True
        self.assertIn("SPI_DMA_CH2", gen.files(d)["src/main.c"])

    def test_pico_pads(self):
        for key, number in (("pico", 40), ("pico2", 42)):
            self.assertEqual(m.BOARDS[key].pads.split()[number - 1], "GP28")

    def test_export_matrix(self):
        self.assertEqual(len(m.BOARDS), 30)
        for key, b in m.BOARDS.items():
            for fw in b.frameworks:
                with self.subTest(board=key, framework=fw):
                    d = dict(m.new(key), framework=fw)
                    buses = m.bus_names(d)
                    if key == "esp32-c3-devkitm-1" and fw == "ESP-IDF":
                        with self.assertRaises(ValueError):
                            m.assign(d, buses)
                        buses.remove("UART1")
                    d = m.assign(d, buses)
                    files = gen.files(d)
                    self.assertEqual(m.decode(files["config.json"]), m.decode(json.dumps(d)))
                    if fw == "Pico SDK":
                        self.assertNotIn("platformio.ini", files)
                        self.assertIn("set(PICO_BOARD " + key + " ", files["CMakeLists.txt"])
                        self.assertIn("spi_init", files["src/main.c"])
                    else:
                        self.assertIn(key, files["platformio.ini"])

    def test_ota_geometry_and_psram(self):
        for key, mb in (("esp32dev", 4), ("esp32-s3-devkitc-1-n8r8", 8)):
            d = dict(m.new(key), framework="ESP-IDF", system={"ota": 1})
            files = gen.files(d)
            csv = files["partitions.csv"].splitlines()
            first, last = ([int(n, 0) for n in row.split(",")[3:]] for row in csv[-2:])
            self.assertEqual(first[1], last[1])
            self.assertEqual(sum(first), last[0])
            self.assertLessEqual(sum(last), mb << 20)
            self.assertEqual(last[0] % 65536, 0)
            self.assertIn("CONFIG_PARTITION_TABLE_CUSTOM=y", files["sdkconfig.defaults"])
            self.assertEqual("CONFIG_SPIRAM_MODE_OCT=y" in files["sdkconfig.defaults"], mb == 8)
        for n in (35, 36, 37):
            d["pins"] = {"IO" + str(n): m.pin_config("Output")}
            with self.assertRaises(ValueError):
                gen.files(d)
        self.assertNotIn(
            "CONFIG_SPIRAM",
            gen.files(dict(m.new("esp32-s3-devkitc-1"), framework="ESP-IDF"))["sdkconfig.defaults"],
        )

    def test_s3_arduino_profiles(self):
        for suffix, mb, bus, layout in (
            ("n8r8", 8, "qio_opi", "default_8MB"),
            ("n16", 16, "qio_qspi", "default_16MB"),
            ("n16r2", 16, "qio_qspi", "default_16MB"),
            ("n16r8", 16, "qio_opi", "default_16MB"),
            ("n32r8v", 32, "opi_opi", "large_littlefs_32MB"),
        ):
            key = "esp32-s3-devkitc-1-" + suffix
            self.assertEqual(m.new(key)["framework"], "ESP-IDF")
            d = dict(m.new(key), framework="Arduino", diagnostic=True)
            files = gen.files(d)
            ini = files["platformio.ini"]
            self.assertIn(f"board_upload.flash_size = {mb}MB", ini)
            self.assertIn("board_build.arduino.memory_type = " + bus, ini)
            self.assertIn(layout + ".csv", ini)
            self.assertEqual("-DBOARD_HAS_PSRAM" in ini, suffix != "n16")
            self.assertIn("esp_spiram_get_size()", files["src/main.cpp"])
            d["system"] = {"ota": 1}
            ini = gen.files(d)["platformio.ini"]
            self.assertEqual(ini.count("board_build.partitions"), 1)
            self.assertIn("partitions.csv", ini)

    def test_all_live_memory_commands(self):
        for key, board in m.BOARDS.items():
            for fw in board.frameworks:
                if fw not in ("ESP-IDF", "Arduino", "Pico SDK"):
                    continue
                with self.subTest(key=key, framework=fw):
                    d = dict(m.new(key), framework=fw, diagnostic=True)
                    source = "\n".join(gen.files(d).values())
                    self.assertIn("BF1 CAPS MEMORY", source)
                    self.assertIn('"MEMORY"', source)
                    d["diagnostic"] = False
                    self.assertNotIn("BF1 CAPS MEMORY", "\n".join(gen.files(d).values()))

    def test_s3_memory_variants(self):
        for suffix, mb, ram in (
            ("n16", 16, None),
            ("n16r2", 16, "QUAD"),
            ("n16r8", 16, "OCT"),
            ("n32r8v", 32, "OCT"),
        ):
            key = "esp32-s3-devkitc-1-" + suffix
            board = m.BOARDS[key]
            d = dict(m.new(key), diagnostic=True, pins={"IO4": m.pin_config("ADC")})
            with self.subTest(suffix=suffix):
                files = gen.files(d)
                self.assertIn("ADC_CHANNEL_3", files["src/main.c"])
                self.assertIn("BF1 READY " + gen.token(d), files["src/main.c"])
                cfg = files["sdkconfig.defaults"]
                self.assertIn(f"CONFIG_ESPTOOLPY_FLASHSIZE_{mb}MB=y", cfg)
                self.assertEqual("CONFIG_ESPTOOLPY_OCT_FLASH=y" in cfg, mb == 32)
                self.assertEqual("CONFIG_SPIRAM=y" in cfg, bool(ram))
                if ram:
                    self.assertIn("CONFIG_SPIRAM_MODE_" + ram + "=y", cfg)
                self.assertEqual(bool(board.modes("IO35", "ESP-IDF")), ram != "OCT")
                self.assertEqual(bool(board.modes("IO47", "ESP-IDF")), mb != 32)
                d["system"] = {"ota": 1}
                slots = gen.files(d)["partitions.csv"].splitlines()[-2:]
                a, b = [[int(x, 0) for x in line.split(",")[3:]] for line in slots]
                self.assertEqual(sum(a), b[0])
                self.assertEqual(a[1], b[1])
                self.assertEqual(sum(b), (mb << 20) - 65536)

    def test_idf_power_and_buses(self):
        d = m.assign(dict(m.new("esp32dev"), framework="ESP-IDF"), ["I2S", "SPI", "I2C"])
        d["buses"]["SPI"]["cs"] = ["IO16", "IO17"]
        d["buses"]["I2C"].update(address_bits=10, pullups=True)
        d["system"]["watchdog"] = 1
        src = gen.files(d)["src/main.c"]
        for phrase in (
            "i2s_channel_read",
            "bf_spi1",
            "I2C_ADDR_BIT_LEN_10",
            "enable_internal_pullup",
            "esp_task_wdt_reset",
        ):
            self.assertIn(phrase, src)
        for cs in (["IO16", "IO16"], ["IO34"], ["IO27"], ["IO23"]):
            d["buses"]["SPI"]["cs"] = cs
            with self.assertRaises(ValueError):
                gen.files(d)
        del d["buses"]["SPI"]
        d["system"] = dict(sleep=2, wake_ms=1000)
        with self.assertRaises(ValueError):
            gen.files(d)
        del d["buses"]["I2S"]
        self.assertIn("esp_deep_sleep_start", gen.files(d)["src/main.c"])
        d["system"]["watchdog"] = 1
        with self.assertRaises(ValueError):
            gen.files(d)
        with TemporaryDirectory() as folder:
            d["system"] = {}
            gen.export(d, folder)
            d["system"]["ota"] = 1
            with self.assertRaisesRegex(ValueError, "new export folder"):
                gen.export(d, folder)

    def test_pico_dma_and_usb(self):
        for key in ("pico", "pico2"):
            d = m.new(key)
            d.update(diagnostic=True, adc_dma=True, system=dict(adc_hz=20000, adc_count=256))
            d["pins"] = {
                "GP28": m.pin_config("ADC"),
                "GP0": m.pin_config("Input", locked=True),
                "GP21": m.pin_config("PWM"),
            }
            d = m.assign(d, m.bus_names(d))
            self.assertNotIn("GP0", m.signals(d))
            self.assertEqual(len(m.signals(d)), 14)
            files = gen.files(d)
            for phrase in (
                "BF1 READY " + gen.token(d),
                "spi_init(spi1",
                "uart_init(uart1",
                "i2c_init(i2c1",
                "dma_channel_configure",
                "bf_samples[BF_ADC_COUNT-1]",
            ):
                self.assertIn(phrase, files["src/main.c"])
            self.assertIn("pico_enable_stdio_usb(bench 1)", files["CMakeLists.txt"])
            d["pins"]["GP28"]["samples"] = 4
            with self.assertRaises(ValueError):
                gen.files(d)
            d["pins"]["GP28"]["samples"] = 1
            d["system"]["adc_hz"] = 1000
            with self.assertRaises(ValueError):
                gen.files(d)

    def test_pico_signals_and_system(self):
        import mcu_pico

        d = m.assign(m.new("pico2"), ["SPI", "UART", "I2C"])
        d["buses"]["UART"].update(format="7E2", RTS="GP3", CTS="GP2")
        d["buses"]["I2C"]["pullups"] = True
        d["buses"]["SPI"]["width"] = 16
        d["system"].update(pwm_hz=1000, pwm_bits=12, watchdog=1000)
        d["pins"]["GP7"] = m.pin_config("PWM", duty=255)
        d["pins"]["GP6"] = m.pin_config("Input", irq="RISING", debounce=20)
        src = gen.files(d)["src/main.c"]
        for phrase in (
            "uart_set_hw_flow",
            "UART_PARITY_EVEN",
            "gpio_pull_up(4)",
            "spi0,16",
            "watchdog_update",
            "GPIO_IRQ_EDGE_RISE",
            "4096",
        ):
            self.assertIn(phrase, src)
        self.assertAlmostEqual(mcu_pico.pwm(150, 1000, 12)[1], 1000, delta=1)
        d["system"]["sleep"] = 1
        with self.assertRaises(ValueError):
            gen.files(d)
        d["system"]["watchdog"] = 0
        self.assertIn("__wfi()", gen.files(d)["src/main.c"])
        d["pins"]["GP2"] = m.pin_config()
        with self.assertRaises(ValueError):
            gen.files(d)
        with self.assertRaises(ValueError):
            mcu_pico.pwm(125, 1, 8)

    def test_kit_paths_and_overrides(self):
        import mcu_pico

        with TemporaryDirectory() as tmp, patch.object(mcu_pico, "KIT", Path(tmp)):
            kit = Path(tmp)
            for f in (
                ".bench-pico",
                "sdk/external/pico_sdk_import.cmake",
                "picotool/picotoolConfig.cmake",
                "cmake/bin/cmake.exe",
                "ninja/ninja.exe",
                "arm/bin/arm-none-eabi-gcc.exe",
                "python/python.exe",
            ):
                path = kit / f
                path.parent.mkdir(parents=True, exist_ok=True)
                path.touch()
            sdk, tool = mcu_pico.locations()
            self.assertEqual(mcu_pico.locations("custom", "tool"), ("custom", "tool"))
            self.assertTrue(mcu_pico.environment(sdk)["PATH"].startswith(str(kit)))
            cmds, image = mcu_pico.commands(tmp, "pico", sdk, tool)
            self.assertIn("-DFETCHCONTENT_FULLY_DISCONNECTED=ON", cmds[0])
            self.assertEqual(image, kit / "build-pico-kit/bench.uf2")

    def test_pico_build_tools(self):
        import mcu_pico

        kit_patch = patch.object(mcu_pico, "bundled", return_value=False)
        kit_patch.start()
        self.addCleanup(kit_patch.stop)
        self.assertEqual(m.BOARDS["pico2"].position("GP16"), "21")
        self.assertEqual(m.BOARDS["pico"].position("GP0"), "1")
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            (folder / "external").mkdir()
            (folder / "external/pico_sdk_import.cmake").touch()
            with patch.object(mcu_pico.shutil, "which", return_value=None):
                with self.assertRaisesRegex(ValueError, "ninja"):
                    mcu_pico.commands(folder, "pico", tmp, "")
            with patch.object(mcu_pico.shutil, "which", side_effect=lambda name: "bin/" + name):
                cmds, image = mcu_pico.commands(folder, "pico2", tmp, "")
                self.assertEqual(cmds[0][0], "bin/cmake")
                self.assertEqual(image, folder / "build-pico2/bench.uf2")

    def test_uf2_family_and_geometry(self):
        import mcu_pico, struct

        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            for key, ident, family in [
                ("pico", "RPI-RP2", 0xE48BFF56),
                ("pico2", "RP2350", 0xE48BFF59),
            ]:
                other = "pico" if key == "pico2" else "pico2"
                info = root / "INFO_UF2.TXT"
                info.write_text("Board-ID: " + ident + "\n")
                self.assertTrue(mcu_pico.target(root, key))
                self.assertFalse(mcu_pico.target(root, other))
                info.write_text("Board-ID: " + ident + "-other")
                self.assertFalse(mcu_pico.target(root, key))
                data = struct.pack(
                    "<8I476xI",
                    0x0A324655,
                    0x9E5D5157,
                    0x2000,
                    0x10000000,
                    256,
                    0,
                    1,
                    family,
                    0x0AB16F30,
                )
                mcu_pico.verify(data, key)
                with self.assertRaises(ValueError):
                    mcu_pico.verify(data, other)
                for invalid in (data[:-1], data * 2, data[:12] + bytes(4) + data[16:]):
                    with self.assertRaises(ValueError):
                        mcu_pico.verify(invalid, key)

    def test_advanced_clock_and_timer(self):
        import mcu_advanced

        d = dict(m.new("blackpill_f401cc"), framework="STM32Cube", clock=60)
        c = d["advanced"]
        c.update(source="HSI", n=240, watchdog=1000, sleep=True, rate=20000)
        self.assertEqual(mcu_advanced.pwm(d)[3], 30)
        src = gen.files(d)["src/main.c"]
        for phrase in ("HAL_TIMEx_PWMN_Start", "HAL_IWDG_Refresh", "HAL_PWR_EnterSLEEPMode"):
            self.assertIn(phrase, src)
        for opt, value in (("m", 0), ("n", 400), ("q", 2), ("dead_ns", 100000)):
            with self.assertRaises(ValueError):
                gen.files(dict(d, advanced={**c, opt: value}))
        d["pins"]["PB13"] = m.pin_config("Output")
        with self.assertRaises(ValueError):
            gen.files(d)

    def test_analog_and_upgrade(self):
        d = dict(m.new("esp32dev"), framework="ESP-IDF")
        d["pins"] = {
            "IO25": m.pin_config("DAC", wave_hz=500),
            "IO32": m.pin_config("ADC", calibrated=True),
        }
        src = gen.files(d)["src/main.c"]
        self.assertIn("dac_cosine", src)
        self.assertIn("adc_cali_raw_to_voltage", src)
        d["pins"]["IO26"] = m.pin_config("DAC", wave_hz=501)
        with self.assertRaises(ValueError):
            gen.files(d)
        old = m.new()
        del old["advanced"]
        old["pins"] = {"D2": {"mode": "Input"}}
        new = m.decode(json.dumps(old))
        self.assertFalse(new["pins"]["D2"]["calibrated"])
        self.assertEqual(new["advanced"]["rate"], 0)


class Profiles(unittest.TestCase):
    def test_packages_and_routes(self):
        sizes = {
            "due": 144,
            "adafruit_feather_nrf52840": 73,
            "esp32-c3-devkitm-1": 48,
            "uno_pic32": 64,
            "esp32-s2-saola-1": 42,
            "esp32-c6-devkitc-1": 28,
            "nucleo_f072rb": 64,
            "nucleo_g071rb": 64,
            "nucleo_l476rg": 64,
            "nucleo_h743zi": 144,
            "nucleo_f767zi": 144,
            "nodemcuv2": 32,
            "leonardo": 44,
            "micro": 44,
            "pro16MHzatmega328": 32,
            "uno_r4_minima": 64,
            "pico": 56,
            "pico2": 60,
            "uno": 28,
            "nanoatmega328": 32,
            "megaatmega2560": 100,
            "bluepill_f103c8": 48,
            "blackpill_f401cc": 48,
            "esp32dev": 38,
            "esp32-s3-devkitc-1": 40,
            "esp32-s3-devkitc-1-n8r8": 40,
            **{"esp32-s3-devkitc-1-" + v: 40 for v in ("n16", "n16r2", "n16r8", "n32r8v")},
        }
        for key, b in m.BOARDS.items():
            with self.subTest(board=key):
                pads = list(layout(b, True))
                if not b.pads:
                    self.assertFalse(pads)
                    self.assertNotIn(key, sizes)
                    points = list(layout(b, False))
                    self.assertEqual(len(points), len({(x, y) for x, y, *_ in points}))
                else:
                    self.assertEqual(len(pads), sizes[key])
                self.assertEqual(len({(x, y) for x, y, *_ in pads}), len(pads))
                if b.pads:
                    self.assertFalse(set(b.pins) - set(b.pads.split()))
                self.assertFalse([p for p in b.pins if not b.position(p)])
                d = m.assign(m.new(key), list(b.routes))
                self.assertFalse([e for e in m.validate(d) if e[0] == "Error"])
                files = gen.files(d)
                if d["framework"] == "Arduino" and "SPI" in b.routes:
                    self.assertIn("SPI.begin", files["src/main.cpp"])

    def test_pin_restrictions(self):
        for key, p, mode in [
            ("uno", "D4", "PWM"),
            ("nanoatmega328", "A6", "Input"),
            ("esp32dev", "IO35", "Output"),
            ("esp32dev", "IO6", "Input"),
            ("esp32-s3-devkitc-1", "IO19", "PWM"),
            ("bluepill_f103c8", "PC15", "Output"),
        ]:
            d = m.new(key)
            d["pins"][p] = m.pin_config(mode)
            with self.assertRaises(ValueError):
                gen.files(d)

    def test_auto_assign(self):
        d = m.new()
        d["pins"]["A4"] = m.pin_config(locked=True)
        with self.assertRaises(ValueError):
            m.assign(d, ["SPI", "I2C"])
        self.assertFalse(d["buses"])
        d = m.new("esp32dev")
        d["pins"]["IO21"] = m.pin_config(locked=True)
        out = m.assign(d, ["I2C", "SPI"])
        self.assertNotIn("IO21", m.signals(out))
        self.assertEqual(len(m.signals(out)), 5)
        out["buses"]["I2C"]["pins"][0] = "IO21"
        with self.assertRaisesRegex(ValueError, "conflicts"):
            gen.files(out)

    def test_timers_and_exti(self):
        d = m.new()
        d["system"] = {"timer_hz": 1000}
        self.assertEqual(m.timer(d)[2], 15999)
        self.assertIn("TIMER1_COMPA", gen.files(d)["src/main.cpp"])
        d["pins"]["D9"] = m.pin_config("PWM")
        with self.assertRaisesRegex(ValueError, "Timer1"):
            gen.files(d)
        d = m.new("bluepill_f103c8")
        d["pins"] = {p: m.pin_config(irq="RISING") for p in ("PA0", "PB0")}
        with self.assertRaisesRegex(ValueError, "EXTI"):
            gen.files(d)

    def test_templates(self):
        d = m.assign(m.new(), ["I2C", "SPI"])
        d["pins"] = {"D10": m.pin_config("Output", initial="HIGH"), "D8": m.pin_config("Output")}
        d["components"] = [
            dict(
                type="SPI TFT display",
                pin="D10",
                value="",
                options=dict(width="320", height="240", DC="D8"),
            ),
            dict(type="I2C LCD", pin="I2C", value="0x27"),
        ]
        self.assertIn("bf_dc_0 = 8", gen.files(d)["src/main.cpp"])
        d["components"].append(dict(type="I2C LCD", pin="I2C", value="39"))
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            gen.files(d)

    def test_native_generators(self):
        for key, b in m.BOARDS.items():
            for fw in b.frameworks:
                d = dict(m.new(key), framework=fw)
                pin = next(p for p in b.pins if "Output" in b.modes(p, fw))
                d["pins"][pin] = m.pin_config("Output", label="led")
                if fw == "ESP-IDF":
                    d = m.assign(d, ["SPI"])
                    d["buses"]["SPI"]["dma"] = True
                out = gen.files(d)
                if fw == "Pico SDK":
                    self.assertIn("set(PICO_BOARD " + key + " ", out["CMakeLists.txt"])
                    self.assertIn("gpio_init(BF_LED)", out["src/main.c"])
                    continue
                self.assertIn(
                    "board = "
                    + (key.split("-1-n")[0] + "-1" if key.startswith("esp32-s3-devkitc-1-n") else key)
                    + "\n",
                    out["platformio.ini"],
                )
                if fw == "STM32Cube":
                    self.assertIn("HAL_RCC_OscConfig", out["src/main.c"])
                elif fw == "AVR C":
                    self.assertIn("BF_LED_MASK", out["src/main.c"])
                elif fw == "ESP-IDF":
                    self.assertIn("SPI_DMA_CH_AUTO", out["src/main.c"])
                else:
                    self.assertIn("pinMode(BF_LED", out["src/main.cpp"])

    def test_invalid_data(self):
        for change in [
            dict(schema=99),
            dict(board="missing"),
            dict(system={"timer_hz": True}),
            dict(pins={"D4": {"label": 42}}),
            dict(clock=999),
            dict(name="../BAD"),
            dict(pins={"D2": m.pin_config(label="PIN_D3"), "D3": m.pin_config()}),
            dict(pins={"D2": m.pin_config(label="A;bad")}),
        ]:
            with self.assertRaises(ValueError):
                gen.files(dict(m.new(), **change))
        d = m.assign(m.new(), ["UART"])
        d["buses"]["UART"]["format"] = "8E2"
        self.assertIn("SERIAL_8E2", gen.files(d)["src/main.cpp"])
        d["buses"]["UART"]["format"] = "8N1);"
        with self.assertRaises(ValueError):
            gen.files(d)

    def test_export_and_persistence(self):
        with TemporaryDirectory() as temp:
            d = m.new()
            d["pins"]["D2"] = m.pin_config("Output")
            path = Path(temp) / "project.json"
            m.save(path, d)
            self.assertEqual(m.decode(path.read_text()), d)
            with self.assertRaises(ValueError):
                gen.export(d, temp)
            folder = gen.export(d, Path(temp) / "demo")
            self.assertEqual(platformio_environment(921600, base={}, project=folder), {})
            user = folder / "src/user.h"
            user.write_text("// custom")
            gen.export(d, folder)
            self.assertEqual(user.read_text(), "// custom")
            (folder / "src/main.cpp").write_text("// edited")
            with self.assertRaises(ValueError):
                gen.export(d, folder)

    def test_connection_columns(self):
        d = m.assign(dict(m.new("uno"), pins={"D2": m.pin_config("Output")}), ["I2C"])
        header, *rows = mcu_reports.rows(d)
        self.assertEqual(len(header), 9)
        output = next(dict(zip(header, r)) for r in rows if r[1] == "D2")
        self.assertEqual((output["Function"], output["Mode"]), ("GPIO", "Output"))
        self.assertTrue(any(r[4] == "Peripheral" and r[7] == "I2C" for r in rows))

    def test_reports(self):
        with TemporaryDirectory() as tmp:
            for ext in ["json", "md", "csv"] + (["pdf"] if find_spec("reportlab") else []):
                path = Path(tmp) / ("test." + ext)
                mcu_reports.write(m.new(), path)
                self.assertGreater(path.stat().st_size, 200)
            self.assertIn("connections", json.loads((Path(tmp) / "test.json").read_text()))


class Advanced(unittest.TestCase):
    def test_old_project_defaults(self):
        d = m.decode(
            '{"board":"uno","framework":"Arduino","name":"Legacy","pins":{"D2":{"mode":"Output"}},"schema":1}'
        )
        self.assertFalse(d["adc_dma"])
        self.assertEqual(d["adc_bits"], 10)
        self.assertIn("pinMode(BF_PIN_D2", gen.files(d)["src/main.cpp"])

    def test_clock_limits(self):
        import mcu_clocks

        d = dict(m.new("bluepill_f103c8"), framework="STM32Cube")
        self.assertIn("ADC1 12 MHz", mcu_clocks.tree(m.BOARDS[d["board"]], d))
        for divs in ({"AHB": 3}, {"ADC": 2}, {"APB1": 1}):
            with self.assertRaises(ValueError):
                gen.files(dict(d, dividers=divs))
        d.update(clock=48, dividers=dict(AHB=2, APB1=1, APB2=1, ADC=2))
        source = gen.files(d)["src/main.c"]
        self.assertIn("RCC_PLL_MUL6", source)
        self.assertIn("RCC_SYSCLK_DIV2", source)

    def test_adc_and_uart_dma(self):
        for board, adc, uart in [
            ("bluepill_f103c8", "DMA1_Channel1", "DMA1_Channel5"),
            ("blackpill_f401cc", "DMA2_Stream0", "DMA2_Stream2"),
        ]:
            d = m.assign(dict(m.new(board), framework="STM32Cube"), ["UART", "SPI", "I2C"])
            d["buses"]["UART"]["dma"] = True
            d["pins"] = {"PA2": m.pin_config("ADC"), "PB0": m.pin_config("ADC")}
            with self.assertRaisesRegex(ValueError, "multi-channel"):
                gen.files(d)
            d.update(adc_dma=True, ll_gpio=True)
            source = gen.files(d)["src/main.c"]
            for term in (
                adc,
                uart,
                "HAL_ADC_Start_DMA",
                "HAL_UART_Receive_DMA",
                "LL_GPIO_SetPinMode",
                "ADC_CHANNEL_8",
            ):
                self.assertIn(term, source)

    def test_timer_modes_and_conflicts(self):
        import mcu_tim

        d = dict(m.new("blackpill_f401cc"), framework="STM32Cube")
        for mode in mcu_tim.MODES[1:]:
            d["tim2"].update(mode=mode)
            source = gen.files(d)["src/main.c"]
            self.assertIn("HAL_TIM", source)
            if mode != "Encoder":
                self.assertAlmostEqual(mcu_tim.settings(d)[2], 1000, delta=1)
        self.assertIn("PA0", m.signals(d))
        d["pins"]["PA0"] = m.pin_config()
        with self.assertRaisesRegex(ValueError, "TIM2 conflicts"):
            gen.files(d)

    def test_avr_c(self):
        from mcu_avr import port_bit

        self.assertEqual(port_bit("D13", False), ("B", 5))
        self.assertEqual(port_bit("D53", True), ("B", 0))
        self.assertEqual(port_bit("A15", True), ("K", 7))
        d = dict(m.new("megaatmega2560"), framework="AVR C", pins={"A15": m.pin_config("ADC")})
        out = gen.files(m.assign(d, ["UART2"]))
        self.assertNotIn("framework =", out["platformio.ini"])
        self.assertIn("_BV(MUX5)", out["src/main.c"])
        self.assertIn("UBRR2", out["src/main.c"])
        with self.assertRaises(ValueError):
            m.assign(d, ["SPI"])

    def test_hardware_flow(self):
        d = m.assign(dict(m.new("esp32dev"), framework="ESP-IDF"), ["UART2"])
        uart = d["buses"]["UART2"]
        uart.update(RTS="IO25", CTS="IO35", rx=1024, tx=256)
        src = gen.files(d)["src/main.c"]
        self.assertIn("UART_HW_FLOWCTRL_CTS_RTS", src)
        self.assertIn("UART_NUM_2,1024,256", src)
        for k, v in [("RTS", "IO35"), ("CTS", "IO17"), ("rx", 128), ("tx", "256")]:
            with self.assertRaises(ValueError):
                gen.files(dict(d, buses={"UART2": {**uart, k: v}}))

    def test_esp_analog_interrupt_and_can(self):
        d = m.assign(dict(m.new("esp32dev"), framework="ESP-IDF"), ["TWAI"])
        d["pins"].update(
            IO32=m.pin_config("ADC", samples=8),
            IO4=m.pin_config("Input", irq="LOW"),
            IO14=m.pin_config("PWM", invert=True),
        )
        src = gen.files(d)["src/main.c"]
        for s in (
            "adc_oneshot_read",
            "gpio_intr_disable",
            "TWAI_MODE_LISTEN_ONLY",
            "ledc_channel_config",
        ):
            self.assertIn(s, src)
        d["buses"]["TWAI"]["rate"] = 300
        with self.assertRaises(ValueError):
            gen.files(d)

    def test_driver_opt_in_and_conflicts(self):
        d = m.assign(m.new(), ["I2C"])
        part = dict(
            type="OLED display",
            pin="I2C",
            value="0x3c",
            options=dict(width="128", height="64", controller="SSD1306"),
        )
        d["components"].append(part)
        self.assertNotIn("lib_deps", gen.files(d)["platformio.ini"])
        part["driver"] = True
        self.assertIn("Adafruit SSD1306", gen.files(d)["platformio.ini"])
        part["options"]["controller"] = "Unknown"
        with self.assertRaises(ValueError):
            gen.files(d)
        d["pins"]["D4"] = m.pin_config("Output")
        d["components"] = [dict(type="Servo motor", pin="D4", value="", driver=True)]
        d["system"]["timer_hz"] = 10
        with self.assertRaisesRegex(ValueError, "Servo"):
            gen.files(d)

    def test_idf_live_profiles(self):
        for key, board in m.BOARDS.items():
            if "ESP-IDF" not in board.frameworks:
                continue
            with self.subTest(key=key):
                d = dict(m.new(key), framework="ESP-IDF")
                self.assertNotIn("BF1 HELLO", gen.files(d)["src/main.c"])
                d["diagnostic"] = True
                source = gen.files(d)["src/main.c"]
                self.assertIn("BF1 READY " + gen.token(d), source)
                self.assertIn("uart_driver_install(UART_NUM_0", source)
                self.assertNotIn("gpio_set_level", source)
                d["system"] = {"sleep": 1, "wake_ms": 1000}
                self.assertTrue(any("Disable sleep" in msg for _, _, msg in m.validate(d)))

    def test_idf_live_commands(self):
        d = m.assign(
            dict(
                m.new("esp32-s2-saola-1"),
                diagnostic=True,
                pins={
                    "IO4": m.pin_config("ADC"),
                    "IO5": m.pin_config("Input"),
                    "IO6": m.pin_config("Output"),
                    "IO7": m.pin_config("PWM"),
                },
            ),
            ["I2C", "UART1"],
        )
        source = gen.files(d)["src/main.c"]
        for text in (
            "bf_poll();",
            "GPIO_MODE_INPUT_OUTPUT",
            "READ IO4",
            "READ IO5",
            "TOGGLE IO6",
            "PWM IO7 ",
            "ledc_set_freq",
            "i2c_master_probe",
            "TEST UART1",
        ):
            self.assertIn(text, source)
        for text in ("HIGH IO5", "TOGGLE IO4", "PWM IO6 ", "TEST UART0"):
            self.assertNotIn(text, source)

    def test_diagnostic_commands(self):
        d = m.assign(dict(m.new("megaatmega2560"), diagnostic=True), ["UART1", "I2C"])
        d["buses"]["I2C"]["target"] = 34
        source = gen.files(d)["src/main.cpp"]
        self.assertIn("Wire.onReceive", source)
        self.assertIn("TEST UART1", source)
        self.assertNotIn('cmd=="SCAN"', source)


class Editor(unittest.TestCase):
    def setUp(self):
        self.root, self.app = make_app()
        self.addCleanup(close_window, self.root)
        self.ui = Configurator(self.app)
        self.ui.win.withdraw()

    def test_peripheral_dialog(self):
        from tkinter import ttk

        def children(widget):
            for child in widget.winfo_children():
                yield child
                yield from children(child)

        ui = self.ui
        for board, fw, settings in (
            ("pico", "Pico SDK", {"rtc": 1}),
            ("uno_r4_minima", "Arduino", {"rtc": 1, "dac_dtc": 1, "can": 1}),
            ("nucleo_l476rg", "Arduino", {"timer6": 1}),
            ("esp32dev", "ESP-IDF", {"ethernet": 1, "sdio": 1}),
            ("esp32-s3-devkitc-1", "ESP-IDF", {"usb": 1}),
        ):
            ui.load(dict(m.new(board), framework=fw), None)
            ui.ports_dialog()
            dialog = ui.win.grab_current()
            for widget in children(dialog):
                if (
                    isinstance(widget, ttk.Combobox)
                    and widget.get() == "Off"
                    and len(widget.cget("values")) < 13
                ):
                    widget.current(1)
            next(
                w for w in children(dialog) if isinstance(w, ttk.Button) and w.cget("text") == "Apply"
            ).invoke()
            self.assertEqual(ui.data["ports"], settings)
            self.assertIn("src/main.cpp" if fw == "Arduino" else "src/main.c", gen.files(ui.data))
            ui.history(False)
            self.assertNotIn("ports", ui.data)
            ui.history(True)
            self.assertEqual(ui.data["ports"], settings)

    def test_boards_history_build(self):
        ui = self.ui
        for key, b in m.BOARDS.items():
            ui.load(m.new(key), None)
            ui.select(b.pins[0])
            bus = next(iter(b.routes))
            ui.commit(m.assign(ui.data, [bus]))
            ui.history(False)
            self.assertFalse(ui.data["buses"])
            ui.history(True)
            self.assertIn(bus, ui.data["buses"])
        ui.load(m.new("blackpill_f401cc"), None)
        with TemporaryDirectory() as tmp, patch(
            "bench_mcu.filedialog.askdirectory", return_value=tmp
        ), patch.object(self.app, "_start_platformio") as start:
            ui.build(False)
            start.assert_called_once_with(upload=False, build=True)
            self.assertEqual(self.app.environment.get(), "blackpill_f401cc")

    def test_diagnostic_gate(self):
        ui = self.ui
        d = dict(m.new(), diagnostic=True, pins={"D2": m.pin_config("Output")})
        ui.load(d, None)
        monitor = self.app.session.monitor
        self.app.session.owner = "monitor"
        monitor.settings = ("COM1", 115200, "LF")
        ui.handshake()
        ui.hello(ui.attempt, monitor.thread, 4)
        self.assertIsNone(ui.pending_device)
        monitor.active = True
        monitor.connection_id += 1
        ui.hello(ui.attempt, monitor.thread, 3)
        self.assertEqual(monitor.outgoing.get_nowait(), b"BF1 HELLO\n")
        ui.feed("BF1 READY wrong\n")
        ui.send("HIGH")
        self.assertTrue(monitor.outgoing.empty())
        ui.feed("BF1 RE")
        ui.feed("ADY " + gen.token(d) + "\r\n")
        ui.send("HIGH")
        self.assertIn(b"HIGH D2", monitor.outgoing.get_nowait())
        monitor.connection_id += 1
        ui.send("LOW")
        self.assertTrue(monitor.outgoing.empty())
        self.assertIsNone(ui.connected)

    def test_usage_and_live_memory(self):
        ui = self.ui
        ui.log("Processing test\nRAM: [ ] 50% (used 512 bytes ")
        ui.log("from 1024 bytes)\nFlash: [ ] 25% (used 256 bytes from 1024 bytes)\n")
        self.assertEqual(float(ui.usage["RAM"][1]["value"]), 50)
        self.assertEqual(float(ui.usage["Flash"][1]["value"]), 25)
        d = dict(m.new("esp32-s3-devkitc-1-n16r8"), framework="Arduino", diagnostic=True)
        ui.load(d, None)
        self.assertEqual(float(ui.usage["RAM"][1]["value"]), 0)
        monitor = self.app.session.monitor
        self.app.session.owner = "monitor"
        monitor.settings = ("COM1", 115200, "LF")
        monitor.active = True
        ui.handshake()
        ui.hello(ui.attempt, monitor.thread, 4)
        monitor.outgoing.get_nowait()
        ui.send("MEMORY")
        self.assertTrue(monitor.outgoing.empty())
        ui.feed("BF1 READY " + gen.token(d) + "\n")
        ui.send("MEMORY")
        self.assertEqual(monitor.outgoing.get_nowait(), ("BF1 " + gen.token(d) + " MEMORY\n").encode())
        ui.load(m.new("esp32-s3-devkitc-1-n16r8"), None)
        self.assertTrue(ui.live_actions["MEMORY"].instate(["disabled"]))

    def test_memory_capability(self):
        ui = self.ui
        monitor = self.app.session.monitor
        self.app.session.owner = "monitor"
        monitor.settings = ("COM1", 115200, "LF")
        monitor.active = True
        for board in ("uno", "esp32-c6-devkitc-1", "pico", "uno_pic32", "nucleo_f767zi"):
            d = dict(m.new(board), diagnostic=True)
            ui.load(d, None)
            ui.handshake()
            ui.hello(ui.attempt, monitor.thread, 4)
            self.assertEqual(monitor.outgoing.get_nowait(), b"BF1 HELLO\n")
            ui.feed("BF1 CAPS MEMORY\nBF1 READY " + gen.token(d) + "\r\n")
            ui.send("MEMORY")
            self.assertTrue(monitor.outgoing.empty())
            ui.feed("BF1 CAPS MEM")
            ui.feed("ORY\r\n")
            ui.send("MEMORY")
            self.assertEqual(
                monitor.outgoing.get_nowait(), ("BF1 " + gen.token(d) + " MEMORY\n").encode()
            )
            ui.feed("BF1 Flash KiB=128 OK\nBF1 Internal heap free=180 largest block=100 bytes\n")
            self.assertEqual([r[-1] for r in ui.samples], [131072, 180, 100])
            ui.memory_watch.set(True)
            ui.last_probe -= 4
            ui.live_tick()
            self.assertEqual(monitor.outgoing.get_nowait(), b"BF1 HELLO\n")
            self.assertTrue(monitor.outgoing.get_nowait().endswith(b" MEMORY\n"))
            monitor.connection_id += 1
            ui.send("MEMORY")
            self.assertFalse(ui.memory_watch.get())
            self.assertTrue(monitor.outgoing.empty())

    def test_idf_handshake(self):
        ui = self.ui
        for board in ("esp32-c6-devkitc-1", "esp32-s2-saola-1", "esp32-s3-devkitc-1-n8r8"):
            d = dict(m.new(board), diagnostic=True, pins={"IO6": m.pin_config("Output")})
            ui.load(d, None)
            self.assertFalse(ui.diag_check.instate(["disabled"]))
            monitor = self.app.session.monitor
            self.app.session.owner = "monitor"
            monitor.settings = ("COM1", 115200, "LF")
            monitor.active = True
            ui.handshake()
            ui.hello(ui.attempt, monitor.thread, 4)
            self.assertEqual(monitor.outgoing.get_nowait(), b"BF1 HELLO\n")
            ui.feed("BF1 READY wrong\n")
            ui.send("TOGGLE")
            self.assertTrue(monitor.outgoing.empty())
            ui.feed("BF1 READY " + gen.token(d) + "\r\n")
            ui.send("TOGGLE")
            self.assertIn(b"TOGGLE IO6", monitor.outgoing.get_nowait())
            ui.stop_live()

    def test_pico_handshake(self):
        ui = self.ui
        d = m.assign(
            dict(m.new("pico"), diagnostic=True, pins={"GP22": m.pin_config("Output")}), ["UART"]
        )
        ui.load(d, None)
        monitor = self.app.session.monitor
        self.app.session.owner = "monitor"
        monitor.settings = ("COM1", 115200, "LF")
        monitor.active = True
        ui.handshake()
        ui.hello(ui.attempt, monitor.thread, 4)
        self.assertEqual(monitor.outgoing.get_nowait(), b"BF1 HELLO\n")
        ui.feed("BF1 READY wrong\n")
        ui.send("TOGGLE")
        self.assertTrue(monitor.outgoing.empty())
        ui.feed("BF1 READY " + gen.token(d) + "\r\n")
        ui.send("TOGGLE")
        self.assertIn(b"TOGGLE GP22", monitor.outgoing.get_nowait())
        self.assertEqual(ui.loopback_ports(), ["UART"])

    def test_live_capture_and_timeout(self):
        from unittest.mock import patch
        import tempfile

        ui = self.ui
        d = dict(
            m.new("pico"),
            diagnostic=True,
            pins={"GP22": m.pin_config("Output"), "GP21": m.pin_config("Input")},
        )
        ui.load(d, None)
        monitor = ui.app.session.monitor
        ui.app.session.owner = "monitor"
        monitor.settings = ("COM1", 115200, "LF")
        monitor.active = True
        ui.handshake()
        ui.hello(ui.attempt, monitor.thread, 4)
        monitor.outgoing.get_nowait()
        ready = "BF1 READY " + gen.token(d) + "\n"
        ui.feed(ready)
        ui.watch.set(True)
        ui.all_pins.set(True)
        for pin in d["pins"]:
            ui.live_tick()
            self.assertTrue(monitor.outgoing.get_nowait().endswith(("READ " + pin + "\n").encode()))
        ui.feed("BF1 GP22=1\nBF1 GP22=x\nBF1 GP0=0\nBF1 GP")
        ui.feed("22=0\r\nBF1 GP21=1\n")
        self.assertEqual(list(ui.traces["GP22"]), [1, 0])
        self.assertEqual(len(ui.samples), 3)
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "samples.csv"
            with patch("bench_mcu.filedialog.asksaveasfilename", return_value=str(path)):
                ui.save_samples()
            self.assertIn("GP21,Input,1", path.read_text())
        ui.last_probe -= 4
        ui.live_tick()
        self.assertEqual(monitor.outgoing.get_nowait(), b"BF1 HELLO\n")
        monitor.outgoing.get_nowait()
        ui.last_ready -= 9
        ui.feed(ready)
        ui.live_tick()
        monitor.outgoing.get_nowait()
        ui.last_ready -= 9
        ui.live_tick()
        ui.send("HIGH")
        self.assertTrue(monitor.outgoing.empty())
        self.assertFalse(ui.watch.get())
        self.assertIsNone(ui.connected)

    def test_settings_pages_reachable(self):
        ui = self.ui
        ui.win.attributes("-alpha", 0)
        ui.win.geometry("1050x720")
        ui.win.deiconify()
        ui.load(m.new("esp32-s3-devkitc-1-n8r8"), None)
        ui.bus = "SPI"
        ui.bus_editor()
        for page in (ui.system, ui.bus_page):
            canvas = ui.scroll_pages[page]
            ui.settings.select(canvas.master)
            self.root.update()
            canvas.yview_moveto(1)
            self.root.update()
            self.assertTrue(page.winfo_ismapped())
            self.assertAlmostEqual(canvas.yview()[1], 1)
        ui.load(m.new("pico"), None)
        self.assertFalse(ui.diag_check.instate(["disabled"]))

    def test_no_pin_overlap_with_caption(self):
        ui = self.ui
        ui.win.attributes("-alpha", 0)
        ui.win.geometry("1224x840")
        ui.win.deiconify()
        self.root.update()
        ui.load(m.new("esp32-s3-devkitc-1-n16r8"), None)
        for view in ("Headers", "Package"):
            ui.view.view.set(view)
            for angle in range(4):
                ui.view.angle = angle
                ui.view.draw()
                canvas = ui.view.c
                for item in canvas.find_withtag("caption"):
                    for other in canvas.find_overlapping(*canvas.bbox(item)):
                        self.assertNotIn((other,), ui.view.targets)

    def test_target_selector_and_serial_page(self):
        ui, app = self.ui, self.app
        ui.target.current(ui.target_keys.index("esp32-s3-devkitc-1-n16r8"))
        ui.choose_target(None)
        self.assertEqual(ui.data["board"], "esp32-s3-devkitc-1-n16r8")
        ui.framework.set("Arduino")
        ui.framework_changed(None)
        self.assertEqual(ui.data["framework"], "Arduino")
        ui.target.current(ui.target_keys.index("uno"))
        with patch.object(ui, "discard", return_value=False):
            ui.choose_target(None)
        self.assertEqual(ui.target_keys[ui.target.current()], ui.data["board"])
        ui.actions["Monitor"].invoke()
        self.assertEqual(ui.output_tabs.select(), str(ui.serial_page))
        app.append_monitor("example reading\n")
        self.assertIn("example reading", ui.serial_log.get("1.0", "end"))
        app.clear_monitor()
        self.assertEqual(ui.serial_log.get("1.0", "end-1c"), "")
        app.command.insert(0, "draft")
        app.session.owner = "monitor"
        app.session.monitor.active = True
        ui.update_serial_state()
        ui.serial_command.insert(0, "ping")
        ui.serial_controls[5].invoke()
        self.assertEqual(app.session.monitor.outgoing.get_nowait(), b"ping\n")
        self.assertEqual(app.command.get(), "draft")
        app.set_busy(True)
        self.assertTrue(ui.serial_controls[5].instate(["disabled"]))
        app.set_busy(False)

    def test_toolbar(self):
        ui = self.ui
        ui.win.attributes("-alpha", 0)
        ui.win.deiconify()
        self.assertTrue(ui.actions["Undo"].instate(["disabled"]))
        for width in (1050, 1224):
            ui.win.geometry(f"{width}x720")
            for busy in (True, False):
                ui.set_busy(busy)
                self.root.update()
                self.assertEqual(bool(ui.actions["Cancel"].winfo_ismapped()), busy)
                self.assertEqual(ui.actions["Flash"].instate(["disabled"]), busy)
                last = 0
                for btn in ui.actions.values():
                    if btn.winfo_ismapped():
                        self.assertGreaterEqual(btn.winfo_x(), last)
                        last = btn.winfo_x() + btn.winfo_width()
                self.assertLessEqual(last, ui.toolbar.winfo_width())
        ui.actions["Code"].invoke()
        self.assertEqual(ui.output_tabs.select(), str(ui.code_frame))

    def test_vertical_code_split(self):
        ui = self.ui
        ui.win.attributes("-alpha", 0)
        ui.win.geometry("1290x820")
        ui.win.deiconify()
        self.root.update()
        pane = ui.workspace
        self.assertEqual(
            [ui.settings.tab(t, "text") for t in ui.settings.tabs()],
            ["Device", "GPIO", "Buses", "System", "Parts"],
        )
        self.assertEqual(
            [ui.output_tabs.tab(t, "text") for t in ui.output_tabs.tabs()],
            ["Code", "Validation", "Summary", "Build", "Live test", "Serial"],
        )
        self.assertEqual(ui.output_tabs.select(), str(ui.code_frame))
        self.assertEqual(ui.settings.select(), str(ui.device_page))
        width = ui.output_tabs.winfo_width()
        x, _ = pane.sash_coord(1)
        for event, offset in (("<ButtonPress-1>", 0), ("<B1-Motion>", -60), ("<ButtonRelease-1>", -60)):
            pane.event_generate(event, x=x + 3 + offset, y=120)
            self.root.update()
        self.assertEqual(ui.output_tabs.winfo_width(), width + 60)
        self.assertEqual(self.app.mcu_code_width, width + 60)
        ui.expand_code.invoke()
        self.root.update()
        self.assertEqual(ui.output_tabs.winfo_width(), pane.winfo_width())
        ui.show_output(ui.console)
        self.root.update()
        self.assertFalse(ui.code_only)
        self.assertEqual(ui.output_tabs.winfo_width(), width + 60)
        self.assertEqual(ui.output_tabs.select(), str(ui.console.frame))
        ui.toggle_output()
        ui.preview()
        self.root.update()
        self.assertTrue(ui.code_frame.winfo_ismapped())
        ui.win.geometry("1050x720")
        self.root.update()
        self.assertGreater(ui.view.c.winfo_width(), 300)
        self.assertGreaterEqual(ui.output_tabs.winfo_width(), 370)
        self.assertTrue(ui.view.search_entry.winfo_ismapped())
        visible_tabs = {
            ui.output_tabs.index(f"@{x},12")
            for x in range(ui.output_tabs.winfo_width())
            if ui.output_tabs.identify(x, 12)
        }
        self.assertEqual(visible_tabs, set(range(6)))
        ui.show_output(ui.live)
        self.root.update()
        for key, widget in ui.live_actions.items():
            self.assertTrue(widget.winfo_ismapped())
        ui.load(dict(m.new("esp32-s3-devkitc-1-n16r8"), framework="Arduino"), None)
        ui.show_output(ui.live)
        self.root.update()
        self.assertTrue(all(w.winfo_ismapped() for w in ui.live_actions.values()))

    def test_panes_and_filter(self):
        ui = self.ui
        ui.toggle_settings()
        self.assertTrue(ui.settings_hidden)
        ui.select("D2")
        self.assertFalse(ui.settings_hidden)
        self.assertEqual(ui.settings.select(), str(ui.properties))
        ui.toggle_output()
        self.assertTrue(ui.output_hidden)
        ui.toggle_code()
        self.assertFalse(ui.output_hidden)
        for k, b in m.BOARDS.items():
            for fw in b.frameworks:
                ui.load(dict(m.new(k), framework=fw), None)
                ui.view.function.set("ADC")
                ui.view.draw()
                self.assertTrue(ui.preview_files)
