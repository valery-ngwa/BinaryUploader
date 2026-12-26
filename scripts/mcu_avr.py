"""Register-level AVR C supported on classic 16 MHz Arduino targets."""

from mcu_model import timer
import mcu_inputs
import mcu_logic_c
import mcu_ports

MEGA = (
    "E0 E1 E4 E5 G5 E3 H3 H4 H5 H6 B4 B5 B6 B7 J1 J0 H1 H0 D3 D2 D1 D0 "
    "A0 A1 A2 A3 A4 A5 A6 A7 C7 C6 C5 C4 C3 C2 C1 C0 D7 G2 G1 G0 "
    "L7 L6 L5 L4 L3 L2 L1 L0 B3 B2 B1 B0"
).split()


def port_bit(p, mega):
    n = int(p[1:])
    if p.startswith("A"):
        return ("FK"[n // 8] if mega else "C", n % 8)
    if mega:
        return MEGA[n][0], int(MEGA[n][1])
    return ("D" if n < 8 else "B", n % 8)


def generate(d, b, symbol, out):
    mega = b.model == "ATmega2560"
    code = ["#include <avr/io.h>", "#include <avr/interrupt.h>"]
    init = []
    rows = mcu_inputs.rows(d)
    for p, c in d["pins"].items():
        s = symbol(p, c)
        port, bit = port_bit(p, mega)
        if c["mode"] == "ADC":
            n = int(p[1:])
            code.append(f"#define {s}_CHANNEL {n}")
            code.append(f"static inline uint16_t bf_read_{p}(void) {{")
            if mega:
                code.append("  ADCSRB=" + ("_BV(MUX5);" if n >= 8 else "0;"))
            ref = {"AVCC": 64, "Internal 1.1V": 128 if mega else 192, "External AREF": 0}[
                d["reference"]
            ]
            code.extend(
                [
                    f"  ADMUX={ref}|{n%8}; uint32_t sum=0;",
                    f"  for(uint8_t i=0;i<{c['samples']};i++) {{ ADCSRA|=_BV(ADSC); while(ADCSRA&_BV(ADSC)) {{}} sum+=ADC; }}",
                    f"  return sum/{c['samples']};",
                    "}",
                ]
            )
            continue
        code.extend(
            [
                f"#define {s}_MASK _BV({bit})",
                f"#define {s}_PORT PORT{port}",
                f"#define {s}_INPUT PIN{port}",
            ]
        )
        if c.get("id") in rows:
            code.append(f"#define {s}_DDR DDR{port}")
        output = c["mode"] == "Output"
        high = c["initial"] == "HIGH" if output else c["pull"] == "Up"
        init.extend(
            [
                f"PORT{port} {'|=' if high else '&= ~'}{s}_MASK;",
                f"DDR{port} {'|=' if output else '&= ~'}{s}_MASK;",
            ]
        )
    if any(c["mode"] == "ADC" for c in d["pins"].values()):
        init.append("ADCSRA=_BV(ADEN)|_BV(ADPS2)|_BV(ADPS1)|_BV(ADPS0);")
    for name, c in d["buses"].items():
        i = name[4:] or "0"
        bits, parity, stop = c.get("format", "8N1")
        divisor = round(16000000 / (8 * c["rate"])) - 1
        fmt = (int(bits) - 5) * 2 + dict(N=0, E=32, O=48)[parity] + (8 if stop == "2" else 0)
        init.extend(
            [
                f"UCSR{i}A=_BV(U2X{i}); UBRR{i}={divisor};",
                f"UCSR{i}C={fmt}; UCSR{i}B=_BV(RXEN{i})|_BV(TXEN{i});",
            ]
        )
    if timer(d):
        _, bits, top, _ = timer(d)
        code.extend(["volatile uint32_t bf_ticks;", "ISR(TIMER1_COMPA_vect) { ++bf_ticks; }"])
        init.extend(
            [
                f"TCCR1A=0; TCNT1=0; OCR1A={top}; TCCR1B=_BV(WGM12)|{bits};",
                *mcu_ports.compare_init(d),
                "TIMSK1=_BV(OCIE1A); sei();",
            ]
        )
    after, events = mcu_logic_c.attach(d, b, out, code, init, symbol)
    return "\n".join(
        code
        + ['#include "user.h"', *after, "int main(void) {"]
        + ["  " + line for line in init]
        + ["  user_setup();", "  for (;;) { " + events + "user_loop(); }" if events else "  for (;;) user_loop();", "}", ""]
    )
