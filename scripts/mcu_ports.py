"""Optional board-specific resources and startup routines."""

ETH = {
    "IO0": "RMII REF_CLK",
    "IO18": "MDIO",
    "IO23": "MDC",
    "IO19": "TXD0",
    "IO22": "TXD1",
    "IO21": "TX_EN",
    "IO25": "RXD0",
    "IO26": "RXD1",
    "IO27": "CRS_DV",
}
SD = {"IO14": "SDIO CLK", "IO15": "SDIO CMD", "IO2": "SDIO D0"}
USB = {"IO19": "USB D-", "IO20": "USB D+"}


# (bus, direction, F103 DMA1 channel, F401 controller, stream choices, request)
TRANSFERS = {
    "spi_rx": ("SPI", "RX", 2, 2, (0, 2), 3),
    "spi_tx": ("SPI", "TX", 3, 2, (3, 5), 3),
    "uart_tx": ("UART", "TX", 4, 2, (7,), 4),
    "i2c_rx": ("I2C", "RX", 7, 1, (0, 5), 1),
    "i2c_tx": ("I2C", "TX", 6, 1, (6, 7), 1),
}


def dma_routes(d):
    if d["framework"] != "STM32Cube":
        return {}
    f1 = d["board"] == "bluepill_f103c8"
    cfg = d.get("ports", {})
    routes = {}
    if d["adc_dma"]:
        routes["ADC1"] = (
            ("DMA1_Channel1", None)
            if f1
            else ("DMA2_Stream4" if cfg.get("adc_stream") else "DMA2_Stream0", 0)
        )
    if d["buses"].get("UART", {}).get("dma"):
        routes["UART RX"] = (
            ("DMA1_Channel5", None)
            if f1
            else ("DMA2_Stream5" if cfg.get("uart_stream") else "DMA2_Stream2", 4)
        )
    for k, (bus, direction, ch, controller, streams, request) in TRANSFERS.items():
        idx = cfg.get(k, 0)
        if 1 <= idx <= (1 if f1 else len(streams)):
            routes[bus + " " + direction] = (
                (f"DMA1_Channel{ch}", None)
                if f1
                else (f"DMA{controller}_Stream{streams[idx-1]}", request)
            )
    return routes


def resolve_dma(d):
    """Minimize changes to selected streams, preserving enabled transfers."""
    from itertools import product

    cfg = d.get("ports", {})
    if d["board"] != "blackpill_f401cc" or d["framework"] != "STM32Cube":
        return cfg.copy()
    keys = [
        k
        for k in ("adc_stream", "uart_stream", "spi_rx", "spi_tx")
        if (
            d["adc_dma"]
            if k == "adc_stream"
            else d["buses"].get("UART", {}).get("dma") if k == "uart_stream" else cfg.get(k)
        )
    ]
    best = None
    for values in product(*[(0, 1) if k.endswith("_stream") else (1, 2) for k in keys]):
        trial = {**cfg, **dict(zip(keys, values))}
        routes = [route for route, _ in dma_routes(dict(d, ports=trial)).values()]
        score = sum(cfg.get(k, 0) != trial[k] for k in keys)
        if len(routes) == len(set(routes)) and (best is None or score < best[0]):
            best = (score, trial)
    if best is None:
        raise ValueError("No free DMA stream combination.")
    return {k: v for k, v in best[1].items() if v}


PICO_TRANSFERS = {
    f"{inst}_{direction}": (bus, inst, direction)
    for bus, inst in (("SPI", "spi0"), ("SPI1", "spi1"), ("UART", "uart0"), ("UART1", "uart1"))
    for direction in ("tx", "rx")
}


def pico_assign(d):
    """Keep the first owner of each fixed channel and move duplicate assignments."""
    cfg = d.get("ports", {}).copy()
    keys = ["adc_channel", *PICO_TRANSFERS]
    free = [i for i in range(1, 13) if all(cfg.get(k) != i for k in keys)]
    used = set()
    for k in keys:
        if not cfg.get(k):
            continue
        if cfg[k] in used:
            cfg[k] = free.pop(0)
        used.add(cfg[k])
    return cfg


AVR_COMPARE = {
    "uno": ("D9", "D10"),
    "nanoatmega328": ("D9", "D10"),
    "pro16MHzatmega328": ("D9", "D10"),
    "megaatmega2560": ("D11", "D12"),
}
PDC = {"UART1": "USART0", "UART2": "USART1", "UART3": "USART3"}


def compare_init(d):
    choice = d.get("ports", {}).get("compare", 0)
    if not choice:
        return []
    bit = (5 if d["board"] == "megaatmega2560" else 1) + choice - 1
    reg = "COM1A0" if choice == 1 else "COM1B0"
    return [f"DDRB |= _BV({bit});", "OCR1B=OCR1A;", f"TCCR1A=_BV({reg});"]


def options(d):
    key, fw = d["board"], d["framework"]
    if key in AVR_COMPARE:
        a, b = AVR_COMPARE[key]
        return {"compare": ("Off", "OC1A / " + a, "OC1B / " + b)}
    if fw == "Arduino":
        if key == "uno_r4_minima":
            return {
                "rtc": ("Off", "Hardware RTC"),
                "dac_dtc": ("Off", "Sine 100 Hz", "Sine 1 kHz", "Saw 100 Hz", "Square 100 Hz"),
                "can": ("Off", "125 kbit/s", "250 kbit/s", "500 kbit/s"),
            }
        if key == "due":
            return {
                "rtc": ("Off", "Hardware RTC"),
                **{bus.lower() + "_pdc": ("Off", "TX", "RX", "TX and RX") for bus in PDC},
            }
        if key.startswith("nucleo_"):
            return {"timer6": ("Off", "1 Hz", "10 Hz", "100 Hz", "1000 Hz")}
        if key == "adafruit_feather_nrf52840":
            return {"spim": ("SPIM3", "SPIM2"), "wdt": ("Off", "2 seconds", "4 seconds", "8 seconds")}
        if key in ("leonardo", "micro"):
            return {
                "oc3": ("Off", "100 Hz", "500 Hz", "1 kHz", "10 kHz"),
                "wdt": ("Off", "2 seconds", "4 seconds", "8 seconds"),
            }
        if key == "nodemcuv2":
            return {"ticker": ("Off", "1 Hz", "10 Hz", "100 Hz")}
        if key == "uno_pic32":
            return {"core_timer": ("Off", "1 Hz", "10 Hz", "100 Hz", "1000 Hz")}
    if fw == "ESP-IDF":
        if key == "esp32dev":
            return {
                "spi_channel": ("Auto", "Channel 1", "Channel 2"),
                "ethernet": ("Off", "LAN8720 address 0", "LAN8720 address 1"),
                "sdio": ("Off", "1-bit slot 1"),
            }
        if key.startswith("esp32-s3-") or key == "esp32-s2-saola-1":
            return {"usb": ("Off", "USB host")}
    if fw == "Pico SDK":
        opts = {"adc_channel": ("Auto",) + tuple(str(i) for i in range(12))}
        for k in PICO_TRANSFERS:
            opts[k] = ("Off",) + tuple(str(i) for i in range(12))
        if key == "pico":
            opts["rtc"] = ("Off", "Hardware RTC")
        return opts
    if fw == "STM32Cube":
        f1 = key == "bluepill_f103c8"
        opts = (
            {}
            if f1
            else {"adc_stream": ("Stream 0", "Stream 4"), "uart_stream": ("Stream 2", "Stream 5")}
        )
        for k, (_, _, ch, controller, streams, _) in TRANSFERS.items():
            opts[k] = (
                ("Off", f"DMA1 channel {ch}")
                if f1
                else ("Off",) + tuple(f"DMA{controller} stream {s}" for s in streams)
            )
        opts["i2c_duty"] = ("2:1", "16:9")
        opts["i2c_bits"] = ("7 bits", "10 bits")
        return opts
    return {}


def pins(d):
    cfg = d.get("ports", {})
    compare = cfg.get("compare")
    if d["board"] in AVR_COMPARE and compare in (1, 2):
        return {AVR_COMPARE[d["board"]][compare - 1]: "Timer1 OC1" + ("A" if compare == 1 else "B")}
    return {
        p: v
        for k, group in (
            ("ethernet", ETH),
            ("sdio", SD),
            ("usb", USB),
            ("oc3", {"D5": "Timer3 OC3A"}),
            ("dac_dtc", {"A0": "DAC / timer DTC"}),
            ("can", {"D4": "CAN TX", "D5": "CAN RX"}),
        )
        if cfg.get(k)
        for p, v in group.items()
    }


def seed(d):
    from datetime import datetime

    return datetime.strptime(d.get("rtc_utc", str(d.get("created", ""))[:19]), "%Y-%m-%dT%H:%M:%S")


def validate(d, error, result):
    if d.get("ports", {}).get("rtc"):
        try:
            if not 2000 <= seed(d).year <= 2099:
                raise ValueError
        except (TypeError, ValueError):
            error("", "Enter UTC as YYYY-MM-DDTHH:MM:SS (2000-2099).")
    cfg = d.get("ports", {})
    choices = options(d)
    if any(k not in choices or v not in range(len(choices[k])) for k, v in cfg.items()):
        error("", "Unsupported peripheral or DMA route.")
    if d["framework"] == "Pico SDK":
        used = {}
        for k in ["adc_channel", *PICO_TRANSFERS]:
            if not cfg.get(k):
                continue
            if k in PICO_TRANSFERS and PICO_TRANSFERS[k][0] not in d["buses"]:
                error("", "Enable " + PICO_TRANSFERS[k][0] + " before setting " + k + " DMA.")
            if cfg[k] in used:
                error("", f"DMA channel {cfg[k]-1} conflict between {used[cfg[k]]} and {k}.")
            used[cfg[k]] = k
        for spi in ("spi0", "spi1"):
            if bool(cfg.get(spi + "_tx")) != bool(cfg.get(spi + "_rx")):
                error("", spi + " requires both TX and RX DMA channels.")
        if d["diagnostic"] and any(cfg.get(k) for k in PICO_TRANSFERS if k.startswith("uart")):
            error("", "Disable loopback diagnostics before using UART DMA.")
    if cfg.get("compare") and not d["system"].get("timer_hz"):
        error("", "Enable Timer1 before assigning its compare output.")
    if cfg.get("dac_dtc"):
        if any(pin["mode"] == "PWM" for pin in d["pins"].values()):
            error("", "Free PWM timers before using the DAC waveform.")
        result.append(
            (
                "Warning",
                "A0",
                "DAC waveform starts at boot. Check the load and voltage before connecting.",
            )
        )
    for bus, unit in PDC.items():
        if cfg.get(bus.lower() + "_pdc"):
            if bus not in d["buses"]:
                error("", f"Enable {bus} before routing {unit} PDC.")
            if d["diagnostic"]:
                error("", "Disable serial diagnostics before assigning PDC.")
            result.append(
                ("Warning", "", unit + " PDC owns this serial port. Avoid Serial reads and writes.")
            )
    if cfg.get("spim") and "SPI" not in d["buses"]:
        error("", "Enable SPI before choosing an EasyDMA instance.")
    if cfg.get("spi_channel") and not d["buses"].get("SPI", {}).get("dma"):
        error("", "Enable SPI DMA before choosing a channel.")
    if cfg.get("spi_rx") and not cfg.get("spi_tx"):
        error("", "SPI master DMA reception requires TX DMA to clock the transfer.")
    owners = {}
    for signal, (route, _) in dma_routes(d).items():
        if route in owners:
            error("", f"{route} conflict between {owners[route]} and {signal}. Choose another stream.")
        owners[route] = signal
    for k, (bus, *_) in TRANSFERS.items():
        if cfg.get(k) and bus not in d["buses"]:
            error("", f"Enable {bus} before selecting {k} DMA.")
    if cfg.get("i2c_duty") and d["buses"].get("I2C", {}).get("rate", 0) <= 100000:
        error("", "I2C 16:9 duty requires fast mode above 100 kHz.")
    if cfg.get("i2c_bits") and "I2C" not in d["buses"]:
        error("", "Enable I2C before choosing 10-bit addressing.")
    if cfg.get("adc_stream") or cfg.get("adc_channel"):
        if not d["adc_dma"]:
            error("", "Enable ADC DMA before selecting a route.")
    if cfg.get("uart_stream") and not d["buses"].get("UART", {}).get("dma"):
        error("", "Enable UART receive DMA before selecting a stream.")
    if cfg.get("usb") or cfg.get("ethernet") or cfg.get("sdio"):
        if d["system"].get("sleep"):
            error("", "Disable timed sleep before using host peripherals.")
    for k, msg in (
        ("ethernet", "LAN8720 needs external 50 MHz REF_CLK on IO0 after boot strap sampling."),
        ("sdio", "SDIO needs external pull-ups. Verify IO2 and IO15 boot levels."),
        (
            "usb",
            "Use the UART bridge for flashing. Supply current-limited USB VBUS and prevent backfeeding.",
        ),
        ("rtc", "The RTC uses the compiled UTC seed. Due reseeds on each setup."),
        (
            "can",
            "CAN requires an external transceiver on D4 TX and D5 RX and appropriate bus termination.",
        ),
        (
            "wdt",
            "A blocked loop can trigger a watchdog reset. Check bootloader support before flashing.",
        ),
        ("timer6", "TIM6 is reserved for periodic ticks. Do not reuse it in libraries or custom code."),
    ):
        if cfg.get(k):
            result.append(("Warning", "", msg))


def idf(d, code, init):
    cfg = d.get("ports", {})
    if cfg.get("ethernet"):
        code.extend(
            [
                '#include "esp_eth.h"',
                '#include "esp_netif.h"',
                '#include "esp_event.h"',
                '#include "esp_eth_netif_glue.h"',
                "static esp_eth_handle_t bf_eth;",
                "static esp_netif_t *bf_netif;",
            ]
        )
        init.extend(
            [
                "ESP_ERROR_CHECK(esp_netif_init());",
                "ESP_ERROR_CHECK(esp_event_loop_create_default());",
                "esp_netif_config_t net=ESP_NETIF_DEFAULT_ETH(); bf_netif=esp_netif_new(&net);",
                "eth_mac_config_t mac_cfg=ETH_MAC_DEFAULT_CONFIG();",
                "eth_esp32_emac_config_t emac=ETH_ESP32_EMAC_DEFAULT_CONFIG();",
                "emac.clock_config.rmii.clock_mode=EMAC_CLK_EXT_IN; emac.clock_config.rmii.clock_gpio=EMAC_CLK_IN_GPIO;",
                "eth_phy_config_t phy_cfg=ETH_PHY_DEFAULT_CONFIG();",
                f"phy_cfg.phy_addr={cfg['ethernet']-1}; phy_cfg.reset_gpio_num=-1;",
                "esp_eth_mac_t *mac=esp_eth_mac_new_esp32(&emac,&mac_cfg);",
                "esp_eth_phy_t *phy=esp_eth_phy_new_lan87xx(&phy_cfg);",
                "ESP_ERROR_CHECK(bf_netif && mac && phy ? ESP_OK : ESP_ERR_NO_MEM);",
                "esp_eth_config_t eth=ETH_DEFAULT_CONFIG(mac,phy);",
                "ESP_ERROR_CHECK(esp_eth_driver_install(&eth,&bf_eth));",
                "ESP_ERROR_CHECK(esp_netif_attach(bf_netif,esp_eth_new_netif_glue(bf_eth)));",
                "ESP_ERROR_CHECK(esp_eth_start(bf_eth));",
            ]
        )
    if cfg.get("sdio"):
        code.extend(
            [
                '#include "driver/sdmmc_host.h"',
                '#include "sdmmc_cmd.h"',
                "static sdmmc_card_t bf_card;",
                "static esp_err_t bf_sdio_status;",
                "static uint8_t bf_cccr_revision;",
            ]
        )
        init.extend(
            [
                "sdmmc_host_t host=SDMMC_HOST_DEFAULT(); host.slot=SDMMC_HOST_SLOT_1; host.flags=SDMMC_HOST_FLAG_1BIT; host.max_freq_khz=SDMMC_FREQ_DEFAULT;",
                "sdmmc_slot_config_t slot=SDMMC_SLOT_CONFIG_DEFAULT(); slot.width=1;",
                "ESP_ERROR_CHECK(sdmmc_host_init()); ESP_ERROR_CHECK(sdmmc_host_init_slot(host.slot,&slot));",
                "bf_sdio_status=sdmmc_card_init(&host,&bf_card);",
                "if(bf_sdio_status==ESP_OK) bf_sdio_status=bf_card.is_sdio ? sdmmc_io_read_byte(&bf_card,0,0,&bf_cccr_revision) : ESP_ERR_NOT_SUPPORTED;",
            ]
        )
    if cfg.get("usb"):
        code.extend(
            [
                '#include "usb/usb_host.h"',
                '#include "esp_intr_alloc.h"',
                "static void bf_usb_events(void *arg) { for (;;) { uint32_t flags; ESP_ERROR_CHECK(usb_host_lib_handle_events(portMAX_DELAY,&flags)); } }",
                "static inline int bf_usb_addresses(uint8_t *addresses, int capacity) { int count=0; return usb_host_device_addr_list_fill(capacity,addresses,&count)==ESP_OK ? count : -1; }",
            ]
        )
        init.extend(
            [
                "usb_host_config_t usb={.intr_flags=ESP_INTR_FLAG_LEVEL1};",
                "ESP_ERROR_CHECK(usb_host_install(&usb));",
                'ESP_ERROR_CHECK(xTaskCreate(bf_usb_events,"usb_events",4096,NULL,5,NULL)==pdPASS ? ESP_OK : ESP_ERR_NO_MEM);',
            ]
        )


def due_pdc(cfg, head, init):
    for bus, unit in PDC.items():
        mode = cfg.get(bus.lower() + "_pdc", 0)
        if not mode:
            continue
        init.extend(
            [
                f"{unit}->US_IDR=0xffffffffu;",
                f"{unit}->US_PTCR=US_PTCR_TXTDIS | US_PTCR_RXTDIS;",
                f"{unit}->US_TNCR=0; {unit}->US_RNCR=0;",
            ]
        )
        for mask, letter in ((1, "T"), (2, "R")):
            if not mode & mask:
                continue
            name = "bf_" + bus.lower() + "_" + letter.lower() + "x"
            reg = f"{unit}->US_{letter}"
            const = "const " if letter == "T" else ""
            head.extend(
                [
                    f"static inline uint32_t {name}_remaining(void) {{ return {reg}CR; }}",
                    f"static inline bool {name}_start({const}uint8_t *data,uint32_t count) {{",
                    f"  if (!data || !count || count>65535 || {reg}CR) return false;",
                    f"  {unit}->US_PTCR=US_PTCR_{letter}XTDIS;",
                    f"  {reg}PR=(uint32_t)data; {reg}CR=count;",
                    f"  {unit}->US_PTCR=US_PTCR_{letter}XTEN; return true;",
                    "}",
                ]
            )
            if letter == "T":
                head.append(
                    f"static inline bool {name}_idle(void) {{ return !{reg}CR && ({unit}->US_CSR & US_CSR_TXEMPTY); }}"
                )


def arduino(d, head, init):
    cfg = d.get("ports", {})
    key = d["board"]
    if key == "due":
        due_pdc(cfg, head, init)
    if cfg.get("oc3"):
        hz = (0, 100, 500, 1000, 10000)[cfg["oc3"]]
        init.extend(
            [
                "TCCR3B=0; TCCR3A=0; TCNT3=0; pinMode(5,OUTPUT);",
                f"OCR3A={16000000//(16*hz)-1}; TCCR3A=_BV(COM3A0); TCCR3B=_BV(WGM32)|_BV(CS31);",
            ]
        )
    if cfg.get("dac_dtc"):
        method, hz = (None, ("sine", 100), ("sine", 1000), ("saw", 100), ("square", 100))[
            cfg["dac_dtc"]
        ]
        head.extend(["#include <analogWave.h>", "static analogWave bf_dac(A0);"])
        init.append(f"bf_dac.{method}({hz});")
    if cfg.get("rtc"):
        t = seed(d)
        head.append("static bool bf_rtc_ready;")
        if key == "uno_r4_minima":
            head.extend(
                [
                    "#include <RTC.h>",
                    "static inline bool bf_rtc_read(RTCTime &value) { return bf_rtc_ready && RTC.getTime(value); }",
                ]
            )
            init.extend(
                [
                    f"RTCTime seed({t.day},Month({t.month-1}),{t.year},{t.hour},{t.minute},{t.second},DayOfWeek({t.isoweekday()%7}),SaveLight::SAVING_TIME_INACTIVE);",
                    "bf_rtc_ready=RTC.begin() && (RTC.isRunning() || RTC.setTime(seed));",
                ]
            )
        else:
            head.extend(
                [
                    "#include <chip.h>",
                    "static inline bool bf_rtc_read(uint8_t &h,uint8_t &m,uint8_t &s) { if (!bf_rtc_ready) return false; RTC_GetTime(RTC,&h,&m,&s); return true; }",
                ]
            )
            init.extend(
                [
                    "RTC_SetHourMode(RTC,0);",
                    f"bf_rtc_ready=RTC_SetDate(RTC,{t.year},{t.month},{t.day},{t.isoweekday()})==0 && RTC_SetTime(RTC,{t.hour},{t.minute},{t.second})==0;",
                ]
            )
    if cfg.get("can"):
        rate = (0, 125, 250, 500)[cfg["can"]]
        head.extend(["#include <Arduino_CAN.h>", "static bool bf_can_ready;"])
        init.append(f"bf_can_ready=CAN.begin(CanBitRate::BR_{rate}k);")
    for name in ("ticker", "timer6", "core_timer"):
        if not cfg.get(name):
            continue
        hz = 10 ** (cfg[name] - 1)
        head.append("static volatile uint32_t bf_ticks;")
        if name == "timer6":
            head.extend(
                [
                    "#include <HardwareTimer.h>",
                    "static HardwareTimer bf_timer(TIM6);",
                    "static void bf_tick() { ++bf_ticks; }",
                ]
            )
            init.extend(
                [
                    f"bf_timer.setOverflow({hz},HERTZ_FORMAT);",
                    "bf_timer.attachInterrupt(bf_tick); bf_timer.resume();",
                ]
            )
        elif name == "ticker":
            head.extend(
                [
                    "#include <Ticker.h>",
                    "static Ticker bf_timer;",
                    "static void bf_tick() { ++bf_ticks; }",
                ]
            )
            init.append(f"bf_timer.attach_ms({1000//hz},bf_tick);")
        else:
            head.extend(
                [
                    "static uint32_t bf_last;",
                    f"static void bf_tick() {{ const uint32_t step=F_CPU/2/{hz}; uint32_t elapsed=readCoreTimer()-bf_last; bf_ticks+=elapsed/step; bf_last+=elapsed/step*step; }}",
                ]
            )
            init.append("bf_last=readCoreTimer();")
            return "bf_tick(); "
    if cfg.get("wdt"):
        seconds = 2 ** cfg["wdt"]
        if key == "adafruit_feather_nrf52840":
            init.extend(
                [
                    f"NRF_WDT->CRV={seconds*32768-1}UL;",
                    "NRF_WDT->CONFIG=0; NRF_WDT->RREN=1; NRF_WDT->TASKS_START=1;",
                ]
            )
            return "NRF_WDT->RR[0]=0x6E524635UL; "
        head.extend(
            [
                "#include <avr/wdt.h>",
                'void bf_wdt_clear(void) __attribute__((naked,used,section(".init3")));',
                "void bf_wdt_clear(void) { MCUSR=0; wdt_disable(); }",
            ]
        )
        init.append(f"wdt_enable(WDTO_{seconds}S);")
        return "wdt_reset(); "
    return ""
