"""Move a configuration to another board or framework as a separate project."""

from copy import deepcopy
from dataclasses import dataclass

import mcu_catalog
import mcu_logic
import mcu_model as model
import mcu_project
from mcu_devices import BOARDS

COMPATIBLE, REWIRE, ADAPT, UNKNOWN, BLOCKED = "Compatible", "Rewire", "Adapt", "Check", "Blocked"


@dataclass
class Item:
    ident: str
    name: str
    old: str
    new: str
    status: str
    note: str = ""


@dataclass
class Migration:
    source: dict
    draft: dict
    items: list
    problems: list  # Validation errors of the draft. A firmware export waits until these are solved.


def volts(b):
    try:
        return float(b.volts.split()[0].split("/")[0].replace("V", ""))
    except ValueError:
        return 0.0


def _errors(d):
    return [(p, m) for level, p, m in model.validate(d) if level == "Error"]


def _fitting(entry, b, p, fw):
    """The settings of a pin without the ones another chip cannot have. Returns (settings, dropped names)."""
    entry, plain, dropped = deepcopy(entry), model.pin_config(), []
    for key, keep in (
        ("pull", entry["pull"] in model.pulls(b, p)),
        ("sample_cycles", entry["sample_cycles"] in model.sample_times(b)),
        ("drive", fw == "ESP-IDF"),
        ("calibrated", fw == "ESP-IDF"),
        ("attenuation", b.family == "ESP"),
        ("wave_hz", fw == "ESP-IDF"),
        ("irq", entry["irq"] in model.interrupts(fw) and p in b.irq.split()),
        ("samples", fw != "STM32Cube"),
    ):
        if entry[key] != plain[key] and not keep:
            entry[key] = plain[key]
            dropped.append(key)
    return entry, dropped


def candidates(d, ident, board, fw):
    """Pins of the new board that offer the function of a signal."""
    kind, key = mcu_project.ids(d)[ident]
    b = BOARDS[board]
    return [p for p in b.pins if d["pins"][key]["mode"] in b.modes(p, fw)] if kind == "signal" else []


def migrate(d, board, fw, locks=None, cancelled=lambda: False):
    """Suggest a complete mapping. locks maps signal IDs to pins that must be used.

    Logical IDs stay the same, so rules and parts keep their references. The project ID is new.
    """
    locks = dict(locks or {})
    b, a = BOARDS[board], BOARDS[d["board"]]
    if fw not in b.frameworks:
        raise ValueError(f"{b.name} does not offer {fw}.")
    out = model.new(board, d["name"])
    out["framework"] = fw
    out["diagnostic"] = d["diagnostic"] and fw in ("Arduino", "ESP-IDF", "Pico SDK")
    for key in ("variables", "rules", "components", "libraries", "layout", "tasks", "links", "wiring"):
        if key in d:
            out[key] = deepcopy(d[key])
    same_chip = a.model == b.model and d["framework"] == fw
    if same_chip or board == d["board"] and fw == d["framework"]:
        for key in ("system", "dividers", "advanced", "tim2", "clock", "adc_dma", "reference", "ll_gpio", "adc_bits"):
            out[key] = deepcopy(d[key])
    items = []
    if volts(a) != volts(b):
        items.append(Item("", "Logic voltage", f"{a.volts} V", f"{b.volts} V", ADAPT, "Check every connected part. A higher level can damage the new board."))
    if d["framework"] != fw:
        items.append(Item("", "Framework", d["framework"], fw, ADAPT, "Your own code in user.h may use functions that the new framework does not have. It is not copied."))
    if "board_profile" in d:
        items.append(Item("", "Own board", d["board_profile"]["name"], "", UNKNOWN, "The new project starts with the plain device. Choose an own board for it under Device."))
    if not same_chip:
        lost = [k for k in ("system", "dividers", "advanced", "tim2") if d[k] and d[k] != model.new(d["board"])[k]]
        if lost:
            items.append(Item("", "Chip settings", ", ".join(lost), "", UNKNOWN, "Clock, sleep and timer settings belong to the old chip. Set them again."))

    # Buses first: they have the fewest possible pins.
    order = sorted(d["buses"], key=lambda k: (k.startswith("UART"), k))
    for bus in order:
        c = d["buses"][bus]
        old = ", ".join(c["pins"])
        try:
            free = not set(c["pins"]) & set(locks.values())
            if free and (board == d["board"] or all(p in b.pins and p not in b.reserved for p in c["pins"]) and same_chip):
                out["buses"][bus] = deepcopy(c)
            else:
                trial = deepcopy(out)
                trial["pins"] = {p: model.pin_config() for p in locks.values()}  # Locked pins are taken.
                out["buses"][bus] = model.assign(trial, [bus])["buses"][bus]
                for key in ("id", "rate", "mode", "pullups"):
                    if key in c:
                        out["buses"][bus][key] = c[key]
        except ValueError as exc:
            # The requirement stays visible, and the validator refuses an export until it is solved.
            items.append(Item(c["id"], bus, old, "", BLOCKED, str(exc)))
            continue
        new = ", ".join(out["buses"][bus]["pins"])
        extra = sorted(set(c) - {"id", "pins", "rate", "mode", "pullups"})
        lost = [k for k in extra if out["buses"][bus].get(k) != c[k] and c[k]]
        note = "Set again: " + ", ".join(lost) if lost else ""
        status = UNKNOWN if lost else COMPATIBLE if new == old and board == d["board"] else REWIRE
        items.append(Item(c["id"], bus, old, new, status, note))

    # Signals: locked ones, then those with the fewest choices.
    busy = lambda: set(out["pins"]) | set(model.signals(out))
    choice = {}
    for p, c in d["pins"].items():
        fits = candidates(d, c["id"], board, fw)
        lock = locks.get(c["id"])
        choice[p] = [lock] if lock else sorted(fits, key=lambda x: (x != p, x in b.input_only, x in b.warning, b.pins.index(x)))
    unresolved = {}
    for p in sorted(choice, key=lambda x: (d["pins"][x]["id"] not in locks, len(choice[x]))):
        if cancelled():
            raise InterruptedError("Cancelled.")
        c = d["pins"][p]
        before = set(m for _, m in _errors(out))
        reasons = []
        for new in choice[p]:
            if new in busy():
                reasons.append(f"{new} is in use")
                continue
            entry, dropped = _fitting(c, b, new, fw)
            trial = deepcopy(out)
            trial["pins"][new] = entry
            wrong = [m for q, m in _errors(trial) if q == new and m not in before]
            if wrong and c["id"] not in locks:
                reasons.append(f"{new}: {wrong[0]}")
                continue
            out = trial
            notes, status = [], COMPATIBLE if new == p and board == d["board"] else REWIRE
            if wrong:
                status = BLOCKED
                notes.append(wrong[0])
            if dropped:
                status = max(status, ADAPT, key=(COMPATIBLE, REWIRE, ADAPT, BLOCKED).index)
                notes.append("Not available here: " + ", ".join(dropped))
            if c["mode"] == "ADC" and a.adc_bits != b.adc_bits:
                status = ADAPT if status != BLOCKED else status
                notes.append(f"Readings change from {a.adc_bits} to {b.adc_bits} bits. Check every limit in the rules.")
            if c["mode"] == "Touch":
                status = ADAPT if status != BLOCKED else status
                notes.append("Calibrate the touch threshold again.")
            if new in b.warning:
                notes.append(b.warning[new])
            items.append(Item(c["id"], c["label"] or p, p, new, status, " ".join(notes)))
            break
        else:
            unresolved[p] = c
            note = reasons[0] if len(reasons) == 1 else f"No free pin offers {c['mode']}." if not reasons else f"No suitable pin: {'; '.join(reasons[:3])}"
            if c["mode"] == "Touch" and not choice[p]:
                note = "This board has no touch inputs for this framework. Use a push button instead, or another board."
            items.append(Item(c["id"], c["label"] or p, p, "", BLOCKED, note))
    moved = {i.old: i.new for i in items if i.ident and i.new and i.old in d["pins"]}
    for c in out["components"]:
        c["pin"] = moved.get(c["pin"], c["pin"])
        for key, v in c.get("options", {}).items():
            c["options"][key] = moved.get(v, v)
        if c["driver"] and fw != "Arduino":
            items.append(Item(c["id"], c["type"], "Driver", "", BLOCKED, "Its driver needs Arduino. Remove the part, or keep Arduino."))
        elif c["type"] == mcu_catalog.CUSTOM and volts(a) != volts(b):
            items.append(Item(c["id"], c["profile"]["name"], "", "", UNKNOWN, "Check its logic levels."))
    # An unresolved signal keeps its settings under its old pin name, where the validator reports it.
    for p, c in unresolved.items():
        key = p
        while key in out["pins"]:
            key += "?"
        out["pins"][key] = c
    mcu_project.fill_ids(out)
    return Migration(d, out, items, _errors(out))


def unresolved(m):
    return [i for i in m.items if i.status == BLOCKED]


def report(m):
    """Printable change sheet with old and new contacts."""
    import mcu_history

    a, b = BOARDS[m.source["board"]], BOARDS[m.draft["board"]]
    lines = [f"# {m.source['name']}: {a.name} to {b.name}", "", "| Item | Before | After | Status | Note |", "|---|---|---|---|---|"]
    lines += [f"| {i.name} | {i.old} | {i.new} | {i.status} | {i.note} |" for i in m.items]
    lines += ["", "## Wiring", "", "| Signal | Old pin | Old contact | New pin | New contact |", "|---|---|---|---|---|"]
    lines += ["| " + " | ".join(row) + " |" for row in mcu_history.wiring(m.source, m.draft)]
    lines += ["", "## To solve before an export", ""] + ([f"- {p} {t}" for p, t in m.problems] or ["Nothing."])
    if any(s["do"] == "Callback" for r in mcu_logic.rules(m.source) for *_, s in mcu_logic.steps(r)):
        lines += ["", "Your callbacks in user.h are not copied. Move them by hand and check pin numbers in them."]
    return "\n".join(lines) + "\n"
