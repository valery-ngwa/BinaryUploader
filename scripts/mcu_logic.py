"""Buttons, touch buttons, variables and rules: the stored model, its checks and readable summaries.

mcu_logic_c.py writes the firmware and mcu_sim.py runs the same rules on the PC. Both read this model.

Rule
    trigger  one of TRIGGERS
    when     condition tree or None: {"all": [..]}, {"any": [..]}, {"not": ..} or {"left": id, "op", "right"}
    then, else, unavailable
             lists of steps. "unavailable" runs when the condition is Unknown.
"""

from copy import deepcopy

import mcu_expr
import mcu_inputs
import mcu_keep
import mcu_link
import mcu_measure
import mcu_power
import mcu_project
import mcu_pwm
import mcu_sleep
import mcu_tasks
from mcu_devices import BOARDS

BEHAVIOURS = ("Momentary button", "Toggle on press", "Latching switch")
GESTURES = ("Press", "Release", "Single", "Double", "Triple", "Long", "Very long", "Repeat")
STATES = ("On", "Off")
EVENTS = GESTURES + STATES
CLICKS = {"Single": 1, "Double": 2, "Triple": 3}
BUTTON = dict(
    mode="Momentary button",
    active="LOW",
    debounce=30,
    window=350,
    long=1000,
    very=5000,
    repeat=250,
    events=["Single"],
)
TOUCH = dict(press=20, release=10, direction="Falling")

TYPES = ("Whole number", "Yes / No", "State")
VARIABLE = dict(name="value", type="Whole number", low=0, high=100, initial=0, known=True, age=0, unit="", keep=False)

TRIGGERS = ("Button", "Threshold", "Timer", "Start", "Variable", "State", "Message", "Function", "Frame", "Connection")
MOVES = ("Enter", "Leave", "After")
OPS = (">", ">=", "<", "<=")
COMPARE = ("==", "!=") + OPS
STEPS = ("Output", "Pulse", "PWM", "Wait", "Check", "Variable", "Callback", "Cancel", "Call", "Transmit", "Send", "Save", "Sleep", "Repeat")
POLICIES = ("Ignore", "Restart", "Queue")
BRANCHES = ("then", "else", "unavailable")
RULE = dict(name="rule", enabled=False, priority=50, policy="Ignore", limit=0)
SAMPLE_MS = 20  # ADC and touch sampling period of the generated firmware.
LONGEST = 86400000  # One day. Keeps every elapsed time far below the wrap of the millisecond counter.
RAMP = 60000
SAVE_QUIET = 2000  # Stored variables are written this long after their last change,
SAVE_LATEST = 60000  # or this long after the first unsaved change. A failed write is repeated after it too.
SLEEP_PATIENCE = 10000  # How long a pulse, ramp or pressed button may delay sleep.
MESSAGE = 40
RULES = VARIABLES = LENGTH = 32


def fresh_rule(d, name="rule"):
    return dict(
        RULE,
        id=mcu_project.fresh("rule"),
        name=unused(name, [r["name"] for r in d.get("rules", [])]),
        trigger=dict(type="Start"),
        when=None,
        then=[],
        **{"else": [], "unavailable": []},
    )


def fresh_variable(d, name="value"):
    return dict(
        VARIABLE,
        id=mcu_project.fresh("variable"),
        name=unused(name, [v["name"] for v in d.get("variables", [])]),
    )


def unused(name, taken):
    taken = {t.lower() for t in taken}
    n, value = 2, name
    while value.lower() in taken:
        value = f"{name}_{n}"
        n += 1
    return value


# ---- structure -------------------------------------------------------------------------------------


def _shape(c, defaults, what):
    if not isinstance(c, dict) or any(type(c.get(k, v)) is not type(v) for k, v in defaults.items()):
        raise ValueError(f"Invalid {what}.")


def _check_condition(c, depth=0):
    if depth > 8 or not isinstance(c, dict) or len({"all", "any", "not", "left"} & set(c)) != 1:
        raise ValueError("Invalid condition.")
    for key in ("all", "any"):
        if key in c:
            if not isinstance(c[key], list) or len(c[key]) > 16:
                raise ValueError("Invalid condition group.")
            for item in c[key]:
                _check_condition(item, depth + 1)
    if "not" in c:
        _check_condition(c["not"], depth + 1)
    if "left" in c:
        _shape(c, dict(left="", op="", right=0), "condition")
        if "op" not in c or "right" not in c:
            raise ValueError("Invalid condition.")


STEP = dict(
    Output=dict(target="", value="On"),
    Pulse=dict(target="", ms=100),
    PWM=dict(target="", value=500, unit="percent", ms=0),
    Wait=dict(ms=1000),
    Check=dict(),
    Variable=dict(target="", op="Set", value=0),
    Callback=dict(id="", name="my_action"),
    Cancel=dict(target=""),
    Call=dict(target="", give=[], wait=False, ms=0),
    Transmit=dict(target=""),
    Send=dict(text="hello", source=""),
    Save=dict(),
    Sleep=dict(mode="Light", ms=10000, pin=""),
    Repeat=dict(count=0),
)
TRIGGER = dict(
    Button=dict(source="", event="Single"),
    Threshold=dict(source="", op=">", level=0, hysteresis=0, dwell=0, first=False),
    Timer=dict(ms=1000),
    Start=dict(),
    Variable=dict(source=""),
    State=dict(source="", event="Enter", value=0, ms=1000),
    Message=dict(text="", store=""),
    Function=dict(),
    Frame=dict(source=""),
    Connection=dict(source="", up=True),
)


def check(d):
    """Structure check for decode. Anything wrong here cannot be edited, so it raises."""
    for p, c in d["pins"].items():
        if "button" in c:
            _shape(c["button"], BUTTON, f"button settings for {p}")
            if not all(isinstance(e, str) for e in c["button"].get("events", [])):
                raise ValueError(f"Invalid button events for {p}.")
        if "touch" in c:
            _shape(c["touch"], TOUCH, f"touch settings for {p}")
        if "pwm" in c:
            mcu_pwm.check(c["pwm"])
    if "power" in d:
        mcu_power.check(d["power"])
    if "wiring" in d:
        import mcu_wiring

        mcu_wiring.check(d["wiring"])
    if "templates" in d:
        import mcu_templates

        mcu_templates.check_records(d["templates"])
    mcu_tasks.check(d)
    mcu_link.check(d)
    mcu_measure.check_records(d.get("calibrations", []))
    for key in ("variables", "rules"):
        items = d.get(key, [])
        if not isinstance(items, list) or not all(isinstance(x, dict) for x in items):
            raise ValueError(f"Invalid {key}.")
    for v in d.get("variables", []):
        _shape(v, VARIABLE, "variable")
        if v.get("calc") is not None:
            mcu_expr.check(v["calc"])
        if v.get("measure") is not None:
            mcu_measure.check(v["measure"])
        if v.get("input") is not None:
            mcu_inputs.check(v["input"])
        if type(v.get("digits", 0)) is not int or not 0 <= v.get("digits", 0) <= 6:
            raise ValueError("Invalid number of decimal places.")
        if not isinstance(v.get("choices", []), list) or not all(
            isinstance(x, str) for x in v.get("choices", [])
        ):
            raise ValueError("Invalid variable choices.")
    for r in d.get("rules", []):
        _shape(r, RULE, "rule")
        t = r.get("trigger")
        if not isinstance(t, dict) or t.get("type") not in TRIGGERS:
            raise ValueError("Invalid rule trigger.")
        _shape(t, TRIGGER[t["type"]], "rule trigger")
        if r.get("when") is not None:
            _check_condition(r["when"])
        for branch in BRANCHES:
            steps = r.get(branch, [])
            if not isinstance(steps, list):
                raise ValueError("Invalid rule steps.")
            for s in steps:
                if not isinstance(s, dict) or s.get("do") not in STEPS:
                    raise ValueError("Invalid rule step.")
                _shape(s, STEP[s["do"]], "rule step")
                if s["do"] == "Check":
                    _check_condition(s.get("when"))
                if s["do"] == "Call" and not all(
                    isinstance(g, list) and len(g) == 2 and isinstance(g[0], str) and type(g[1]) in (int, str) for g in s.get("give", [])
                ):
                    raise ValueError("Invalid values for a function.")


# ---- views used by the generator, the simulator and the editor -------------------------------------


def full(c, defaults):
    return {**defaults, **c}


def buttons(d):
    """Configured inputs in a fixed order, as (pin, pin settings, complete button settings)."""
    return [(p, c, full(c["button"], BUTTON)) for p, c in d["pins"].items() if "button" in c]


def variables(d):
    # A calculated value is unknown until its first calculation.
    return [{**full(v, VARIABLE), **({"known": False} if derived(v) else {})} for v in d.get("variables", [])]


def derived(v):
    """True when only the runtime sets the variable: calculated from others or measured."""
    return v.get("calc") is not None or v.get("measure") is not None


def sources(v):
    """IDs that a calculated or measured variable reads."""
    if v.get("measure") is not None:
        return {v["measure"].get("source", "")}
    return set(mcu_expr.refs(v.get("calc")))


def calculated(d):
    """Indexes of the calculated and measured variables, each after the ones that it needs. Raises ValueError for a loop."""
    items = d.get("variables", [])
    index = {v["id"]: i for i, v in enumerate(items) if derived(v)}
    order, active = [], []

    def visit(ident):
        i = index[ident]
        if ident in active:
            names = [items[index[x]]["name"] for x in active[active.index(ident) :]]
            raise ValueError("Calculations need each other: " + " > ".join(names + names[:1]))
        if i in order:
            return
        active.append(ident)
        for ref in sorted(sources(items[i])):
            if ref in index:
                visit(ref)
        active.pop()
        order.append(i)

    for ident in index:
        visit(ident)
    return order


def rules(d):
    """Enabled rules in evaluation order: higher priority first, then the saved order."""
    enabled = [_complete(r) for r in d.get("rules", []) if r.get("enabled")]
    return sorted(enabled, key=lambda r: -r["priority"])


def leaders(active):
    """Index of the first rule with the same trigger, for each rule. Equal triggers are one event."""
    triggers = [(r["trigger"], r["id"] if r["trigger"]["type"] == "Function" else "") for r in active]
    return [triggers.index(t) for t in triggers]


def _complete(r):
    r = full(r, RULE)
    r["trigger"] = full(r["trigger"], TRIGGER[r["trigger"]["type"]])
    for branch in BRANCHES:
        r[branch] = [full(s, STEP[s["do"]]) for s in r.get(branch, [])]
    r.setdefault("when", None)
    return r


def used(d):
    """True when the project needs the event runtime."""
    return bool(buttons(d) or rules(d) or d.get("variables") or d.get("tasks") or d.get("links"))


def subscribed(d, c, b):
    """Events of one input that reach the callback or an enabled rule."""
    wanted = set(b["events"])
    for r in rules(d):
        t = r["trigger"]
        if t["type"] == "Button" and t["source"] == c.get("id"):
            wanted.add(t["event"])
    return [e for e in EVENTS if e in wanted and e in available(b)]


def available(b):
    return GESTURES if b["mode"] == BEHAVIOURS[0] else STATES


def leaves(c):
    if c is None:
        return
    for key in ("all", "any"):
        for item in c.get(key, []):
            yield from leaves(item)
    if "not" in c:
        yield from leaves(c["not"])
    if "left" in c:
        yield c


def steps(r):
    for branch in BRANCHES:
        for i, s in enumerate(r.get(branch, [])):
            yield branch, i, s


def conditions(r):
    yield r["when"]
    for _, _, s in steps(r):
        if s["do"] == "Check":
            yield s["when"]


def analog(d):
    """ADC pins that a rule reads."""
    wanted = set()
    for r in rules(d):
        if r["trigger"]["type"] == "Threshold":
            wanted.add(r["trigger"]["source"])
        wanted |= {leaf["left"] for c in conditions(r) for leaf in leaves(c)}
    for v in d.get("variables", []):
        wanted |= sources(v)
    return [p for p, c in d["pins"].items() if c["mode"] == "ADC" and c.get("id") in wanted]


def outputs(d):
    """Digital outputs and PWM outputs that rules use or read, in pin order."""
    wanted = set()
    for r in rules(d):
        wanted |= {s["target"] for _, _, s in steps(r) if s["do"] in ("Output", "Pulse", "PWM")}
        wanted |= {leaf["left"] for c in conditions(r) for leaf in leaves(c)}
    return (
        [p for p, c in d["pins"].items() if c["mode"] in ("Output", "Open drain") and c.get("id") in wanted],
        [p for p, c in d["pins"].items() if c["mode"] == "PWM" and c.get("id") in wanted],
    )


def sleeps(d):
    """Sleep steps of the enabled rules."""
    return [s for r in rules(d) for _, _, s in steps(r) if s["do"] == "Sleep"]


def kept(d):
    """Indexes of the variables that survive a restart."""
    return [i for i, v in enumerate(variables(d)) if v["keep"]]


def uses(d, kind):
    """True when an enabled rule has this trigger or step."""
    return any(r["trigger"]["type"] == kind or any(s["do"] == kind for _, _, s in steps(r)) for r in rules(d))


TRACE_FLAGS = "static uint32_t bf_traced; static uint8_t bf_tracing;"


def tracing(d):
    """True when diagnostic firmware also reports events and rule activity."""
    return bool(d.get("trace") and d["diagnostic"] and used(d) and d["framework"] in ("Arduino", "ESP-IDF", "Pico SDK"))


def serial(d):
    """True when the generated firmware connects Message and Send to the serial port by itself."""
    return d["framework"] == "Arduino" and (d["diagnostic"] or "UART" not in d["buses"])


def calibrate(idle, touched):
    """Touch settings from raw readings. Raises ValueError when they do not separate clearly."""
    if min(len(idle), len(touched)) < 20:
        raise ValueError("Collect at least 20 readings in each state.")
    middle = lambda x: sorted(x)[len(x) // 2]
    base, noise = middle(idle), max(idle) - min(idle)
    rising = middle(touched) > base
    # The weakest reading while touched decides, apart from the few taken while the finger moved.
    strengths = sorted((x - base) * (1 if rising else -1) for x in touched)
    weakest = strengths[len(strengths) // 10]
    press, release = weakest * 6 // 10, weakest * 3 // 10
    if weakest < 6 or release <= noise:
        raise ValueError(f"Touch changes the value by {weakest}, but it also moves by {noise} while idle.")
    return dict(press=press, release=release, direction="Rising" if rising else "Falling")


def label(d, value):
    """Readable name for an ID."""
    kind, key = mcu_project.ids(d).get(value, ("", ""))
    if kind == "signal":
        return d["pins"][key]["label"] or key
    if kind in ("variable", "rule"):
        return d[kind + "s"][key]["name"]
    if kind == "link":
        return d["links"][key]["name"]
    if kind == "message":
        k = mcu_link.links(d)[key[0]]
        return f"{k['name']}.{mcu_link.items(k)[key[1]]['name']}"
    return "missing item" if not kind else str(key)


# ---- summaries -------------------------------------------------------------------------------------


def duration(ms):
    return f"{ms} ms" if ms < 1000 or ms % 100 else f"{ms/1000:g} s"


def button_text(p, c, b):
    parts = [p, "active " + b["active"].lower() if c["mode"] == "Input" else "touch"]
    parts.append(f"{b['debounce']} ms debounce")
    if b["mode"] == BEHAVIOURS[0]:
        parts.append(", ".join(e.lower() for e in GESTURES if e in b["events"]) or "no callbacks")
    else:
        parts.append(b["mode"].lower())
    return " / ".join(parts)


def value_text(d, target, value):
    for v in variables(d):
        if v["id"] == target:
            if v["type"] == "Yes / No":
                return "yes" if value else "no"
            if v["type"] == "State" and 0 <= value < len(v.get("choices", [])):
                return v["choices"][value]
            return f"{decimal(value, v.get('digits', 0))} {v['unit']}".strip()
    return str(value)


def decimal(value, digits):
    """235 with one decimal place is 23.5."""
    if not digits:
        return str(value)
    text = str(abs(value)).rjust(digits + 1, "0")
    return ("-" if value < 0 else "") + text[:-digits] + "." + text[-digits:]


def calculation(d, v):
    return mcu_expr.text(v["calc"], lambda i: label(d, i)) if v.get("calc") is not None else ""


def condition_text(d, c):
    if c is None:
        return "always"
    for key, word in (("all", " and "), ("any", " or ")):
        if key in c:
            return "(" + word.join(condition_text(d, x) for x in c[key]) + ")"
    if "not" in c:
        return "not " + condition_text(d, c["not"])
    name = label(d, c["left"])
    if c["op"] == "is":
        kind, _ = mcu_project.ids(d).get(c["left"], ("", ""))
        words = ("not running", "running") if kind == "rule" else ("off", "on")
        return f"{name} is {words[bool(c['right'])]}"
    return f"{name} {c['op']} {value_text(d, c['left'], c['right'])}"


def trigger_text(d, t):
    t = full(t, TRIGGER[t["type"]])
    kind = t["type"]
    if kind == "Button":
        return f"{label(d, t['source'])}: {t['event'].lower()}"
    if kind == "Threshold":
        text = f"{label(d, t['source'])} {t['op']} {value_text(d, t['source'], t['level'])}"
        if t["hysteresis"]:
            text += f", hysteresis {t['hysteresis']}"
        if t["dwell"]:
            text += f", for {duration(t['dwell'])}"
        return text
    if kind == "Timer":
        return "every " + duration(t["ms"])
    if kind == "Variable":
        return label(d, t["source"]) + " changes"
    if kind == "State":
        name, value = label(d, t["source"]), value_text(d, t["source"], t["value"])
        if t["event"] == "After":
            return f"{name} was {value} for {duration(t['ms'])}"
        return f"{name} {t['event'].lower()}s {value}"
    if kind == "Message":
        return f'message "{t["text"]}"' + (f" with a number for {label(d, t['store'])}" if t["store"] else "")
    if kind == "Frame":
        return f"{label(d, t['source'])} arrives"
    if kind == "Connection":
        return f"{label(d, t['source'])} " + ("is connected" if t["up"] else "loses its connection")
    if kind == "Function":
        return "called by another rule"
    return "start-up"


def step_text(d, s):
    s = full(s, STEP[s["do"]])
    do = s["do"]
    if do in ("Output", "Pulse", "PWM", "Variable", "Cancel", "Call"):
        name = label(d, s["target"])
    if do == "Output":
        return "toggle " + name if s["value"] == "Toggle" else f"turn {name} {s['value'].lower()}"
    if do == "Pulse":
        return f"pulse {name} for {duration(s['ms'])}"
    if do == "PWM":
        value = f"{s['value']} us" if s["unit"] == "us" else f"{s['value']/10:g} %"
        return f"set {name} to {value}" + (f" over {duration(s['ms'])}" if s["ms"] else "")
    if do == "Wait":
        return "wait " + duration(s["ms"])
    if do == "Check":
        return "continue only if " + condition_text(d, s["when"])
    if do == "Variable":
        if s["op"] == "Add":
            return f"add {s['value']} to {name}"
        return f"set {name} to {value_text(d, s['target'], s['value'])}"
    if do == "Callback":
        return f"call {s['name']}"
    if do == "Cancel":
        return f"cancel {name}"
    if do == "Transmit":
        return f"send {label(d, s['target'])}"
    if do == "Call":
        given = ", ".join(
            f"{label(d, a)} = {label(d, b) if isinstance(b, str) else value_text(d, a, b)}" for a, b in s["give"]
        )
        text = f"run {name}" + (f" with {given}" if given else "")
        if s["wait"]:
            text += " and wait for it" + (f", at most {duration(s['ms'])}" if s["ms"] else "")
        return text
    if do == "Send":
        return f'send "{s["text"]}"' + (f" and {label(d, s['source'])}" if s["source"] else "")
    if do == "Save":
        return "save the stored variables"
    if do == "Sleep":
        until = f"for {duration(s['ms'])}" if s["ms"] else "until an input changes" if s["mode"] == "Light" else ""
        if s["mode"] == "Deep" and s["pin"]:
            until += (" or " if until else "") + f"until {label(d, s['pin'])} is on"
        return f"{s['mode'].lower()} sleep {until}"
    return f"run this {s['count']} times in total" if s["count"] else "repeat until cancelled"


def rule_text(d, r):
    r = _complete(r)
    text = "When " + trigger_text(d, r["trigger"])
    if r["when"]:
        text += ", if " + condition_text(d, r["when"])
    for branch, word in zip(BRANCHES, (" then ", " otherwise ", " if unavailable ")):
        if r[branch]:
            text += "," + word + ", ".join(step_text(d, s) for s in r[branch])
    if r["limit"]:
        text += f", stopped after {duration(r['limit'])}"
    return text + "."


def diagram(d, r):
    """Boxes and arrows of a rule. Returns nodes {kind, text, column, row, at} and links (from, to, label).

    The layout is computed from the rule, so the table and the diagram can never disagree.
    """
    r = _complete(r)
    nodes = [dict(kind="trigger", text=trigger_text(d, r["trigger"]), column=0, row=0, at=("trigger", 0))]
    links = []
    source = 0
    if r["when"]:
        nodes.append(dict(kind="condition", text=condition_text(d, r["when"]), column=1, row=0, at=("when", 0)))
        links.append((0, 1, ""))
        source = 1
    row = 0
    entry = {}
    checks = []
    for branch, word in zip(BRANCHES, ("True", "False", "Unavailable")):
        before, text = source, word if r["when"] else ""
        if branch != "then" and not r["when"]:
            before = None  # Reached only from a check.
        for i, s in enumerate(r.get(branch, [])):
            node = dict(kind="step", text=step_text(d, s), column=source + 1 + i, row=row, at=(branch, i))
            nodes.append(node)
            here = len(nodes) - 1
            entry.setdefault(branch, here)
            if before is not None:
                links.append((before, here, text))
            if s["do"] == "Check" and branch != "unavailable":
                checks.append(here)
            if s["do"] == "Repeat" and i:
                links.append((here, entry[branch], ""))
            before, text = here, ""
        row += bool(r[branch])
    if "unavailable" in entry:
        # A check in the first column of its branch has no room for an arrow, so it is only noted.
        for n in checks:
            nodes[n]["text"] += " (else: unavailable branch)"
    return nodes, links


def where_used(d, value):
    """Names of the rules, enabled or not, that mention an ID."""
    out = []
    for r in d.get("rules", []):
        found = set()
        mcu_project._collect({k: v for k, v in r.items() if k != "id"}, found)
        if value in found:
            out.append(r["name"])
    out += [v["name"] for v in d.get("variables", []) if value in sources(v)]
    for k in d.get("links", []):
        found = set()
        mcu_project._collect({**k, "id": ""}, found)
        out += [k["name"]] * (value in found)
    out += [c["type"] for c in d["components"] if value in c.get("options", {}).values()]
    return out


def duplicate_rule(d, index):
    """Copy a rule under a new ID. It keeps its hardware and callbacks, and starts disabled."""
    r = deepcopy(d["rules"][index])
    copy = fresh_rule(d, r["name"])
    return {**r, "id": copy["id"], "name": copy["name"], "enabled": False}


# ---- validation ------------------------------------------------------------------------------------


def busy_steps(items):
    """True when a list of steps takes time, so that repeating it cannot block the main loop."""
    return any(s["do"] in ("Wait", "Pulse", "Sleep") or (s["do"] == "PWM" and s["ms"]) or (s["do"] == "Call" and s["wait"]) for s in items)


def _immediate(r):
    """Variables that a rule can change without any delay after its trigger."""
    for branch in BRANCHES:
        for s in r[branch]:
            if s["do"] == "Call":
                yield s["target"], None
                for target, value in s["give"]:
                    yield target, value if type(value) is int else None
            if busy_steps([s]):
                break
            if s["do"] == "Variable":
                yield s["target"], s["value"] if s["op"] == "Set" else None


def cycles(d):
    """Loops of rules that trigger each other without a delay, as lists of rule names."""
    active = rules(d)
    listens = {}
    for r in active:
        t = r["trigger"]
        if t["type"] == "Function":
            listens[r["id"]] = [(r["id"], None)]
        if t["type"] in ("Variable", "Threshold") and not t.get("dwell"):
            listens.setdefault(t["source"], []).append((r["id"], None))
        if t["type"] == "State" and t["event"] != "After":
            # Entering needs exactly this value. Leaving needs any other value.
            only = t["value"]
            test = (lambda x, v=only: x == v) if t["event"] == "Enter" else (lambda x, v=only: x != v)
            listens.setdefault(t["source"], []).append((r["id"], test))
    # A calculated variable changes with everything that it depends on.
    items = d.get("variables", [])
    for v in reversed([items[i] for i in calculated(d)]):
        for ref in sources(v):
            listens.setdefault(ref, []).extend((q, None) for q, _ in listens.get(v["id"], []))
    edges = {
        r["id"]: [q for v, x in _immediate(r) for q, test in listens.get(v, []) if test is None or test(x)]
        for r in active
    }
    names = {r["id"]: r["name"] for r in active}
    found, done = [], set()

    def visit(node, path):
        if node in path:
            loop = path[path.index(node) :]
            if set(loop) not in [set(x) for x in found]:
                found.append(loop)
            return
        if node in done:
            return
        for q in edges[node]:
            visit(q, path + [node])
        done.add(node)

    for node in edges:
        visit(node, [])
    return [[names[x] for x in loop] for loop in found]


def calls(d):
    """Loops in the call graph, as lists of rule names. Even a call that waits first would never end."""
    active = rules(d)
    graph = {r["id"]: {s["target"] for _, _, s in steps(r) if s["do"] == "Call"} for r in active}
    names = {r["id"]: r["name"] for r in active}
    done = set()

    def visit(node, path):
        if node in path:
            return path[path.index(node) :]
        if node in done or node not in graph:
            return None
        found = next(filter(None, (visit(q, path + [node]) for q in sorted(graph[node]))), None)
        done.add(node)
        return found

    return [[names[x] for x in loop] for loop in filter(None, (visit(node, []) for node in graph))]


def late(d):
    """True when a rule or a call has a time limit."""
    return any(r["limit"] or any(s["do"] == "Call" and s["wait"] and s["ms"] for *_, s in steps(r)) for r in rules(d))


def unsupported(d):
    """Why this project cannot run the event runtime, or an empty string."""
    b = BOARDS[d["board"]]
    fw = d["framework"]
    if fw in ("ESP-IDF", "Pico SDK") and d["system"].get("sleep"):
        return "Turn off sleep to use buttons, variables or rules. Sleep stops the input polling."
    if fw == "AVR C" and b.mhz != 16:
        return "Buttons and rules with AVR C need a 16 MHz board."
    return ""


def _target(d, value, kinds):
    kind, key = mcu_project.ids(d).get(value, ("", ""))
    if not kind:
        raise ValueError("uses something that no longer exists")
    if kind not in kinds:
        raise ValueError(f"cannot use {label(d, value)} here")
    return d["pins"][key] if kind == "signal" else d[kind + "s"][key]


def _in_range(d, value, number):
    for v in variables(d):
        if v["id"] == value:
            low, high = bounds(v)
            if not low <= number <= high:
                raise ValueError(f"uses {number} for {v['name']}, which allows {low} to {high}")


def bounds(v):
    if v["type"] == "Yes / No":
        return 0, 1
    if v["type"] == "State":
        return 0, len(v.get("choices", [])) - 1
    return v["low"], v["high"]


def _check_leaf(d, c):
    target = _target(d, c["left"], ("signal", "variable", "rule"))
    logical = "trigger" in target or "button" in target or target.get("mode") in ("Output", "Open drain")
    if logical:
        if c["op"] != "is" or c["right"] not in (0, 1):
            raise ValueError(f"compares {label(d, c['left'])} with a number")
        return
    if "mode" in target and target["mode"] != "ADC":
        raise ValueError(f"reads {label(d, c['left'])}, which has no button behaviour or ADC function")
    if c["op"] not in COMPARE:
        raise ValueError("has an invalid comparison")
    _in_range(d, c["left"], c["right"])
    if abs(c["right"]) >= 1 << 31:
        raise ValueError("compares with a number that is too large")


def _check_group(d, c):
    for key in ("all", "any"):
        if key in c:
            if not c[key]:
                raise ValueError("has an empty condition group")
            for item in c[key]:
                _check_group(d, item)
    if "not" in c:
        _check_group(d, c["not"])
    if "left" in c:
        _check_leaf(d, c)


def _check_trigger(d, t):
    kind = t["type"]
    if kind == "Button":
        pin = _target(d, t["source"], ("signal",))
        if "button" not in pin:
            raise ValueError(f"listens to {label(d, t['source'])}, which has no button behaviour")
        if t["event"] not in available(full(pin["button"], BUTTON)):
            raise ValueError(f"waits for an event that {label(d, t['source'])} never sends")
    if kind == "Threshold":
        source = _target(d, t["source"], ("signal", "variable"))
        if source.get("mode", "ADC") != "ADC":
            raise ValueError(f"needs an ADC input or a variable instead of {label(d, t['source'])}")
        if t["op"] not in OPS or t["hysteresis"] < 0 or not 0 <= t["dwell"] <= LONGEST:
            raise ValueError("has invalid threshold settings")
        if abs(t["level"]) + t["hysteresis"] >= 1 << 30:
            raise ValueError("has a threshold that is too large")
        _in_range(d, t["source"], t["level"])
    if kind == "Timer" and not 1 <= t["ms"] <= LONGEST:
        raise ValueError("needs a timer period from 1 ms to one day")
    if kind == "Variable":
        _target(d, t["source"], ("variable",))
    if kind == "State":
        if full(_target(d, t["source"], ("variable",)), VARIABLE)["type"] != "State":
            raise ValueError(f"needs a State variable instead of {label(d, t['source'])}")
        _in_range(d, t["source"], t["value"])
        if t["event"] not in MOVES or not 1 <= t["ms"] <= LONGEST:
            raise ValueError("has invalid state settings")
    if kind == "Frame":
        k, x = _frame(d, t["source"])
        if x.get("send"):
            raise ValueError(f"waits for {label(d, t['source'])}, which this board sends")
    if kind == "Connection":
        if not mcu_link.states({**mcu_link.LINK, **_target(d, t["source"], ("link",))}):
            raise ValueError(f"waits for a connection of {label(d, t['source'])}, which cannot tell")
    if kind == "Message":
        _check_text(t["text"])
        if t["store"] and _target(d, t["store"], ("variable",)).get("calc", _target(d, t["store"], ("variable",)).get("measure")) is not None:
            raise ValueError(f"stores a number in {label(d, t['store'])}, which is calculated or measured")
        if t["store"] and full(_target(d, t["store"], ("variable",)), VARIABLE)["type"] == "State":
            raise ValueError("cannot store a received number in a State variable")


def _frame(d, value):
    at = mcu_link.target(d, value)
    if at is None:
        raise ValueError("refers to a missing protocol message")
    k = mcu_link.links(d)[at[0]]
    return k, mcu_link.items(k)[at[1]]


def _check_text(text):
    if not 1 <= len(text) <= MESSAGE or text != text.strip() or not (text.isascii() and text.isprintable()):
        raise ValueError(f"needs a text of 1 to {MESSAGE} plain characters without outer spaces")
    if text.upper().startswith("BF1"):
        raise ValueError("uses BF1, which is reserved for the live test")


def _check_step(d, s, last):
    do = s["do"]
    if do in ("Output", "Pulse"):
        pin = _target(d, s["target"], ("signal",))
        if pin["mode"] not in ("Output", "Open drain"):
            raise ValueError(f"switches {label(d, s['target'])}, which is not a digital output")
        if do == "Output" and s["value"] not in ("On", "Off", "Toggle"):
            raise ValueError("has an invalid output value")
    if do == "PWM":
        pin = _target(d, s["target"], ("signal",))
        if pin["mode"] != "PWM":
            raise ValueError(f"dims {label(d, s['target'])}, which is not a PWM output")
        if not 0 <= s["ms"] <= RAMP:
            raise ValueError("needs a ramp of at most 60 seconds")
        key = mcu_project.ids(d)[s["target"]][1]
        own = mcu_pwm.settings(pin)
        limits = (0, 1000)
        if own and own["unit"] == s["unit"]:
            limits = own["low"], own["high"]
        if s["unit"] not in mcu_pwm.UNITS or not limits[0] <= s["value"] <= limits[1] and s["unit"] != "us":
            raise ValueError(f"sets {label(d, s['target'])} outside its limits")
        if s["unit"] == "us" and own and own["unit"] == "us" and not limits[0] <= s["value"] <= limits[1]:
            raise ValueError(f"sets {label(d, s['target'])} outside its pulse limits")
        mcu_pwm.plan(d, key).counts(s["value"], s["unit"])
    if do in ("Wait", "Pulse") and not 1 <= s["ms"] <= LONGEST:
        raise ValueError("needs a delay from 1 ms to one day")
    if do == "Check":
        _check_group(d, s["when"])
    if do == "Variable":
        target = full(_target(d, s["target"], ("variable",)), VARIABLE)
        if s["op"] not in ("Set", "Add") or (s["op"] == "Add" and target["type"] != "Whole number"):
            raise ValueError(f"cannot add to {target['name']}")
        if s["op"] == "Set":
            _in_range(d, s["target"], s["value"])
        elif abs(s["value"]) >= 1 << 30:
            raise ValueError("adds a number that is too large")
    if do == "Cancel":
        _target(d, s["target"], ("rule",))
    if do == "Variable" and derived(target):
        raise ValueError(f"sets {target['name']}, which is calculated or measured")
    if do == "Call":
        r = _target(d, s["target"], ("rule",))
        if r["trigger"]["type"] != "Function":
            raise ValueError(f"calls {r['name']}, which does not start as a function")
        if not r.get("enabled"):
            raise ValueError(f"calls {r['name']}, which is disabled")
        if not 0 <= s["ms"] <= LONGEST:
            raise ValueError("has an invalid time limit for a function")
        for target, value in s["give"]:
            v = _target(d, target, ("variable",))
            if derived(v):
                raise ValueError(f"sets {v['name']}, which is calculated or measured")
            if type(value) is int:
                _in_range(d, target, value)
            else:
                _target(d, value, ("variable",))
    if do == "Transmit":
        k, x = _frame(d, s["target"])
        if k["kind"] == "Modbus server" or not x["write" if mcu_link.modbus(k) else "send"]:
            raise ValueError(f"sends {label(d, s['target'])}, which this board only receives")
        if k["kind"] == "HTTP server":
            raise ValueError(f"sends {label(d, s['target'])}. An HTTP server only answers, so no rule is needed")
    if do == "Callback":
        from mcu_model import valid_label

        if not mcu_project.ID.fullmatch(s["id"]) or not s["id"].startswith("act_"):
            raise ValueError("has a callback without an ID")
        if not valid_label(s["name"]):
            raise ValueError("needs a callback name with only letters, digits and underscores")
    if do == "Send":
        _check_text(s["text"])
        if s["source"]:
            _target(d, s["source"], ("variable",))
        if not serial(d) and d["framework"] != "ESP-IDF":
            raise ValueError("can send only with Arduino, without a UART bus, or with ESP-IDF")
    if do == "Save" and not kept(d):
        raise ValueError("saves, but no variable is set to survive a restart")
    if do == "Sleep":
        _check_sleep(d, s)
    if do == "Repeat" and (not last or not 0 <= s["count"] <= 60000):
        raise ValueError("can repeat only as the last step, at most 60000 times")


def _check_sleep(d, s):
    if s["mode"] not in ("Light", "Deep") or not (0 if s["mode"] == "Light" or s["pin"] else 10) <= s["ms"] <= LONGEST:
        raise ValueError("needs a sleep time from 10 ms to one day, or 0 for light sleep until an input changes")
    mcu_sleep.check(d, s)
    if d["diagnostic"]:
        raise ValueError("sleeps, which would disconnect the live test. Turn off diagnostics")
    if d["system"].get("watchdog") and d["framework"] != "Pico SDK":
        raise ValueError("sleeps, which is not possible with the task watchdog")
    inputs = [c for _, c, _ in buttons(d) if c["mode"] == "Input"]
    if not s["ms"] and not inputs:
        raise ValueError("sleeps until an input changes, but there is no input with button behaviour")
    if any(c["irq"] != "None" for c in inputs):
        raise ValueError("sleeps, but an input that wakes the chip also has an interrupt")


def _writers(d, r):
    """Map each output that a rule writes to the set of its commands."""
    found = {}
    for _, _, s in steps(r):
        if s["do"] in ("Output", "Pulse", "PWM"):
            found.setdefault(s["target"], []).append({k: v for k, v in s.items() if k != "target"})
    return found


def validate(d, error, warn):
    """Semantic checks. error(pin, text) blocks the export, warn(pin, text) does not."""
    from mcu_model import valid_label

    mcu_pwm.validate(d, error)
    for p, c in d["pins"].items():
        if "touch" in c and c["mode"] != "Touch":
            error(p, "Touch settings need the Touch function.")
        if "button" not in c:
            continue
        b = full(c["button"], BUTTON)
        if c["mode"] not in ("Input", "Touch"):
            error(p, "Button behaviour needs an input. Remove it or restore the Input function.")
        if b["mode"] not in BEHAVIOURS or b["active"] not in ("LOW", "HIGH"):
            error(p, "Invalid button behaviour.")
            continue
        if set(b["events"]) - set(EVENTS):
            error(p, "Unknown button event.")
        if not 0 <= b["debounce"] <= 10000 or not 1 <= b["window"] <= 10000:
            error(p, "Use a debounce of 0-10000 ms and a click window of 1-10000 ms.")
        if not 1 <= b["long"] <= 600000 or not 1 <= b["very"] <= 600000 or not 1 <= b["repeat"] <= 600000:
            error(p, "Hold times and the repeat interval must be 1-600000 ms.")
        events = subscribed(d, c, b)
        if "Very long" in events and {"Long", "Repeat"} & set(events) and b["very"] <= b["long"]:
            error(p, "Very long press must take longer than long press.")
        if {"Press", "Release"} & set(events) and {"Single", "Double", "Triple"} & set(events):
            warn(p, "One physical press sends both Press and a click event.")
        if c["mode"] == "Input":
            idle = "HIGH" if b["active"] == "LOW" else "LOW"
            if c["pull"] == "Floating":
                warn(p, f"No internal pull. The circuit must hold this input {idle} while it is released.")
            elif (c["pull"] == "Up") != (idle == "HIGH"):
                error(p, f"Pull {c['pull'].lower()} holds this input at its pressed level.")
        else:
            t = full(c.get("touch", {}), TOUCH)
            if not 0 <= t["release"] < t["press"] or t["direction"] not in ("Falling", "Rising"):
                error(p, "The press threshold must be above the release threshold.")
            warn(p, "Measure this electrode with Live test and adjust its thresholds before use.")
    items = variables(d)
    if len(items) > VARIABLES or len(d.get("rules", [])) > RULES:
        error("", f"Use at most {VARIABLES} variables and {RULES} rules.")
    names = set()
    for v in items:
        text = f"Variable {v['name']}"
        if not valid_label(v["name"]) or v["name"].upper() in names:
            error("", text + " needs a unique name with only letters, digits and underscores.")
        names.add(v["name"].upper())
        if v["type"] not in TYPES:
            error("", text + " has an unknown type.")
            continue
        if v["type"] == "State" and not 2 <= len(v.get("choices", [])) <= 32:
            error("", text + " needs 2 to 32 states.")
            continue
        if v.get("measure") is not None:
            if v.get("calc") is not None or v["keep"] or v["age"]:
                error("", text + " is measured, so it cannot be calculated, expire or survive a restart as well.")
            for problem in mcu_measure.problems(v["measure"]):
                error("", f"{text} {problem}.")
            for caution in mcu_measure.cautions(v["measure"]):
                warn("", f"{text} {caution}.")
            if v["type"] != "Whole number":
                error("", text + " is measured, so it has to be a whole number.")
            source = v["measure"].get("source", "")
            try:
                if _target(d, source, ("signal", "variable")).get("mode", "ADC") != "ADC" or source == v["id"]:
                    raise ValueError(f"cannot measure {label(d, source)}")
            except ValueError as exc:
                error("", f"{text} {exc}.")
            records = [r for r in d.get("calibrations", []) if r.get("variable") == v["id"]]
            if records and not any({**mcu_measure.RECORD, **r}["valid"] for r in records):
                warn("", text + " has only calibration records that are marked invalid. Calibrate it again.")
        if v.get("calc") is not None:
            if v["keep"] or v["age"]:
                error("", text + " is calculated, so it cannot expire or survive a restart by itself.")
            for ref in sorted(sources(v)):
                try:
                    if _target(d, ref, ("signal", "variable")).get("mode", "ADC") != "ADC":
                        raise ValueError(f"cannot use {label(d, ref)} here")
                except ValueError as exc:
                    error("", f"{text}: the calculation {exc}.")
        low, high = bounds(v)
        if not -(1 << 30) < low < high < 1 << 30 or not low <= v["initial"] <= high:
            error("", text + " has an invalid range or initial value.")
        if not 0 <= v["age"] <= LONGEST:
            error("", text + " has an invalid maximum age.")
        if v["keep"]:
            if v["age"]:
                error("", text + " cannot both expire and survive a restart.")
            if not mcu_keep.supported(d):
                error("", text + " cannot survive a restart on this board. Its program memory has no safe place for it.")
    mcu_inputs.validate(d, error, warn)
    mcu_tasks.validate(d, error, warn)
    mcu_link.validate(d, error, warn)
    mcu_link.restrictions(d, error)
    try:
        calculated(d)
    except ValueError as exc:
        return error("", f"{exc}.")
    if not used(d):
        return
    reason = unsupported(d)
    if reason:
        error("", reason)
    short = {}
    for value, (kind, key) in mcu_project.ids(d).items():
        if kind != "project" and short.setdefault(value[4:12], value) != value:
            error("", "Two items have IDs that start alike. Duplicate the project to get new IDs.")
    active = rules(d)
    names = set()
    for r in [_complete(r) for r in d.get("rules", [])]:
        problems = []
        if not r["name"].strip() or r["name"].lower() in names:
            problems.append("needs a unique name")
        names.add(r["name"].lower())
        if r["policy"] not in POLICIES or not 0 <= r["priority"] <= 100:
            problems.append("has an invalid priority or retrigger setting")
        if not 0 <= r["limit"] <= LONGEST:
            problems.append("has an invalid time limit")
        if not any(r[branch] for branch in BRANCHES):
            problems.append("has no action")

        def attempt(fn, *args):
            try:
                fn(d, *args)
            except ValueError as exc:
                problems.append(str(exc).rstrip("."))

        attempt(_check_trigger, r["trigger"])
        if r["when"]:
            attempt(_check_group, r["when"])
        if (r["else"] or r["unavailable"]) and not r["when"] and not any(
            s["do"] == "Check" for s in r["then"]
        ):
            problems.append("has an alternative branch but no condition")
        for branch in BRANCHES:
            items = r[branch]
            if len(items) > LENGTH:
                problems.append(f"has more than {LENGTH} steps")
            for i, s in enumerate(items):
                attempt(_check_step, s, i == len(items) - 1)
            if any(s["do"] == "Repeat" for s in items) and not busy_steps(items):
                problems.append("repeats without a wait")
        for text in dict.fromkeys(problems):
            # A disabled rule is a draft. Its problems are shown but do not block the export.
            (error if r["enabled"] else warn)("", f"Rule {r['name']} {text}.")
    names = {}
    for r in active:
        for _, _, s in steps(r):
            if s["do"] == "Callback" and names.setdefault(s["name"].upper(), s["id"]) != s["id"]:
                error("", f"Two callbacks are called {s['name']}. Rename one of them.")
    for loop in calls(d):
        error("", "Functions call each other: " + " > ".join(loop + loop[:1]) + ".")
    for loop in cycles(d):
        error("", "Rules trigger each other without a delay: " + " > ".join(loop + loop[:1]) + ".")
    _conflicts(d, active, error, warn)
    if kept(d) and mcu_keep.note(d):
        warn("", mcu_keep.note(d))
    if uses(d, "Message") and not serial(d):
        warn("", "Pass received characters to bench_receive in user.h. This framework has no automatic input.")
    if (uses(d, "Message") or uses(d, "Send")) and serial(d) and not d["diagnostic"]:
        for p in BOARDS[d["board"]].routes.get("UART", "").split():
            if p in d["pins"]:
                error(p, "Messages use Serial, which needs this pin.")
    if sleeps(d):
        for text in mcu_sleep.notes(d, sleeps(d)):
            warn("", text)
        if BOARDS[d["board"]].family == "ESP" and any(c["mode"] == "PWM" for c in d["pins"].values()):
            warn("", "PWM signals stop while the chip sleeps.")
        if any(s["mode"] == "Deep" for s in sleeps(d)):
            warn("", "Deep sleep restarts the program. Outputs float until then, so check the circuit.")
        if uses(d, "Message"):
            warn("", "Messages that arrive during sleep are lost.")


def _conflicts(d, active, error, warn):
    for i, a in enumerate(active):
        for b in active[i + 1 :]:
            if a["trigger"] != b["trigger"] or a["trigger"]["type"] == "Function":
                continue
            one, two = _writers(d, a), _writers(d, b)
            for target in one:
                if target not in two or one[target] == two[target]:
                    continue
                text = f"Rules {a['name']} and {b['name']} both control {label(d, target)} on the same event."
                if a["priority"] != b["priority"]:
                    warn("", f"{text} {b['name']} runs last, so its command wins.")
                elif a["when"] and b["when"]:
                    warn("", text + " Check that their conditions exclude each other.")
                else:
                    error("", text + " Add conditions or give them different priorities.")


def memory(d):
    """Rough RAM use of the generated runtime in bytes. An estimate, not a measurement."""
    if not used(d):
        return 0
    digital, dimmed = outputs(d)
    queue = 12 * capacity(d)
    return (
        queue
        + 24 * len(buttons(d))
        + 24 * len(variables(d))
        + 20 * len(rules(d))
        + 6 * len(digital)
        + 20 * len(dimmed)
        + 6 * len(analog(d))
        + 20
        + sum(mcu_link.capacity(d) + 48 for _ in d.get("links", []))
        + sum(mcu_measure.delay(v["measure"])[1] for v in d.get("variables", []) if v.get("measure") is not None)
        + (50 if uses(d, "Message") else 0)
        + sum(16 + 8 * len(x["pins"]) for _, x in mcu_inputs.controls(d))
        + (5 * len(kept(d)) + 24 if kept(d) else 0)
    )


def capacity(d):
    """Events the queue holds. Small AVR boards have 2 KB of RAM."""
    return 8 if BOARDS[d["board"]].family.startswith("AVR") else 32


def notes(d):
    """Lines for reports."""
    for p, c, b in buttons(d):
        yield "Button " + button_text(p, c, b)
        if b["mode"] == BEHAVIOURS[0]:
            yield (
                f"{p} click window {b['window']} ms, long {b['long']} ms, very long {b['very']} ms, "
                f"repeat {b['repeat']} ms"
            )
    for p, c in d["pins"].items():
        if "pwm" in c:
            try:
                yield from (f"{p} PWM: {line}" for line in mcu_pwm.describe(d, p))
            except ValueError as exc:
                yield f"{p} PWM: {exc}"
    for v in variables(d):
        low, high = bounds(v)
        yield f"Variable {v['name']}: {v['type']}, {low} to {high} {v['unit']}".rstrip() + (f" = {calculation(d, v)}" if v.get("calc") is not None else "")
    for v in variables(d):
        if v.get("measure") is not None:
            x = mcu_measure.full(v["measure"])
            curve = f"{len(x['points'])} curve points" if x["points"] else "no curve"
            smooth = "no filter" if x["filter"] == "None" else f"{x['filter'].lower()} of {x['size']}"
            yield f"Measurement {v['name']}: {label(d, x['source'])} every {duration(x['every'])}, {smooth}, {curve}, plausible {x['low']} to {x['high']}"
        if v.get("input") is not None:
            yield f"Input {v['name']}: {mcu_inputs.text(d, v)}"
    for r in d.get("calibrations", []):
        r = {**mcu_measure.RECORD, **r}
        state = "valid" if r["valid"] else "invalid"
        yield f"Calibration {label(d, r['variable'])}: {r['instance']}, {r['date']}, {r['equipment']}, {state}"
    for t in mcu_tasks.tasks(d):
        yield f"Task {t['name']}: " + (f"once after {duration(t['ms'])}" if t["once"] else f"every {duration(t['ms'])}")
    for k in mcu_link.links(d):
        yield f"Protocol {k['name']}: {k['kind']} on {k['bus']}, " + ", ".join(x["name"] for x in mcu_link.items(k))
    for r in d.get("rules", []):
        state = "" if r.get("enabled") else " (disabled)"
        yield f"Rule {r['name']}{state}: {rule_text(d, r)}"
    if d.get("power", {}).get("states"):
        yield from ("Power budget: " + line for line in mcu_power.describe(d["power"]))
    if used(d):
        yield f"Event runtime uses about {memory(d)} bytes of RAM (estimate)"
