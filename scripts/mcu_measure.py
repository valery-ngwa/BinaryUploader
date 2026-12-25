"""From a raw reading to a published value: plausibility, filter, calibration curve and quality.

Meter follows C step by step. test_mcu_measure.py feeds both the same readings and compares every result.
All numbers are whole. A result is rounded to the nearest whole number, half away from zero.
"""

import math

FILTERS = ("None", "Average", "Median", "Low-pass")
OUTSIDE = ("Unknown", "Hold the end", "Extend the line")
ORDERS = ("Filter, then curve", "Curve, then filter")
QUALITY = ("good", "no reading", "below the plausible range", "above the plausible range", "outside the curve or the variable's range", "filter is filling", "jump ignored")
MEASURE = dict(source="", every=100, low=0, high=4095, jump=0, filter=FILTERS[0], size=5, order=ORDERS[0], points=[], outside=OUTSIDE[0])
RECORD = dict(variable="", instance="", board="", equipment="", unit="", uncertainty="", date="", notes="", valid=True, points=[], samples=[], outside=OUTSIDE[0])
POINTS, PATIENCE = 16, 3
BIG = 1 << 30


def full(m):
    return {**MEASURE, **m}


def check(m):
    if not isinstance(m, dict) or any(type(m.get(k, v)) is not type(v) for k, v in MEASURE.items()):
        raise ValueError("Invalid measurement settings.")
    _pairs(m.get("points", []))


def _pairs(points):
    if not all(isinstance(p, list) and len(p) == 2 and all(type(x) is int for x in p) for p in points):
        raise ValueError("Invalid calibration points.")


def check_records(items):
    if not isinstance(items, list) or not all(isinstance(r, dict) and all(type(r.get(k, v)) is type(v) for k, v in RECORD.items()) for r in items):
        raise ValueError("Invalid calibration records.")
    for r in items:
        _pairs(r.get("points", []))
        _pairs(r.get("samples", []))


def problems(m):
    """What is wrong with the settings, without the source."""
    m = full(m)
    if not 10 <= m["every"] <= 3600000:
        yield "needs a sample period from 10 ms to one hour"
    if not -BIG < m["low"] < m["high"] < BIG or not 0 <= m["jump"] < BIG:
        yield "has an invalid plausible range"
    if m["filter"] not in FILTERS or m["outside"] not in OUTSIDE or m["order"] not in ORDERS:
        yield "has an unknown setting"
    elif m["filter"] != "None" and not 2 <= m["size"] <= (64 if m["filter"] == "Low-pass" else 15):
        yield "needs a filter size of 2 to 15, or to 64 for the low-pass filter"
    elif m["filter"] == "Median" and not m["size"] % 2:
        yield "needs an odd size for the median filter"
    points = m["points"]
    if len(points) == 1 or len(points) > POINTS:
        yield f"needs no curve or 2 to {POINTS} points"
    if any(max(map(abs, p)) >= BIG for p in points):
        yield "has a curve point that is too large"
    raw = [p[0] for p in points]
    if len(raw) != len(set(raw)):
        yield "has two curve points with the same raw value"
    elif raw != sorted(raw):
        yield "needs its curve points in rising order"


def cautions(m):
    m = full(m)
    p = m["points"]
    if p and (p[0][0] > m["low"] or p[-1][0] < m["high"]) and m["outside"] == OUTSIDE[2]:
        yield "extends its curve beyond the measured points, where nothing was checked"
    rising = [b[1] > a[1] for a, b in zip(p, p[1:])]
    if len(set(rising)) > 1 or any(a[1] == b[1] for a, b in zip(p, p[1:])):
        yield "has a curve that does not always rise or always fall. Check the points for a mistake"


def divide(a, b):
    """Nearest whole number, half away from zero."""
    q = (abs(a) * 2 + abs(b)) // (2 * abs(b))
    return q if (a < 0) == (b < 0) else -q


def curve(points, outside, x):
    """Value for a raw reading, or None."""
    if not points:
        return x
    if x < points[0][0] or x > points[-1][0]:
        if outside == OUTSIDE[0]:
            return None
        if outside == OUTSIDE[1]:
            return points[0 if x < points[0][0] else -1][1]
    i = 0
    while i < len(points) - 2 and x > points[i + 1][0]:
        i += 1
    (a, c), (b, e) = points[i], points[i + 1]
    y = c + divide((x - a) * (e - c), b - a)
    return y if abs(y) < BIG else None


class Meter:
    def __init__(self, m):
        self.m = full(m)
        self.history, self.sum, self.count = [], 0, 0
        self.last, self.jumps, self.quality = None, 0, 1
        self.stages = {}  # For the preview only.

    def clear(self, quality):
        self.history, self.count, self.last, self.jumps, self.quality = [], 0, None, 0, quality

    def smooth(self, x):
        """Filtered value, or None while the filter is filling."""
        kind, size = self.m["filter"], self.m["size"]
        if kind == "None":
            return x
        if kind == "Low-pass":
            self.sum = self.sum + x - divide(self.sum, size) if self.count else x * size
            self.count = 1
            return divide(self.sum, size)
        self.history = (self.history + [x])[-size:]
        if len(self.history) < size:
            return None
        return sorted(self.history)[size // 2] if kind == "Median" else divide(sum(self.history), size)

    def feed(self, x):
        """Returns (keep, value). keep means that the published value stays as it is."""
        m = self.m
        self.stages = {"raw": x}
        if x is None or not m["low"] <= x <= m["high"]:
            self.clear(1 if x is None else 2 if x < m["low"] else 3)
            return False, None
        if m["jump"] and self.last is not None and abs(x - self.last) > m["jump"]:
            self.jumps += 1
            if self.jumps < PATIENCE:
                self.quality = 6
                return True, None
            self.clear(0)  # It really changed, so the filter starts again.
        self.last, self.jumps = x, 0
        first = m["order"] == ORDERS[1]
        if first:
            x = self.stages["curve"] = curve(m["points"], m["outside"], x)
            if x is None:
                self.clear(4)
                return False, None
        x = self.stages["filter"] = self.smooth(x)
        if x is None:
            self.quality = 5
            return False, None
        if not first:
            x = self.stages["curve"] = curve(m["points"], m["outside"], x)
        self.quality = 4 if x is None else 0
        return False, x


def delay(m):
    """(ms by which the filter follows a change, bytes of RAM). Calculated from the settings."""
    m = full(m)
    size = m["size"]
    ms = 0 if m["filter"] == "None" else size * m["every"] if m["filter"] == "Low-pass" else (size - 1) * m["every"] // 2
    return ms, 36 + (4 * size if m["filter"] in FILTERS[1:3] else 0)


# ---- curves from reference samples -------------------------------------------------------------------


def fit(samples, count=2):
    """Points of a curve from (raw, reference) samples. Two points are the best straight line, more go through means."""
    grouped = {}
    for x, y in samples:
        grouped.setdefault(x, []).append(y)
    if len(grouped) < 2:
        raise ValueError("Take samples at two different raw values at least.")
    xs = sorted(grouped)
    if count == 2:
        n = len(samples)
        mx, my = sum(x for x, _ in samples) / n, sum(y for _, y in samples) / n
        slope = sum((x - mx) * (y - my) for x, y in samples) / sum((x - mx) ** 2 for x, _ in samples)
        return [[x, _round(my + slope * (x - mx))] for x in (xs[0], xs[-1])]
    points = [[x, _round(sum(grouped[x]) / len(grouped[x]))] for x in xs]
    if len(points) > POINTS:
        raise ValueError(f"Use samples at no more than {POINTS} raw values, or a straight line.")
    return points


def _round(x):
    return int(math.floor(abs(x) + 0.5)) * (1 if x >= 0 else -1)


def residuals(samples, points, outside=OUTSIDE[2]):
    """(raw, reference, curve, difference) of each sample."""
    out = []
    for x, y in samples:
        z = curve(points, outside, x)
        out.append((x, y, z, None if z is None else z - y))
    return out


def thermistor(full_scale, resistor, nominal, beta, low, high, pulled_up=True, scale=10):
    """Curve of an NTC in a divider: raw readings to 1/scale degrees. pulled_up: the fixed resistor goes to the supply."""
    if not (0 < full_scale < BIG and 0 < resistor and 0 < nominal and 500 <= beta <= 10000 and -60 <= low < high <= 300):
        raise ValueError("Use positive resistances, a beta of 500 to 10000 and -60 to 300 degrees.")
    points = {}
    for i in range(POINTS):
        t = low + (high - low) * i / (POINTS - 1)
        r = nominal * math.exp(beta * (1 / (t + 273.15) - 1 / 298.15))
        ratio = r / (r + resistor) if pulled_up else resistor / (r + resistor)
        points.setdefault(_round(ratio * full_scale), _round(t * scale))
    if len(points) < 2:
        raise ValueError("This divider gives the same reading over the whole range.")
    return [list(p) for p in sorted(points.items())]


# ---- C -----------------------------------------------------------------------------------------------

C = r"""
/* filter: 0 none, 1 average, 2 median, 3 low-pass. outside: 0 unknown, 1 hold, 2 extend. first: the curve comes first */
typedef struct { int32_t low, high, jump; uint32_t every; uint16_t point, history; uint8_t variable, filter, size, first, outside, points; } bf_meter;
typedef struct { int64_t sum; int32_t last; uint32_t at; uint8_t count, next, jumps, seen; } bf_meter_state;
/* 0 good, 1 no reading, 2 below and 3 above the plausible range, 4 outside the curve, 5 filter is filling, 6 jump ignored */
static uint8_t bench_quality[BF_METERS];
static bf_meter_state bf_meter_states[BF_METERS];
static int32_t bf_history[BF_HISTORY];
static int64_t bf_divide(int64_t a, int64_t b) {
  uint8_t down = (a < 0) != (b < 0);
  int64_t q;
  if (a < 0) a = -a;
  if (b < 0) b = -b;
  q = (a * 2 + b) / (2 * b);
  return down ? -q : q;
}
static uint8_t bf_curve(const bf_meter *m, int32_t *x) {
  const int32_t (*p)[2] = bf_points + m->point;
  uint8_t i = 0, n = m->points;
  int64_t y;
  if (!n) return 1;
  if (*x < p[0][0] || *x > p[n - 1][0]) {
    if (!m->outside) return 0;
    if (m->outside == 1) { *x = p[*x < p[0][0] ? 0 : n - 1][1]; return 1; }
  }
  while (i < n - 2 && *x > p[i + 1][0]) ++i;
  y = p[i][1] + bf_divide(((int64_t)*x - p[i][0]) * ((int64_t)p[i + 1][1] - p[i][1]), (int64_t)p[i + 1][0] - p[i][0]);
  if (y <= -1073741824LL || y >= 1073741824LL) return 0;
  *x = (int32_t)y;
  return 1;
}
static uint8_t bf_smooth(const bf_meter *m, bf_meter_state *s, int32_t *x) {
  int32_t *h = bf_history + m->history, sorted[15];
  uint8_t i, k;
  int64_t sum = 0;
  if (!m->filter) return 1;
  if (m->filter == 3) {
    s->sum = s->count ? s->sum + *x - bf_divide(s->sum, m->size) : (int64_t)*x * m->size;
    s->count = 1;
    *x = (int32_t)bf_divide(s->sum, m->size);
    return 1;
  }
  h[s->next] = *x;
  s->next = (uint8_t)((s->next + 1) % m->size);
  if (s->count < m->size) ++s->count;
  if (s->count < m->size) return 0;
  for (i = 0; i < m->size; ++i) {
    sum += h[i];
    for (k = i; k && sorted[k - 1] > h[i]; --k) sorted[k] = sorted[k - 1];
    sorted[k] = h[i];
  }
  *x = m->filter == 2 ? sorted[m->size / 2] : (int32_t)bf_divide(sum, m->size);
  return 1;
}
static uint8_t bf_judge(uint8_t k, uint8_t known, int32_t *x) {
  const bf_meter *m = &bf_meters[k];
  bf_meter_state *s = &bf_meter_states[k];
  if (!known || *x < m->low || *x > m->high) { s->count = s->next = s->seen = s->jumps = 0; return !known ? 1 : *x < m->low ? 2 : 3; }
  if (m->jump && s->seen && ((int64_t)*x - s->last > m->jump || (int64_t)s->last - *x > m->jump)) {
    if (++s->jumps < 3) return 6;
    s->count = s->next = 0; /* It really changed, so the filter starts again. */
  }
  s->last = *x; s->seen = 1; s->jumps = 0;
  if (m->first && !bf_curve(m, x)) { s->count = s->next = s->seen = 0; return 4; }
  if (!bf_smooth(m, s, x)) return 5;
  return m->first || bf_curve(m, x) ? 0 : 4;
}
static void bf_measure(uint8_t k, uint8_t known, int32_t x) {
  const bf_meter *m = &bf_meters[k];
  bf_meter_state *s = &bf_meter_states[k];
  if (bf_clock - s->at < m->every) return;
  s->at += (bf_clock - s->at) / m->every * m->every;
  bench_quality[k] = bf_judge(k, known, &x);
  if (!bench_quality[k] && !bf_set(m->variable, x)) bench_quality[k] = 4;
  if (bench_quality[k] && bench_quality[k] != 6) bf_variables[m->variable].known = 0;
}
"""


def generate(items):
    """items are (variable index, settings) in the order of the C tables."""
    rows, points, history = [], [], 0
    for variable, m in items:
        window = m["size"] if m["filter"] in FILTERS[1:3] else 0
        rows.append(
            f"{{{m['low']}L, {m['high']}L, {m['jump']}L, {m['every']}UL, {len(points)}, {history}, {variable}, {FILTERS.index(m['filter'])}, {m['size']}, "
            f"{ORDERS.index(m['order'])}, {OUTSIDE.index(m['outside'])}, {len(m['points'])}}}"
        )
        points += [f"{{{x}L, {y}L}}" for x, y in m["points"]]
        history += window
    head, tail = C.split("typedef struct { int64_t", 1)
    return (
        f"#define BF_METERS {len(items)}\n#define BF_HISTORY {max(1, history)}" + head
        + f"static const bf_meter bf_meters[BF_METERS] = {{{', '.join(rows)}}};\n"
        + f"static const int32_t bf_points[{max(1, len(points))}][2] = {{{', '.join(points or ['{0L, 0L}'])}}};\ntypedef struct {{ int64_t" + tail
    )
