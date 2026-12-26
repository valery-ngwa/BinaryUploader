"""Sleep for each controller family: light sleep that continues, and deep sleep that restarts the program."""

from mcu_devices import BOARDS

STM32 = {"bluepill_f103c8", "blackpill_f401cc", "nucleo_f072rb", "nucleo_g071rb", "nucleo_l476rg"}
RTC_PINS = {
    "esp32": {0, 2, 4, 12, 13, 14, 15, 25, 26, 27, *range(32, 40)},
    "esp32-s2": set(range(22)), "esp32-s3": set(range(22)), "esp32-c3": set(range(6)), "esp32-c6": set(range(8)),
}


def chip(board):
    return next((k for k in ("esp32-s2", "esp32-s3", "esp32-c3", "esp32-c6") if board.startswith(k)), "esp32")


def wake_pins(d):
    """IDs of the inputs that can end a deep sleep on this board."""
    b = BOARDS[d["board"]]
    inputs = {p: c for p, c in d["pins"].items() if c["mode"] == "Input" and "button" in c}
    if b.family == "ESP":
        good = RTC_PINS[chip(d["board"])]
        return [c["id"] for p, c in inputs.items() if int("".join(filter(str.isdigit, p))) in good]
    if d["board"] in STM32:
        want = "PA0" if b.family == "STM32" else "A0"
        return [c["id"] for p, c in inputs.items() if p == want and c["button"].get("active", "LOW") == "HIGH"]
    return []


def used_pins(d):
    import mcu_logic

    return list(dict.fromkeys(s["pin"] for s in mcu_logic.sleeps(d) if s["mode"] == "Deep" and s["pin"]))


def check(d, s):
    """Raises ValueError when the board cannot do a sleep step."""
    b = BOARDS[d["board"]]
    if s["mode"] == "Light":
        return
    if b.family != "ESP" and d["board"] not in STM32 | {"pico2"}:
        raise ValueError("uses deep sleep, which this board does not offer. Use light sleep")
    if s["pin"] and s["pin"] not in wake_pins(d):
        if b.family == "ESP":
            raise ValueError("wakes with a pin that stays off during deep sleep. Choose a button on another pin")
        raise ValueError("can wake from deep sleep only with a button on PA0 (A0 on a Nucleo board) that is active HIGH" if d["board"] in STM32 else "cannot wake this board from deep sleep with a pin")
    if d["board"] in STM32 and d.get("ports", {}).get("rtc"):
        raise ValueError("uses deep sleep, which needs the RTC for itself")


def notes(d, found):
    b = BOARDS[d["board"]]
    if b.family != "ESP" and any(s["mode"] == "Light" for s in found):
        yield "Light sleep stops only the processor between two milliseconds. Clocks and peripherals keep running, so it saves less than on an ESP32."
    if d["board"] in STM32 and any(s["mode"] == "Deep" and s["ms"] for s in found):
        yield "The internal clock that ends the deep sleep can be wrong by several percent."
    if d["board"] in STM32 and any(s["mode"] == "Deep" for s in found):
        yield "A debugger loses its connection in deep sleep. Hold reset to program the board."


def _espressif(d, w, name, talks):
    arduino = d["framework"] == "Arduino"
    pins = [name(p) for p, c, _ in w.buttons if c["mode"] == "Input"]
    cast = "(gpio_num_t)" if arduino else ""
    yield '#include "esp_sleep.h"\n#include "driver/gpio.h"'
    wakes = used_pins(d)
    kind = chip(d["board"])
    if wakes and kind != "esp32-c3":
        yield '#include "driver/rtc_io.h"'
    yield "static uint8_t bf_sleep(uint8_t deep, uint32_t ms) {"
    if arduino and talks:
        yield "  Serial.flush();"
    yield "  esp_sleep_disable_wakeup_source(ESP_SLEEP_WAKEUP_ALL);"
    yield "  if (ms) esp_sleep_enable_timer_wakeup((uint64_t)ms * 1000);"
    where = {c["id"]: (p, c) for p, c in d["pins"].items()}
    for n, ident in enumerate(wakes, 2):
        p, c = where[ident]
        s, high = f"{cast}{name(p)}", c["button"].get("active", "LOW") == "HIGH"
        yield f"  if (deep == {n}) {{"
        if kind == "esp32-c3":
            yield f"    esp_deep_sleep_enable_gpio_wakeup(1ULL << {name(p)}, ESP_GPIO_WAKEUP_GPIO_{'HIGH' if high else 'LOW'});"
        else:
            if c["pull"] != "Floating":
                yield f"    rtc_gpio_pull{'up' if c['pull'] == 'Up' else 'down'}_en({s});\n    rtc_gpio_pull{'down' if c['pull'] == 'Up' else 'up'}_dis({s});"
                yield "    esp_sleep_pd_config(ESP_PD_DOMAIN_RTC_PERIPH, ESP_PD_OPTION_ON); /* Keeps the pull resistor. */"
            if kind == "esp32-c6":
                yield f"    esp_sleep_enable_ext1_wakeup(1ULL << {name(p)}, ESP_EXT1_WAKEUP_ANY_{'HIGH' if high else 'LOW'});"
            else:
                yield f"    esp_sleep_enable_ext0_wakeup({s}, {int(high)});"
        yield "  }"
    yield "  if (deep) esp_deep_sleep_start();"
    for p in pins:  # Wake on any change from the present level.
        yield f"  gpio_wakeup_enable({cast}{p}, gpio_get_level({cast}{p}) ? GPIO_INTR_LOW_LEVEL : GPIO_INTR_HIGH_LEVEL);"
    if pins:
        yield "  esp_sleep_enable_gpio_wakeup();"
    yield "  esp_light_sleep_start();"
    yield from (f"  gpio_wakeup_disable({cast}{p});" for p in pins)
    yield "  return esp_sleep_get_wakeup_cause() == ESP_SLEEP_WAKEUP_GPIO;\n}"


IDLE = {
    "Arduino AVR": "set_sleep_mode(SLEEP_MODE_IDLE); sleep_mode();", "AVR C": "set_sleep_mode(SLEEP_MODE_IDLE); sleep_mode();",
    "Pico SDK": "best_effort_wfe_or_timeout(make_timeout_time_ms(1));", "ARM": "__WFI();", "Other": "delay(1);",
}
F1 = """/* Standby. The RTC counter runs with about 1 kHz from the internal low speed clock. */
static void bf_standby(uint8_t pin, uint32_t ms) {
  __HAL_RCC_PWR_CLK_ENABLE(); __HAL_RCC_BKP_CLK_ENABLE();
  HAL_PWR_EnableBkUpAccess();
  if (ms) {
    RCC->CSR |= RCC_CSR_LSION; while (!(RCC->CSR & RCC_CSR_LSIRDY)) {}
    RCC->BDCR |= RCC_BDCR_BDRST; RCC->BDCR &= ~RCC_BDCR_BDRST;
    RCC->BDCR |= RCC_BDCR_RTCSEL_1 | RCC_BDCR_RTCEN;
    RTC->CRL &= ~RTC_CRL_RSF; while (!(RTC->CRL & RTC_CRL_RSF)) {}
    while (!(RTC->CRL & RTC_CRL_RTOFF)) {}
    RTC->CRL |= RTC_CRL_CNF;
    RTC->PRLH = 0; RTC->PRLL = 39; RTC->CNTH = 0; RTC->CNTL = 0;
    RTC->ALRH = ms >> 16; RTC->ALRL = ms & 0xffff;
    RTC->CRL &= ~(RTC_CRL_CNF | RTC_CRL_ALRF);
    while (!(RTC->CRL & RTC_CRL_RTOFF)) {}
  }
"""
WAKE_TIMER = """/* Standby. The wake-up timer of the RTC runs from the internal low speed clock. */
static void bf_standby(uint8_t pin, uint32_t ms) {
  static RTC_HandleTypeDef r;
  RCC_OscInitTypeDef o;
  RCC_PeriphCLKInitTypeDef c;
  memset(&o, 0, sizeof o); memset(&c, 0, sizeof c); memset(&r, 0, sizeof r);
  __HAL_RCC_PWR_CLK_ENABLE();
  HAL_PWR_EnableBkUpAccess();
  if (ms) {
%s    o.OscillatorType = RCC_OSCILLATORTYPE_LSI; o.LSIState = RCC_LSI_ON; o.PLL.PLLState = RCC_PLL_NONE;
    HAL_RCC_OscConfig(&o);
    c.PeriphClockSelection = RCC_PERIPHCLK_RTC; c.RTCClockSelection = RCC_RTCCLKSOURCE_LSI;
    HAL_RCCEx_PeriphCLKConfig(&c);
    __HAL_RCC_RTC_ENABLE();
    r.Instance = RTC; r.Init.HourFormat = RTC_HOURFORMAT_24;
    r.Init.AsynchPrediv = 127; r.Init.SynchPrediv = %d; r.Init.OutPut = RTC_OUTPUT_DISABLE;
    HAL_RTC_Init(&r);
    HAL_RTCEx_DeactivateWakeUpTimer(&r);
    /* Up to 30 s in steps of about half a millisecond, longer times in seconds. */
    if (ms <= 30000) HAL_RTCEx_SetWakeUpTimer_IT(&r, ms * %d / 1000 - 1, RTC_WAKEUPCLOCK_RTCCLK_DIV16%s);
    else if (ms <= 65536000) HAL_RTCEx_SetWakeUpTimer_IT(&r, (ms + 500) / 1000 - 1, RTC_WAKEUPCLOCK_CK_SPRE_16BITS%s);
    else HAL_RTCEx_SetWakeUpTimer_IT(&r, (ms + 500) / 1000 - 65537, RTC_WAKEUPCLOCK_CK_SPRE_17BITS%s);
    __HAL_RTC_WAKEUPTIMER_CLEAR_FLAG(&r, RTC_FLAG_WUTF);
  }
"""
END = """  HAL_PWR_DisableWakeUpPin(PWR_WAKEUP_PIN1);
  __HAL_PWR_CLEAR_FLAG(BF_WOKEN);
  if (pin) HAL_PWR_EnableWakeUpPin(PWR_WAKEUP_PIN1);
  HAL_PWR_EnterSTANDBYMode();
  for (;;) {}
}"""
POWMAN = """#include "hardware/powman.h"
#include "hardware/sync.h"
/* All power domains off. The low power oscillator ends the sleep, and the chip starts again. */
static void bf_standby(uint8_t pin, uint32_t ms) {
  (void)pin;
  powman_timer_set_1khz_tick_source_lposc();
  powman_timer_start();
  powman_set_debug_power_request_ignored(true);
  powman_enable_alarm_wakeup_at_ms(powman_timer_get_ms() + ms);
  for (int i = 0; i < 4; ++i) powman_hw->boot[i] = 0;
  powman_set_power_state(POWMAN_POWER_STATE_NONE);
  for (;;) __wfi();
}"""


def _standby(board):
    return f"#define BF_WOKEN {'PWR_FLAG_WUF' if board == 'nucleo_g071rb' else 'PWR_FLAG_WU'}\n" + _timer(board)


def _timer(board):
    if board == "bluepill_f103c8":
        return F1 + END
    lsi = 40000 if board == "nucleo_f072rb" else 32000
    extra = ""
    if board in ("nucleo_l476rg", "nucleo_g071rb"):
        extra = " BF_AUTO"
    text = WAKE_TIMER % ("    __HAL_RCC_RTCAPB_CLK_ENABLE();\n" if board == "nucleo_g071rb" else "", lsi // 128 - 1, lsi // 16, *[extra] * 3)
    if extra:  # Newer versions of the HAL have one more parameter on some chips.
        text = "#ifdef RTC_WUTR_WUTOCLR\n#define BF_AUTO , 0\n#else\n#define BF_AUTO\n#endif\n" + text
    return "#include <string.h>\n" + text + END


def _others(d, w, talks):
    b, fw = BOARDS[d["board"]], d["framework"]
    deep = any(s["mode"] == "Deep" for s in w.sleeping)
    if b.family.startswith("AVR"):
        yield "#include <avr/sleep.h>"
        idle = IDLE["AVR C"]
    else:
        idle = IDLE["Pico SDK"] if fw == "Pico SDK" else IDLE["ARM"] if b.family in ("STM32", "Nucleo", "SAM3X", "Renesas RA4M1") else IDLE["Other"]
    if deep:
        yield POWMAN if d["board"] == "pico2" else _standby(d["board"])
    pins = [i for i, (_, c, _) in enumerate(w.buttons) if c["mode"] == "Input"]
    yield "static uint8_t bf_sleep(uint8_t deep, uint32_t ms) {\n  uint32_t since = bf_now();"
    if pins:
        yield f"  uint8_t before[{len(w.buttons)}];"
    if fw == "Arduino" and talks:
        yield "  Serial.flush();"
    yield "  if (deep) bf_standby(deep > 1, ms);" if deep else "  (void)deep;"
    yield from (f"  before[{i}] = bf_level({i});" for i in pins)
    yield "  while (!ms || bf_now() - since < ms) {"
    yield from (f"    if (bf_level({i}) != before[{i}]) return 1;" for i in pins)
    if d["system"].get("watchdog") and fw == "Pico SDK":
        yield "    watchdog_update();"
    yield f"    {idle}\n  }}\n  return 0;\n}}"


def code(d, w, name, talks):
    import mcu_logic

    w.sleeping = mcu_logic.sleeps(d)
    return list(_espressif(d, w, name, talks) if BOARDS[d["board"]].family == "ESP" else _others(d, w, talks))
