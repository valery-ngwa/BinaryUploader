"""Native Pico SDK projects and family-checked BOOTSEL upload."""

import os
import shutil
import struct
import sys
from pathlib import Path

import mcu_logic


def pwm(clock, hz, bits):
    """Return hardware divider in sixteenths and the achieved PWM frequency."""
    if not 8 <= bits <= 15 or not 0 <= hz <= 1000000:
        raise ValueError("Choose 8-15 PWM bits and a frequency from 0 to 1000000 Hz.")
    base = clock * 1000000 / (1 << bits)
    divider = round(base * 16 / hz) if hz else 16
    if not 16 <= divider <= 4095:
        raise ValueError(
            f"At {bits} bits choose {base*16/4095:.2f} to {base:.2f} Hz, or 0 for full speed."
        )
    return divider, base * 16 / divider


def timing(d):
    cfg = d["system"]
    bits = cfg.get("pwm_bits", 8)
    div, actual = pwm(d["clock"], cfg.get("pwm_hz", 0), bits)
    return f"PWM {actual:.3f} Hz at {bits} bits, divider {div/16:g}"


def diagnostics(d, token, symbol):
    """USB CDC command handler. Accept only complete BF1 lines for this configuration."""
    import mcu_logic

    code = [
        "#include <stdio.h>",
        "#include <malloc.h>",
        "#include <string.h>",
        "#include <stdlib.h>",
        "static void bf_command(const char *cmd) {",
        f'  if (!strcmp(cmd,"BF1 HELLO")) {{ puts("BF1 READY {token}"); puts("BF1 CAPS MEMORY"); return; }}',
        f'  const char prefix[]="BF1 {token} ";',
        "  if (strncmp(cmd,prefix,sizeof(prefix)-1)) return;",
        "  cmd+=sizeof(prefix)-1;",
        '  if(!strcmp(cmd,"MEMORY")){ printf("BF1 Build flash=%u Heap allocated=%u bytes\\n",(unsigned)PICO_FLASH_SIZE_BYTES,(unsigned)mallinfo().uordblks); return; }',
    ]
    if mcu_logic.tracing(d):
        code[5] = code[5].replace('puts("BF1 CAPS MEMORY");', 'puts("BF1 CAPS MEMORY"); puts("BF1 CAPS TRACE");')
        code.append('  if (!strcmp(cmd,"TRACE")) { bf_tracing=1; bf_traced=bf_now(); return; }')
        code.insert(4, mcu_logic.TRACE_FLAGS)
    for pin, c in d["pins"].items():
        name = symbol(pin, c)
        mode = c["mode"]
        if mode in ("Input", "Output", "ADC"):
            read = f"gpio_get({name})"
            if mode == "ADC":
                read = "bf_samples[BF_ADC_COUNT-1]" if d["adc_dma"] else f"bf_read_{pin}()"
            code.append(
                f'  if (!strcmp(cmd,"READ {pin}")) {{ printf("BF1 {pin}=%u\\n",(unsigned){read}); return; }}'
            )
        if mode == "Output":
            for op, value in (("HIGH", "1"), ("LOW", "0"), ("TOGGLE", f"!gpio_get_out_level({name})")):
                code.append(
                    f'  if (!strcmp(cmd,"{op} {pin}")) {{ gpio_put({name},{value}); puts("BF1 OK"); return; }}'
                )
        if mode == "PWM":
            import mcu_pwm

            full = mcu_pwm.plan(d, pin).full
            prefix = f"PWM {pin} "
            code.extend(
                [
                    f'  if (!strncmp(cmd,"{prefix}",{len(prefix)})) {{',
                    f"    const char *s=cmd+{len(prefix)};",
                    '    if (*s && strlen(s)<=3 && strspn(s,"0123456789")==strlen(s)) {',
                    "      unsigned v=atoi(s); if (v<=255) {",
                    f'        pwm_set_gpio_level({name}, (({ "255-v" if c["invert"] else "v" })*{full}u+127)/255);',
                    '        puts("BF1 OK"); return; } } }',
                ]
            )
    if "I2C" in d["buses"]:
        code.extend(
            [
                '  if (!strcmp(cmd,"SCAN")) {',
                "    for (unsigned a=8;a<120;a++) { uint8_t b;",
                '      if (i2c_read_timeout_us(i2c0,a,&b,1,false,1500)==1) printf("BF1 I2C=%u\\n",a); }',
                '    puts("BF1 OK"); return; }',
            ]
        )
    for bus in ("UART", "UART1"):
        if bus not in d["buses"] or d["buses"][bus].get("RTS"):
            continue
        u = "uart1" if bus == "UART1" else "uart0"
        code.extend(
            [
                f'  if (!strcmp(cmd,"TEST {bus}")) {{',
                f"    for (int i=0;i<32 && uart_is_readable({u});i++) (void)uart_getc({u});",
                f"    uart_putc_raw({u},0x55);",
                f'    puts(uart_is_readable_within_us({u},100000) && uart_getc({u})==0x55 ? "BF1 {bus} PASS" : "BF1 {bus} FAIL"); return; }}',
            ]
        )
    code.extend(
        [
            '  puts("BF1 ERROR");',
            "}",
            r"""
static void bf_poll(void) {
  static char line[96];
  static unsigned n;
  static bool invalid;
  for (int i=0;i<128;i++) {
    int ch=getchar_timeout_us(0);
    if (ch<0) break;
    if (ch=='\n') {
      line[n]=0;
      if (!invalid) bf_command(line);
      invalid=false;
      n=0;
    } else if (ch!='\r') {
      if (ch<32 || ch>126 || n==sizeof(line)-1) invalid=true;
      else line[n++]=(char)ch;
    }
  }
}
""",
        ]
    )
    return code


def bus_dma(d, out, code, init):
    import mcu_ports

    cfg = d.get("ports", {})
    active = {k: cfg[k] - 1 for k in mcu_ports.PICO_TRANSFERS if cfg.get(k)}
    if not active:
        return
    if not d["adc_dma"]:
        out["CMakeLists.txt"] += "\ntarget_link_libraries(bench hardware_dma)\n"
    code.append('#include "hardware/dma.h"')
    for key, ch in active.items():
        bus, inst, direction = mcu_ports.PICO_TRANSFERS[key]
        kind = inst[:-1]
        tx = direction == "tx"
        bits = d["buses"][bus].get("width", 8) if kind == "spi" else 8
        ctype = f"uint{bits}_t"
        init.append(f"dma_channel_claim({ch});")
        code.append(f"#define BF_{key.upper()}_DMA {ch}")
        target = f"&{kind}_get_hw({inst})->dr"
        dst, src = (target, "data") if tx else ("data", target)
        code.extend(
            [
                f"static inline void bf_config_{key}({'const ' if tx else ''}{ctype} *data, uint32_t count) {{",
                f"  dma_channel_config c=dma_channel_get_default_config({ch});",
                f"  channel_config_set_transfer_data_size(&c,DMA_SIZE_{bits});",
                f"  channel_config_set_read_increment(&c,{int(tx)}); channel_config_set_write_increment(&c,{int(not tx)});",
                f"  channel_config_set_dreq(&c,{kind}_get_dreq({inst},{int(tx)}));",
                f"  dma_channel_configure({ch},&c,{dst},{src},count,false);",
                "}",
            ]
        )
        if kind == "uart":
            code.extend(
                [
                    f"static inline bool bf_{key}_start({'const ' if tx else ''}uint8_t *data,uint32_t count) {{",
                    f"  if(!data || !count || count>0x0fffffff || dma_channel_is_busy({ch})) return false;",
                    f"  bf_config_{key}(data,count); dma_channel_start({ch}); return true;",
                    "}",
                ]
            )
        elif not tx:
            other = active[inst + "_tx"]
            code.extend(
                [
                    f"static inline bool bf_{inst}_start(const {ctype} *tx,{ctype} *rx,uint32_t count) {{",
                    f"  if(!tx || !rx || !count || count>0x0fffffff || dma_channel_is_busy({ch}) || dma_channel_is_busy({other}) || spi_is_busy({inst}) || spi_is_readable({inst})) return false;",
                    f"  bf_config_{inst}_rx(rx,count); bf_config_{inst}_tx(tx,count);",
                    f"  dma_start_channel_mask((1u<<{ch})|(1u<<{other})); return true;",
                    "}",
                ]
            )


def project(d, out, symbol, token):
    key = d["board"]
    out["CMakeLists.txt"] = f"""cmake_minimum_required(VERSION 3.13)
set(PICO_BOARD {key} CACHE STRING "Target board" FORCE)
include("$ENV{{PICO_SDK_PATH}}/external/pico_sdk_import.cmake")
project(bench C CXX ASM)
pico_sdk_init()
add_executable(bench src/main.c)
target_link_libraries(bench pico_stdlib hardware_adc hardware_pwm hardware_uart hardware_i2c hardware_spi hardware_watchdog hardware_sync)
pico_add_extra_outputs(bench)
"""
    out["README.md"] = out["README.md"].replace(
        "Run pio run.",
        "Set PICO_SDK_PATH and use cmake -S . -B build -G Ninja followed by cmake --build build. Output is build/bench.uf2.",
    )
    code = ['#include "pico/stdlib.h"'] + [
        f'#include "hardware/{k}.h"' for k in ("adc", "pwm", "uart", "i2c", "spi")
    ]
    init = []
    cfg = d.get("ports", {})
    if cfg.get("rtc"):
        import mcu_ports

        t = mcu_ports.seed(d)
        out["CMakeLists.txt"] += "\ntarget_link_libraries(bench hardware_rtc)\n"
        code.extend(
            [
                '#include "hardware/rtc.h"',
                "static inline bool bf_rtc_read(datetime_t *value) { return rtc_get_datetime(value); }",
            ]
        )
        init.extend(
            [
                "if(!rtc_running()) { rtc_init();",
                f"datetime_t seed={{.year={t.year},.month={t.month},.day={t.day},.dotw={t.isoweekday()%7},.hour={t.hour},.min={t.minute},.sec={t.second}}};",
                'if(!rtc_set_datetime(&seed)) panic("Invalid RTC date");',
                "sleep_us(100); }",
            ]
        )
    bus_dma(d, out, code, init)
    channel = cfg.get("adc_channel", 0) - 1
    settings = d["system"]
    bits = settings.get("pwm_bits", 8)
    divider, _ = pwm(d["clock"], settings.get("pwm_hz", 0), bits)
    watchdog = settings.get("watchdog", 0)
    events = {
        "RISING": "GPIO_IRQ_EDGE_RISE",
        "FALLING": "GPIO_IRQ_EDGE_FALL",
        "CHANGE": "GPIO_IRQ_EDGE_RISE | GPIO_IRQ_EDGE_FALL",
    }
    handlers = []
    irq_init = []
    loop = ["user_loop();"]
    needs = ["hardware_flash"] * bool(mcu_logic.kept(d)) + ["hardware_powman"] * any(s["mode"] == "Deep" for s in mcu_logic.sleeps(d))
    if needs:
        out["CMakeLists.txt"] += f"\ntarget_link_libraries(bench {' '.join(needs)})\n"
    if watchdog:
        code.append('#include "hardware/watchdog.h"')
        loop.append("watchdog_update();")
    if settings.get("sleep"):
        code.append('#include "hardware/sync.h"')
        loop.append("__wfi();")
    loop.append("tight_loop_contents();")
    if any(c["mode"] == "ADC" for c in d["pins"].values()):
        init.append("adc_init();")
    for name, bus in d["buses"].items():
        peripheral = name.removesuffix("1")
        instance = int(name.endswith("1"))
        k = peripheral.lower()
        init.append(f"{k}_init({k}{instance},{bus['rate']});")
        for p in bus["pins"]:
            init.append(f"gpio_set_function({p[2:]},GPIO_FUNC_{peripheral});")
        if peripheral == "UART":
            data, parity, stop = bus.get("format", "8N1")
            parity = {"N": "NONE", "E": "EVEN", "O": "ODD"}[parity]
            init.append(f"uart_set_format(uart{instance},{data},{stop},UART_PARITY_{parity});")
            if bus.get("RTS"):
                init.extend(
                    [
                        f"gpio_set_function({bus['RTS'][2:]}, GPIO_FUNC_UART);",
                        f"gpio_set_function({bus['CTS'][2:]}, GPIO_FUNC_UART);",
                        f"uart_set_hw_flow(uart{instance},true,true);",
                    ]
                )
        if peripheral == "I2C" and bus.get("pullups"):
            init.extend(f"gpio_pull_up({p[2:]});" for p in bus["pins"])
        if peripheral == "SPI":
            mode = bus.get("mode", 0)
            init.append(
                f"spi_set_format(spi{instance},{bus.get('width',8)},SPI_CPOL_{mode>>1},SPI_CPHA_{mode&1},SPI_MSB_FIRST);"
            )
    for p, c in d["pins"].items():
        n = int(p[2:])
        s = symbol(p, c)
        code.append(f"#define {s} {n}")
        if c["mode"] == "ADC":
            init.append(f"adc_gpio_init({s});")
            if d["adc_dma"]:
                out["CMakeLists.txt"] = out["CMakeLists.txt"].replace(
                    "hardware_adc ", "hardware_adc hardware_dma "
                )
                code.extend(
                    [
                        '#include "hardware/dma.h"',
                        f"#define BF_ADC_COUNT {settings.get('adc_count',128)}",
                        "static uint16_t bf_samples[BF_ADC_COUNT];",
                        "static int bf_adc_dma;",
                        "static void bf_capture(void) {",
                        "  adc_fifo_drain();",
                        "  dma_channel_config cfg=dma_channel_get_default_config(bf_adc_dma);",
                        "  channel_config_set_transfer_data_size(&cfg,DMA_SIZE_16);",
                        "  channel_config_set_read_increment(&cfg,false); channel_config_set_write_increment(&cfg,true);",
                        "  channel_config_set_dreq(&cfg,DREQ_ADC);",
                        "  dma_channel_configure(bf_adc_dma,&cfg,bf_samples,&adc_hw->fifo,BF_ADC_COUNT,true);",
                        "  adc_run(true); dma_channel_wait_for_finish_blocking(bf_adc_dma);",
                        "  adc_run(false); adc_fifo_drain();",
                        "}",
                    ]
                )
                init.extend(
                    [
                        f"adc_select_input({n-26});",
                        "adc_fifo_setup(true,true,1,false,false);",
                        f"adc_set_clkdiv({48000000//settings.get('adc_hz',10000)-1}.0f);",
                        (
                            "bf_adc_dma=dma_claim_unused_channel(true);"
                            if channel < 0
                            else f"dma_channel_claim({channel}); bf_adc_dma={channel};"
                        ),
                    ]
                )
                loop.insert(0, "bf_capture();")
                continue
            code.append(
                f"static inline uint16_t bf_read_{p}(void) {{ adc_select_input({n-26}); uint32_t sum=0; for(int i=0;i<{c['samples']};i++) sum+=adc_read(); return sum/{c['samples']}; }}"
            )
        elif c["mode"] == "PWM":
            v = 255 - c["duty"] if c["invert"] else c["duty"]
            level = round(v * (1 << bits) / 255)
            pin_bits, pin_divider = bits, divider
            if "pwm" in c:
                import mcu_pwm

                own = mcu_pwm.plan(d, p)
                pin_bits, pin_divider = own.bits, round(own.divider * 16)
                level = mcu_pwm.electrical(c, own)
            init.extend(
                [
                    f"gpio_set_function({s},GPIO_FUNC_PWM);",
                    f"pwm_set_clkdiv_int_frac(pwm_gpio_to_slice_num({s}),{pin_divider//16},{pin_divider%16});",
                    f"pwm_set_wrap(pwm_gpio_to_slice_num({s}),{(1<<pin_bits)-1});",
                    f"pwm_set_gpio_level({s},{level});",
                    f"pwm_set_enabled(pwm_gpio_to_slice_num({s}),true);",
                ]
            )
        else:
            init.append(f"gpio_init({s});")
            if c["mode"] == "Output":
                init.extend(
                    [f"gpio_put({s},{int(c['initial']=='HIGH')});", f"gpio_set_dir({s},GPIO_OUT);"]
                )
            else:
                init.append(f"gpio_set_dir({s},GPIO_IN);")
                if c["pull"] != "Floating":
                    init.append(f"gpio_pull_{c['pull'].lower()}({s});")
                if c["irq"] != "None":
                    code.append(f"static volatile uint32_t edges_{p};")
                    handlers.append(f"case {s}: {{")
                    if c["debounce"]:
                        handlers.extend(
                            [
                                "static uint32_t last; uint32_t now=time_us_32();",
                                f"if (edges_{p} && now-last < {c['debounce']*1000}u) break; last=now;",
                            ]
                        )
                    handlers.append(f"++edges_{p}; break; }}")
                    irq_init.append(
                        f"gpio_set_irq_enabled_with_callback({s},{events[c['irq']]},true,bf_edge);"
                    )
    if handlers:
        code.extend(
            [
                "static void bf_edge(uint gpio,uint32_t events) { (void)events; switch(gpio) {",
                *handlers,
                "default: break; } }",
            ]
        )
        init.extend(irq_init)
    if d["diagnostic"]:
        out["CMakeLists.txt"] += "pico_enable_stdio_uart(bench 0)\npico_enable_stdio_usb(bench 1)\n"
        code.extend(diagnostics(d, token, symbol))
        init.append("stdio_init_all();")
        loop.insert(loop.index("user_loop();"), "bf_poll();")
    elif any(k["bus"] == "USB" for k in d.get("links", [])):
        out["CMakeLists.txt"] += "\npico_enable_stdio_uart(bench 0)\npico_enable_stdio_usb(bench 1)\n"
        code.append("#include <stdio.h>")
        init.append("stdio_init_all(); stdio_set_translate_crlf(&stdio_usb, false);")
        code.append('#include "pico/stdio_usb.h"')
    if watchdog:
        init.append(f"watchdog_enable({watchdog},true);")
    import mcu_logic_c
    from mcu_devices import BOARDS

    after, events = mcu_logic_c.attach(d, BOARDS[key], out, code, init, symbol)
    if events:
        loop.insert(loop.index("user_loop();"), events.strip())
    out["src/main.c"] = "\n".join(
        code
        + ['#include "user.h"', *after, "int main(void) {"]
        + ["  " + x for x in init]
        + ["  user_setup();", "  while (true) { " + " ".join(loop) + " }", "}", ""]
    )


KIT = (
    Path(sys.executable).parent
    if getattr(sys, "frozen", False)
    else Path(__file__).resolve().parents[1] / "build"
) / "pico-kit"


def bundled():
    return (KIT / ".bench-pico").is_file() and (KIT / "sdk/external/pico_sdk_import.cmake").is_file()


def locations(sdk="", picotool=""):
    if bundled():
        return sdk or str(KIT / "sdk"), picotool or str(KIT / "picotool")
    return sdk or os.getenv("PICO_SDK_PATH", ""), picotool


def environment(sdk):
    env = dict(os.environ, PICO_SDK_PATH=Path(sdk).as_posix())
    if bundled():
        dirs = [KIT / name for name in ("cmake/bin", "ninja", "arm/bin", "python", "picotool")]
        env["PATH"] = os.pathsep.join([*(str(p) for p in dirs), env.get("PATH", "")])
        env["PICO_TOOLCHAIN_PATH"] = (KIT / "arm").as_posix()
        for key in (
            "PYTHONPATH",
            "PYTHONHOME",
            "PICO_PLATFORM",
            "PICO_COMPILER",
            "PICO_TINYUSB_PATH",
            "PICO_SDK_FETCH_FROM_GIT_PATH",
        ):
            env.pop(key, None)
    return env


def tools():
    if bundled():
        return {
            name: str(KIT / path) if (KIT / path).is_file() else None
            for name, path in (
                ("cmake", "cmake/bin/cmake.exe"),
                ("ninja", "ninja/ninja.exe"),
                ("arm-none-eabi-gcc", "arm/bin/arm-none-eabi-gcc.exe"),
                ("python", "python/python.exe"),
            )
        }

    result = {}
    for exe in ("cmake", "ninja", "arm-none-eabi-gcc", "python"):
        path = shutil.which(exe)
        if not path and exe == "python":
            path = shutil.which("python3")
        result[exe] = path
    return result


def commands(folder, key, sdk, picotool):
    if not sdk or not (Path(sdk) / "external/pico_sdk_import.cmake").is_file():
        raise ValueError("Select a Pico SDK folder in Device > Pico SDK settings.")
    found = tools()
    missing = [exe for exe, path in found.items() if not path]
    if missing:
        if bundled():
            raise ValueError("Repair the Pico kit with Windows Setup. Missing " + ", ".join(missing))
        raise ValueError("Add " + ", ".join(missing) + " to PATH and restart Bench Flasher.")
    build = Path(folder) / ("build-" + key)
    if bundled():
        build = Path(folder) / ("build-" + key + "-kit")
    args = [
        found["cmake"],
        "-S",
        str(folder),
        "-B",
        str(build),
        "-G",
        "Ninja",
        "-DPICO_SDK_PATH=" + Path(sdk).as_posix(),
    ]
    if bundled():
        args.extend(
            [
                "--fresh",
                "-DCMAKE_MAKE_PROGRAM=" + Path(found["ninja"]).as_posix(),
                "-DPython3_EXECUTABLE=" + Path(found["python"]).as_posix(),
                "-DPICO_TOOLCHAIN_PATH=" + (KIT / "arm").as_posix(),
                "-DFETCHCONTENT_FULLY_DISCONNECTED=ON",
            ]
        )
    if picotool:
        if not (Path(picotool) / "picotoolConfig.cmake").is_file():
            raise ValueError("Choose the picotool folder containing picotoolConfig.cmake.")
        args.append("-Dpicotool_DIR=" + Path(picotool).as_posix())
    return [args, [found["cmake"], "--build", str(build), "--parallel", "4"]], build / "bench.uf2"


def target(drive, key):
    if not drive.is_dir():
        return False
    try:
        info = (drive / "INFO_UF2.TXT").read_text(errors="replace")
    except OSError:
        return False
    ids = [line.partition(":")[2].strip() for line in info.splitlines() if line.startswith("Board-ID:")]
    return key in ("pico", "pico2") and ids == ["RPI-RP2" if key == "pico" else "RP2350"]


def build(app, folder, key, upload):
    sdk, tool = locations(app.pico_sdk, app.picotool)
    cmds, image = commands(folder, key, sdk, tool)
    env = environment(sdk)
    drive = None
    if upload:
        from tkinter import filedialog

        selected = filedialog.askdirectory(title="Select matching BOOTSEL drive root", parent=app.root)
        if not selected:
            return
        drive = Path(selected)
        if drive != Path(drive.anchor) or not target(drive, key):
            raise ValueError("Select a matching Pico BOOTSEL drive root.")

    def work():
        for command in cmds:
            status, _ = app.run_command(command, env=env)
            if status:
                raise RuntimeError("Pico SDK build failed. See Build output.")
        payload = image.read_bytes()
        verify(payload, key)
        if drive:
            if not app.ask_from_worker(
                "Flash firmware", f"Replace firmware on {key} at {drive} with {image}?"
            ):
                raise app.core.Cancelled("Upload cancelled.")
            if not target(drive, key):
                raise RuntimeError("BOOTSEL target changed.")
            if app.job:
                app.job.check()
            with (drive / "UPDATE.UF2").open("xb") as dst:
                dst.write(payload)
            return "UF2 copied. Check that the board restarted."
        return f"Built {image} ({len(payload)} bytes)"

    app.begin("Pico SDK", f"\nBuilding {key} in {folder}\n", work, uses_port=upload)


def verify(payload, key):
    """Validate the contiguous flash image emitted by picotool for this project."""
    if key not in ("pico", "pico2") or not payload or len(payload) % 512:
        raise ValueError("Invalid UF2 length or target.")
    family = 0xE48BFF56 if key == "pico" else 0xE48BFF59
    pages = len(payload) // 512
    start = 0
    for index in range(pages):
        offset = index * 512
        a, b, flags, addr, n, i, total, device = struct.unpack_from("<8I", payload, offset)
        if (a, b, n, struct.unpack_from("<I", payload, offset + 508)[0]) != (
            0x0A324655,
            0x9E5D5157,
            256,
            0x0AB16F30,
        ):
            raise ValueError("Invalid UF2 block.")
        # picotool emits the RP2350-E10 compatibility block before secure Arm images.
        if (
            key == "pico2"
            and index == 0
            and (flags, addr, i, total, device) == (0xA000, 0x10FFFF00, 0, 2, 0xE48BFF57)
        ):
            start = 1
            continue
        if (flags, addr, i, total, device) != (
            0x2000,
            0x10000000 + 256 * (index - start),
            index - start,
            pages - start,
            family,
        ):
            raise ValueError("Unexpected UF2 target, address or block order.")
    if not 0 < pages - start <= ((2 if key == "pico" else 4) * 1024 * 1024) // 256:
        raise ValueError("UF2 payload exceeds board flash or is empty.")
