"""STM32 hardware settings shared by the editor, validator and HAL writer."""

from math import ceil
from mcu_clocks import dividers

DEFAULT = dict(
    source="Auto",
    m=16,
    n=336,
    p=4,
    q=7,
    multiplier=9,
    watchdog=0,
    sleep=False,
    rate=0,
    duty=50,
    dead_ns=500,
)
PAIR = {"PA8": "TIM1 CH1", "PB13": "TIM1 CH1N"}


def pll(board, c):
    if c["source"] == "Auto":
        return None
    if c["source"] not in ("HSI", "HSE"):
        raise ValueError("Choose HSI or HSE.")
    hse = c["source"] == "HSE"
    if board.mhz == 72:
        factor = c["multiplier"]
        if not 2 <= factor <= 16:
            raise ValueError("PLL multiplier must be 2-16.")
        hz = (8 if hse else 4) * factor
        if hz > 72:
            raise ValueError("F103 SYSCLK exceeds 72 MHz.")
        return hz
    m, n, p, q = [c[k] for k in ("m", "n", "p", "q")]
    ref = 25 if hse else 16
    if not 2 <= m <= 63 or not m <= ref <= m * 2:
        raise ValueError("PLL input must be 1-2 MHz.")
    if not 192 <= n <= 432 or not 192 * m <= ref * n <= 432 * m:
        raise ValueError("Keep PLL VCO within 192-432 MHz and N within 192-432.")
    if p not in (2, 4, 6, 8) or ref * n % (m * p):
        raise ValueError("Use an integer SYSCLK in MHz.")
    if not 2 <= q <= 15 or ref * n > 48 * m * q:
        raise ValueError("Keep PLLQ output at or below 48 MHz.")
    hz = ref * n // (m * p)
    if hz > 84:
        raise ValueError("F401 SYSCLK exceeds 84 MHz.")
    return hz


def pwm(d):
    a, _, q, _ = dividers(d)
    cfg = d["advanced"]
    hz = cfg["rate"]
    if not hz:
        return None
    if not 10 <= hz <= 100000 or not 1 <= cfg["duty"] <= 99 or not 1 <= cfg["dead_ns"] <= 100000:
        raise ValueError("Use 10-100000 Hz, 1-99% and positive dead time.")
    clock = d["clock"] * 1000000 * (2 if q > 1 else 1) / (a * q)
    div = max(1, ceil(clock / hz / 65535))
    period = round(clock / hz / div)
    compare = round(period * cfg["duty"] / 100)
    ticks = ceil(cfg["dead_ns"] * clock / 1e9)
    if ticks > 127:
        raise ValueError("Dead time exceeds 127 timer ticks. Reduce the requested time.")
    if ticks >= min(compare, period - compare) * div:
        raise ValueError("Dead time consumes a PWM pulse.")
    return div - 1, period - 1, compare, ticks, clock / div / period, ticks * 1e9 / clock


def describe(d, b):
    cfg = d["advanced"]
    mhz = pll(b, cfg)
    msg = [f"{cfg['source']} / SYSCLK {mhz or d['clock']} MHz"]
    if mhz and mhz != d["clock"]:
        raise ValueError("Apply PLL settings to update SYSCLK.")
    if cfg["watchdog"] not in (0, 500, 1000, 2000, 4000):
        raise ValueError("Unsupported watchdog period.")
    values = pwm(d)
    if values:
        msg.append(f"PA8 / PB13  {values[4]:.3f} Hz\nDead time {values[5]:.1f} ns ({values[3]} ticks)")
    if cfg["watchdog"]:
        msg.append(f"Watchdog approximately {cfg['watchdog']} ms")
    if cfg["sleep"]:
        msg.append("Sleep until the next interrupt")
    return "\n".join(msg)


def generate(d, b, code, init):
    c = d["advanced"]
    loop = ["user_loop();"]
    if c["watchdog"]:
        ticks = round(c["watchdog"] * (40 if b.mhz == 72 else 32) / 64)
        code.append("static IWDG_HandleTypeDef bf_watchdog;")
        init.extend(
            [
                "bf_watchdog.Instance=IWDG; bf_watchdog.Init.Prescaler=IWDG_PRESCALER_64;",
                f"bf_watchdog.Init.Reload={ticks-1};",
                "if (HAL_IWDG_Init(&bf_watchdog)!=HAL_OK) while(1) {}",
            ]
        )
        loop.append("HAL_IWDG_Refresh(&bf_watchdog);")
    if c["sleep"]:
        loop.append("HAL_PWR_EnterSLEEPMode(PWR_MAINREGULATOR_ON,PWR_SLEEPENTRY_WFI);")
    if c["rate"]:
        psc, arr, cc, dt, _, _ = pwm(d)
        alt = "" if b.mhz == 72 else ",.Alternate=GPIO_AF1_TIM1"
        code.append("static TIM_HandleTypeDef bf_pair;")
        init.extend(
            [
                "__HAL_RCC_TIM1_CLK_ENABLE(); __HAL_RCC_GPIOA_CLK_ENABLE(); __HAL_RCC_GPIOB_CLK_ENABLE();",
                "bf_pair.Instance=TIM1;",
                f"bf_pair.Init.Period={arr}; bf_pair.Init.Prescaler={psc};",
                f"TIM_OC_InitTypeDef pair_out={{.OCMode=TIM_OCMODE_PWM1,.Pulse={cc}}};",
                f"TIM_BreakDeadTimeConfigTypeDef pair_dt={{.DeadTime={dt}}};",
                "if(HAL_TIM_PWM_Init(&bf_pair)!=HAL_OK) while(1) {}",
                "if(HAL_TIM_PWM_ConfigChannel(&bf_pair,&pair_out,TIM_CHANNEL_1)!=HAL_OK) while(1) {}",
                "if(HAL_TIMEx_ConfigBreakDeadTime(&bf_pair,&pair_dt)!=HAL_OK) while(1) {}",
                f"GPIO_InitTypeDef pair_io={{.Pin=GPIO_PIN_8,.Mode=GPIO_MODE_AF_PP,.Speed=GPIO_SPEED_FREQ_HIGH{alt}}};",
                "HAL_GPIO_Init(GPIOA,&pair_io); pair_io.Pin=GPIO_PIN_13; HAL_GPIO_Init(GPIOB,&pair_io);",
                "if(HAL_TIM_PWM_Start(&bf_pair,TIM_CHANNEL_1)!=HAL_OK) while(1) {}",
                "if(HAL_TIMEx_PWMN_Start(&bf_pair,TIM_CHANNEL_1)!=HAL_OK) while(1) {}",
            ]
        )
    return " ".join(loop)
