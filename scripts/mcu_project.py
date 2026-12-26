"""Stable object identity, schema migration and signal moves for a configuration.

A project is a plain dict. Pins are still keyed by physical name, because generators need that name.
Everything that has to survive a rename or a move refers to the "id" stored on the object instead.
"""

import hashlib
import json
import re
import uuid
from copy import deepcopy

SCHEMA = 2
# Events and functions are reserved for later phases. References to every kind are recognised, kept and
# rewritten when a project is duplicated.
KINDS = dict(
    project="prj",
    signal="sig",
    bus="bus",
    component="cmp",
    variable="var",
    event="evt",
    function="fun",
    action="act",
    rule="rul",
    link="lnk",
    message="msg",
)
ID = re.compile("(?:" + "|".join(KINDS.values()) + ")_[0-9a-f]{16}")

BUS_FIELDS = {
    *("id", "pins", "rate", "mode", "dma", "target", "width", "address_bits", "cs", "pullups"),
    *("format", "order", "rx", "tx", "RTS", "CTS"),
}
COMPONENT_FIELDS = {"id", "type", "pin", "value", "driver", "options", "profile", "package"}


class NewerSchema(ValueError):
    """Written by a later version. The file can be shown but not edited."""


def fresh(kind):
    return KINDS[kind] + "_" + uuid.uuid4().hex[:16]


def derived(kind, *parts):
    text = json.dumps(parts)
    return KINDS[kind] + "_" + hashlib.sha256(text.encode()).hexdigest()[:16]


def objects(d):
    """Yield (kind, key, object) for every configured object."""
    for pin, c in d["pins"].items():
        yield "signal", pin, c
    for bus, c in d["buses"].items():
        yield "bus", bus, c
    for index, c in enumerate(d["components"]):
        yield "component", index, c
    for kind in ("variable", "rule"):
        for index, c in enumerate(d.get(kind + "s", [])):
            yield kind, index, c
    for index, k in enumerate(d.get("links", [])):
        yield "link", index, k
        for i, c in enumerate(k.get("registers" if k.get("kind", "").startswith("Modbus") else "messages", [])):
            yield "message", (index, i), c


def ids(d):
    """Map each ID in the project to (kind, key)."""
    found = {c["id"]: (kind, key) for kind, key, c in objects(d) if "id" in c}
    if d.get("project_id"):
        found[d["project_id"]] = ("project", "")
    return found


def check_ids(d):
    kinds = [("project", d["project_id"])] if "project_id" in d else []
    kinds += [(kind, c["id"]) for kind, _, c in objects(d) if "id" in c]
    seen = set()
    for kind, value in kinds:
        if not isinstance(value, str) or not ID.fullmatch(value) or value[:3] != KINDS[kind]:
            raise ValueError(f"Invalid {kind} ID.")
        if value in seen:
            raise ValueError(f"Duplicate ID {value}.")
        seen.add(value)


def fill_ids(d, seed=None):
    """Give each object without an ID a new one, in place. A seed makes the result repeatable."""
    if not d.get("project_id"):
        d["project_id"] = derived("project", seed) if seed else fresh("project")
    used = set(ids(d))
    for kind, key, c in objects(d):
        if "id" in c:
            continue
        n = 0
        value = derived(kind, seed, key) if seed else fresh(kind)
        while value in used:
            n += 1
            value = derived(kind, seed, key, n) if seed else fresh(kind)
        c["id"] = value
        used.add(value)
    return d


def _one_to_two(d):
    # The seed is the old content, so opening the same file twice gives the same IDs.
    seed = hashlib.sha256(json.dumps(d, sort_keys=True).encode()).hexdigest()
    if "project_id" in d:
        d["legacy_project_id"] = d.pop("project_id")
    for _, _, c in objects(d):
        if "id" in c:
            c["legacy_id"] = c.pop("id")
    d["schema"] = 2
    return fill_ids(d, seed)


STEPS = {1: _one_to_two}


def migrate(d):
    """Return an upgraded copy. The argument is not changed."""
    d = deepcopy(d)
    while d["schema"] != SCHEMA:
        d = STEPS[d["schema"]](d)
    return d


def identity(d):
    """The part of a project that decides whether flashed firmware matches it.

    This is the schema 1 form, so an upgraded project keeps the diagnostic ID of the firmware built
    before the upgrade. A setting added later must be left out here while it has its default value.
    """
    spec = deepcopy({k: v for k, v in d.items() if k not in ("created", "modified")})
    if spec["schema"] == 1:
        return spec
    # Rules refer to objects by ID, so those IDs have to stay while the firmware contains rules.
    firmware = [r for r in spec.pop("rules", []) if r.get("enabled")]
    variables = spec.pop("variables", [])
    for v in variables:
        if v.get("keep") is False:
            del v["keep"]
        v.pop("digits", None)  # Only for the display.
    if not spec.get("trace"):
        spec.pop("trace", None)
    spec.pop("board_profile", None)  # Connectors and reservations, the chip stays the same.
    spec.pop("calibrations", None)  # Records. The curve in use belongs to the variable.
    spec.pop("templates", None)  # Records of inserted templates.
    spec.pop("wiring", None)  # Drawing, cables and supplies.
    spec.pop("layout", None)  # The same firmware in other files.
    spec.pop("power", None)  # The power budget is a calculation, not firmware.
    for r in firmware:
        if not r.get("limit"):
            r.pop("limit", None)
    for t in spec.get("tasks", []):
        t.pop("budget", None)
    if not spec.get("tasks"):
        spec.pop("tasks", None)
    if not spec.get("links"):
        spec.pop("links", None)
    if firmware or variables:
        spec["logic"] = dict(
            rules=[{k: v for k, v in r.items() if k not in ("name", "enabled")} for r in firmware],
            variables=variables,
            ids={value: key for value, (kind, key) in ids(spec).items() if kind in ("signal", "bus", "link", "message")},
        )
    spec["schema"] = 1
    spec.pop("project_id", None)
    if "legacy_project_id" in spec:
        spec["project_id"] = spec.pop("legacy_project_id")
    for _, _, c in objects(spec):
        c.pop("id", None)
        if "legacy_id" in c:
            c["id"] = c.pop("legacy_id")
    return spec


def token(d):
    return hashlib.sha256(json.dumps(identity(d), sort_keys=True).encode()).hexdigest()[:16]


def unknown(d):
    """Fields this version keeps but does not use, as dotted paths."""
    import mcu_advanced
    import mcu_model
    import mcu_tim

    known = {*mcu_model.new(d["board"]), "ports", "rtc_utc", "legacy_project_id", "variables", "rules", "power", "layout", "libraries", "trace", "board_profile", "tasks", "links", "calibrations", "wiring", "templates"}
    yield from (k for k in d if k not in known)
    pin = {*mcu_model.pin_config(), "id", "button", "touch", "pwm"}
    for kind, key, c in objects(d):
        if kind in ("variable", "rule", "link", "message"):
            continue
        group, fields = {
            "signal": ("pins", pin),
            "bus": ("buses", BUS_FIELDS),
            "component": ("components", COMPONENT_FIELDS),
        }[kind]
        yield from (f"{group}.{key}.{k}" for k in c if k not in fields and k != "legacy_id")
    for name, defaults in (("tim2", mcu_tim.DEFAULT), ("advanced", mcu_advanced.DEFAULT)):
        yield from (f"{name}.{k}" for k in d[name] if k not in defaults)


def carry(old, new, fields):
    """Keep the ID and any unknown fields of an object that an editor rebuilt from its controls."""
    kept = {k: v for k, v in (old or {}).items() if k == "id" or k not in fields}
    return {**kept, **new}


def _rewrite(value, table):
    if isinstance(value, dict):
        return {table.get(k, k): _rewrite(v, table) for k, v in value.items()}
    if isinstance(value, list):
        return [_rewrite(v, table) for v in value]
    return table.get(value, value) if isinstance(value, str) else value


def _collect(value, found):
    if isinstance(value, dict):
        for k, v in value.items():
            _collect(k, found)
            _collect(v, found)
    elif isinstance(value, list):
        for v in value:
            _collect(v, found)
    elif isinstance(value, str) and ID.fullmatch(value):
        found.add(value)


def references(d):
    """Every ID mentioned anywhere, including inside fields this version does not know."""
    found = set()
    _collect(d, found)
    return found


def duplicate(d, name):
    """Copy a project with new IDs. References inside the copy follow the new IDs."""
    from mcu_model import now

    d = migrate(d) if d["schema"] != SCHEMA else fill_ids(deepcopy(d))
    prefixes = {v: k for k, v in KINDS.items()}
    copy = _rewrite(d, {old: fresh(prefixes[old[:3]]) for old in references(d)})
    copy.update(name=name, created=now())
    return copy


def dependents(d, pin):
    """Components wired to a pin, as (index, option name or None)."""
    from mcu_model import AUX

    for index, c in enumerate(d["components"]):
        if c["pin"] == pin:
            yield index, None
        wired = [k for k in c.get("options", {}) if k.startswith("wire.")]
        for role in (*AUX.get(c["type"], {}), *wired):
            if c.get("options", {}).get(role) == pin:
                yield index, role


def _moved(d, source, target):
    out = deepcopy(d)
    for index, role in dependents(d, source):
        c = out["components"][index]
        if role is None:
            c["pin"] = target
        else:
            c["options"][role] = target
    out["pins"] = {target if p == source else p: c for p, c in out["pins"].items()}
    return out


def _blocker(d, source, target, before):
    from mcu_model import signals, validate

    if target in d["pins"]:
        return "In use by " + (d["pins"][target]["label"] or "a configured signal")
    if target in signals(d):
        return "In use by " + signals(d)[target]
    out = _moved(d, source, target)
    # Compare messages without pins: a problem the signal already had moves along with it.
    for level, _, message in validate(out):
        if level == "Error":
            if message not in before:
                return message
    return ""


def _errors(d):
    from mcu_model import validate

    return {message for level, _, message in validate(d) if level == "Error"}


def move_options(d, source):
    """List (pin, reason) for every other pin. An empty reason means the signal can move there."""
    from mcu_devices import BOARDS

    before = _errors(d)
    return [(p, _blocker(d, source, p, before)) for p in BOARDS[d["board"]].pins if p != source]


def move(d, source, target):
    """Move a signal to another pin with its ID, settings and wiring references."""
    if source not in d["pins"]:
        raise ValueError(f"{source} has no assignment to move.")
    if d["pins"][source]["locked"]:
        raise ValueError(f"{source} is locked. Unlock it before moving the signal.")
    if source == target:
        return d
    reason = _blocker(d, source, target, _errors(d))
    if reason:
        raise ValueError(f"{target}: {reason}")
    return _moved(d, source, target)
