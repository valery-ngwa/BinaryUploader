"""Average current and battery life from a table of operating states. A calculation, never a measurement.

d["power"] = {battery, usable, states: [{name, ma, ms, source}]}
ma is the current of the whole board in that state on one supply rail. None means unknown.
"""

import math

SOURCES = ("Measured", "Datasheet", "Estimate", "Unknown")
DEFAULT = dict(battery=0, usable=80, states=[])
STATE = dict(name="Active", ma=None, ms=1000, source="Unknown")


def _number(x):
    return type(x) in (int, float) and math.isfinite(x)


def check(p):
    """Structure check for decode."""
    if not isinstance(p, dict) or not isinstance(p.get("states", []), list) or len(p.get("states", [])) > 32:
        raise ValueError("Invalid power budget.")
    p = {**DEFAULT, **p}
    if not _number(p["battery"]) or not 0 <= p["battery"] <= 1e7:
        raise ValueError("Use a battery capacity from 0 to 10000000 mAh.")
    if not _number(p["usable"]) or not 1 <= p["usable"] <= 100:
        raise ValueError("Use a usable share from 1 to 100 %.")
    for s in p["states"]:
        if not isinstance(s, dict) or not isinstance(s.get("name", ""), str):
            raise ValueError("Invalid power state.")
        s = {**STATE, **s}
        if s["ma"] is not None and (not _number(s["ma"]) or not 0 <= s["ma"] <= 100000):
            raise ValueError("Use a current from 0 to 100000 mA, or leave it empty when it is unknown.")
        if not _number(s["ms"]) or not 0 < s["ms"] <= 1e10:
            raise ValueError("Use a duration above 0 ms.")
        if s["source"] not in SOURCES:
            raise ValueError("Choose where each current comes from.")


def budget(p):
    """Return average and peak current in mA, cycle in ms, hours or None, and what is missing."""
    p = {**DEFAULT, **p}
    states = [{**STATE, **s} for s in p["states"]]
    missing = [f"The current of {s['name']} is unknown." for s in states if s["ma"] is None]
    if not states:
        missing.append("Add the states of one repeating cycle.")
    cycle = sum(s["ms"] for s in states)
    average = peak = hours = None
    if not missing:
        average = sum(s["ma"] * s["ms"] for s in states) / cycle
        peak = max(s["ma"] for s in states)
        if p["battery"] and average:
            hours = p["battery"] * p["usable"] / 100 / average
    return dict(average=average, peak=peak, cycle=cycle, hours=hours, missing=missing)


def describe(p):
    b = budget(p)
    if b["missing"]:
        return b["missing"]
    out = [f"Average {b['average']:.4g} mA, peak {b['peak']:.4g} mA over a cycle of {b['cycle']:g} ms"]
    if b["hours"]:
        days = f" ({b['hours']/24:.3g} days)" if b["hours"] >= 48 else ""
        out.append(f"About {b['hours']:.3g} hours{days} from the usable battery capacity")
    states = [{**STATE, **s} for s in p["states"]]
    weak = [s["name"] for s in states if s["source"] != "Measured"]
    if weak:
        out.append("Not measured: " + ", ".join(weak))
    out.append("Regulator losses, battery ageing and temperature are not included.")
    return out
