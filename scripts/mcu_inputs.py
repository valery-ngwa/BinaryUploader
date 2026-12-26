"""Rotary encoders, matrix keypads and touch sliders or wheels that drive a variable.

The settings are stored with the variable, as v["input"]. Controls follows C step by step, and
test_mcu_inputs.py feeds both the same signals and compares every result.
"""

KINDS = ("Encoder", "Keypad", "Slider", "Wheel")
# pins: encoder A and B, keypad rows and then columns, slider pads in their order.
INPUT = dict(kind="Encoder", pins=[], rows=0, step=1, pulses=4, wrap=False, reverse=False, smooth=1, move=1, release="Keep")
PULSES = {"4, most knobs": 4, "2": 2, "1": 1}
SCAN_MS, STABLE = 5, 4


def full(x):
    return {**INPUT, **x}


def check(x):
    """Structure check. Raises ValueError."""
    good = isinstance(x, dict) and all(type(x.get(k, v)) is type(v) for k, v in INPUT.items())
    if not good or full(x)["kind"] not in KINDS or len(x.get("pins", [])) > 16 or not all(isinstance(p, str) for p in x.get("pins", [])):
        raise ValueError("Invalid settings of a knob, keypad or slider.")


def controls(d):
    """(variable index, complete settings) of each variable that such an input drives."""
    return [(i, full(v["input"])) for i, v in enumerate(d.get("variables", [])) if v.get("input") is not None]


def scanned(d):
    """IDs of the pins in use, in the order of the generated adapters."""
    return [p for _, x in controls(d) for p in x["pins"]]


def rows(d):
    return [p for _, x in controls(d) if x["kind"] == "Keypad" for p in x["pins"][: x["rows"]]]


def names(x):
    n = len(x["pins"])
    if x["kind"] == "Encoder":
        return ["A", "B"]
    if x["kind"] == "Keypad":
        return [f"row {i + 1}" for i in range(x["rows"])] + [f"column {i + 1}" for i in range(n - x["rows"])]
    return [f"pad {i + 1}" for i in range(n)]


def text(d, v):
    import mcu_logic

    x = full(v["input"])
    known = {c["id"]: mcu_logic.label(d, c["id"]) for c in d["pins"].values() if "id" in c}
    return x["kind"].lower() + " on " + ", ".join(known.get(p, "a missing pin") for p in x["pins"])


def validate(d, error, warn):
    import mcu_logic as logic

    pins = {c["id"]: (p, c) for p, c in d["pins"].items() if "id" in c}
    taken = {}
    for i, x in controls(d):
        v = logic.full(d["variables"][i], logic.VARIABLE)
        name, kind, n = v["name"], x["kind"], len(x["pins"])
        low, high = logic.bounds(v)
        if logic.derived(v):
            error("", f"{name} is calculated or measured, so an input cannot drive it as well.")
        if kind == "Encoder" and n != 2:
            error("", f"{name}: an encoder needs the pins A and B.")
        if kind == "Keypad":
            columns = n - x["rows"]
            if not 1 <= x["rows"] <= 8 or not 1 <= columns <= 8:
                error("", f"{name}: a keypad needs 1 to 8 rows and 1 to 8 columns.")
            elif low > 0 or high < x["rows"] * columns:
                error("", f"{name}: the range has to contain 0 for no key and the {x['rows'] * columns} keys.")
        if kind in ("Slider", "Wheel") and not (2 if kind == "Slider" else 3) <= n <= 12:
            error("", f"{name}: a {kind.lower()} needs {'2' if kind == 'Slider' else '3'} to 12 pads.")
        if x["pulses"] not in (1, 2, 4) or not 1 <= x["step"] <= max(1, high - low):
            error("", f"{name}: use 1, 2 or 4 pulses for each click and a step inside the range.")
        if not 0 <= x["smooth"] <= 4 or not 1 <= x["move"] <= max(1, high - low) or x["release"] not in ("Keep", "Unknown"):
            error("", f"{name}: use a smoothing from 0 to 4 and a smallest movement of at least 1.")
        if v["age"] and kind != "Encoder":
            warn("", f"{name} expires although its input is still held.")
        for role, ident in zip(names(x), x["pins"]):
            if ident not in pins:
                error("", f"{name}: choose a pin for {role}.")
                continue
            p, c = pins[ident]
            want = "Touch" if kind in ("Slider", "Wheel") else "Input"
            if c["mode"] != want:
                error(p, f"{name} needs the {want} function on this pin.")
            if ident in taken or "button" in c:
                error(p, f"{name} cannot share this pin with {taken.get(ident, 'a button')}.")
            taken[ident] = name
            if want == "Input" and c["pull"] != "Up" and not role.startswith("row"):
                warn(p, f"{name} needs a pull-up here. Select Up, or add a resistor.")
            if role.startswith("row") and c["irq"] != "None":
                error(p, "A keypad row cannot use an interrupt.")


# ---- firmware

STATE = """
/* Knobs, keypads and sliders. bf_pin reads an input or a raw touch value, bf_row pulls a keypad row low. */
static int32_t bf_pin(uint8_t i);
"""
ENCODER = """
typedef struct { uint8_t last, ready; int8_t rest; } bf_knob;
static bf_knob bf_knobs[%d];
static void bf_turn(uint8_t k, uint8_t a, uint8_t variable, int32_t step, int8_t pulses, uint8_t wrap) {
  static const int8_t moves[16] = {0, 1, -1, 0, -1, 0, 0, 1, 1, 0, 0, -1, 0, -1, 1, 0};
  bf_knob *s = &bf_knobs[k];
  uint8_t now = (uint8_t)((bf_pin(a) != 0) | (bf_pin((uint8_t)(a + 1)) != 0) << 1);
  int32_t low = bf_low[variable], high = bf_high[variable], value;
  if (!s->ready) { s->ready = 1; s->last = now; return; }
  s->rest = (int8_t)(s->rest + moves[s->last << 2 | now]);
  s->last = now;
  if (s->rest < pulses && s->rest > -pulses) return;
  if (s->rest < 0) step = -step;
  s->rest = 0;
  if (!bf_variables[variable].known) { bf_set(variable, step < 0 ? high : low); return; }
  value = bf_variables[variable].value + step;
  if (value > high) value = wrap ? low : high;
  if (value < low) value = wrap ? high : low;
  if (value != bf_variables[variable].value) bf_set(variable, value);
}
"""
KEYPAD = """
static void bf_row(uint8_t i, uint8_t on);
static void bf_settle(void);
typedef struct { uint32_t at; uint8_t last, next, same; } bf_pad;
static bf_pad bf_pads[%d];
/* A held key stays the answer while others are pressed. Otherwise exactly one key has to be down. */
static void bf_keys(uint8_t k, uint8_t first, uint8_t row, uint8_t rows, uint8_t columns, uint8_t variable) {
  bf_pad *s = &bf_pads[k];
  uint8_t r, c, down = 0, found = 0, held = 0;
  if (bf_clock - s->at < %dUL) return;
  s->at = bf_clock;
  for (r = 0; r < rows; ++r) {
    bf_row((uint8_t)(row + r), 1);
    bf_settle();
    for (c = 0; c < columns; ++c)
      if (!bf_pin((uint8_t)(first + rows + c))) {
        uint8_t key = (uint8_t)(r * columns + c + 1);
        ++down;
        found = key;
        if (key == s->last) held = 1;
      }
    bf_row((uint8_t)(row + r), 0);
  }
  found = held ? s->last : down == 1 ? found : 0;
  if (found != s->next) { s->next = found; s->same = 0; }
  if (s->same < %d) { ++s->same; return; }
  if (found == s->last) return;
  s->last = found;
  bf_set(variable, found);
}
"""
SLIDER = """
typedef struct { int32_t sum; uint8_t count; } bf_strip_pad;
typedef struct { uint32_t at; int32_t position; uint8_t on; } bf_strip;
static bf_strip_pad bf_strip_pads[%d];
static bf_strip bf_strips[%d];
static const int32_t bf_strip_limits[][3] = {%s}; /* press, release, rising */
static void bf_slide(uint8_t k, uint8_t a, uint8_t pad, uint8_t n, uint8_t wheel, uint8_t variable, uint8_t reverse,
                     uint8_t smooth, int32_t move, uint8_t forget) {
  bf_strip *s = &bf_strips[k];
  int32_t strength[12], low = bf_low[variable], span = bf_high[variable] - low, position, value, length;
  int64_t total = 0, weighted = 0;
  uint8_t i, touched = 0, ready = 1, start = 0, groups = 0, active = 0;
  if (bf_clock - s->at < %dUL) return;
  s->at = bf_clock;
  for (i = 0; i < n; ++i) {
    bf_strip_pad *p = &bf_strip_pads[pad + i];
    const int32_t *limit = bf_strip_limits[pad + i];
    int32_t raw = bf_pin((uint8_t)(a + i));
    if (p->count < 8) {
      p->sum += raw; ready = 0;
      if (++p->count == 8) p->sum *= 2;
      continue;
    }
    strength[i] = limit[2] ? raw - p->sum / 16 : p->sum / 16 - raw;
    if (strength[i] >= limit[0]) touched = 1;
    if (strength[i] <= limit[1]) {
      if (strength[i] < -limit[0]) p->sum = raw * 16;
      else p->sum += raw - p->sum / 16;
      strength[i] = 0;
    } else active = 1;
  }
  if (!ready) return;
  if (!active || (!s->on && !touched)) {
    if (s->on && forget) bf_variables[variable].known = 0;
    s->on = 0;
    return;
  }
  for (i = 0; i < n; ++i)
    if (strength[i] && !(i ? strength[i - 1] : wheel ? strength[n - 1] : 0)) { ++groups; start = i; }
  if (groups > 1) { bf_variables[variable].known = 0; s->on = 0; return; } /* Two fingers, no clear position. */
  for (i = 0; i < n; ++i) {
    int32_t x = strength[(start + i) %% n];
    if (!x) break;
    total += x; weighted += (int64_t)x * i * 256;
  }
  length = (wheel ? n : n - 1) * 256L;
  position = (int32_t)(weighted / total) + start * 256L;
  if (wheel) position %%= length;
  if (s->on) {
    int32_t change = position - s->position;
    if (wheel && change > length / 2) change -= length;
    if (wheel && change < -(length / 2)) change += length;
    position = s->position + change / (1L << smooth);
    if (wheel) position = (position + length) %% length;
  }
  value = wheel ? (int32_t)((int64_t)position * (span + 1) / length) : (int32_t)((int64_t)position * span / length);
  value = reverse ? low + span - value : low + value;
  active = s->on;
  s->on = 1; s->position = position;
  if (active && bf_variables[variable].known) {
    int32_t gap = value - bf_variables[variable].value;
    if (gap < move && gap > -move) return;
  }
  bf_set(variable, value);
}
"""


def _plan(d):
    """(kind, own index, variable, settings, first pin, first row or pad) of each control."""
    at, count = 0, {}
    for i, x in controls(d):
        kind = "Slider" if x["kind"] == "Wheel" else x["kind"]
        own, extra = count.get(kind, (0, 0))
        yield kind, own, i, x, at, extra
        count[kind] = own + 1, extra + (x["rows"] if kind == "Keypad" else len(x["pins"]))
        at += len(x["pins"])


def declarations(d):
    plan = list(_plan(d))
    number = lambda kind: sum(p[0] == kind for p in plan)
    yield STATE
    if number("Encoder"):
        yield ENCODER % number("Encoder")
    if number("Keypad"):
        yield KEYPAD % (number("Keypad"), SCAN_MS, STABLE - 1)
    if number("Slider"):
        limits = [limit for p in plan if p[0] == "Slider" for limit in _limits(d, p[3])]
        table = ", ".join(f"{{{a}L, {b}L, {c}}}" for a, b, c in limits)
        import mcu_logic

        yield SLIDER % (len(limits), number("Slider"), table, mcu_logic.SAMPLE_MS)


def _limits(d, x):
    import mcu_logic

    pins = {c["id"]: c for c in d["pins"].values()}
    for p in x["pins"]:
        t = mcu_logic.full(pins[p].get("touch", {}), mcu_logic.TOUCH)
        yield t["press"], t["release"], int(t["direction"] == "Rising")


def polls(d):
    for kind, own, i, x, at, extra in _plan(d):
        if kind == "Encoder":
            yield f"  bf_turn({own}, {at}, {i}, {-x['step'] if x['reverse'] else x['step']}L, {x['pulses']}, {int(x['wrap'])});"
        elif kind == "Keypad":
            yield f"  bf_keys({own}, {at}, {extra}, {x['rows']}, {len(x['pins']) - x['rows']}, {i});"
        else:
            yield (
                f"  bf_slide({own}, {at}, {extra}, {len(x['pins'])}, {int(x['kind'] == 'Wheel')}, {i}, {int(x['reverse'])}, "
                f"{x['smooth']}, {x['move']}L, {int(x['release'] == 'Unknown')});"
            )


def row_code(d, fw, name):
    """Statements that release or drive each keypad row. They follow the C variable on."""
    pins = {c["id"]: (p, c) for p, c in d["pins"].items()}
    for ident in rows(d):
        p, c = pins[ident]
        s = name(p)
        pull = c["pull"]
        yield {
            "Arduino": f"digitalWrite({s}, LOW); pinMode({s}, on ? OUTPUT : {dict(Up='INPUT_PULLUP', Down='INPUT_PULLDOWN').get(pull, 'INPUT')}); break;",
            "ESP-IDF": f"gpio_set_level({s}, 0); gpio_set_direction({s}, on ? GPIO_MODE_OUTPUT : GPIO_MODE_INPUT); break;",
            "Pico SDK": f"gpio_put({s}, 0); gpio_set_dir({s}, on); break;",
            "STM32Cube": f"bf_direction({s}_PORT, {s}_PIN, on, GPIO_{dict(Up='PULLUP', Down='PULLDOWN').get(pull, 'NOPULL')}); break;",
            "AVR C": f"{s}_PORT &= (uint8_t)~{s}_MASK; if (on) {s}_DDR |= {s}_MASK; else {{ {s}_DDR &= (uint8_t)~{s}_MASK;{f' {s}_PORT |= {s}_MASK;' if pull == 'Up' else ''} }} break;",
        }[fw]


SETTLE = {
    "Arduino": "delayMicroseconds(5);", "ESP-IDF": "esp_rom_delay_us(5);", "Pico SDK": "busy_wait_us_32(5);", "AVR C": "_delay_us(5);",
    "STM32Cube": "volatile uint32_t n = SystemCoreClock / 1000000; while (n--) {}",
}
HELPERS = {
    "ESP-IDF": '#include "esp_rom_sys.h"', "AVR C": "#include <util/delay.h>",
    "STM32Cube": """static void bf_direction(GPIO_TypeDef *port, uint32_t pin, uint8_t on, uint32_t pull) {
  GPIO_InitTypeDef g = {0};
  HAL_GPIO_WritePin(port, pin, GPIO_PIN_RESET);
  g.Pin = pin; g.Mode = on ? GPIO_MODE_OUTPUT_PP : GPIO_MODE_INPUT; g.Pull = pull; g.Speed = GPIO_SPEED_FREQ_LOW;
  HAL_GPIO_Init(port, &g);
}""",
}


# ---- lines of a preview script

CYCLE = (3, 2, 0, 1)  # The states of both contacts while an encoder turns up.
EDGE_MS = 2


def gesture(x, text, where):
    """(what, number) for a line such as "turn 3", "press 5" or "touch 50". None when the text is something else."""
    word, _, rest = text.partition(" ")
    if word not in ("turn", "press", "release", "touch"):
        return None
    wanted = {"Encoder": ("turn",), "Keypad": ("press", "release")}.get(x["kind"], ("touch",))
    rest = rest.strip()
    try:
        number = -1 if word == "touch" and rest == "none" else int(rest)
        low, high = {"turn": (-1000, 1000), "touch": (-1 if rest == "none" else 0, 100)}.get(word, (1, x["rows"] * (len(x["pins"]) - x["rows"])))
        if word not in wanted or not low <= number <= high:
            raise ValueError
    except ValueError:
        example = {"Encoder": "turn 3 or turn -3", "Keypad": "press 5 and release 5"}.get(x["kind"], "touch 50 for the middle and touch none")
        raise ValueError(f"{where}: use {example}.") from None
    return word, number


class Player:
    """Turns gestures into contact levels, readings and pressed keys. put(pin, value) gives a pin its level or reading."""

    def __init__(self, engine, d, put):
        self.engine, self.put = engine, put
        self.items = {key: (x, pins, limits) for key, x, pins, limits, _ in engine.controls.items}
        self.edges, self.phase, self.free = {}, {}, {}

    def rest(self, key):
        """Readings of untouched pads. Only for a script that touches them."""
        _, pins, limits = self.items[key]
        for p, (press, _, _) in zip(pins, limits):
            self.put(p, max(1000, 8 * press))

    def play(self, key, what, number, now):
        x, pins, limits = self.items[key]
        if what in ("press", "release"):
            (self.engine.keys.add if what == "press" else self.engine.keys.discard)((key, number))
        elif what == "turn":
            at = max(now, self.free.get(key, 0))
            for _ in range(abs(number) * x["pulses"]):
                self.phase[key] = (self.phase.get(key, 0) + (1 if number > 0 else -1)) % 4
                state = CYCLE[self.phase[key]]
                self.edges.setdefault(at, []).extend(zip(pins, (state & 1, state >> 1)))
                at += EDGE_MS
            self.free[key] = at
        else:
            n = len(pins)
            place = number / 100 * (n if x["kind"] == "Wheel" else n - 1)
            for i, (p, (press, _, rising)) in enumerate(zip(pins, limits)):
                away = abs(place - i)
                if x["kind"] == "Wheel":
                    away = min(away, n - away)
                strength = round(4 * press * max(0, 1 - away)) if number >= 0 else 0
                self.put(p, max(1000, 8 * press) + (strength if rising else -strength))

    def poll(self, now):
        for p, level in self.edges.pop(now, ()):
            self.put(p, level)


# ---- the same in Python


def cut(a, b):
    """Division that drops the remainder, as in C."""
    return -(-a // b) if a < 0 else a // b


MOVES = (0, 1, -1, 0, -1, 0, 0, 1, 1, 0, 0, -1, 0, -1, 1, 0)


class Controls:
    """engine offers clock, levels, readings, keys, variables and set. keys holds pressed (variable ID, key) pairs."""

    def __init__(self, engine, d):
        self.engine = engine
        self.items = []
        pins = {c["id"]: p for p, c in d["pins"].items() if "id" in c}
        for i, x in controls(d):
            limits = list(_limits(d, x)) if x["kind"] in ("Slider", "Wheel") else []
            state = dict(ready=False, last=0, rest=0, at=0, next=0, same=0, on=False, position=0, sums=[0] * len(limits), counts=[0] * len(limits))
            self.items.append((d["variables"][i]["id"], x, [pins[p] for p in x["pins"]], limits, state))
        for _, x, own, limits, _ in self.items:
            for p in own if not limits else ():
                engine.levels.setdefault(p, 1)

    def poll(self):
        for item in self.items:
            getattr(self, "_" + item[1]["kind"].lower())(*item)

    def _due(self, s, ms):
        if (self.engine.clock - s["at"]) % (1 << 32) < ms:
            return False
        s["at"] = self.engine.clock
        return True

    def _encoder(self, key, x, pins, _, s):
        a, b = (int(bool(self.engine.levels[p])) for p in pins)
        now = a | b << 1
        if not s["ready"]:
            s.update(ready=True, last=now)
            return
        s["rest"] += MOVES[s["last"] << 2 | now]
        s["last"] = now
        if abs(s["rest"]) < x["pulses"]:
            return
        step = -x["step"] if x["reverse"] else x["step"]
        step = -step if s["rest"] < 0 else step
        s["rest"] = 0
        v = self.engine.variables[key]
        if not v.known:
            self.engine.set(key, v.high if step < 0 else v.low)
            return
        value = v.value + step
        if value > v.high:
            value = v.low if x["wrap"] else v.high
        elif value < v.low:
            value = v.high if x["wrap"] else v.low
        if value != v.value:
            self.engine.set(key, value)

    def _keypad(self, key, x, pins, _, s):
        if not self._due(s, SCAN_MS):
            return
        down = sorted(k for v, k in self.engine.keys if v == key)
        found = s["last"] if s["last"] in down else down[0] if len(down) == 1 else 0
        if found != s["next"]:
            s.update(next=found, same=0)
        if s["same"] < STABLE - 1:
            s["same"] += 1
            return
        if found != s["last"]:
            s["last"] = found
            self.engine.set(key, found)

    def _slider(self, key, x, pins, limits, s):
        import mcu_logic

        if not self._due(s, mcu_logic.SAMPLE_MS):
            return
        n, wheel = len(pins), x["kind"] == "Wheel"
        strength, touched, active, ready = [0] * n, False, False, True
        for i, (p, (press, release, rising)) in enumerate(zip(pins, limits)):
            raw = self.engine.readings.get(p) or 0
            if s["counts"][i] < 8:
                s["sums"][i] += raw
                s["counts"][i] += 1
                ready = False
                if s["counts"][i] == 8:
                    s["sums"][i] *= 2
                continue
            base = cut(s["sums"][i], 16)
            strength[i] = raw - base if rising else base - raw
            touched |= strength[i] >= press
            if strength[i] <= release:
                s["sums"][i] = raw * 16 if strength[i] < -press else s["sums"][i] + raw - base
                strength[i] = 0
            else:
                active = True
        if not ready:
            return
        v = self.engine.variables[key]
        if not active or not s["on"] and not touched:
            if s["on"] and x["release"] == "Unknown":
                self.engine.invalidate(key)
            s["on"] = False
            return
        starts = [i for i in range(n) if strength[i] and not (strength[i - 1] if i or wheel else 0)]
        if len(starts) > 1:
            self.engine.invalidate(key)
            s["on"] = False
            return
        start = starts[0] if starts else 0
        total = weighted = 0
        for i in range(n):
            y = strength[(start + i) % n]
            if not y:
                break
            total += y
            weighted += y * i * 256
        length = (n if wheel else n - 1) * 256
        position = weighted // total + start * 256
        if wheel:
            position %= length
        if s["on"]:
            change = position - s["position"]
            if wheel and change > length // 2:
                change -= length
            if wheel and change < -(length // 2):
                change += length
            position = s["position"] + cut(change, 1 << x["smooth"])
            if wheel:
                position = (position + length) % length
        span = v.high - v.low
        value = position * (span + 1) // length if wheel else position * span // length
        value = v.low + span - value if x["reverse"] else v.low + value
        before = s["on"]
        s.update(on=True, position=position)
        if before and v.known and abs(value - v.value) < x["move"]:
            return
        self.engine.set(key, value)

    _wheel = _slider
