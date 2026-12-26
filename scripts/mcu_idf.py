"""ESP-IDF driver configuration, targeting the pinned PlatformIO platform."""

import mcu_logic
import mcu_net


def peripherals(d, code, init):
    for name, c in d["buses"].items():
        a, b = [p[2:] for p in c["pins"][:2]]
        rate = c["rate"]
        if name == "TWAI":
            twai(code, init, a, b, rate, mcu_net.can_mode(d), any(k.get("bus") == "TWAI" for k in d.get("links", [])))
        if name == "I2C":
            ten = c.get("address_bits", 7) == 10
            bias = ", .flags.enable_internal_pullup=true" if c.get("pullups") else ""
            address_type = "uint16_t" if ten else "uint8_t"
            guard = "  if (address>1023) return ESP_ERR_INVALID_ARG;\n" if ten else ""
            code.extend(
                [
                    '#include "driver/i2c_master.h"',
                    "static i2c_master_bus_handle_t bf_i2c;",
                    f"#define BF_I2C_SPEED {rate}",
                    f"static inline esp_err_t bf_add_device({address_type} address, i2c_master_dev_handle_t *device) {{",
                    guard
                    + f"  i2c_device_config_t cfg = {{.dev_addr_length=I2C_ADDR_BIT_LEN_{10 if ten else 7}, .device_address=address, .scl_speed_hz=BF_I2C_SPEED}};",
                    "  return i2c_master_bus_add_device(bf_i2c,&cfg,device);",
                    "}",
                ]
            )
            init.extend(
                [
                    f"i2c_master_bus_config_t i2c = {{.i2c_port=0,.sda_io_num={a},.scl_io_num={b},.clk_source=I2C_CLK_SRC_DEFAULT,.glitch_ignore_cnt=7{bias}}};",
                    "ESP_ERROR_CHECK(i2c_new_master_bus(&i2c,&bf_i2c));",
                ]
            )
        if name == "I2S":
            din = c["pins"][2][2:]
            code.extend(
                [
                    '#include "driver/i2s_std.h"',
                    "static i2s_chan_handle_t bf_i2s_rx;",
                    "static inline esp_err_t bf_i2s_read(int16_t *data, size_t frames, size_t *bytes, uint32_t timeout_ms) {",
                    "  return i2s_channel_read(bf_i2s_rx,data,frames*2*sizeof(int16_t),bytes,timeout_ms);",
                    "}",
                ]
            )
            init.extend(
                [
                    "i2s_chan_config_t channel=I2S_CHANNEL_DEFAULT_CONFIG(I2S_NUM_0,I2S_ROLE_MASTER);",
                    "ESP_ERROR_CHECK(i2s_new_channel(&channel,NULL,&bf_i2s_rx));",
                    "i2s_std_config_t audio={",
                    f"  .clk_cfg=I2S_STD_CLK_DEFAULT_CONFIG({rate}),",
                    "  .slot_cfg=I2S_STD_PHILIPS_SLOT_DEFAULT_CONFIG(I2S_DATA_BIT_WIDTH_16BIT,I2S_SLOT_MODE_STEREO),",
                    f"  .gpio_cfg={{.mclk=I2S_GPIO_UNUSED,.bclk={a},.ws={b},.dout=I2S_GPIO_UNUSED,.din={din}}}}};",
                    "ESP_ERROR_CHECK(i2s_channel_init_std_mode(bf_i2s_rx,&audio));",
                    "ESP_ERROR_CHECK(i2s_channel_enable(bf_i2s_rx));",
                ]
            )
        if name.startswith("UART"):
            handshake = bool(c.get("RTS"))
            flow = "UART_HW_FLOWCTRL_CTS_RTS" if handshake else "UART_HW_FLOWCTRL_DISABLE"
            rts, cts = (
                (c["RTS"][2:], c["CTS"][2:])
                if handshake
                else ("UART_PIN_NO_CHANGE", "UART_PIN_NO_CHANGE")
            )
            bits, parity, stop = c.get("format", "8N1")
            uart = "UART_NUM_" + name[-1]
            parity = dict(N="DISABLE", E="EVEN", O="ODD")[parity]
            code.append('#include "driver/uart.h"')
            init.extend(
                [
                    f"uart_config_t serial = {{.baud_rate={rate},.data_bits=UART_DATA_{bits}_BITS,.parity=UART_PARITY_{parity},.stop_bits=UART_STOP_BITS_{stop},.flow_ctrl={flow},.rx_flow_ctrl_thresh=96,.source_clk=UART_SCLK_DEFAULT}};",
                    f'ESP_ERROR_CHECK(uart_driver_install({uart},{c.get("rx",512)},{c.get("tx",512)},0,NULL,0));',
                    f"ESP_ERROR_CHECK(uart_param_config({uart},&serial));",
                    f"ESP_ERROR_CHECK(uart_set_pin({uart},{a},{b},{rts},{cts}));",
                ]
            )
    if any(c["mode"] == "ADC" for c in d["pins"].values()):
        code.extend(['#include "esp_adc/adc_oneshot.h"', "static adc_oneshot_unit_handle_t bf_adc;"])
        init.extend(
            [
                "adc_oneshot_unit_init_cfg_t adc = {.unit_id=ADC_UNIT_1};",
                "ESP_ERROR_CHECK(adc_oneshot_new_unit(&adc,&bf_adc));",
            ]
        )


def analog(d, p, c, s, code, init):
    channel = (
        int(p[2:]) - 1
        if d["board"].startswith("esp32-s3-devkitc-1") or d["board"] == "esp32-s2-saola-1"
        else (
            int(p[2:])
            if d["board"] in ("esp32-c3-devkitm-1", "esp32-c6-devkitc-1")
            else dict(IO36=0, IO39=3, IO32=4, IO33=5, IO34=6, IO35=7)[p]
        )
    )
    atten = {0: "0", 2: "2_5", 6: "6", 11: "12"}[c["attenuation"]]
    code += [
        f"static inline int bf_read_{p}(void) {{",
        "  int value, sum=0;",
        f"  for(int i=0;i<{c['samples']};++i) {{",
        f"    ESP_ERROR_CHECK(adc_oneshot_read(bf_adc,ADC_CHANNEL_{channel},&value)); sum+=value;",
        f"  }} return sum/{c['samples']};",
        "}",
    ]
    init.extend(
        [
            f"adc_oneshot_chan_cfg_t cfg_{p}={{.atten=ADC_ATTEN_DB_{atten},.bitwidth=ADC_BITWIDTH_{d['adc_bits']}}};",
            f"ESP_ERROR_CHECK(adc_oneshot_config_channel(bf_adc,ADC_CHANNEL_{channel},&cfg_{p}));",
        ]
    )

    if c["calibrated"]:
        code.extend(
            [
                '#include "esp_adc/adc_cali.h"',
                '#include "esp_adc/adc_cali_scheme.h"',
                f"static adc_cali_handle_t cal_{p};",
                f"static inline int bf_mv_{p}(void) {{ int mv; if (!cal_{p} || adc_cali_raw_to_voltage(cal_{p},bf_read_{p}(),&mv)!=ESP_OK) return -1; return mv; }}",
            ]
        )
        init.extend(
            [
                "#if ADC_CALI_SCHEME_CURVE_FITTING_SUPPORTED",
                f"adc_cali_curve_fitting_config_t ref_{p}={{.unit_id=ADC_UNIT_1,.chan=ADC_CHANNEL_{channel},.atten=ADC_ATTEN_DB_{atten},.bitwidth=ADC_BITWIDTH_{d['adc_bits']}}};",
                f"if (adc_cali_create_scheme_curve_fitting(&ref_{p},&cal_{p})!=ESP_OK) cal_{p}=NULL;",
                "#elif ADC_CALI_SCHEME_LINE_FITTING_SUPPORTED",
                f"adc_cali_line_fitting_config_t ref_{p}={{.unit_id=ADC_UNIT_1,.atten=ADC_ATTEN_DB_{atten},.bitwidth=ADC_BITWIDTH_{d['adc_bits']}}};",
                f"if (adc_cali_create_scheme_line_fitting(&ref_{p},&cal_{p})!=ESP_OK) cal_{p}=NULL;",
                "#endif",
            ]
        )


def output(d, p, c, s, ch, code, init):
    import mcu_pwm

    custom = any("pwm" in x for x in d["pins"].values())
    if c["wave_hz"]:
        code.extend(['#include "driver/dac_cosine.h"', f"static dac_cosine_handle_t dac_{p};"])
        init.extend(
            [
                f"dac_cosine_config_t cfg_{p}={{.chan_id=DAC_CHAN_{int(p[2:])-25},.freq_hz={c['wave_hz']},.clk_src=DAC_COSINE_CLK_SRC_DEFAULT,.atten=DAC_COSINE_ATTEN_DB_{c['wave_db']},.phase=DAC_COSINE_PHASE_0}};",
                f"ESP_ERROR_CHECK(dac_cosine_new_channel(&cfg_{p},&dac_{p}));",
                f"ESP_ERROR_CHECK(dac_cosine_start(dac_{p}));",
            ]
        )
        return
    if c["mode"] == "DAC":
        code.extend(['#include "driver/dac_oneshot.h"', f"static dac_oneshot_handle_t dac_{p};"])
        init.extend(
            [
                f"dac_oneshot_config_t cfg_{p}={{.chan_id=DAC_CHAN_{int(p[2:])-25}}};",
                f"ESP_ERROR_CHECK(dac_oneshot_new_channel(&cfg_{p},&dac_{p}));",
                f"ESP_ERROR_CHECK(dac_oneshot_output_voltage(dac_{p},{c['duty']}));",
            ]
        )
        return
    if ch == 0:
        code.append('#include "driver/ledc.h"')
    if ch == 0 and not custom:
        init.extend(
            [
                f"ledc_timer_config_t pwm={{.speed_mode=LEDC_LOW_SPEED_MODE,.duty_resolution=LEDC_TIMER_8_BIT,.timer_num=LEDC_TIMER_0,.freq_hz={d['system'].get('pwm_hz',5000)},.clk_cfg=LEDC_AUTO_CLK}};",
                "ESP_ERROR_CHECK(ledc_timer_config(&pwm));",
            ]
        )
    timer, count = 0, c["duty"]
    if custom:
        timing = mcu_pwm.plan(d, p)
        ch, timer = mcu_pwm.channels(d)[p]
        count = timing.count
        # Pins that share a timer have the same settings, so only the first one configures it.
        if next(q for q, (_, t) in mcu_pwm.channels(d).items() if t == timer) == p:
            hz = c["pwm"].get("hz", 5000) if "pwm" in c else d["system"].get("pwm_hz", 5000)
            init.extend(
                [
                    f"ledc_timer_config_t pwm{timer}={{.speed_mode=LEDC_LOW_SPEED_MODE,.duty_resolution=(ledc_timer_bit_t){timing.bits},.timer_num=(ledc_timer_t){timer},.freq_hz={hz},.clk_cfg=LEDC_AUTO_CLK}};",
                    f"ESP_ERROR_CHECK(ledc_timer_config(&pwm{timer}));",
                ]
            )
    init.extend(
        [
            f"ledc_channel_config_t cfg_{p}={{.gpio_num={s},.speed_mode=LEDC_LOW_SPEED_MODE,.channel=LEDC_CHANNEL_{ch},.timer_sel=LEDC_TIMER_{timer},.duty={count},.flags.output_invert={int(c['invert'])}}};",
            f"ESP_ERROR_CHECK(ledc_channel_config(&cfg_{p}));",
        ]
    )


def interrupt(p, c, s, code, init):
    edge = dict(
        RISING="POSEDGE", FALLING="NEGEDGE", CHANGE="ANYEDGE", HIGH="HIGH_LEVEL", LOW="LOW_LEVEL"
    )[c["irq"]]
    code.extend([f"static volatile uint32_t edges_{p};", f"static void edge_{p}(void *arg) {{"])
    if c["irq"] in ("HIGH", "LOW"):
        code.append(f"  gpio_intr_disable({s}); /* Re-arm with gpio_intr_enable after level clears. */")
    if c["debounce"]:
        code.extend(
            [
                "  static TickType_t last; TickType_t now=xTaskGetTickCountFromISR();",
                f"  if(edges_{p} && now-last<pdMS_TO_TICKS({c['debounce']})) return;",
                "  last=now;",
            ]
        )
    code.extend([f"  ++edges_{p};", "}"])
    init.extend(
        [
            f"ESP_ERROR_CHECK(gpio_set_intr_type({s},GPIO_INTR_{edge}));",
            f"ESP_ERROR_CHECK(gpio_isr_handler_add({s},edge_{p},NULL));",
        ]
    )


def twai(code, init, tx, rx, rate, mode="LISTEN_ONLY", long=False):
    timing = "1MBITS" if rate == 1000000 else f"{rate//1000}KBITS"
    code.extend(
        [
            '#include "driver/twai.h"',
            "static inline bool bf_can_read(twai_message_t *frame) { return twai_receive(frame,0)==ESP_OK; }",
        ]
    )
    init.extend(
        [
            f"twai_general_config_t can_bus=TWAI_GENERAL_CONFIG_DEFAULT(GPIO_NUM_{tx},GPIO_NUM_{rx},TWAI_MODE_{mode});",
            *(["can_bus.rx_queue_len=32;"] if long else []),
            f"twai_timing_config_t timing=TWAI_TIMING_CONFIG_{timing}();",
            "twai_filter_config_t filter=TWAI_FILTER_CONFIG_ACCEPT_ALL();",
            "ESP_ERROR_CHECK(twai_driver_install(&can_bus,&timing,&filter));",
            "ESP_ERROR_CHECK(twai_start());",
        ]
    )


N8R8 = "esp32-s3-devkitc-1-n8r8"
SLEEP = ("Off", "Light", "Deep")


def slot_size(b):
    return (int(b.flash.split()[0]) * 1024 * 1024 // 2) - 0x10000


def flash(d, b, out, ini):
    ota = d["system"].get("ota")
    if d["framework"] == "Arduino" and d["board"].startswith("esp32-s3-devkitc-1-n"):
        mb = int(b.flash.split()[0])
        flash_bus = "opi" if mb == 32 else "qio"
        ram_bus = "opi" if b.model.endswith(("R8", "R8V")) else "qspi"
        ini += f"board_upload.flash_size = {mb}MB\nboard_build.arduino.memory_type = {flash_bus}_{ram_bus}\n"
        ini += "board_build.flash_mode = " + ("dout" if mb == 32 else "qio") + "\n"
        if "PSRAM" in b.ram:
            ini += "build_flags = -DBOARD_HAS_PSRAM\n"
        if not ota:
            layout = {8: "default_8MB", 16: "default_16MB", 32: "large_littlefs_32MB"}[mb]
            ini += f"board_build.partitions = {layout}.csv\n"
    if ota:
        slot = slot_size(b)
        out["partitions.csv"] = (
            "# Name,Type,SubType,Offset,Size\n"
            "nvs,data,nvs,0x9000,0x5000\n"
            "otadata,data,ota,0xe000,0x2000\n"
            f"ota_0,app,ota_0,0x10000,{hex(slot)}\n"
            f"ota_1,app,ota_1,{hex(0x10000+slot)},{hex(slot)}\n"
        )
        ini += "board_build.partitions = partitions.csv\n"
    if d["framework"] == "ESP-IDF":
        if d["board"].startswith("esp32-s3-devkitc-1-n") and d["board"] != N8R8:
            ini += f"board_upload.flash_size = {b.flash.split()[0]}MB\n"
            if b.model.endswith("N32R8V"):
                ini += "board_build.flash_mode = dout\n"
                out[
                    "sdkconfig.defaults"
                ] += "CONFIG_ESPTOOLPY_OCT_FLASH=y\nCONFIG_ESPTOOLPY_FLASHMODE_OPI=y\nCONFIG_ESPTOOLPY_FLASH_SAMPLE_MODE_DTR=y\n"
            if b.model.endswith("N16R2"):
                out[
                    "sdkconfig.defaults"
                ] += "CONFIG_SPIRAM=y\nCONFIG_SPIRAM_MODE_QUAD=y\nCONFIG_SPIRAM_SPEED_80M=y\nCONFIG_SPIRAM_USE_MALLOC=y\n"
        if b.model.endswith(("N8R8", "N16R8", "N32R8V")):
            # Limit the N8R8 build to the peripherals used here. Building the unused
            # RGB LCD driver with octal RAM crashes Xtensa GCC 14.2 at -Og.
            out["CMakeLists.txt"] = out["CMakeLists.txt"].replace(
                "project(bench_mcu)", "set(EXCLUDE_COMPONENTS esp_lcd)\nproject(bench_mcu)"
            )
            out["sdkconfig.defaults"] += (
                "CONFIG_SPIRAM=y\nCONFIG_SPIRAM_MODE_OCT=y\n"
                "CONFIG_SPIRAM_SPEED_80M=y\nCONFIG_SPIRAM_USE_MALLOC=y\n"
            )
        if ota or d["board"].startswith("esp32-s3-devkitc-1-n"):
            out["sdkconfig.defaults"] += f"CONFIG_ESPTOOLPY_FLASHSIZE_{b.flash.split()[0]}MB=y\n"
        if ota:
            out[
                "sdkconfig.defaults"
            ] += 'CONFIG_PARTITION_TABLE_CUSTOM=y\nCONFIG_PARTITION_TABLE_CUSTOM_FILENAME="partitions.csv"\n'
    return ini


def power(d, code, init):
    system = d["system"]
    loop = "user_loop(); vTaskDelay(1);"
    if system.get("watchdog"):
        code.append('#include "esp_task_wdt.h"')
        init.append("ESP_ERROR_CHECK(esp_task_wdt_add(NULL));")
        loop += " ESP_ERROR_CHECK(esp_task_wdt_reset());"
    if system.get("sleep"):
        code.append('#include "esp_sleep.h"')
        loop += f" ESP_ERROR_CHECK(esp_sleep_enable_timer_wakeup({system['wake_ms']}ULL*1000));"
        loop += (
            " esp_deep_sleep_start();"
            if system["sleep"] == 2
            else " ESP_ERROR_CHECK(esp_light_sleep_start());"
        )
    return loop


def diagnostics(d, token, code, init):
    """BF1 over the board's default UART0 pins, independent of stdio buffering."""
    init.extend(
        [
            "uart_config_t diag={.baud_rate=115200,.data_bits=UART_DATA_8_BITS,.parity=UART_PARITY_DISABLE,.stop_bits=UART_STOP_BITS_1,.flow_ctrl=UART_HW_FLOWCTRL_DISABLE,.source_clk=UART_SCLK_DEFAULT};",
            "ESP_ERROR_CHECK(uart_driver_install(UART_NUM_0,512,0,0,NULL,0));",
            "ESP_ERROR_CHECK(uart_param_config(UART_NUM_0,&diag));",
        ]
    )
    code.append(r"""
#include "driver/uart.h"
#include "esp_flash.h"
#include "esp_heap_caps.h"
#ifdef CONFIG_SPIRAM
#include "esp_psram.h"
#endif
#include <string.h>
#include <stdio.h>
#include <stdarg.h>
static void bf_reply(const char *fmt, ...) {
  char buf[96];
  va_list ap;
  va_start(ap,fmt);
  int n=vsnprintf(buf,sizeof(buf)-1,fmt,ap);
  va_end(ap);
  if(n>=0 && n<(int)sizeof(buf)-1){
    buf[n++]='\n';
    uart_write_bytes(UART_NUM_0,buf,n);
  }
}
static inline int bf_number(const char *p) {
  if(!*p) return -1;
  int v=0;
  for(;*p;p++){
    if(*p<'0'||*p>'9'||v>4000) return -1;
    v=v*10+*p-'0';
  }
  return v;
}
static void bf_command(const char *cmd) {
  if(!strcmp(cmd,"BF1 HELLO")){bf_reply("BF1 READY @ID@");bf_reply("BF1 CAPS MEMORY");return;}
  static const char prefix[]="BF1 @ID@ ";
  if(strncmp(cmd,prefix,sizeof(prefix)-1)) return;
  cmd+=sizeof(prefix)-1;""".replace("@ID@", token))
    if mcu_logic.tracing(d):
        code[-1] = mcu_logic.TRACE_FLAGS + code[-1].replace('bf_reply("BF1 CAPS MEMORY");', 'bf_reply("BF1 CAPS MEMORY");bf_reply("BF1 CAPS TRACE");')
        code[-1] += '\n  if(!strcmp(cmd,"TRACE")){bf_tracing=1;bf_traced=bf_now();return;}'
    from mcu_devices import BOARDS

    board = BOARDS[d["board"]]
    mb = int(board.flash.split()[0])
    ram = 2 if board.model.endswith("R2") else 8 if "PSRAM" in board.ram else 0
    code.append(f"""  if(!strcmp(cmd,"MEMORY")){{
    uint32_t flash=0;
    unsigned psram=0;
#ifdef CONFIG_SPIRAM
    if(esp_psram_is_initialized()) psram=esp_psram_get_size();
#endif
    if(esp_flash_get_physical_size(NULL,&flash)!=ESP_OK){{bf_reply("BF1 Flash probe failed");return;}}
    bf_reply("BF1 Flash=%u PSRAM=%u bytes %s",(unsigned)flash,psram,
        flash=={mb}U*1048576 && psram=={ram}U*1048576 ? "OK" : "CHECK MEMORY PROFILE");
    unsigned caps=MALLOC_CAP_INTERNAL|MALLOC_CAP_8BIT;
    bf_reply("BF1 Internal heap free=%u largest block=%u bytes",
        (unsigned)heap_caps_get_free_size(caps),(unsigned)heap_caps_get_largest_free_block(caps));
    return;
  }}""")
    channel = 0
    import mcu_pwm

    custom = any("pwm" in x for x in d["pins"].values())
    for p, c in d["pins"].items():
        gpio = "GPIO_NUM_" + p[2:]
        mode = c["mode"]
        if mode in ("Input", "Output", "ADC"):
            read = f"bf_read_{p}()" if mode == "ADC" else f"gpio_get_level({gpio})"
            code.append(f'  if(!strcmp(cmd,"READ {p}")){{bf_reply("BF1 {p}=%d",{read});return;}}')
        if mode == "Output":
            for op, v in (("LOW", "0"), ("HIGH", "1"), ("TOGGLE", f"!gpio_get_level({gpio})")):
                code.append(
                    f'  if(!strcmp(cmd,"{op} {p}")){{bf_reply(gpio_set_level({gpio},{v})==ESP_OK?"BF1 OK":"BF1 ERROR");return;}}'
                )
        if mode == "PWM":
            prefix = f"PWM {p} "
            scale = f" && (duty=(duty*{mcu_pwm.plan(d, p).full}+127)/255)>=0" if custom else ""
            if custom:
                channel = mcu_pwm.channels(d)[p][0]
            code.append(f"""  if(!strncmp(cmd,"{prefix}",{len(prefix)})){{
    int duty=bf_number(cmd+{len(prefix)});
    bool ok=duty>=0 && duty<=255{scale} && ledc_set_duty_and_update(LEDC_LOW_SPEED_MODE,LEDC_CHANNEL_{channel},duty,0)==ESP_OK;
    bf_reply(ok?"BF1 OK":"BF1 ERROR");return;
  }}""")
            channel += 1
    if channel and not custom:
        code.append("""  if(!strncmp(cmd,"HZ ",3)){
    int hz=bf_number(cmd+3);
    if(hz>=100 && hz<=40000 && ledc_set_freq(LEDC_LOW_SPEED_MODE,LEDC_TIMER_0,hz)==ESP_OK)
      bf_reply("BF1 Hz=%u",(unsigned)ledc_get_freq(LEDC_LOW_SPEED_MODE,LEDC_TIMER_0));
    else bf_reply("BF1 ERROR");
    return;
  }""")
    for name, bus in d["buses"].items():
        if name.startswith("UART") and not bus.get("RTS"):
            code.append(f"""  if(!strcmp(cmd,"TEST {name}")){{
    uart_port_t port=UART_NUM_{name[-1]};
    uart_flush_input(port);
    uint8_t byte=0x55;
    bool ok=uart_write_bytes(port,&byte,1)==1 && uart_read_bytes(port,&byte,1,pdMS_TO_TICKS(100))==1 && byte==0x55;
    bf_reply(ok?"BF1 {name} PASS":"BF1 {name} FAIL");return;
  }}""")
        if name == "I2C":
            code.append("""  if(!strcmp(cmd,"SCAN")){
    for(int i=8;i<120;i++){
      esp_err_t ret=i2c_master_probe(bf_i2c,i,20);
      if(ret==ESP_OK) bf_reply("BF1 I2C=%d",i);
      else if(ret!=ESP_ERR_NOT_FOUND){bf_reply("BF1 ERROR");return;}
    }
    bf_reply("BF1 OK");return;
  }""")
        if name == "TWAI":
            code.append("""  if(!strcmp(cmd,"CAN")){
    twai_message_t frame;
    if(!bf_can_read(&frame)){bf_reply("BF1 EMPTY");return;}
    char data[25]={0};
    if(!frame.rtr) for(int i=0;i<frame.data_length_code && i<8;i++)
      snprintf(data+3*i,4," %02X",(unsigned)frame.data[i]);
    bf_reply("BF1 CAN %X%s",(unsigned)frame.identifier,data);return;
  }""")
    code.append(r"""  bf_reply("BF1 ERROR");
}
static void bf_poll(void) {
  static char line[96];
  static size_t used;
  static bool discard;
  uint8_t bytes[64];
  int n=uart_read_bytes(UART_NUM_0,bytes,sizeof(bytes),0);
  for(int i=0;i<n;i++){
    uint8_t ch=bytes[i];
    if(ch=='\n'){
      if(!discard){
        if(used && line[used-1]=='\r') used--;
        line[used]=0;
        bf_command(line);
      }
      used=0;
      discard=false;
    } else if(!ch || ch>126 || used>=sizeof(line)-1) discard=true;
    else if(!discard) line[used++]=ch;
  }
}""")
