"""STM32Cube HAL peripherals for the two reference boards."""

from mcu_clocks import dividers
import mcu_tim
import mcu_ports


def peripherals(d, b, code, init):
    cfg = d.get("ports", {})
    uart_route = "DMA2_Stream5" if cfg.get("uart_stream") else "DMA2_Stream2"
    adc_route = "DMA2_Stream4" if cfg.get("adc_stream") else "DMA2_Stream0"
    mcu_tim.generate(d, b, code, init)
    f1 = b.mhz == 72
    a, _, q, r = dividers(d)

    def run(call):
        init.append(f"if ({call} != HAL_OK) while(1) {{}}")

    for name, bus in d["buses"].items():
        kind = "USART1" if name == "UART" else name + "1"
        handle = "bf_" + name.lower()
        code.append(f"static {name}_HandleTypeDef {handle};")
        init.append(f"__HAL_RCC_{kind}_CLK_ENABLE();")
        if f1 and name in ("I2C", "UART") and bus["pins"] != b.routes[name].split():
            init.extend(["__HAL_RCC_AFIO_CLK_ENABLE();", f"__HAL_AFIO_REMAP_{kind}_ENABLE();"])
        for i, p in enumerate(bus["pins"]):
            port = "GPIO" + p[1]
            mode = "AF_OD" if name == "I2C" else "INPUT" if f1 and i == 1 else "AF_PP"
            alt = "" if f1 else f", .Alternate=GPIO_AF{dict(I2C=4,SPI=5,UART=7)[name]}_{kind}"
            init.extend(
                [
                    f"__HAL_RCC_{port}_CLK_ENABLE();",
                    f"GPIO_InitTypeDef cfg_{p} = {{.Pin=GPIO_PIN_{p[2:]}, .Mode=GPIO_MODE_{mode}, .Pull=GPIO_NOPULL, .Speed=GPIO_SPEED_FREQ_HIGH{alt}}};",
                    f"HAL_GPIO_Init({port}, &cfg_{p});",
                ]
            )
        init.append(f"{handle}.Instance={kind};")
        hz = bus["rate"]
        if name == "UART":
            bits, parity, stop = bus.get("format", "8N1")
            length = int(bits) + int(parity != "N")
            settings = dict(
                BaudRate=hz,
                WordLength=f"UART_WORDLENGTH_{length}B",
                StopBits="UART_STOPBITS_" + stop,
                Parity="UART_PARITY_" + dict(N="NONE", O="ODD", E="EVEN")[parity],
                Mode="UART_MODE_TX_RX",
                HwFlowCtl="UART_HWCONTROL_NONE",
            )
        elif name == "I2C":
            settings = dict(
                ClockSpeed=hz,
                DutyCycle="I2C_DUTYCYCLE_16_9" if cfg.get("i2c_duty") else "I2C_DUTYCYCLE_2",
                AddressingMode=(
                    "I2C_ADDRESSINGMODE_10BIT" if cfg.get("i2c_bits") else "I2C_ADDRESSINGMODE_7BIT"
                ),
            )
        else:
            div = next(
                x for x in (2, 4, 8, 16, 32, 64, 128, 256) if d["clock"] * 1000000 / a / q / x <= hz
            )
            mode = bus.get("mode", 0)
            settings = dict(
                Mode="SPI_MODE_MASTER",
                Direction="SPI_DIRECTION_2LINES",
                DataSize=f"SPI_DATASIZE_{bus.get('width',8)}BIT",
                CLKPolarity="SPI_POLARITY_HIGH" if mode & 2 else "SPI_POLARITY_LOW",
                CLKPhase="SPI_PHASE_2EDGE" if mode & 1 else "SPI_PHASE_1EDGE",
                NSS="SPI_NSS_SOFT",
                BaudRatePrescaler=f"SPI_BAUDRATEPRESCALER_{div}",
                FirstBit="SPI_FIRSTBIT_LSB" if bus.get("order") == "LSBFIRST" else "SPI_FIRSTBIT_MSB",
                CRCPolynomial=7,
            )
        init.extend(f"{handle}.Init.{key}={v};" for key, v in settings.items())
        run(f"HAL_{name}_Init(&{handle})")
        transfers = [
            (sig.split()[1], route, request)
            for sig, (route, request) in mcu_ports.dma_routes(d).items()
            if sig.startswith(name + " ") and sig != "UART RX"
        ]

        def irq(vector, handler):
            code.append(f"void {vector}_IRQHandler(void) {{ {handler}; }}")
            init.append(f"HAL_NVIC_SetPriority({vector}_IRQn,4,0); HAL_NVIC_EnableIRQ({vector}_IRQn);")

        if transfers:
            if name == "I2C":
                irq("I2C1_EV", "HAL_I2C_EV_IRQHandler(&bf_i2c)")
                irq("I2C1_ER", "HAL_I2C_ER_IRQHandler(&bf_i2c)")
            elif not bus.get("dma"):
                irq(kind, f"HAL_{name}_IRQHandler(&{handle})")
        for direction, route, request in transfers:
            var = handle + "_" + direction.lower() + "_dma"
            size = "HALFWORD" if name == "SPI" and bus.get("width") == 16 else "BYTE"
            movement = "PERIPH_TO_MEMORY" if direction == "RX" else "MEMORY_TO_PERIPH"
            code.append(f"static DMA_HandleTypeDef {var};")
            init.extend([f"__HAL_RCC_{route[:4]}_CLK_ENABLE();", f"{var}.Instance={route};"])
            if request is not None:
                init.append(f"{var}.Init.Channel=DMA_CHANNEL_{request};")
            for attr, val in dict(
                Direction=movement,
                PeriphInc="PINC_DISABLE",
                MemInc="MINC_ENABLE",
                PeriphDataAlignment="PDATAALIGN_" + size,
                MemDataAlignment="MDATAALIGN_" + size,
                Mode="NORMAL",
                Priority="PRIORITY_HIGH",
            ).items():
                init.append(f"{var}.Init.{attr}=DMA_{val};")
            run(f"HAL_DMA_Init(&{var})")
            init.append(f"__HAL_LINKDMA(&{handle},hdma{direction.lower()},{var});")
            irq(route, f"HAL_DMA_IRQHandler(&{var})")
        if name == "UART" and bus.get("dma"):
            code.extend(
                [
                    "static DMA_HandleTypeDef bf_uart_dma;",
                    "static volatile uint8_t bf_rx[256];",
                    "void USART1_IRQHandler(void) { HAL_UART_IRQHandler(&bf_uart); }",
                    "void "
                    + ("DMA1_Channel5" if f1 else uart_route)
                    + "_IRQHandler(void) { HAL_DMA_IRQHandler(&bf_uart_dma); }",
                ]
            )
            init += [
                "__HAL_RCC_DMA1_CLK_ENABLE();" if f1 else "__HAL_RCC_DMA2_CLK_ENABLE();",
                (
                    "bf_uart_dma.Instance=DMA1_Channel5;"
                    if f1
                    else f"bf_uart_dma.Instance={uart_route}; bf_uart_dma.Init.Channel=DMA_CHANNEL_4;"
                ),
                "bf_uart_dma.Init.Direction=DMA_PERIPH_TO_MEMORY; bf_uart_dma.Init.MemInc=DMA_MINC_ENABLE;",
                "bf_uart_dma.Init.Mode=DMA_CIRCULAR; bf_uart_dma.Init.Priority=DMA_PRIORITY_HIGH;",
            ]
            run("HAL_DMA_Init(&bf_uart_dma)")
            init.append("__HAL_LINKDMA(&bf_uart,hdmarx,bf_uart_dma);")
            for irq in ("USART1_IRQn", "DMA1_Channel5_IRQn" if f1 else uart_route + "_IRQn"):
                init.append(f"HAL_NVIC_SetPriority({irq},4,0); HAL_NVIC_EnableIRQ({irq});")
            run("HAL_UART_Receive_DMA(&bf_uart,(uint8_t*)bf_rx,sizeof bf_rx)")
    pins = [p for p, c in d["pins"].items() if c["mode"] == "ADC"]
    if not pins:
        return
    dma = d["adc_dma"]
    code.append("static ADC_HandleTypeDef bf_adc;")
    init += [
        "__HAL_RCC_ADC1_CLK_ENABLE();",
        "bf_adc.Instance=ADC1;",
        f"bf_adc.Init.ScanConvMode={'ENABLE' if len(pins)>1 else 'DISABLE'};",
        f"bf_adc.Init.ContinuousConvMode={'ENABLE' if dma else 'DISABLE'};",
        f"bf_adc.Init.NbrOfConversion={len(pins)};",
        "bf_adc.Init.ExternalTrigConv=ADC_SOFTWARE_START;",
    ]
    if not f1:
        init.extend(
            [
                f"bf_adc.Init.Resolution=ADC_RESOLUTION_{d['adc_bits']}B;",
                f"bf_adc.Init.ClockPrescaler=ADC_CLOCK_SYNC_PCLK_DIV{r};",
                f"bf_adc.Init.DMAContinuousRequests={'ENABLE' if dma else 'DISABLE'};",
            ]
        )
    run("HAL_ADC_Init(&bf_adc)")
    if f1:
        run("HAL_ADCEx_Calibration_Start(&bf_adc)")
    for i, p in enumerate(pins):
        ch = int(p[2:]) + (8 if p[1] == "B" else 0)
        cycles = d["pins"][p]["sample_cycles"] or (555 if f1 else 840)
        sample = f"{cycles//10}CYCLES_5" if f1 else f"{cycles//10}CYCLES"
        if f1 and cycles == 15:
            sample = "1CYCLE_5"
        code.append(f"#define BF_ADC_INDEX_{p} {i}")
        init.append(
            f"ADC_ChannelConfTypeDef adc_{p}={{.Channel=ADC_CHANNEL_{ch},.Rank={i+1},.SamplingTime=ADC_SAMPLETIME_{sample}}};"
        )
        run(f"HAL_ADC_ConfigChannel(&bf_adc,&adc_{p})")
    if dma:
        code.extend(
            [
                "static DMA_HandleTypeDef bf_dma;",
                f"static volatile uint16_t bf_samples[{len(pins)}] __attribute__((aligned(4)));",
            ]
        )
        init += [
            "__HAL_RCC_DMA1_CLK_ENABLE();" if f1 else "__HAL_RCC_DMA2_CLK_ENABLE();",
            (
                "bf_dma.Instance=DMA1_Channel1;"
                if f1
                else f"bf_dma.Instance={adc_route}; bf_dma.Init.Channel=DMA_CHANNEL_0;"
            ),
            "bf_dma.Init.Direction=DMA_PERIPH_TO_MEMORY; bf_dma.Init.MemInc=DMA_MINC_ENABLE;",
            "bf_dma.Init.PeriphDataAlignment=DMA_PDATAALIGN_HALFWORD; bf_dma.Init.MemDataAlignment=DMA_MDATAALIGN_HALFWORD;",
            "bf_dma.Init.Mode=DMA_CIRCULAR; bf_dma.Init.Priority=DMA_PRIORITY_HIGH;",
        ]
        run("HAL_DMA_Init(&bf_dma)")
        init.append("__HAL_LINKDMA(&bf_adc,DMA_Handle,bf_dma);")
        run(f"HAL_ADC_Start_DMA(&bf_adc,(uint32_t*)bf_samples,{len(pins)})")
    else:
        code.append(
            "static int bf_read_adc(void) { if(HAL_ADC_Start(&bf_adc)!=HAL_OK || HAL_ADC_PollForConversion(&bf_adc, 20)!=HAL_OK) return -1; return HAL_ADC_GetValue(&bf_adc); }"
        )


def ll_pin(c, b, s, init):
    pin = f"{s}_PORT,{s}_PIN"
    mode = c["mode"]
    if mode == "ADC":
        init.append(f"LL_GPIO_SetPinMode({pin},LL_GPIO_MODE_ANALOG);")
    elif mode == "Input":
        floating = c["pull"] == "Floating"
        cfg = "FLOATING" if floating and b.mhz == 72 else "INPUT"
        init.append(f"LL_GPIO_SetPinMode({pin},LL_GPIO_MODE_{cfg});")
        if not floating:
            init.append(f"LL_GPIO_SetPinPull({pin},LL_GPIO_PULL_{c['pull'].upper()});")
    else:
        level = "Set" if c["initial"] == "HIGH" else "Reset"
        drive = "OPENDRAIN" if mode == "Open drain" else "PUSHPULL"
        init.extend(
            [
                f"LL_GPIO_{level}OutputPin({pin});",
                f"LL_GPIO_SetPinMode({pin},LL_GPIO_MODE_OUTPUT);",
                f"LL_GPIO_SetPinOutputType({pin},LL_GPIO_OUTPUT_{drive});",
                f"LL_GPIO_SetPinSpeed({pin},LL_GPIO_SPEED_FREQ_{c['speed'].upper()});",
            ]
        )
