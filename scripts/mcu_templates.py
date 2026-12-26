"""Reusable parts of a configuration. A template is data only: nothing in it can run."""

import json
import re
from copy import deepcopy

import mcu_catalog
import mcu_export
import mcu_history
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


RECORDS = "templates"
MARK = "t:"  # Keeps the IDs of the template apart from those of the project, so that a copy of the project does not change them.
LABELS = {"new": "The new version changes it", "own": "You changed it", "both": "Both changed it", "added": "New in the template", "removed": "No longer in the template", "gone": "You removed it"}
PLACED = ("id", "legacy_id", "pin", "pins", "locked", "bus", "name", "label")  # Decided by the project that uses the template.


def check_records(items):
    good = isinstance(items, list) and all(
        isinstance(r, dict) and all(type(r.get(k)) is kind for k, kind in dict(id=str, version=int, name=str, ids=dict, data=str).items())
        and all(isinstance(x, str) for x in r["ids"].values()) for r in items
    )
    if not good:
        raise ValueError("Invalid record of an inserted template.")


def _named(data):
    """Objects of a template or project by ID. The messages of a protocol are part of it."""
    return {c["id"]: (kind, key, c) for kind, key, c in mcu_project.objects({**dict.fromkeys(PARTS[2:], []), "pins": {}, "buses": {}, **data}) if kind != "message" and "id" in c}


def _unwired(options):
    """Options of a part without its pins, which belong to the project."""
    roles = {role for x in model.AUX.values() for role in x}
    return {k: v for k, v in (options or {}).items() if k not in roles and not k.startswith("wire.")}


def compare(d, record, t):
    """Rows (kind, ID in the project or template, name, field, original, own, new) for a newer version of an inserted template.

    Values are given with the IDs of the project, so they can be compared and applied.
    """
    swap = lambda x: mcu_project._rewrite(deepcopy(x), {k.removeprefix(MARK): v for k, v in record["ids"].items()})
    old, new, own, rows = _named(swap(json.loads(record["data"]))), _named(swap(check(t)["data"])), _named(d), []
    # A callback gets another name when the project already has one with that name.
    called = {s["id"]: s["name"] for r in d.get("rules", []) for *_, s in mcu_logic.steps(r) if s["do"] == "Callback"}
    for _, _, c in [x for table in (old, new) for x in table.values() if x[0] == "rule"]:
        for *_, s in mcu_logic.steps(c):
            if s["do"] == "Callback":
                s["name"] = called.get(s["id"], s["name"])
    for ident in [*old, *(i for i in new if i not in old)]:
        kind, key, c = new.get(ident) or old[ident]
        title = mcu_history.name(kind, key, c)
        if ident not in new or ident not in old:
            rows.append(("removed" if ident not in new else "added", ident, title, "", "", "", ""))
            continue
        if ident not in own:
            rows.append(("gone", ident, title, "", "", "", ""))
            continue
        a, b, x = old[ident][2], c, own[ident][2]
        for field in dict.fromkeys([*a, *b, *x]):
            if field in PLACED:
                continue
            one, two, mine = (_unwired(o) if field == "options" else o for o in (a.get(field), b.get(field), x.get(field)))
            if one == two and one == mine or two == mine:
                continue
            state = "own" if one == two else "new" if one == mine else "both"
            rows.append((state, ident, mcu_history.name(kind, key, x), field, one, mine, two))
    return rows


def update(d, index, t, rows):
    """Take over the given rows of compare. Everything else stays as it is in the project."""
    out = deepcopy(d)
    record = out[RECORDS][index]
    own = _named(out)
    for state, ident, _, field, _, _, value in rows:
        if state not in ("new", "both"):
            continue
        c = own[ident][2]
        if value is None:
            c.pop(field, None)
        else:
            wired = {k: v for k, v in c.get(field, {}).items() if k not in _unwired(c[field])} if field == "options" else None
            c[field] = {**deepcopy(value), **wired} if wired else deepcopy(value)
    record.update(version=t["version"], name=t["name"], data=json.dumps(t["data"]))
    return out


def detach(d, index):
    """Forget where a part came from. The part itself stays."""
    out = deepcopy(d)
    del out[RECORDS][index]
    if not out[RECORDS]:
        del out[RECORDS]
    return out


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
    place = {p: pins[c["id"]] for p, c in data["pins"].items()}
    for p, c in data["pins"].items():
        if place[p] in out["pins"]:
            if out["pins"][place[p]]["mode"] != c["mode"]:
                raise ValueError(f"{place[p]} is not {c['mode']}.")
            renamed[c["id"]] = out["pins"][place[p]]["id"]
    for bus, c in data["buses"].items():
        if bus in out["buses"]:
            renamed[c["id"]] = out["buses"][bus]["id"]
    data = mcu_project._rewrite(data, renamed)  # Before it is added, because the project may hold the same IDs.
    for p, c in data["pins"].items():
        new = place[p]
        if new not in out["pins"]:
            c = dict(c, locked=False)
            taken = {x["label"].casefold() for x in out["pins"].values()}
            n, label = 2, c["label"]
            while label and label.casefold() in taken:
                label = f"{c['label']}_{n}"
                n += 1
            out["pins"][new] = dict(c, label=label)
    for bus, c in data["buses"].items():
        if bus in out["buses"]:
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
    out = mcu_project.fill_ids(out)
    # The original and where each part went, so that a newer version can be compared later.
    out.setdefault(RECORDS, []).append(dict(id=t["id"], version=t["version"], name=t["name"], ids={MARK + k: v for k, v in renamed.items()}, data=json.dumps(t["data"])))
    return out


def start(t, name):
    """A new project from a template of a complete configuration."""
    check(t)
    d = dict(model.new(t["board"], name), framework=t["framework"])
    d.update(deepcopy({k: v for k, v in t["data"].items() if v}))
    return mcu_project.duplicate(mcu_project.fill_ids(d), name)
