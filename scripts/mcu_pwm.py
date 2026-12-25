"""PWM timing: requested against achievable frequency, resolution and duty, and timer allocation.

A pin without a "pwm" setting keeps the shared frequency and 8-bit duty of earlier versions. Requested
values are stored in the project. Counts are derived here and rounded once.
"""

from dataclasses import dataclass

import mcu_pico
from mcu_devices import BOARDS

DEFAULT = dict(hz=5000, bits=0, unit="percent", permille=500, pulse=1500, low=0, high=1000)
PRESETS = {
    "LED": dict(hz=5000, bits=0, unit="percent", permille=500),
    "Fan, 25 kHz": dict(hz=25000, bits=0, unit="percent", permille=0),
    "DC motor, 20 kHz": dict(hz=20000, bits=0, unit="percent", permille=0),
    "Servo, 50 Hz": dict(hz=50, bits=0, unit="us", pulse=1500, low=1000, high=2000),
    "Passive buzzer, 2 kHz": dict(hz=2000, bits=0, unit="percent", permille=0),
}
UNITS = ("percent", "us")


@dataclass(frozen=True)
class Plan:
    hz: float  # Achieved frequency, 0 when the framework chooses it.
    bits: int
    full: int  # The count that means always active.
    count: int  # The configured duty in counts.
    timer: str
    channel: int = -1
    divider: float = 0

    @property
    def period_us(self):
        return 1000000 / self.hz if self.hz else 0

    @property
    def active_us(self):
        return self.period_us * self.count / self.full

    def counts(self, value, unit):
        """Convert a duty in tenths of a percent, or a pulse in microseconds, to counts."""
        if unit == "us":
            if not self.hz:
                raise ValueError("Pulse width needs a pin with its own PWM timing.")
            ticks = int(value * self.full / self.period_us + 0.5)
        else:
            ticks = (2 * value * self.full + 1000) // 2000
        if not 0 <= ticks <= self.full:
            raise ValueError("The pulse does not fit into the PWM period.")
        return ticks


def managed(d):
    """True when the generated project cannot set the timing of a single pin."""
    family = BOARDS[d["board"]].family
    return family != "Pico" and not (family == "ESP" and d["framework"] in ("Arduino", "ESP-IDF"))


def check(c):
    """Type check of a stored setting. Raises ValueError."""
    if not isinstance(c, dict) or any(
        type(c.get(k, v)) is not type(v) for k, v in DEFAULT.items()
    ):
        raise ValueError("Invalid PWM settings.")


def settings(c):
    return {**DEFAULT, **c["pwm"]} if "pwm" in c else None


def pins(d):
    return [p for p, c in d["pins"].items() if c["mode"] == "PWM"]


def source_mhz(d):
    """LEDC source clock that the pinned Arduino core and ESP-IDF select."""
    b = BOARDS[d["board"]]
    return 80 if d["framework"] == "ESP-IDF" or b.model == "ESP32-WROOM-32" else 40


def _ledc(d, hz, bits):
    clock = source_mhz(d) * 1000000
    choices = [bits] if bits else range(14, 0, -1)
    for n in choices:
        divider = int(clock * 256 / (hz * (1 << n)) + 0.5)
        if n <= 14 and 256 <= divider < 1 << 18:
            return n, divider / 256, clock * 256 / divider / (1 << n)
    raise ValueError(f"{hz} Hz at {bits or 'any'} bits is outside the range of the PWM timer.")


def _pico(d, hz, bits):
    for n in [bits] if bits else range(15, 7, -1):
        try:
            divider, actual = mcu_pico.pwm(d["clock"], hz, n)
        except ValueError:
            continue
        return n, divider / 16, actual
    raise ValueError(f"{hz} Hz at {bits or '8-15'} bits is outside the range of the PWM slice.")


def _request(d, p):
    c = settings(d["pins"][p])
    if c:
        return (c["hz"], c["bits"])
    family = BOARDS[d["board"]].family
    hz = d["system"].get("pwm_hz", 5000 if family == "ESP" else 0)
    return (hz, d["system"].get("pwm_bits", 8) if family == "Pico" else 8)


def channels(d):
    """LEDC (channel, timer) of each PWM pin.

    Without custom timing this is the numbering of earlier versions. Arduino ties each pair of channels to
    one timer, so a group of pins with equal timing always starts on an even channel.
    """
    names = pins(d)
    arduino = d["framework"] == "Arduino"
    if arduino:
        names = sorted(names)
    if not any("pwm" in d["pins"][p] for p in names):
        return {p: (i, i // 2 % 4 if arduino else 0) for i, p in enumerate(names)}
    groups = {}
    for p in names:
        groups.setdefault(_request(d, p), []).append(p)
    out = {}
    channel = 0
    for index, members in enumerate(groups.values()):
        if arduino:
            channel += channel % 2
        for p in members:
            out[p] = (channel, channel // 2 % 4 if arduino else index)
            channel += 1
    return out


def capacity(d):
    """(channels, timers) available to this generator."""
    return (6, 4) if BOARDS[d["board"]].chip in ("esp32c3", "esp32c6") else (8, 4)


def slice_of(p):
    return int(p[2:]) % 16 // 2


def plan(d, p):
    """The achieved timing of one PWM pin. Raises ValueError when it cannot be produced."""
    c = d["pins"][p]
    own = settings(c)
    family = BOARDS[d["board"]].family
    if managed(d):
        if own:
            raise ValueError("This framework chooses the PWM frequency itself.")
        return Plan(0, 8, 255, c["duty"], "Framework managed")
    hz, bits = _request(d, p)
    if family == "Pico":
        n, divider, actual = _pico(d, hz, bits)
        draft = dict(hz=actual, bits=n, full=1 << n, timer=f"PWM slice {slice_of(p)}", divider=divider)
    else:
        n, divider, actual = _ledc(d, hz, bits)
        channel, timer = channels(d)[p]
        full = 255 if not own and d["framework"] == "Arduino" else 1 << n
        draft = dict(
            hz=actual, bits=n, full=full, timer=f"LEDC timer {timer}", channel=channel, divider=divider
        )
    result = Plan(count=0, **draft)
    if not own:
        count = c["duty"]
        if family == "Pico":
            count = round(count * result.full / 255)
    else:
        count = result.counts(own["pulse"] if own["unit"] == "us" else own["permille"], own["unit"])
    return Plan(count=count, **draft)


def electrical(c, timing, count=None):
    """The count to program, with inversion applied in software."""
    count = timing.count if count is None else count
    return timing.full - count if c["invert"] else count


def shared(d, p):
    """Other pins that change when the timing of this pin changes."""
    if managed(d):
        return []
    if BOARDS[d["board"]].family == "Pico":
        return [q for q in pins(d) if q != p and slice_of(q) == slice_of(p)]
    table = channels(d)
    return [q for q in pins(d) if q != p and table[q][1] == table[p][1]]


def apply(d, p, values, group=()):
    """Return a copy with new timing on a pin. Pins in group get the same frequency and resolution."""
    from copy import deepcopy

    d = deepcopy(d)
    for q in (p, *group):
        c = d["pins"][q]
        if q != p and c["locked"]:
            raise ValueError(f"{c['label'] or q} is locked.")
        old = settings(c)
        if old is None:
            old = dict(DEFAULT, permille=(c["duty"] * 2000 + 255) // 510)
        c["pwm"] = {**old, **(values if q == p else {k: values[k] for k in ("hz", "bits")})}
    return d


def validate(d, error):
    custom = [p for p in d["pins"] if "pwm" in d["pins"][p]]
    if not custom:
        return
    for p in custom:
        c = settings(d["pins"][p])
        if d["pins"][p]["mode"] != "PWM":
            error(p, "PWM timing needs a PWM output.")
            continue
        limit = 1000 if c["unit"] == "percent" else 1000000
        value = c["permille"] if c["unit"] == "percent" else c["pulse"]
        if c["unit"] not in UNITS or not 1 <= c["hz"] <= 1000000 or not 0 <= c["bits"] <= 16:
            error(p, "Invalid PWM frequency, resolution or unit.")
        elif not 0 <= c["low"] <= c["high"] <= limit or not c["low"] <= value <= c["high"]:
            error(p, "The PWM value is outside its own limits.")
        else:
            try:
                timing = plan(d, p)
                timing.counts(c["high"], c["unit"])
            except ValueError as exc:
                error(p, str(exc))
    if managed(d):
        return
    if BOARDS[d["board"]].family == "Pico":
        for p in custom:
            for q in shared(d, p):
                if _request(d, q) != _request(d, p):
                    error(p, f"Shares a PWM slice with {q}. Use the same frequency and resolution.")
        return
    limit, timers = capacity(d)
    used = channels(d)
    requests = {_request(d, p) for p in used}
    pairs = {channel // 2 for channel, _ in used.values()}
    if (
        max(channel for channel, _ in used.values()) >= limit
        or len(pairs if d["framework"] == "Arduino" else requests) > timers
    ):
        error(custom[0], "Not enough PWM timers for this many different frequencies.")


def describe(d, p):
    """Lines for the editor and reports."""
    c = d["pins"][p]
    own = settings(c)
    timing = plan(d, p)
    if not timing.hz:
        return [f"Framework managed frequency, 8-bit duty {timing.count}/255"]
    wanted = _request(d, p)[0]
    lines = [
        f"Requested {wanted} Hz" if wanted else "Fastest frequency",
        f"Achieved {timing.hz:.3f} Hz, period {timing.period_us:.3f} us",
        f"{timing.bits} bits, one step is {100/timing.full:.4f} % or {timing.period_us/timing.full:.4f} us",
        f"Active {timing.active_us:.3f} us ({100*timing.count/timing.full:.3f} %), "
        f"inactive {timing.period_us-timing.active_us:.3f} us",
        f"{timing.timer}, divider {timing.divider:g}",
    ]
    if wanted:
        lines[1] += f", error {100*(timing.hz-wanted)/wanted:+.3f} %"
    if c["invert"]:
        lines.append("Inverted: the active part of the period is electrically LOW")
    if own and own["unit"] == "us":
        lines.append(f"Pulse {own['pulse']} us, limits {own['low']} to {own['high']} us")
    others = shared(d, p)
    if others:
        lines.append("Shares this timer with " + ", ".join(d["pins"][q]["label"] or q for q in others))
    return lines
