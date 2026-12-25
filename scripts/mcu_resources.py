"""One list of the hardware each configured object uses.

Reports, the Summary panel and the final conflict check in mcu_model.validate all read this list. The
detailed electrical rules stay in the validators of each peripheral.
"""

from collections import namedtuple

import mcu_advanced
import mcu_idf
import mcu_logic
import mcu_ports
import mcu_project
import mcu_pwm
import mcu_tim
from mcu_devices import BOARDS

# owner is a stable ID, or the name of a fixed setting. pin is "" when the resource is not a pin.
Claim = namedtuple("Claim", "kind name owner text pin shared")

KINDS = ("pin", "peripheral", "timer", "dma", "interrupt", "clock", "memory")


def allocations(d):
    """Every claim, grouped by kind."""
    from mcu_model import roles, signals, timer

    b = BOARDS[d["board"]]
    fw = d["framework"]
    ports = d.get("ports", {})
    out = []

    def claim(kind, name, owner, text, pin="", shared=False):
        out.append(Claim(kind, name, owner, text, pin, shared))

    pwm = mcu_pwm.pins(d)
    for p, c in d["pins"].items():
        owner = c.get("id", p)
        text = (c["label"] or p) + " " + c["mode"]
        claim("pin", p, owner, text, p)
        if c["irq"] != "None" and b.family == "STM32":
            claim("interrupt", "EXTI line " + p[2:], owner, text, p)
        if c["mode"] == "PWM" and b.family == "ESP":
            channel, unit = mcu_pwm.channels(d)[p]
            claim("timer", f"LEDC channel {channel}", owner, text, p)
            if any("pwm" in d["pins"][q] for q in pwm):
                claim("timer", f"LEDC timer {unit}", owner, text, p, True)
        if c["mode"] == "PWM" and b.family == "Pico":
            n = int(p[2:]) % 16
            claim("timer", f"PWM slice {n//2} channel {'AB'[n%2]}", owner, text, p)

    labels = signals(d)
    for bus, c in d["buses"].items():
        owner = c.get("id", bus)
        for p, role in zip(c["pins"], roles(bus)):
            claim("pin", p, owner, f"{bus} {role}", p)
        for n, p in enumerate(c.get("cs", [])):
            claim("pin", p, owner, f"{bus} CS{n}", p)
        for role in ("RTS", "CTS"):
            if c.get(role):
                claim("pin", c[role], owner, f"{bus} {role}", c[role])
        unit = labels.get(c["pins"][0], bus).split(" ")[0] if c["pins"] else bus
        claim("peripheral", unit, owner, f"{bus} at {c['rate']}")
        for direction in ("rx", "tx"):
            if c.get(direction):
                claim("memory", f"{c[direction]} byte buffer", owner, f"{bus} {direction.upper()}", "", True)

    for p, role in mcu_ports.pins(d).items():
        claim("pin", p, "ports", role, p)
    if fw == "STM32Cube":
        mode = d["tim2"]["mode"]
        if mode != "Off":
            claim("timer", "TIM2", "tim2", mode)
            for p, role in mcu_tim.pins(mode).items():
                claim("pin", p, "tim2", role, p)
        if d["advanced"]["rate"]:
            claim("timer", "TIM1", "advanced", "Complementary PWM")
            for p, role in mcu_advanced.PAIR.items():
                claim("pin", p, "advanced", role, p)
    if timer(d):
        claim("timer", "Timer1", "system", f"Periodic interrupt at {d['system']['timer_hz']} Hz")
    for key, name in (
        ("oc3", "Timer3"),
        ("timer6", "TIM6"),
        ("ticker", "SDK ticker"),
        ("core_timer", "Core timer"),
        ("rtc", "RTC"),
    ):
        if ports.get(key):
            claim("timer", name, "ports", mcu_ports.options(d)[key][ports[key]])

    if fw == "AVR C" and mcu_logic.used(d):
        claim("timer", "Timer0", "system", "1 ms clock for buttons and rules")
    if mcu_logic.used(d):
        claim("memory", f"About {mcu_logic.memory(d)} bytes", "system", "Event runtime", "", True)

    for signal, (route, _) in mcu_ports.dma_routes(d).items():
        claim("dma", route, signal, signal)
    if fw == "Pico SDK":
        for key in ("adc_channel", *mcu_ports.PICO_TRANSFERS):
            if ports.get(key):
                claim("dma", f"DMA channel {ports[key]-1}", key, key.replace("_", " ").upper())
        if d["adc_dma"]:
            size = 2 * d["system"].get("adc_count", 128)
            claim("memory", f"{size} byte buffer", "system", "ADC DMA block", "", True)
    for bus, unit in mcu_ports.PDC.items():
        if ports.get(bus.lower() + "_pdc"):
            claim("dma", unit + " PDC", bus, bus)

    claim("clock", "CPU clock", "system", f"{d['clock']} MHz", "", True)
    for name, value in d["dividers"].items():
        claim("clock", name + " divider", "system", str(value), "", True)
    if b.family == "ESP" and d["system"].get("ota"):
        claim("memory", "Two OTA slots", "system", f"{mcu_idf.slot_size(b)//1024} KiB each", "", True)
    return sorted(out, key=lambda c: KINDS.index(c.kind))


def conflicts(d):
    """Pairs of claims on one resource. The second claim is the earlier owner."""
    owners = {}
    found = []
    for claim in allocations(d):
        if claim.shared:
            continue
        first = owners.setdefault((claim.kind, claim.name), claim)
        # A bus that names one pin twice also conflicts, although it has a single owner.
        if first is not claim:
            found.append((claim, first))
    return found


def table(d):
    """Lines for the Summary panel and reports."""
    clash = {(c.kind, c.name) for pair in conflicts(d) for c in pair}
    names = {value: key for value, (_, key) in mcu_project.ids(d).items()}
    for c in allocations(d):
        note = "  CONFLICT" if (c.kind, c.name) in clash else ""
        yield f"{c.kind:<11} {c.name:<22} {c.text}  ({names.get(c.owner, c.owner)}){note}"
