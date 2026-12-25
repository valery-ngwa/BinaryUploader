"""PlatformIO project writers. Only fixed identifiers and validated scalars enter C/C++."""

from pathlib import Path
import hashlib
from mcu_clocks import hal_clock
import mcu_hal
import mcu_avr
import mcu_pico
import mcu_advanced
import mcu_idf
import mcu_ports
import mcu_parts
import json
from mcu_devices import BOARDS
from mcu_model import decode, validate, timer, AUX, DISPLAYS, COMPONENTS


def symbol(pin, c):
    return "BF_" + (c["label"] or "PIN_" + pin).upper()


def value(p):
    return p[2:] if p.startswith("IO") else p[1:] if p.startswith("D") else p


def token(d):
    spec = {k: v for k, v in d.items() if k not in ("created", "modified")}
    return hashlib.sha256(json.dumps(spec, sort_keys=True).encode()).hexdigest()[:16]


def files(d):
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
        out["src/main.cpp"] = arduino(d, b)
    elif fw == "AVR C":
        ini = ini.split("framework =")[0]
        out["src/main.c"] = mcu_avr.generate(d, b, symbol)
    elif fw == "ESP-IDF":
        out["CMakeLists.txt"] = (
            "cmake_minimum_required(VERSION 3.16)\ninclude($ENV{IDF_PATH}/tools/cmake/project.cmake)\nproject(bench_mcu)\n"
        )
        out["src/CMakeLists.txt"] = 'idf_component_register(SRCS "main.c" INCLUDE_DIRS ".")\n'
        out["sdkconfig.defaults"] = f"CONFIG_ESP_DEFAULT_CPU_FREQ_MHZ_{b.mhz}=y\n"
        out["src/main.c"] = idf(d)
    else:
        out["src/main.c"] = hal(d, b)
    if b.family == "ESP":
        ini = mcu_idf.flash(d, b, out, ini)
    if fw != "Pico SDK":
        out["platformio.ini"] = ini
    out["src/user.h"] = (
        "#pragma once\nstatic void user_setup(void) {}\nstatic void user_loop(void) {}\n"
    )
    return out


def pwm_channels(d):
    return {p: i for i, p in enumerate(sorted(p for p, c in d["pins"].items() if c["mode"] == "PWM"))}


def arduino(d, b):
    head = ["#include <Arduino.h>"]
    if d["diagnostic"] and d["board"].startswith("esp32-s3-devkitc-1-n"):
        head.append("#include <soc/esp32s3/spiram.h>")
    if d["diagnostic"] and b.family in ("STM32", "Nucleo", "Renesas RA4M1", "SAM3X", "Nordic"):
        head.append("#include <malloc.h>")
    if b.family == "Nordic":
        head.append("#include <Adafruit_TinyUSB.h>")
    init = []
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
            mcu_idf.twai(head, init, *pins, hz)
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
            init.extend(
                [
                    f"ledcSetup({ch}, {d['system'].get('pwm_hz',5000)}, 8);",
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
        if c["type"] in ("I2C LCD", "OLED display"):
            head.append(f"constexpr uint8_t bf_address_{i} = {int(c['value'],0)};")
        mcu_parts.generate(i, c, head, init, d)
    if d["diagnostic"]:
        head.append(diagnostics(d))
    service = mcu_ports.arduino(d, head, init)
    head.append('#include "user.h"')
    init.append("user_setup();")
    loop = "bf_poll(); " if d["diagnostic"] else ""
    return (
        "\n".join(head)
        + "\n\nvoid setup() {\n  "
        + "\n  ".join(init)
        + "\n}\n\nvoid loop() { "
        + service
        + loop
        + "user_loop(); }\n"
    )


def idf(d):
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
        loop = "bf_poll(); " + loop
    return (
        "\n".join(code)
        + '\n#include "user.h"\nvoid app_main(void) {\n  '
        + "\n  ".join(init)
        + "\n  user_setup();\n  for (;;) { "
        + loop
        + " }\n}\n"
    )


def hal(d, b):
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
    return (
        "\n".join(code)
        + '\n#include "user.h"\nint main(void) {\n  '
        + "\n  ".join(init)
        + "\n  user_setup();\n  while (1) { "
        + loop
        + " }\n}\n"
    )


def diagnostics(d):
    out = [
        "static void bf_poll() {",
        "  if (!Serial.available()) return;",
        "  String cmd = Serial.readStringUntil('\\n'); cmd.trim();",
        '  if (cmd == "BF1 HELLO") { Serial.println("BF1 READY '
        + token(d)
        + '"); Serial.println("BF1 CAPS MEMORY"); return; }',
        '  if (!cmd.startsWith("BF1 ' + token(d) + ' ")) return;',
        "  cmd.remove(0, 21);",
    ]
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
            out.append(
                f'  if (cmd.startsWith("{prefix}")) {{ long v=cmd.substring({len(prefix)}).toInt(); if(v>=0 && v<=255) {{ {write}; Serial.println("BF1 OK"); }} return; }}'
            )
    if BOARDS[d["board"]].family == "ESP" and pwm_channels(d):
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


def export(d, folder):
    folder = Path(folder)
    content = files(d)
    manifest = folder / ".bench-generated.json"
    old = {}
    if folder.is_symlink() or (folder.exists() and not manifest.exists() and any(folder.iterdir())):
        raise ValueError("Choose an empty project directory.")
    if manifest.exists():
        old = json.loads(manifest.read_text(encoding="utf8"))
        if not isinstance(old, dict):
            raise ValueError("Invalid generated file list")

    def digest(path):
        return hashlib.sha256(path.read_bytes()).hexdigest()

    if (
        d["framework"] == "ESP-IDF"
        and "sdkconfig.defaults" in old
        and (folder / "sdkconfig.defaults").is_file()
        and (folder / "sdkconfig.defaults").read_text() != content["sdkconfig.defaults"]
    ):
        raise ValueError(
            "Choose a new export folder for changed SDK settings to avoid reusing cached sdkconfig."
        )
    pending = {}
    for name, text in content.items():
        path = folder / name
        if path.is_symlink() or path.parent.is_symlink():
            raise ValueError("Choose a regular output folder.")
        if path.exists():
            if name == "src/user.h":
                continue
            if name == "config.json" and decode(path.read_text(encoding="utf8")) == d:
                pass
            elif old.get(name) != digest(path):
                raise ValueError(f"Preserving {name}. Choose an empty export directory.")
        pending[path] = text
    if set(old) - set(content) or manifest.is_symlink():
        raise ValueError("Choose a fresh folder for this framework.")
    for path, text in pending.items():
        path.parent.mkdir(exist_ok=True, parents=True)
        path.write_text(text, encoding="utf8")
    manifest.write_text(
        json.dumps({n: digest(folder / n) for n in content if n != "src/user.h"}), encoding="utf8"
    )
    return folder
