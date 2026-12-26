"""Coverage inventory, speed budgets and an endurance run for a release of Bench Flasher.

    python scripts/mcu_qualify.py [previous.json]    writes QUALIFICATION.md and qualification.json

A result is only "Pass" when the check ran here or a recorded build exists. Nothing is claimed for real boards.
"""

import gc
import json
import platform
import sys
import time
import tracemalloc
from collections import Counter
from datetime import date
from pathlib import Path

import mcu_codegen
import mcu_compat
import mcu_debug
import mcu_driver
import mcu_expr
import mcu_keep
import mcu_link
import mcu_logic as logic
import mcu_measure
import mcu_model as model
import mcu_project
import mcu_sim
import mcu_tasks
import mcu_wiring
from mcu_devices import BOARDS

PASS, FAIL, BLOCKED, NOT_RUN, UNKNOWN, NONE = "Pass", "Fail", "Blocked", "Not run", "Inconclusive", "Not applicable"
METHODS = ("Catalogue", "Generation", "Compilation", "Simulation", "Programming", "Physical")
# Longest acceptable time in ms. They are far above normal, so that only a real slowdown fails.
BUDGETS = {"open": 500, "check": 500, "generate": 1500, "wiring": 300, "simulate one minute": 3000, "save": 1000}


# Test projects


def accepted(d, pin, mode, **values):
    """The project with the pin set up, or None when the checks refuse it."""
    out = dict(d, pins={**d["pins"], pin: model.pin_config(mode, **values)})
    mcu_project.fill_ids(out)
    return None if _errors(out) else out


def minimal(board, fw):
    d = model.new(board, "minimal")
    d["framework"] = fw
    d["diagnostic"] = False
    b = BOARDS[board]
    return next(filter(None, (accepted(d, p, "Output", label="LAMP") for p in b.pins if p not in b.reserved)), None)


def _with_rule(d):
    lamp = next(c["id"] for c in d["pins"].values())
    d["variables"] = [dict(logic.fresh_variable(d, "count"), known=True)]
    r = dict(logic.fresh_rule(d, "blink"), enabled=True)
    r["trigger"] = dict(type="Timer", ms=500)
    r["then"] = [dict(do="Output", target=lamp, value="Toggle"), dict(do="Variable", target=d["variables"][0]["id"], op="Add", value=1)]
    d["rules"] = [r]
    return d


def rules(board, fw):
    return mcu_project.fill_ids(_with_rule(minimal(board, fw)))


def calculated(board, fw):
    d = rules(board, fw)
    d["variables"].append(dict(logic.fresh_variable(d, "double"), high=2000000, calc=mcu_expr.parse("count * 2", {"count": d["variables"][0]["id"]})))
    return mcu_project.fill_ids(d)


def measured(board, fw):
    d = minimal(board, fw)
    b = BOARDS[board]
    d = next(filter(None, (accepted(d, p, "ADC", label="SENSE") for p in b.pins if p in b.analog and p not in d["pins"])), None)
    if d is None:
        return None
    sense = next(c["id"] for c in d["pins"].values() if c["mode"] == "ADC")
    settings = dict(mcu_measure.MEASURE, source=sense, high=1000, filter="Median", size=5, points=[[100, 0], [900, 500]])
    d["variables"] = [dict(logic.fresh_variable(d, "level"), high=1000, measure=settings)]
    return mcu_project.fill_ids(d)


def packaged(board, fw):
    if fw != "Arduino" or "I2C" not in model.bus_names(dict(model.new(board), framework=fw)):
        return None
    d = dict(mcu_driver.example(mcu_driver._built_in()[1], board), diagnostic=False)
    return mcu_project.fill_ids(d)


def stored(board, fw):
    d = rules(board, fw)
    d["variables"][0]["keep"] = True
    return d if mcu_keep.supported(d) and not _errors(d) else None


def knob(board, fw):
    d = minimal(board, fw)
    b = BOARDS[board]
    for label in ("KNOB_A", "KNOB_B"):
        d = next(filter(None, (accepted(d, p, "Input", label=label) for p in b.pins if p not in b.reserved and p not in d["pins"])), None)
        if d is None:
            return None
    pins = [c["id"] for c in d["pins"].values() if c["mode"] == "Input"]
    d["variables"] = [dict(logic.fresh_variable(d, "level"), input=dict(kind="Encoder", pins=pins))]
    return mcu_project.fill_ids(d)


def sleeping(board, fw):
    d = rules(board, fw)
    d["rules"][0]["then"].append(dict(do="Sleep", ms=1000))
    return d if not _errors(d) else None


def _messages(kind):
    def make(board, fw):
        d = minimal(board, fw)
        if kind not in mcu_link.carriers(d, kind):
            return None
        d["variables"] = [dict(logic.fresh_variable(d, "speed"), high=200)]
        field = dict(name="speed", type="u8", var=d["variables"][0]["id"])
        d["links"] = [dict(mcu_link.fresh(d), name="net", kind=kind, bus=kind, start="", check="None", messages=[dict(name="set", code=1, fields=[field])])]
        return mcu_project.fill_ids(d)

    return make


FEATURES = {"Smallest project": minimal, "Rules and variables": rules, "Calculated variables": calculated, "Sensor measurement": measured, "Driver package": packaged, "Stored variable": stored, "Knob": knob, "Light sleep": sleeping, **{x + " messages": _messages(x) for x in mcu_link.NETWORK}}


UNSIMULATED = {"Driver package", "Knob", *(x + " messages" for x in mcu_link.NETWORK)}  # Without input nothing happens. The other tests simulate them.


def play(engine, ms, step=10):
    for now in range(0, ms, step):
        engine.poll(now)
    if engine.rules and not engine.log:
        raise ValueError("The simulation recorded nothing.")


def _errors(d):
    return [text for level, _, text in model.validate(d) if level == "Error"]


def inventory(boards=None):
    """One row for each board, framework, feature and method: {key: (result, reason)}."""
    out = {}
    for board in boards or BOARDS:
        b = BOARDS[board]
        for fw in b.frameworks:
            for feature, make in FEATURES.items():
                d = make(board, fw)
                keys = {m: f"{board}|{fw}|{feature}|{m}" for m in METHODS}
                if d is None:
                    out.update({k: (NONE, "The board or framework does not offer this.") for k in keys.values()})
                    continue
                problems = _errors(d)
                out[keys["Catalogue"]] = (FAIL, problems[0]) if problems else (PASS, "")
                try:
                    files = mcu_codegen.files(d)
                    good = files == mcu_codegen.files(json.loads(json.dumps(d)))
                    out[keys["Generation"]] = (PASS, "") if good else (FAIL, "Two runs gave different files.")
                except ValueError as exc:
                    out[keys["Generation"]] = (FAIL, str(exc))
                found = mcu_compat.EVIDENCE.get(f"{board}|{fw}")
                # The recorded builds are of one sample, which has no rules.
                out[keys["Compilation"]] = (PASS, f"Recorded sample build of {found['date']}") if found and feature == "Smallest project" else (NOT_RUN, "No recorded build of this feature for the board")
                if logic.used(d) and feature not in UNSIMULATED:
                    try:
                        engine = mcu_sim.Engine(d)
                        engine.readings = {p: 500 for p in engine.analog.values()}
                        play(engine, 2000)
                        if feature == "Sensor measurement" and engine.variables[d["variables"][0]["id"]].value != 250:
                            raise ValueError("A reading of 500 must give 250.")
                        out[keys["Simulation"]] = (PASS, "")
                    except (ValueError, KeyError, IndexError) as exc:
                        out[keys["Simulation"]] = (FAIL, f"{type(exc).__name__}: {exc}")
                else:
                    out[keys["Simulation"]] = (NONE, "Nothing to simulate")
                out[keys["Programming"]] = (BLOCKED, "No test board")
                out[keys["Physical"]] = (BLOCKED, "No test board")
    return out


def compare(old, new):
    """What a reviewer has to look at since the previous release."""
    rows = [("Missing", k, old[k][0], "") for k in old if k not in new]
    rows += [("New", k, "", new[k][0]) for k in new if k not in old]
    rows += [("Changed", k, old[k][0], new[k][0]) for k in new if k in old and old[k][0] != new[k][0]]
    return rows


# Speed and endurance


SIZES = {"small": 2, "medium": 12, "large": logic.RULES}


def fixture(count, board="esp32-s3-devkitc-1"):
    """A project with so many rules and variables. The large one is at the limit of one project."""
    d = model.new(board, "fixture")
    d["framework"] = "Arduino"
    b = BOARDS[board]
    outputs = []
    for p in b.pins:
        found = accepted(d, p, "Output", label=f"OUT_{len(outputs)}") if p not in b.reserved and len(outputs) < 16 else None
        if found:
            d = found
            outputs.append(p)
    mcu_project.fill_ids(d)
    d["variables"] = []
    for i in range(count):
        d["variables"].append(dict(logic.fresh_variable(d, f"value_{i}"), known=True))
    d["rules"] = []
    for i in range(count):
        r = dict(logic.fresh_rule(d, f"rule_{i}"), enabled=True)
        r["trigger"] = dict(type="Timer", ms=100 + i * 10)
        r["then"] = [dict(do="Output", target=d["pins"][outputs[i % len(outputs)]]["id"], value="Toggle"), dict(do="Variable", target=d["variables"][i]["id"], op="Add", value=1)]
        d["rules"].append(r)
    return mcu_project.fill_ids(d)


def speed(count=logic.RULES, rounds=3):
    """{step: best time in ms} for one project. The best of a few runs is the least disturbed one."""
    from tempfile import TemporaryDirectory

    d = fixture(count)
    text = json.dumps(d)

    def simulate():
        engine = mcu_sim.Engine(d)
        play(engine, 60000)

    with TemporaryDirectory() as tmp:
        steps = {
            "open": lambda: model.decode(text), "check": lambda: model.validate(d), "generate": lambda: mcu_codegen.files(d), "wiring": lambda: mcu_wiring.svg(d),
            "simulate one minute": simulate, "save": lambda: Path(tmp, "a.json").write_text(json.dumps(d), encoding="utf8"),
        }
        out = {}
        for name, fn in steps.items():
            times = []
            for _ in range(rounds):
                at = time.perf_counter()
                fn()
                times.append(1000 * (time.perf_counter() - at))
            out[name] = round(min(times), 1)
    return out


def endurance(rounds=60):
    """Growth of memory in bytes over repeated work, after a warm-up."""
    d = rules("uno", "Arduino")

    def work():
        mcu_codegen.files(d)
        mcu_wiring.draw(d)
        engine = mcu_sim.Engine(d)
        play(engine, 1000)

    tracemalloc.start()
    try:
        for _ in range(5):
            work()
        gc.collect()
        before = tracemalloc.get_traced_memory()[0]
        for _ in range(rounds):
            work()
        gc.collect()
        return tracemalloc.get_traced_memory()[0] - before
    finally:
        tracemalloc.stop()


# Report


def report(version, previous=None):
    found, times, growth = inventory(), {k: speed(n) for k, n in SIZES.items()}, endurance()
    lines = [
        f"# Qualification of Bench Flasher {version}", "",
        f"Run on {date.today().isoformat()} with Python {platform.python_version()} on {platform.system()} {platform.version()}. Responsible reviewer: not named.", "",
        "No physical board was connected. Programming and physical results are blocked for every board, and no such result is claimed.", "",
        f"Boards: {len(BOARDS)}. Board and framework combinations: {sum(len(b.frameworks) for b in BOARDS.values())}.", "",
        "## Results by method", "", "| Method | " + " | ".join((PASS, FAIL, BLOCKED, NOT_RUN, NONE)) + " |", "|---|" + "---:|" * 5,
    ]
    for m in METHODS:
        counts = Counter(r for k, (r, _) in found.items() if k.endswith("|" + m))
        lines.append(f"| {m} | " + " | ".join(str(counts[x]) for x in (PASS, FAIL, BLOCKED, NOT_RUN, NONE)) + " |")
    lines += ["", "## Results by controller family", "", "| Family | " + " | ".join((PASS, FAIL, BLOCKED, NOT_RUN, NONE)) + " |", "|---|" + "---:|" * 5]
    for family in dict.fromkeys(b.family for b in BOARDS.values()):
        counts = Counter(r for k, (r, _) in found.items() if BOARDS[k.split("|")[0]].family == family)
        lines.append(f"| {family} | " + " | ".join(str(counts[x]) for x in (PASS, FAIL, BLOCKED, NOT_RUN, NONE)) + " |")
    failed = [(k, why) for k, (r, why) in found.items() if r == FAIL]
    lines += ["", "## Failed cases", "", *(f"- {k}: {why}" for k, why in failed)] if failed else ["", "No case failed."]
    lines += ["", "## Speed", "", "Projects with " + ", ".join(f"{n} ({k})" for k, n in SIZES.items()) + " rules and as many variables. Best of three runs.", "", "| Step | " + " | ".join(SIZES) + " | Limit |", "|---|" + "---:|" * (len(SIZES) + 1)]
    lines += [f"| {k} | " + " | ".join(f"{times[s][k]:g} ms" for s in SIZES) + f" | {limit} ms |" for k, limit in BUDGETS.items()]
    lines += ["", f"Memory after 60 more rounds of generation, drawing and simulation: {growth / 1024:+.1f} KiB."]
    lines += ["", "## Debug probes", "", "| Board | Probes | State |", "|---|---|---|", *(f"| {n} | {p} | {s} |" for n, p, _, s in mcu_debug.matrix() if p != "None")]
    if previous is not None:
        rows = compare(previous.get("results", {}), found)
        lines += ["", f"## Changes since {previous.get('version')}", "", *(f"- {a}: {k} {x} {'to ' if x and y else ''}{y}".rstrip() for a, k, x, y in rows[:200])] if rows else ["", f"The coverage is the same as in {previous.get('version')}."]
    return "\n".join(lines) + "\n", dict(version=version, date=date.today().isoformat(), results=found, speed=times, growth=growth)


def main():
    from bench_flasher import APP_VERSION

    previous = json.loads(Path(sys.argv[1]).read_text(encoding="utf8")) if len(sys.argv) > 1 else None
    text, data = report(APP_VERSION, previous)
    folder = Path(__file__).resolve().parent
    (folder / "QUALIFICATION.md").write_text(text, encoding="utf8", newline="\n")
    (folder / "qualification.json").write_text(json.dumps(data, indent=0) + "\n", encoding="utf8", newline="\n")
    print(text)


if __name__ == "__main__":
    main()
