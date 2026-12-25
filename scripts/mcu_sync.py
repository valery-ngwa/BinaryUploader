"""Three-way comparison between the last agreed configuration, the files on disk and the open draft.

Nothing here writes to a project folder. mcu_codegen.plan and mcu_store.apply own that. Where a project
was imported from is stored outside the project, so that an exported folder holds no local paths.
"""

import difflib
import json
from copy import deepcopy
from dataclasses import dataclass

import mcu_import
import mcu_model as model
import mcu_project
import mcu_store

SAME, DISK, HERE, ALIGNED, BOTH, ADDED, MISSING = (
    "No change",
    "Changed on disk",
    "Changed here",
    "Same on both sides",
    "Changed on both sides",
    "New on disk",
    "Missing on disk",
)


@dataclass
class Row:
    ident: str  # ID of the object, or the key of a new finding.
    name: str
    field: str
    agreed: object
    disk: object
    here: object
    state: str
    finding: object = None


# Where a project came from


def _file(project_id):
    return mcu_store.root() / "imports" / (project_id + ".json")


def remember(d, scan, path):
    record = dict(
        time=mcu_store.stamp(),
        path=str(path),
        root=scan.root.path,
        kind=scan.root.kind,
        target=scan.target,
        board=scan.board,
        framework=scan.framework,
        agreed=d,
        findings=[f.record() for f in scan.findings],
    )
    write(d["project_id"], record)
    return record


def write(project_id, record):
    target = _file(project_id)
    target.parent.mkdir(parents=True, exist_ok=True)
    mcu_store.write_atomic(target, json.dumps(record).encode("utf8"))


def recall(d):
    try:
        record = json.loads(_file(d.get("project_id", "")).read_text(encoding="utf8"))
        return record if isinstance(record, dict) and isinstance(record.get("findings"), list) else None
    except (OSError, ValueError):
        return None


def rescan(record, cancelled=lambda: False):
    folder = mcu_import.Folder(record["path"], cancelled)
    root = next((r for r in mcu_import.discover(folder) if r.path == record["root"]), None)
    if root is None:
        raise ValueError("The project was not found in this folder any more.")
    if record["target"] not in root.targets:
        raise ValueError(f"The target {record['target']} no longer exists. Import the project again.")
    return mcu_import.scan(folder, root, record["target"], record["board"], record["framework"])


def _finding(item):
    known = {k: item[k] for k in ("key", "area", "text", "status", "value", "needs") if k in item}
    return mcu_import.Finding(**known, where=[(*w, "") for w in item.get("where", [])])


# Comparison


def flatten(d):
    """Map each object ID to (name, fields)."""
    out = {}
    for pin, c in d["pins"].items():
        values = {k: v for k, v in c.items() if k not in ("id", "locked")}
        out[c["id"]] = (c["label"] or pin, dict(values, pin=pin))
    for bus, c in d["buses"].items():
        out[c["id"]] = (bus, {k: v for k, v in c.items() if k != "id"})
    for c in d["components"]:
        values = {k: v for k, v in c.items() if k not in ("id", "options")}
        values.update({f"options.{k}": v for k, v in c.get("options", {}).items()})
        out[c["id"]] = (c["type"], values)
    for kind in ("variables", "rules"):
        for c in d.get(kind, []):
            out[c["id"]] = (c["name"], {"definition": {k: v for k, v in c.items() if k != "id"}})
    general = {k: d[k] for k in ("name", "framework", "clock", "diagnostic", "reference", "adc_bits")}
    general.update({f"system.{k}": v for k, v in d["system"].items()})
    out["project"] = ("Project", general)
    return out


def _fields(value):
    """Fields of a finding with the names that flatten uses."""
    out = {}
    for k, v in value.items():
        if k == "options":
            out.update({f"options.{n}": x for n, x in v.items()})
        elif k not in ("bus", "modes", "library"):
            out[k] = v
    return out


def _owner(d, f):
    """ID of the object that a finding describes in a project."""
    value = f.value
    if f.key.startswith("pin:"):
        name = f.key[4:]
        for pin, c in d["pins"].items():
            if name in (c["label"], pin):
                return c["id"]
        if value.get("pin") in d["pins"]:
            return d["pins"][value["pin"]]["id"]
    elif f.key.startswith("bus:"):
        return d["buses"].get(value.get("bus", f.key[4:]), {}).get("id")
    elif f.key.startswith("part:"):
        for c in d["components"]:
            if c["type"] == value.get("type") and (c["pin"], c["value"].lower()) == (value.get("pin"), str(value.get("value")).lower()):
                return c["id"]
    elif f.key.startswith("setting:") and "clock" in value:
        return "project"
    return None


def compare(agreed, before, after, draft):
    """Rows for every setting that is not the same on all three sides.

    before and after are findings of the same reader, for the agreed state and for the disk. Only a
    difference between those two counts as an edit, so a setting that the reader cannot see stays quiet.
    """
    base, here = flatten(agreed), flatten(draft)
    disk = {k: (name, dict(values)) for k, (name, values) in base.items()}
    rows, missing = [], set()
    old = {f.key: f for f in before}
    new = {f.key: f for f in after}
    for key, f in old.items():
        owner = _owner(agreed, f)
        if not owner or not f.value:
            continue
        found = new.get(key)
        if found is None:
            missing.add(owner)
            rows.append(Row(owner, base[owner][0], "", "present", "not found", "present" if owner in here else "removed", MISSING, f))
            continue
        if not found.value:
            rows.append(Row(owner, base[owner][0], "", "known", found.status.lower(), "known", MISSING, found))
            continue
        was, now = _fields(f.value), _fields(found.value)
        for name in now:
            if was.get(name) != now[name]:
                disk[owner][1][name] = now[name]
    for key, f in new.items():
        if key not in old and mcu_import.selectable(f) and f.area in ("Pin", "Bus", "Part"):
            if _owner(agreed, f) or _owner(draft, f):
                continue
            rows.append(Row(key, f.text, "", "", "present", "", ADDED, f))
    for ident in dict.fromkeys([*base, *here]):
        name, values = here.get(ident) or base[ident]
        if ident not in base or ident not in here:
            on = lambda side: "present" if ident in side else "removed" if side is here else ""
            rows.append(Row(ident, name, "", on(base), on(base), on(here), HERE))
            continue
        fields = dict.fromkeys([*base[ident][1], *disk[ident][1], *values])
        for field in fields:
            a, b, c = base[ident][1].get(field), disk[ident][1].get(field), values.get(field)
            if a == b == c:
                continue
            state = ALIGNED if b == c else HERE if a == b else DISK if a == c else BOTH
            rows.append(Row(ident, name, field, a, b, c, state))
    order = (BOTH, DISK, ADDED, MISSING, HERE, ALIGNED)
    return sorted(rows, key=lambda r: (order.index(r.state), r.name))


def compare_export(folder_path, draft, cancelled=lambda: False):
    """Compare a folder written by an export. Its config.json is the last agreed configuration."""
    import mcu_codegen

    folder = mcu_import.Folder(folder_path, cancelled)
    root = next((r for r in mcu_import.discover(folder) if r.kind == "Bench Flasher" and not r.path), None)
    if root is None:
        raise ValueError("This folder was not written by an export.")
    now = mcu_import.scan(folder, root)
    if now.config is None:
        raise ValueError("config.json in this folder cannot be read. Import the folder instead.")
    if now.config["project_id"] != draft["project_id"]:
        raise ValueError("This folder belongs to a different project.")
    memory = mcu_import.Files({**mcu_codegen.files(now.config), mcu_codegen.MANIFEST: "{}"})
    then = mcu_import.scan(memory, mcu_import.discover(memory)[0])
    return compare(now.config, then.findings, now.findings, draft), now


def compare_import(record, draft, cancelled=lambda: False):
    now = rescan(record, cancelled)
    return compare(record["agreed"], [_finding(f) for f in record["findings"]], now.findings, draft), now


def take(draft, rows):
    """Copy the disk side of the chosen rows into a new draft. Raises ValueError when a pin is taken."""
    d = deepcopy(draft)
    by_id = lambda: {c["id"]: (kind, key, c) for kind, key, c in mcu_project.objects(d)}
    moves = [r for r in rows if r.field == "pin" and r.ident in by_id() and by_id()[r.ident][0] == "signal"]
    waiting = list(moves)
    while waiting:  # A move can become possible once another signal has left the pin.
        ready = [r for r in waiting if r.disk not in d["pins"]]
        if not ready:
            raise ValueError(f"{waiting[0].name}: {waiting[0].disk} is already used in the draft.")
        for r in ready:
            source = by_id()[r.ident][1]
            for index, role in mcu_project.dependents(d, source):
                c = d["components"][index]
                if role is None:
                    c["pin"] = r.disk
                else:
                    c["options"][role] = r.disk
            d["pins"] = {r.disk if p == source else p: c for p, c in d["pins"].items()}
            waiting.remove(r)
    for r in rows:
        if r in moves:
            continue
        if r.state == ADDED:
            mcu_import.put(d, r.finding, r.finding.value)
        elif r.state == MISSING:
            _remove(d, r.ident)
        elif r.ident == "project":
            if r.field.startswith("system."):
                d["system"][r.field[7:]] = r.disk
            else:
                d[r.field] = r.disk
        elif r.ident in by_id():
            c = by_id()[r.ident][2]
            if r.field.startswith("options."):
                c.setdefault("options", {})[r.field[8:]] = r.disk
            elif r.field:
                c[r.field] = deepcopy(r.disk)
    return mcu_project.fill_ids(d)


def _remove(d, ident):
    d["pins"] = {p: c for p, c in d["pins"].items() if c["id"] != ident}
    d["buses"] = {p: c for p, c in d["buses"].items() if c["id"] != ident}
    d["components"] = [c for c in d["components"] if c["id"] != ident]


def advance(record, scan, rows, draft):
    """Move the agreed state forward for the rows that were taken. Everything else stays pending."""
    out = deepcopy(record)
    try:
        out["agreed"] = take(record["agreed"], rows)
    except ValueError:
        out["agreed"] = deepcopy(draft)
    # An added object has the ID that the draft gave it.
    for r in rows:
        if r.state == ADDED:
            owner, mine = _owner(draft, r.finding), _owner(out["agreed"], r.finding)
            for _, _, c in mcu_project.objects(out["agreed"]):
                if c.get("id") == mine and owner:
                    c["id"] = owner
    new = {f.key: f.record() for f in scan.findings}
    items = {f["key"]: f for f in record["findings"]}
    for r in rows:
        keys = [r.finding.key] if r.finding else [k for k, f in items.items() if _owner(record["agreed"], _finding(f)) == r.ident]
        for key in keys:
            if key not in new:
                items.pop(key, None)
            elif r.field and key in items:  # Only this field. The others are still waiting for a decision.
                value = deepcopy(items[key]["value"])
                if r.field.startswith("options."):
                    value.setdefault("options", {})[r.field[8:]] = r.disk
                else:
                    value[r.field] = r.disk
                items[key] = dict(items[key], value=value)
            else:
                items[key] = new[key]
    for key, f in new.items():  # Findings without a setting carry no decision.
        if not f["value"] or not mcu_import.selectable(_finding(f)):
            items.setdefault(key, f)
    out["findings"] = list(items.values())
    return out


# Files


def merge(base, mine, theirs):
    """Combine two edits of one text. Returns None when they touch the same lines."""

    def edits(text):
        a, b = base.splitlines(True), text.splitlines(True)
        codes = difflib.SequenceMatcher(None, a, b, False).get_opcodes()
        out = []
        for tag, i1, i2, j1, j2 in codes:
            if tag == "replace" and i2 - i1 == j2 - j1:  # One edit per line.
                out += [(i1 + n, i1 + n + 1, [b[j1 + n]]) for n in range(i2 - i1)]
            elif tag != "equal":
                out.append((i1, i2, b[j1:j2]))
        return out

    left, right = edits(mine), edits(theirs)
    merged = []
    while left or right:
        if not right or left and left[0][:2] < right[0][:2]:
            side, other = left, right
        else:
            side, other = right, left
        first = side.pop(0)
        if other:
            nexts = other[0]
            if nexts == first:
                other.pop(0)
            elif nexts[0] < first[1] or nexts[0] == first[0] or nexts[1] == nexts[0] == first[1]:
                return None
        merged.append(first)
    lines = base.splitlines(True)
    for start, end, text in reversed(merged):
        lines[start:end] = text
    return "".join(lines)


def accepted(folder):
    """Digests of generated files whose manual edits the user chose to keep."""
    try:
        found = json.loads((mcu_store.root() / "accepted" / (mcu_store.key(folder) + ".json")).read_text("utf8"))
        return found if isinstance(found, dict) else {}
    except (OSError, ValueError):
        return {}


def accept(folder, digests):
    target = mcu_store.root() / "accepted" / (mcu_store.key(folder) + ".json")
    target.parent.mkdir(parents=True, exist_ok=True)
    mcu_store.write_atomic(target, json.dumps(digests).encode("utf8"))
