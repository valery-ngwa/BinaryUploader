"""Clock choices restricted to supported board presets."""


def options(board, framework):
    if framework == "STM32Cube":
        return (8, 24, 32, 40, 48, 56, 64, 72) if board.mhz == 72 else (16, 48, 60, 72, 84)
    return board.clocks if framework == "Arduino" else (board.mhz,)


def tree(board, d):
    mhz = d["clock"]
    if d["framework"] == "STM32Cube":
        f1 = board.mhz == 72
        source = (
            "HSI" if mhz in (8, 16) else f"HSE 8 x {mhz//8}" if f1 else f"HSI 16 / 16 x {mhz*4} / 4"
        )
        cfg = d["advanced"]
        if cfg["source"] != "Auto":
            source = cfg["source"] + (
                f" x {cfg['multiplier']}" if f1 else f" / {cfg['m']} x {cfg['n']} / {cfg['p']}"
            )
            if f1 and cfg["source"] == "HSI":
                source = "HSI / 2 x " + str(cfg["multiplier"])
        a, p, q, r = dividers(d)
        h = mhz / a
        return (
            f"{source} -> SYS {mhz} MHz\nAHB {h:g} MHz\nAPB1 {h/p:g} MHz / TIM {h/p*(2 if p>1 else 1):g} MHz\n"
            f"APB2 {h/q:g} MHz / TIM {h/q*(2 if q>1 else 1):g} MHz\nADC1 {h/q/r:g} MHz"
        )
    if board.family == "AVR":
        return "Board oscillator 16 MHz\n  ↓ CPU 16 MHz\n  └ Timer1 / prescaler"
    return f"Framework clock preset\n  ↓ CPU {mhz} MHz"


def dividers(d):
    cfg = d.get("dividers", {})
    return tuple(
        cfg.get(k, v)
        for k, v in zip(
            ("AHB", "APB1", "APB2", "ADC"),
            (1, 2 if d["clock"] > 36 else 1, 1, 6 if d["clock"] <= 72 else 4),
        )
    )


def check(b, d, error):
    if d["framework"] != "STM32Cube":
        return
    a, p, q, r = dividers(d)
    if any(v not in (1, 2, 4, 8, 16) for v in (a, p, q)) or r not in (2, 4, 6, 8):
        error("", "Unsupported bus divider.")
        return
    h = d["clock"] / a
    if h / p > b.mhz / 2:
        error("", "APB1 exceeds the device limit. Increase the divider.")
    if h / q / r > (14 if b.mhz == 72 else 30):
        error("", "ADC1 exceeds the device limit. Increase the divider.")
    if "UART" in d["buses"] and h * 1000000 / q < 16 * d["buses"]["UART"]["rate"]:
        error("", "USART1 needs a faster APB2.")
    if "I2C" in d["buses"] and (h / p < 4 or h / p % 1):
        error("", "I2C1 needs an integer APB1 MHz of at least 4.")
    if "SPI" in d["buses"] and h * 1000000 / q / 256 > d["buses"]["SPI"]["rate"]:
        error("", "SPI rate below the minimum for APB2.")


def hal_clock(d, b):
    mhz = d["clock"]
    a, p, q, r = dividers(d)
    root = "HSI" if mhz in (8, 16) and d["advanced"]["source"] == "Auto" else "PLLCLK"
    latency = 0 if mhz in (8, 16) else 2
    result = oscillator(mhz, b, d["advanced"])
    result += [
        "RCC_ClkInitTypeDef bus = {0};",
        "bus.ClockType = RCC_CLOCKTYPE_SYSCLK | RCC_CLOCKTYPE_HCLK | RCC_CLOCKTYPE_PCLK1 | RCC_CLOCKTYPE_PCLK2;",
        f"bus.SYSCLKSource = RCC_SYSCLKSOURCE_{root};",
        f"bus.AHBCLKDivider = RCC_SYSCLK_DIV{a}; bus.APB1CLKDivider = RCC_HCLK_DIV{p}; bus.APB2CLKDivider = RCC_HCLK_DIV{q};",
        f"if (HAL_RCC_ClockConfig(&bus, FLASH_LATENCY_{latency}) != HAL_OK) while (1) {{}};",
    ]
    if b.mhz == 72:
        result.append(f"__HAL_RCC_ADC_CONFIG(RCC_ADCPCLK2_DIV{r});")
    return result


def oscillator(mhz, b, c):
    if mhz in (8, 16) and c["source"] == "Auto":
        return []
    common = ["RCC_OscInitTypeDef osc = {0};"]
    if b.mhz == 72:
        common += [
            "osc.OscillatorType = RCC_OSCILLATORTYPE_HSE;",
            "osc.HSEState = RCC_HSE_ON; osc.HSEPredivValue = RCC_HSE_PREDIV_DIV1;",
            f"osc.PLL.PLLSource = RCC_PLLSOURCE_HSE; osc.PLL.PLLMUL = RCC_PLL_MUL{mhz//8};",
        ]
    else:
        common += [
            "__HAL_RCC_PWR_CLK_ENABLE();",
            "__HAL_PWR_VOLTAGESCALING_CONFIG(PWR_REGULATOR_VOLTAGE_SCALE2);",
            "osc.OscillatorType = RCC_OSCILLATORTYPE_HSI; osc.HSIState = RCC_HSI_ON;",
            "osc.HSICalibrationValue = RCC_HSICALIBRATION_DEFAULT;",
            f"osc.PLL.PLLSource = RCC_PLLSOURCE_HSI; osc.PLL.PLLM = 16; osc.PLL.PLLN = {mhz*4};",
            "osc.PLL.PLLP = RCC_PLLP_DIV4; osc.PLL.PLLQ = 7;",
        ]
    if c["source"] != "Auto":
        hse = c["source"] == "HSE"
        common = ["RCC_OscInitTypeDef osc = {0};"]
        if b.mhz == 84:
            common.extend(
                [
                    "__HAL_RCC_PWR_CLK_ENABLE();",
                    "__HAL_PWR_VOLTAGESCALING_CONFIG(PWR_REGULATOR_VOLTAGE_SCALE2);",
                ]
            )
        if hse:
            common.append("osc.OscillatorType=RCC_OSCILLATORTYPE_HSE; osc.HSEState=RCC_HSE_ON;")
        else:
            common.append(
                "osc.OscillatorType=RCC_OSCILLATORTYPE_HSI; osc.HSIState=RCC_HSI_ON; osc.HSICalibrationValue=RCC_HSICALIBRATION_DEFAULT;"
            )
        common.append(
            "osc.PLL.PLLSource=RCC_PLLSOURCE_HSI_DIV2;"
            if b.mhz == 72 and not hse
            else f"osc.PLL.PLLSource=RCC_PLLSOURCE_{c['source']};"
        )
        if b.mhz == 72:
            if hse:
                common.append("osc.HSEPredivValue=RCC_HSE_PREDIV_DIV1;")
            common.append(f"osc.PLL.PLLMUL=RCC_PLL_MUL{c['multiplier']};")
        else:
            common.append(
                f"osc.PLL.PLLM={c['m']}; osc.PLL.PLLN={c['n']}; osc.PLL.PLLP=RCC_PLLP_DIV{c['p']}; osc.PLL.PLLQ={c['q']};"
            )
    return common + [
        "osc.PLL.PLLState = RCC_PLL_ON;",
        "if (HAL_RCC_OscConfig(&osc) != HAL_OK) while (1) {}",
    ]
