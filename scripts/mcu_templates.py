"""Reusable parts of a configuration. A template is data only: nothing in it can run."""

import json
import re
from copy import deepcopy

import mcu_catalog
import mcu_export
import mcu_logic
import mcu_model as model
import mcu_project
import mcu_store
from mcu_devices import BOARDS
from mcu_logic import unused

FORMAT = 1
PARTS = ("pins", "buses", "components", "variables", "rules", "links")


def folder():
    return mcu_store.root() / "templates"


def closure(d, chosen):
    """The chosen objects with everything they depend on."""
    graph, out = mcu_export.needs(d), set(chosen)
    while more := {w for i in out for w in graph.get(i, ())} - out:
        out |= more
    return out


def create(d, name, description="", chosen=None):
    if not re.fullmatch(r"[\w .()-]{1,60}", name) or name != name.strip():
        raise ValueError("Use letters, digits, spaces, dots or brackets for the template name.")
    everything = {c["id"] for kind, _, c in mcu_project.objects(d) if kind != "message"}
    keep = closure(d, chosen if chosen is not None else everything)
    if not keep:
        raise ValueError("Choose at least one part of the project.")
    small = deepcopy(d)
    for key in ("pins", "buses"):
        small[key] = {k: c for k, c in d[key].items() if c["id"] in keep}
    for key in ("components", "variables", "rules", "links"):
        small[key] = [deepcopy(c) for c in d.get(key, []) if c["id"] in keep]
    b = BOARDS[d["board"]]
    return dict(
        format=FORMAT, id=mcu_project.fresh("project").replace("prj_", ""), version=1, name=name, description=description,
        board=d["board"], framework=d["framework"], volts=b.volts, complete=chosen is None,
        data={k: small[k] for k in PARTS if k != "links" or small[k]},
    )


def check(t):
    """Refuse a template that is damaged or that this version cannot understand."""
    if not isinstance(t, dict) or t.get("format") != FORMAT:
        raise ValueError("This is not a template of this version.")
    if any(type(t.get(k)) is not kind for k, kind in dict(id=str, version=int, name=str, description=str, board=str, framework=str, data=dict).items()):
        raise ValueError("The template is incomplete.")
    if set(t["data"]) - set(PARTS):
        raise ValueError("Unknown content: " + ", ".join(sorted(set(t["data"]) - set(PARTS))))
    if t["board"] not in BOARDS or t["framework"] not in BOARDS[t["board"]].frameworks:
        raise ValueError(f"This version does not know the board {t['board']}.")
    if not re.fullmatch(r"[0-9a-f]{16}", t["id"]) or not re.fullmatch(r"[\w .()-]{1,60}", t["name"]):
        raise ValueError("Invalid template name or ID.")
    d = dict(model.new(t["board"]), framework=t["framework"], **deepcopy(t["data"]))
    model.decode(json.dumps(d))
    known = set(mcu_project.ids(d))
    loose = {i for i in mcu_project.references(t["data"]) if i not in known and i[:3] not in ("act", "evt")}
    if loose:
        raise ValueError("References to missing parts: " + ", ".join(sorted(loose)))
    return t


def stored():
    out, bad = [], []
    for path in sorted(folder().glob("*.json")) if folder().is_dir() else []:
        try:
            out.append(check(json.loads(path.read_text(encoding="utf8"))))
        except (OSError, ValueError) as exc:
            bad.append(f"{path.name}: {exc}")
    return out, bad


def keep(t):
    """Store a template. The same ID replaces it with a higher version. Projects are never touched."""
    t = deepcopy(check(t))
    old = next((x for x in stored()[0] if x["id"] == t["id"]), None)
    if old and {**old, "version": 0} != {**t, "version": 0}:
        t["version"] = max(t["version"], old["version"] + 1)
    folder().mkdir(parents=True, exist_ok=True)
    mcu_store.write_atomic(folder() / (t["id"] + ".json"), json.dumps(t, indent=2).encode("utf8"))
    return t


def remove(t):
    (folder() / (t["id"] + ".json")).unlink(missing_ok=True)


def inputs(t):
    """Signals of a template that need a pin, as (ID, name, mode)."""
    return [(c["id"], c["label"] or p, c["mode"]) for p, c in t["data"]["pins"].items()]


def choices(d, t, ident):
    """Pins for one signal: existing signals with the same function first, then free pins."""
    b = BOARDS[d["board"]]
    mode = next(m for i, _, m in inputs(t) if i == ident)
    reuse = [p for p, c in d["pins"].items() if c["mode"] == mode]
    taken = set(d["pins"]) | set(model.signals(d))
    free = [p for p in b.pins if p not in taken and mode in b.modes(p, d["framework"])]
    # Some sensors drive their input pin, so pins that can only read come last.
    return reuse + sorted(free, key=lambda p: (p in b.input_only, p in b.warning))


def insert(d, t, pins):
    """Add a template with new IDs. pins maps signal IDs of the template to pins of the project.

    A pin that is already configured is reused with its own settings. Returns the new draft.
    """
    check(t)
    out = deepcopy(d)
    data = deepcopy(t["data"])
    missing = [name for i, name, _ in inputs(t) if not pins.get(i)]
    if missing:
        raise ValueError("Choose a pin for " + ", ".join(missing) + ".")
    chosen = [pins[i] for i, _, _ in inputs(t)]
    if len(set(chosen)) != len(chosen):
        raise ValueError("Choose a different pin for each signal.")
    renamed = {}
    for i in mcu_project.references(data):
        renamed[i] = mcu_project.fresh(next(k for k, v in mcu_project.KINDS.items() if v == i[:3]))
    place = {}
    for p, c in data["pins"].items():
        new = pins[c["id"]]
        place[p] = new
        if new in out["pins"]:
            if out["pins"][new]["mode"] != c["mode"]:
                raise ValueError(f"{new} is not {c['mode']}.")
            renamed[c["id"]] = out["pins"][new]["id"]
        else:
            c = dict(c, locked=False)
            taken = {x["label"].casefold() for x in out["pins"].values()}
            n, label = 2, c["label"]
            while label and label.casefold() in taken:
                label = f"{c['label']}_{n}"
                n += 1
            out["pins"][new] = dict(c, label=label)
    for bus, c in data["buses"].items():
        if bus in out["buses"]:
            renamed[c["id"]] = out["buses"][bus]["id"]
            place.update(zip(c["pins"], out["buses"][bus]["pins"]))
        else:
            made = model.assign(out, [bus])["buses"][bus]
            place.update(zip(c["pins"], made["pins"]))
            out["buses"][bus] = {**{k: v for k, v in c.items() if k in ("id", "rate", "mode", "pullups")}, "pins": made["pins"]}
    for c in data["components"]:
        c["pin"] = place.get(c["pin"], c["pin"])
        c["options"] = {k: place.get(v, v) if isinstance(v, str) else v for k, v in c.get("options", {}).items()}
        out["components"].append(c)
    names = [s["name"] for r in out.get("rules", []) for *_, s in mcu_logic.steps(r) if s["do"] == "Callback"]
    for r in data["rules"]:
        for *_, s in mcu_logic.steps(r):
            if s["do"] == "Callback":
                s["name"] = unused(s["name"], names)
                names.append(s["name"])
    for key in ("variables", "rules"):
        for c in data[key]:
            out.setdefault(key, []).append(dict(c, name=unused(c["name"], [x["name"] for x in out.get(key, [])])))
    for k in data.get("links", []):
        if any(x["bus"] == k["bus"] for x in out.get("links", [])):
            raise ValueError(f"{k['bus']} is already used by another protocol.")
        out.setdefault("links", []).append(dict(k, name=unused(k["name"], [x["name"] for x in out.get("links", [])])))
    if not out.get("rules"):
        out.pop("rules", None)
    if not out.get("variables"):
        out.pop("variables", None)
    renamed = {k: v for k, v in renamed.items() if k not in mcu_project.references(d)}
    return mcu_project.fill_ids(mcu_project._rewrite(out, renamed))


def start(t, name):
    """A new project from a template of a complete configuration."""
    check(t)
    d = dict(model.new(t["board"], name), framework=t["framework"])
    d.update(deepcopy({k: v for k, v in t["data"].items() if v}))
    return mcu_project.duplicate(mcu_project.fill_ids(d), name)
