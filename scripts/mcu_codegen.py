"""PlatformIO project writers. Only fixed identifiers and validated scalars enter C/C++."""

from dataclasses import dataclass
import difflib
from pathlib import Path
from mcu_clocks import hal_clock
import mcu_hal
import mcu_avr
import mcu_pico
import mcu_advanced
import mcu_idf
import mcu_keep
import mcu_logic
import mcu_logic_c
import mcu_net
import mcu_ports
import mcu_parts
import mcu_pwm
import json
import os
import mcu_export
import mcu_store
import mcu_sync
from mcu_devices import BOARDS
from mcu_model import decode, validate, timer, AUX, DISPLAYS, COMPONENTS
from mcu_project import token


def symbol(pin, c):
    return "BF_" + (c["label"] or "PIN_" + pin).upper()


def value(p):
    return p[2:] if p.startswith("IO") else p[1:] if p.startswith("D") else p


def files(d, top="../../include/"):
    """The generated text files of a project. top is where the modular layout finds its public headers."""
    d = decode(json.dumps(d))
    errors = [f"{p} {m}" for level, p, m in validate(d) if level == "Error"]
    if errors:
        raise ValueError("\n".join(errors))
    b = BOARDS[d["board"]]
    fw = d["framework"]
    target = "esp32-s3-devkitc-1" if d["board"].startswith("esp32-s3-devkitc-1-n") else d["board"]
    ini = f"[env:{d['board']}]\nplatform = {b.platform}\nboard = {target}\nframework = {fw.lower().replace('-','')}\n"
    out = {
        "config.json": json.dumps(d, indent=2),
        "README.md": f"# {d['name']}\n\n{b.name} / {b.model}\n\n{b.docs}\n\nRun pio run. Edit only the user header.\n",
    }
    if fw == "Pico SDK":
        mcu_pico.project(d, out, symbol, token(d))
    elif fw == "Arduino":
        if b.family == "ESP":
            ini += f"board_build.f_cpu = {d['clock']}000000L\n"
        if d["diagnostic"]:
            ini += "monitor_speed = 115200\n"
        if d.get("ports", {}).get("spim"):
            ini += "build_flags = -DSPI_32MHZ_INTERFACE=1\n"
        ini += mcu_parts.libraries(d, b)
        parts = {}
        out["src/main.cpp"] = arduino(d, b, out, parts)
    elif fw == "AVR C":
        ini = ini.split("framework =")[0]
        out["src/main.c"] = mcu_avr.generate(d, b, symbol, out)
    elif fw == "ESP-IDF":
        out["CMakeLists.txt"] = (
            "cmake_minimum_required(VERSION 3.16)\ninclude($ENV{IDF_PATH}/tools/cmake/project.cmake)\nproject(bench_mcu)\n"
        )
        out["src/CMakeLists.txt"] = 'idf_component_register(SRCS "main.c" INCLUDE_DIRS ".")\n'
        out["sdkconfig.defaults"] = f"CONFIG_ESP_DEFAULT_CPU_FREQ_MHZ_{b.mhz}=y\n" + mcu_net.settings(d)
        out["src/main.c"] = idf(d, out)
    else:
        out["src/main.c"] = hal(d, b, out)
    if (text := mcu_net.example(d)) is not None:
        out["src/bench_secrets.example.h"] = text
    if b.family == "ESP":
        ini = mcu_idf.flash(d, b, out, ini)
    if mcu_logic.kept(d):
        ini += mcu_keep.limit(d)
    if fw != "Pico SDK":
        out["platformio.ini"] = ini
    out["src/user.h"] = (
        mcu_logic_c.user_code(d)
        if mcu_logic.used(d)
        else "#pragma once\nstatic void user_setup(void) {}\nstatic void user_loop(void) {}\n"
    )
    if d.get("layout") == mcu_export.MODULES:
        return mcu_export.arrange(d, out, parts if fw == "Arduino" else None, top)
    return out


def pwm_channels(d):
    return {p: channel for p, (channel, _) in mcu_pwm.channels(d).items()}


def arduino(d, b, out, parts=None):
    head, init = mcu_export.Lines(["#include <Arduino.h>"]), mcu_export.Lines()

    def module(name):
        head.module = init.module = name

    if d["diagnostic"] and d["board"].startswith("esp32-s3-devkitc-1-n"):
        head.append("#include <soc/esp32s3/spiram.h>")
    if d["diagnostic"] and b.family in ("STM32", "Nucleo", "Renesas RA4M1", "SAM3X", "Nordic"):
        head.append("#include <malloc.h>")
    if b.family == "Nordic":
        head.append("#include <Adafruit_TinyUSB.h>")
    module("buses")
    for key, c in d["buses"].items():
        pins = [value(p) for p in c["pins"]]
        hz = c["rate"]
        remap = b.family in ("Nordic", "Nucleo", "ESP8266") and c["pins"] != b.routes[key].split()
        if remap and b.family == "Nordic":
            if key == "SPI":
                init.append(f"SPI.setPins({pins[1]}, {pins[2]}, {pins[0]});")
            elif key == "UART1":
                init.append(f"Serial1.setPins({pins[1]}, {pins[0]});")
            else:
                init.append(f"Wire.setPins({pins[0]}, {pins[1]});")
        if remap and b.family == "Nucleo":
            obj, methods = (
                ("SPI", ("MOSI", "MISO", "SCLK")) if key == "SPI" else ("Wire", ("SDA", "SCL"))
            )
            init.extend(f"{obj}.set{method}({pin});" for method, pin in zip(methods, pins))
        if key == "TWAI":
            mcu_idf.twai(head, init, *pins, hz, mcu_net.can_mode(d), any(k.get("bus") == "TWAI" for k in d.get("links", [])))
        elif key == "I2C":
            head.append("#include <Wire.h>")
            if c.get("target"):
                head.extend(
                    [
                        "volatile uint8_t bf_received, bf_reply;",
                        "static void bf_receive(int n) { while (Wire.available()) bf_received=Wire.read(); }",
                        "static void bf_request() { Wire.write(bf_reply); }",
                    ]
                )
                init.append(
                    f"Wire.begin((uint8_t){c['target']}); Wire.onReceive(bf_receive); Wire.onRequest(bf_request);"
                )
                continue
            if b.family == "ESP" or (remap and b.family == "ESP8266"):
                init.append(f"Wire.begin({pins[0]}, {pins[1]});")
            else:
                init.append("Wire.begin();")
            init.append(f"Wire.setClock({hz}UL);")
        elif key == "SPI":
            head.extend(
                [
                    "#include <SPI.h>",
                    f"SPISettings bf_spi({hz}UL, {c.get('order','MSBFIRST')}, SPI_MODE{c.get('mode',0)});",
                ]
            )
            args = f"{pins[2]}, {pins[1]}, {pins[0]}, -1" if b.family == "ESP" else ""
            init.extend(
                [f"SPI.begin({args});", "SPI.beginTransaction(bf_spi);", "SPI.endTransaction();"]
            )
        else:
            args = f", SERIAL_{c.get('format','8N1')}"
            if b.family == "ESP":
                args += f", {pins[1]}, {pins[0]}"
            if b.family in ("SAM3X", "Renesas RA4M1", "ESP8266", "PIC32", "Nordic"):
                args = ""
            init.append(f"Serial{key[4:]}.begin({hz}{args});")
            if b.family == "ESP8266" and remap:
                init.append("Serial.swap();")
    module("pins")
    if b.family == "AVR" and d["reference"] != "AVCC":
        ref = (
            "EXTERNAL"
            if d["reference"] == "External AREF"
            else ("INTERNAL1V1" if b.model == "ATmega2560" else "INTERNAL")
        )
        init.append(f"analogReference({ref});")
    if b.family not in ("AVR", "AVR USB", "ESP8266", "PIC32") and any(
        c["mode"] == "ADC" for c in d["pins"].values()
    ):
        init.append(f"analogReadResolution({d['adc_bits']});")
    if d["diagnostic"]:
        init.append("Serial.begin(115200);")
    for p, c in d["pins"].items():
        s = symbol(p, c)
        head.append(f"constexpr int {s} = {value(p)};")
        mode = c["mode"]
        duty = 255 - c["duty"] if c["invert"] and mode == "PWM" else c["duty"]
        if mode == "Input":
            pull = {"Floating": "INPUT", "Up": "INPUT_PULLUP", "Down": "INPUT_PULLDOWN"}[c["pull"]]
            init.append(f"pinMode({s}, {pull});")
            if c["irq"] != "None":
                attr = "IRAM_ATTR " if b.family in ("ESP", "ESP8266") else ""
                handler = f"volatile uint32_t edges_{p} = 0;\nvoid {attr}edge_{p}() {{\n"
                if c["debounce"]:
                    handler += f"  static uint32_t last; uint32_t t = millis(); if (t-last < {c['debounce']}UL) return; last = t;\n"
                head.append(handler + f"  ++edges_{p};\n}}")
                init.append(f"attachInterrupt(digitalPinToInterrupt({s}), edge_{p}, {c['irq']});")
        elif mode in ("Output", "Open drain"):
            drive = "OUTPUT" if mode == "Output" else "OUTPUT_OPEN_DRAIN"
            head.append(f"constexpr int {s}_ACTIVE = {c['active']};")
            init.extend([f"pinMode({s}, {drive});", f"digitalWrite({s}, {c['initial']});"])
        elif mode == "ADC":
            if b.family == "ESP":
                atten = {0: "0", 2: "2_5", 6: "6", 11: "11"}[c["attenuation"]]
                init.append(f"analogSetPinAttenuation({s},ADC_{atten}db);")
            head.append(
                f"static int bf_read_{p}(int pin) {{ uint32_t sum=0; for (int i=0;i<{c['samples']};i++) sum+=analogRead(pin); return sum/{c['samples']}; }}"
            )
            init.append(f"(void)bf_read_{p}({s});")
        elif mode == "PWM" and b.family == "ESP":
            ch = pwm_channels(d)[p]
            hz, bits = d["system"].get("pwm_hz", 5000), 8
            if "pwm" in c:
                timing = mcu_pwm.plan(d, p)
                hz, bits, duty = c["pwm"].get("hz", 5000), timing.bits, mcu_pwm.electrical(c, timing)
            init.extend(
                [
                    f"ledcSetup({ch}, {hz}, {bits});",
                    f"ledcAttachPin({s}, {ch});",
                    f"ledcWrite({ch}, {duty});",
                ]
            )
        elif mode == "PWM":
            init.append(f"analogWrite({s}, {duty});")
        elif mode == "Touch":
            init.append(f"(void)touchRead({s});")
        elif mode == "DAC":
            init.append(f"dacWrite({s}, {duty});")
    module("controller")
    if timer(d):
        div, bits, top, actual = timer(d)
        head.extend(["volatile uint32_t bf_ticks = 0;", "ISR(TIMER1_COMPA_vect) { ++bf_ticks; }"])
        init.extend(
            [
                "noInterrupts();",
                "TCCR1A = TCCR1B = 0; TCNT1 = 0;",
                f"OCR1A = {top};",
                f"TCCR1B = _BV(WGM12) | {bits};",
                "TIMSK1 |= _BV(OCIE1A);",
                *mcu_ports.compare_init(d),
                "interrupts();",
            ]
        )
    module("parts")
    for i, c in enumerate(d["components"]):
        opts = c.get("options", {})
        for role in AUX.get(c["type"], {}):
            if opts.get(role):
                head.append(f"constexpr int bf_{role.lower()}_{i} = {value(opts[role])};")
        if COMPONENTS[c["type"]][0] == "SPI":
            head.append(f"constexpr int bf_cs_{i} = {value(c['pin'])};")
        if c["type"] in DISPLAYS:
            for k in ("width", "height", "rotation"):
                head.append(f"constexpr int bf_{k}_{i} = {int(opts.get(k,'0'))};")
        if c["type"] in ("I2C LCD", "OLED display", "BME280 sensor"):
            head.append(f"constexpr uint8_t bf_address_{i} = {int(c['value'],0)};")
        mcu_parts.generate(i, c, head, init, d)
    module("controller")
    if d["diagnostic"]:
        head.append(diagnostics(d))
    service = mcu_ports.arduino(d, head, init)
    after, events = mcu_logic_c.attach(d, b, out, head, init, symbol)
    sensing, calls = mcu_parts.services(d)
    head.extend(['#include "user.h"'] + after + sensing)
    init.append("user_setup();")
    loop = ("bf_poll(); " if d["diagnostic"] else "") + calls + events
    if parts is not None:
        parts.update(head=head, init=init, loop=service + loop + "user_loop(); ")
    return (
        "\n".join(head)
        + "\n\nvoid setup() {\n  "
        + "\n  ".join(init)
        + "\n}\n\nvoid loop() { "
        + service
        + loop
        + "user_loop(); }\n"
    )


def idf(d, out):
    code = [
        '#include "driver/gpio.h"',
        '#include "esp_err.h"',
        '#include "freertos/FreeRTOS.h"',
        '#include "freertos/task.h"',
    ]
    init = []
    loop = mcu_idf.power(d, code, init)
    mcu_ports.idf(d, code, init)
    mcu_idf.peripherals(d, code, init)
    if any(c["irq"] != "None" for c in d["pins"].values()):
        init.append("ESP_ERROR_CHECK(gpio_install_isr_service(0));")
    next_pwm = 0
    if "SPI" in d["buses"]:
        bus = d["buses"]["SPI"]
        mosi, miso, sck = map(value, bus["pins"])
        dma = "SPI_DMA_CH_AUTO" if bus.get("dma") else "SPI_DMA_DISABLED"
        if d.get("ports", {}).get("spi_channel"):
            dma = "SPI_DMA_CH" + str(d["ports"]["spi_channel"])
        selects = bus.get("cs") or [None]
        code.extend(['#include "driver/spi_master.h"', "static spi_device_handle_t bf_spi;"])
        for i in range(1, len(selects)):
            code.append(f"static spi_device_handle_t bf_spi{i};")
        init.extend(
            [
                f"spi_bus_config_t lines = {{.mosi_io_num={mosi}, .miso_io_num={miso}, .sclk_io_num={sck}, .quadwp_io_num=-1, .quadhd_io_num=-1}};",
                f"ESP_ERROR_CHECK(spi_bus_initialize(SPI2_HOST, &lines, {dma}));",
                f"spi_device_interface_config_t dev = {{.clock_speed_hz={bus['rate']}, .mode={bus.get('mode',0)}, .spics_io_num={value(selects[0]) if selects[0] else -1}, .queue_size=1}};",
                "ESP_ERROR_CHECK(spi_bus_add_device(SPI2_HOST, &dev, &bf_spi));",
            ]
        )
        for i, p in enumerate(selects[1:], 1):
            init.extend(
                [
                    f"dev.spics_io_num={value(p)};",
                    f"ESP_ERROR_CHECK(spi_bus_add_device(SPI2_HOST, &dev, &bf_spi{i}));",
                ]
            )
    for p, c in d["pins"].items():
        s = symbol(p, c)
        code.append(f"#define {s} GPIO_NUM_{value(p)}")
        if c["mode"] in ("PWM", "DAC"):
            mcu_idf.output(d, p, c, s, next_pwm, code, init)
            next_pwm += int(c["mode"] == "PWM")
            continue
        if c["mode"] == "ADC":
            mcu_idf.analog(d, p, c, s, code, init)
            continue
        mode = {"Input": "INPUT", "Output": "OUTPUT", "Open drain": "OUTPUT_OD"}[c["mode"]]
        if mode == "OUTPUT" and d["diagnostic"]:
            mode = "INPUT_OUTPUT"
        init.append(
            f"gpio_config_t cfg_{p} = {{.pin_bit_mask = 1ULL << {s}, .mode = GPIO_MODE_{mode}, "
            f".pull_up_en = {int(c['pull']=='Up')}, .pull_down_en = {int(c['pull']=='Down')}}};"
        )
        init.append(f"ESP_ERROR_CHECK(gpio_config(&cfg_{p}));")
        if c["irq"] != "None":
            mcu_idf.interrupt(p, c, s, code, init)
        if mode != "INPUT":
            if c["drive"] >= 0:
                init.append(
                    f"ESP_ERROR_CHECK(gpio_set_drive_capability({s}, GPIO_DRIVE_CAP_{c['drive']}));"
                )
            init.append(f"ESP_ERROR_CHECK(gpio_set_level({s}, {int(c['initial']=='HIGH')}));")
    if d["diagnostic"]:
        mcu_idf.diagnostics(d, token(d), code, init)
    after, events = mcu_logic_c.attach(d, BOARDS[d["board"]], out, code, init, symbol)
    loop = ("bf_poll(); " if d["diagnostic"] else "") + events + loop
    return (
        "\n".join(code)
        + '\n#include "user.h"\n'
        + "".join(line + "\n" for line in after)
        + "void app_main(void) {\n  "
        + "\n  ".join(init)
        + "\n  user_setup();\n  for (;;) { "
        + loop
        + " }\n}\n"
    )


def hal(d, b, out):
    family = b.model[5:7].lower()
    code = [f'#include "stm32{family}xx_hal.h"']
    if d["ll_gpio"]:
        code.append(f'#include "stm32{family}xx_ll_gpio.h"')
    code.append("void SysTick_Handler(void) { HAL_IncTick(); }")
    init = ["HAL_Init();"] + hal_clock(d, b)
    for p, c in d["pins"].items():
        s = symbol(p, c)
        port = "GPIO" + p[1]
        if d["ll_gpio"]:
            code.extend([f"#define {s}_PORT {port}", f"#define {s}_PIN LL_GPIO_PIN_{p[2:]}"])
            init.append(f"__HAL_RCC_{port}_CLK_ENABLE();")
            mcu_hal.ll_pin(c, b, s, init)
            continue
        code.extend([f"#define {s}_PORT {port}", f"#define {s}_PIN GPIO_PIN_{p[2:]}"])
        init.append(f"__HAL_RCC_{port}_CLK_ENABLE();")
        mode = {"ADC": "ANALOG", "Input": "INPUT", "Output": "OUTPUT_PP", "Open drain": "OUTPUT_OD"}[
            c["mode"]
        ]
        pull = {"Floating": "NOPULL", "Up": "PULLUP", "Down": "PULLDOWN"}[c["pull"]]
        if mode not in ("INPUT", "ANALOG"):
            state = "SET" if c["initial"] == "HIGH" else "RESET"
            init.append(f"HAL_GPIO_WritePin({port}, {s}_PIN, GPIO_PIN_{state});")
        speed = c["speed"].upper()
        init.extend(
            [
                f"GPIO_InitTypeDef cfg_{p} = {{.Pin={s}_PIN, .Mode=GPIO_MODE_{mode}, .Pull=GPIO_{pull}, .Speed=GPIO_SPEED_FREQ_{speed}}};",
                f"HAL_GPIO_Init({port}, &cfg_{p});",
            ]
        )
    mcu_hal.peripherals(d, b, code, init)
    loop = mcu_advanced.generate(d, b, code, init)
    after, events = mcu_logic_c.attach(d, b, out, code, init, symbol)
    loop = events + loop
    return (
        "\n".join(code)
        + '\n#include "user.h"\n'
        + "".join(line + "\n" for line in after)
        + "int main(void) {\n  "
        + "\n  ".join(init)
        + "\n  user_setup();\n  while (1) { "
        + loop
        + " }\n}\n"
    )


def diagnostics(d):
    trace = mcu_logic.tracing(d)
    out = [
        *(["static void bench_receive(char c);"] if mcu_logic.uses(d, "Message") else []),
        "static void bf_poll() {",
        "  if (!Serial.available()) return;",
        "  String cmd = Serial.readStringUntil('\\n'); cmd.trim();",
        '  if (cmd == "BF1 HELLO") { Serial.println("BF1 READY '
        + token(d)
        + '"); Serial.println("BF1 CAPS MEMORY");' + (' Serial.println("BF1 CAPS TRACE");' if trace else "") + " return; }",
        *(
            [
                '  if (!cmd.startsWith("BF1")) {',
                "    for (unsigned i = 0; i < cmd.length(); ++i) bench_receive(cmd[i]);",
                "    bench_receive('\\n'); return;",
                "  }",
            ]
            if mcu_logic.uses(d, "Message")
            else []
        ),
        '  if (!cmd.startsWith("BF1 ' + token(d) + ' ")) return;',
        "  cmd.remove(0, 21);",
        *(['  if (cmd == "TRACE") { bf_tracing = 1; bf_traced = bf_now(); return; }'] if trace else []),
    ]
    if trace:
        out.insert(0, mcu_logic.TRACE_FLAGS)
    if d["board"].startswith("esp32-s3-devkitc-1-n"):
        board = BOARDS[d["board"]]
        flash = int(board.flash.split()[0])
        ram = 2 if board.model.endswith("R2") else 8 if "PSRAM" in board.ram else 0
        out.append(f"""  if(cmd=="MEMORY"){{
    unsigned flash=ESP.getFlashChipSize(), psram=psramFound() ? esp_spiram_get_size() : 0;
    Serial.printf("BF1 Flash=%u bytes PSRAM=%u bytes Free heap=%u bytes %s\\n",flash,psram,(unsigned)ESP.getFreeHeap(),
      flash=={flash}U*1048576 && psram=={ram}U*1048576 ? "OK" : "CHECK MEMORY PROFILE");
    return;
  }}""")
    else:
        board = BOARDS[d["board"]]
        family = board.family
        if family.startswith("AVR"):
            out.insert(0, 'extern "C" { extern char __heap_start; extern char *__brkval; }')
            body = """    char marker;
    uintptr_t top=(uintptr_t)&marker, bottom=(uintptr_t)(__brkval ? __brkval : &__heap_start);
    Serial.print(F("BF1 Build flash=")); Serial.print((unsigned long)FLASHEND+1UL);
    Serial.print(F(" SRAM=")); Serial.print((unsigned long)RAMEND-RAMSTART+1);
    Serial.print(F(" stack/heap gap~")); Serial.print(top>bottom ? top-bottom : 0); Serial.println(F(" bytes"));"""
        elif family == "PIC32":
            out.insert(0, 'extern "C" { extern char _splim; }')
            body = """    char marker;
    uintptr_t top=(uintptr_t)&marker, limit=(uintptr_t)&_splim;
    Serial.print("BF1 Stack margin~"); Serial.print((unsigned long)(top>limit ? top-limit : 0)); Serial.println(" bytes");"""
        elif family in ("ESP", "ESP8266"):
            probe = "ESP.getFlashChipRealSize()" if family == "ESP8266" else "ESP.getFlashChipSize()"
            body = f"""    unsigned flash={probe};
    Serial.printf("BF1 Flash=%u Free heap=%u bytes %s\\n",flash,(unsigned)ESP.getFreeHeap(),
      flash=={int(board.flash.split()[0])}U*1048576 ? "OK" : "CHECK MEMORY PROFILE");"""
        else:
            body = """    Serial.print("BF1 Heap allocated="); Serial.print((unsigned long)mallinfo().uordblks); Serial.println(" bytes");"""
            if family in ("STM32", "Nucleo"):
                body += """
#ifdef FLASHSIZE_BASE
    unsigned kb=*(volatile const uint16_t*)FLASHSIZE_BASE;
    Serial.print("BF1 Flash KiB="); Serial.print(kb);
    Serial.println(kb==%d ? " OK" : " CHECK MEMORY PROFILE");
#endif""" % int(board.flash.split()[0])
            if family == "Nordic":
                body += """
    Serial.print("BF1 Flash KiB="); Serial.print((unsigned long)NRF_FICR->INFO.FLASH);
    Serial.print(" RAM KiB="); Serial.println((unsigned long)NRF_FICR->INFO.RAM);"""
        out.append('  if(cmd=="MEMORY"){\n' + body + "\n    return;\n  }")
    for p, c in d["pins"].items():
        s = symbol(p, c)
        mode = c["mode"]
        if mode in ("Input", "Output", "ADC", "Touch"):
            fn = f"bf_read_{p}" if mode == "ADC" else "touchRead" if mode == "Touch" else "digitalRead"
            out.append(
                f'  if (cmd == "READ {p}") {{ Serial.print("BF1 {p}="); Serial.println({fn}({s})); return; }}'
            )
        if mode == "Output":
            for op, x in [("HIGH", "HIGH"), ("LOW", "LOW"), ("TOGGLE", f"!digitalRead({s})")]:
                out.append(
                    f'  if (cmd == "{op} {p}") {{ digitalWrite({s}, {x}); Serial.println("BF1 OK"); return; }}'
                )
        if mode == "PWM":
            prefix = f"PWM {p} "
            write = (
                f"ledcWrite({pwm_channels(d)[p]}, v)"
                if BOARDS[d["board"]].family == "ESP"
                else f"analogWrite({s}, v)"
            )
            if c["invert"]:
                write = write.replace(", v)", ", 255-v)")
            if "pwm" in c:
                full = mcu_pwm.plan(d, p).full
                level = "255-v" if c["invert"] else "v"
                write = f"ledcWrite({pwm_channels(d)[p]}, (({level})*{full}L+127)/255)"
            out.append(
                f'  if (cmd.startsWith("{prefix}")) {{ long v=cmd.substring({len(prefix)}).toInt(); if(v>=0 && v<=255) {{ {write}; Serial.println("BF1 OK"); }} return; }}'
            )
    custom = any("pwm" in c for c in d["pins"].values())
    if BOARDS[d["board"]].family == "ESP" and pwm_channels(d) and not custom:
        out.append(
            '  if(cmd.startsWith("HZ ")){ long hz=cmd.substring(3).toInt(); if(hz<100 || hz>40000) return;'
        )
        for ch in range(0, len(pwm_channels(d)), 2):
            out.append(
                f'    Serial.print("BF1 Hz="); Serial.println(ledcChangeFrequency({ch}, hz, 8));'
            )
        out.append("    return; }")
    if "TWAI" in d["buses"]:
        out.append(
            '  if(cmd=="CAN"){ twai_message_t frame; if(!bf_can_read(&frame)){ Serial.println("BF1 EMPTY"); return; } Serial.print("BF1 CAN "); Serial.print(frame.identifier,HEX); if(!frame.rtr) for(int i=0;i<frame.data_length_code && i<8;i++){Serial.print(" ");Serial.print(frame.data[i],HEX);} Serial.println(); return; }'
        )
    for name in d["buses"]:
        if name.startswith("UART") and name != "UART":
            serial = "Serial" + name[4:]
            out.append(
                f'  if(cmd=="TEST {name}") {{ while({serial}.available()) {serial}.read(); {serial}.write(0x55); {serial}.flush(); unsigned long start=millis(); while(!{serial}.available() && millis()-start<100) {{}} Serial.println({serial}.read()==0x55 ? "BF1 {name} PASS" : "BF1 {name} FAIL"); return; }}'
            )
    if "I2C" in d["buses"] and not d["buses"]["I2C"].get("target"):
        out.append(
            '  if(cmd=="SCAN"){ for(int i=8;i<120;i++){ Wire.beginTransmission(i); if(!Wire.endTransmission()){ Serial.print("BF1 I2C="); Serial.println(i); }} Serial.println("BF1 OK"); return; }'
        )
    return "\n".join(out + ['  Serial.println("BF1 ERROR");', "}"])


MANIFEST = ".bench-generated.json"
USER = "src/user.h"
OPTIONAL = ("bench_logic.h", "events_example.h")  # Emptied when the last rule goes.


@dataclass
class Change:
    """One file of an export. action is create, update, same, keep or blocked."""

    name: str
    action: str
    text: str = ""
    old: str = ""
    reason: str = ""
    combined: str = None  # Both edits together, when they do not touch the same lines.
    record: str = ""  # Digest of the generated text when something else is on disk.

    def diff(self):
        if isinstance(self.text, bytes):
            return "This file is not text."
        lines = difflib.unified_diff(
            self.old.splitlines(), self.text.splitlines(), "on disk", "new", lineterm=""
        )
        return "\n".join(lines)


@dataclass
class Plan:
    """What an export will do. Nothing is written until apply is called with it."""

    folder: Path
    changes: list
    problems: list
    expected: dict

    @property
    def updates(self):
        return [c for c in self.changes if c.action == "update"]


def _undated(d):
    return {k: v for k, v in d.items() if k not in ("created", "modified")}


def _config(path):
    """The project stored in an export folder, or None when it cannot be read."""
    try:
        return decode(path.read_text(encoding="utf8"))
    except (OSError, ValueError):
        return None


def _earlier(folder, old):
    """The files of the last export, generated again from its unchanged config.json."""
    raw = mcu_store.file_digest(folder / "config.json")
    if not raw or raw != old.get("config.json"):
        return {}
    config = _config(folder / "config.json")
    try:
        return files(config) if config else {}
    except ValueError:
        return {}


def _linked(folder, path):
    """True when a link or junction on the way leads somewhere else."""
    parent = path.parent
    while not parent.exists() and parent != folder:
        parent = parent.parent
    if path.is_symlink() or folder.is_symlink():
        return True
    here = os.path.join(os.path.realpath(folder), parent.relative_to(folder))
    return parent.exists() and os.path.normcase(os.path.realpath(parent)) != os.path.normcase(os.path.normpath(here))


def plan(d, folder, resolve=None, content=None):
    """Compare the generated project with a folder. Read-only.

    resolve maps the name of a manually edited file to "combine" or "replace", as chosen by the user.
    content replaces the generated files, for exports that are not a PlatformIO project.

    A generated file may be replaced only when three things agree: its name is one this project
    generates, its content still matches the digest recorded at the last export, and config.json in the
    folder belongs to this project. The list of files in the folder is never enough on its own.
    """
    folder = Path(folder)
    if mcu_store.pending(folder):
        raise mcu_store.Interrupted(f"An earlier write to {folder} was interrupted. Restore it first.")
    resolve = resolve or {}
    if content is None:
        content = files(d)
        if d.get("layout"):
            content.update(mcu_export.documents(d))
    d = decode(content["config.json"])  # The frozen copy that these files were generated from.
    manifest = folder / MANIFEST
    problems, changes = [], []
    if folder.is_symlink() or manifest.is_symlink():
        problems.append("Choose a regular output folder.")
        return Plan(folder, changes, problems, {})
    if folder.exists() and not manifest.exists() and any(folder.iterdir()):
        problems.append("Choose an empty project directory.")
        return Plan(folder, changes, problems, {})
    owned = mcu_export.owned(content)
    expected = {MANIFEST: mcu_store.file_digest(manifest)}
    old = {}
    earlier = None
    kept = mcu_sync.accepted(folder)
    if manifest.exists():
        try:
            old = json.loads(manifest.read_text(encoding="utf8"))
        except ValueError:
            old = None
        if not isinstance(old, dict):
            problems.append("Invalid generated file list")
            return Plan(folder, changes, problems, expected)
        disk = _config(folder / "config.json")
        if disk and disk.get("project_id") and d.get("project_id"):
            same = disk["project_id"] == d["project_id"]
        else:
            # Folders written before format 2 have no project ID.
            same = disk is None or (disk["board"], disk["name"]) == (d["board"], d["name"])
        if not same:
            problems.append("This folder belongs to a different project. Choose a new export folder.")
        for name in {n for n in old if n.endswith(OPTIONAL)} - set(content):
            content[name] = mcu_logic_c.UNUSED  # Emptied instead of deleted when the last rule goes.
        if set(old) - set(content):
            problems.append("Choose a fresh folder for this framework.")
    for name, text in content.items():
        path = folder / name
        if path.is_symlink() or path.parent.is_symlink() or _linked(folder, path):
            problems.append("Choose a regular output folder.")
            continue
        expected[name] = current = mcu_store.file_digest(path)
        if not current:
            changes.append(Change(name, "create", text))
            continue
        if name in owned:
            reason = "Your code. Never replaced."
            if name.endswith("user.h") and any(n.endswith("bench_logic.h") for n in content) and b"BENCH_EVENTS" not in path.read_bytes():
                reason += f" It has no event functions yet. Copy them from events_example.h."
            changes.append(Change(name, "keep", reason=reason))
            continue
        if isinstance(text, bytes):
            same = path.read_bytes() == text
            action = "same" if same else "update" if old.get(name) == current or resolve.get(name) else "blocked"
            changes.append(Change(name, action, text))
            if action == "blocked":
                changes[-1].reason = "Changed outside Bench Flasher"
                problems.append(f"Preserving {name}. Choose an empty export directory.")
            continue
        before = path.read_text(encoding="utf8", errors="replace")
        change = Change(name, "update", text, before)
        config = _config(path) if name == "config.json" else None
        if before == text or (config and _undated(config) == _undated(d)):
            change.action = "same"
        elif old.get(name) != current:
            if earlier is None:
                earlier = _earlier(folder, old)
            base = earlier.get(name)
            if base is not None and mcu_store.digest(mcu_store.encode(base)) == old.get(name):
                change.combined = mcu_sync.merge(base, before, text)
            choice = resolve.get(name) or ("combine" if kept.get(name) == current else "")
            if choice == "replace":
                change.reason = "Your edits are replaced. A backup is kept."
                changes.append(change)
                continue
            if choice == "combine" and change.combined is not None:
                change.record = mcu_store.digest(mcu_store.encode(text))
                change.text = change.combined
                change.reason = "Your edits are kept"
                if change.combined == before:
                    change.action = "keep"
                changes.append(change)
                continue
            change.action = "blocked"
            change.reason = "Changed outside Bench Flasher"
            problems.append(f"Preserving {name}. It was changed outside Bench Flasher.")
        changes.append(change)
    sdk = next((c for c in changes if c.name == "sdkconfig.defaults"), None)
    if sdk and sdk.action == "update" and d["framework"] == "ESP-IDF":
        problems.append(
            "Choose a new export folder for changed SDK settings to avoid reusing cached sdkconfig."
        )
    return Plan(folder, changes, problems, expected)


def apply(todo):
    """Write a plan. Every file is checked again first, and a failure restores the previous files."""
    if todo.problems:
        raise ValueError("\n".join(dict.fromkeys(todo.problems)))
    owned = mcu_export.owned([c.name for c in todo.changes])
    writes = {
        c.name: c.text if isinstance(c.text, bytes) else mcu_store.encode(c.text)
        for c in todo.changes
        if c.action in ("create", "update")
    }
    recorded = {
        c.name: c.record or (mcu_store.digest(writes[c.name]) if c.name in writes else todo.expected[c.name])
        for c in todo.changes
        if c.name not in owned
    }
    data = json.dumps(recorded).encode("utf8")
    if mcu_store.digest(data) != todo.expected[MANIFEST]:
        writes[MANIFEST] = data
    if writes:
        mcu_store.apply(todo.folder, writes, todo.expected)
    edited = {
        c.name: mcu_store.digest(writes[c.name]) if c.name in writes else todo.expected[c.name]
        for c in todo.changes
        if c.record
    }
    if edited != mcu_sync.accepted(todo.folder):
        mcu_sync.accept(todo.folder, edited)
    return todo.folder


def export(d, folder):
    """Plan and write in one call, for new folders and scripts."""
    return apply(plan(d, folder))
