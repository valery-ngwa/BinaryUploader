"""TIM2 on the default STM32 PA0/PA1 route. Use the common 16-bit range."""

from math import ceil
from mcu_clocks import dividers

MODES = ("Off", "Periodic IRQ", "PWM", "Output compare", "Input capture", "Encoder")
DEFAULT = dict(mode="Off", hz=1000, duty=50, invert=False)


def pins(mode):
    if mode == "Encoder":
        return {"PA0": "TIM2 CH1", "PA1": "TIM2 CH2"}
    if mode in MODES[2:]:
        return {"PA1": "TIM2 CH2"}
    return {}


def settings(d):
    a, p, _, _ = dividers(d)
    clock = d["clock"] * 1000000 * (2 if p > 1 else 1) / (a * p)
    cfg = d["tim2"]
    if cfg["mode"] == "Encoder":
        return (0, 65535, 0)
    rate = cfg["hz"]
    if not 1 <= rate <= 1000000 or (cfg["mode"] == "Periodic IRQ" and rate > 10000):
        return None
    toggle = 2 if cfg["mode"] == "Output compare" else 1
    ticks = clock / (rate * toggle)
    div = max(1, ceil(ticks / 65535))
    count = round(ticks / div)
    if count < 2 or div > 65536:
        return None
    return div - 1, count - 1, clock / div / count / toggle


def describe(d):
    mode = d["tim2"]["mode"]
    if mode == "Off":
        return "TIM2 disabled"
    if mode == "Encoder":
        return "PA0 + PA1 quadrature, 16-bit counter"
    data = settings(d)
    if not data:
        return "Unachievable rate or IRQ exceeds 10 kHz."
    psc, arr, hz = data
    return f"TIM2 {mode}  {hz:.4f} Hz\nPSC {psc} / ARR {arr} / {1000/hz:.5f} ms\n" + ", ".join(
        pins(mode)
    )


def generate(d, b, code, init):
    cfg = d["tim2"]
    mode = cfg["mode"]
    if mode == "Off":
        return
    psc, arr, _ = settings(d)
    code.append("static TIM_HandleTypeDef bf_tim;")
    init.extend(
        [
            "__HAL_RCC_TIM2_CLK_ENABLE();",
            "bf_tim.Instance=TIM2;",
            f"bf_tim.Init.Prescaler={psc}; bf_tim.Init.Period={arr}; bf_tim.Init.CounterMode=TIM_COUNTERMODE_UP;",
        ]
    )

    def run(call):
        init.append(f"if ({call}!=HAL_OK) while(1) {{}}")

    if mode == "Periodic IRQ":
        code.extend(
            [
                "volatile uint32_t bf_ticks;",
                "void TIM2_IRQHandler(void) { HAL_TIM_IRQHandler(&bf_tim); }",
                "void HAL_TIM_PeriodElapsedCallback(TIM_HandleTypeDef *t) { if(t==&bf_tim) ++bf_ticks; }",
            ]
        )
        run("HAL_TIM_Base_Init(&bf_tim)")
        init.extend(
            [
                "__HAL_TIM_CLEAR_FLAG(&bf_tim,TIM_FLAG_UPDATE);",
                "HAL_NVIC_SetPriority(TIM2_IRQn,3,0); HAL_NVIC_EnableIRQ(TIM2_IRQn);",
            ]
        )
        run("HAL_TIM_Base_Start_IT(&bf_tim)")
        return
    output = mode in ("PWM", "Output compare")
    pin = "GPIO_PIN_0|GPIO_PIN_1" if mode == "Encoder" else "GPIO_PIN_1"
    drive = "GPIO_MODE_INPUT" if b.mhz == 72 and not output else "GPIO_MODE_AF_PP"
    alt = "" if b.mhz == 72 else ",.Alternate=GPIO_AF1_TIM2"
    init += [
        "__HAL_RCC_GPIOA_CLK_ENABLE();",
        f"GPIO_InitTypeDef tim_io={{.Pin={pin},.Mode={drive},.Speed=GPIO_SPEED_FREQ_HIGH{alt}}};",
        "HAL_GPIO_Init(GPIOA,&tim_io);",
    ]
    if mode == "Encoder":
        init.append(
            "TIM_Encoder_InitTypeDef enc={.EncoderMode=TIM_ENCODERMODE_TI12,.IC1Selection=TIM_ICSELECTION_DIRECTTI,.IC2Selection=TIM_ICSELECTION_DIRECTTI,.IC1Filter=4,.IC2Filter=4};"
        )
        run("HAL_TIM_Encoder_Init(&bf_tim,&enc)")
        run("HAL_TIM_Encoder_Start(&bf_tim,TIM_CHANNEL_ALL)")
        return
    if output:
        prefix = "PWM" if mode == "PWM" else "OC"
        drive = "PWM1" if mode == "PWM" else "TOGGLE"
        pulse = round((arr + 1) * cfg["duty"] / 100) if mode == "PWM" else 0
        polarity = "LOW" if cfg["invert"] else "HIGH"
        init.append(
            f"TIM_OC_InitTypeDef channel={{.OCMode=TIM_OCMODE_{drive},.Pulse={pulse},.OCPolarity=TIM_OCPOLARITY_{polarity}}};"
        )
    else:
        prefix = "IC"
        edge = "FALLING" if cfg["invert"] else "RISING"
        init.append(
            f"TIM_IC_InitTypeDef channel={{.ICPolarity=TIM_ICPOLARITY_{edge},.ICSelection=TIM_ICSELECTION_DIRECTTI}};"
        )
    run(f"HAL_TIM_{prefix}_Init(&bf_tim)")
    run(f"HAL_TIM_{prefix}_ConfigChannel(&bf_tim,&channel,TIM_CHANNEL_2)")
    run(f"HAL_TIM_{prefix}_Start(&bf_tim,TIM_CHANNEL_2)")
