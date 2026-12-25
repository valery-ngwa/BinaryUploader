"""Saved revisions and named snapshots of a configuration, and comparison by object ID.

History belongs to this computer. It holds configurations only, never source files.
"""

import json
from dataclasses import dataclass

import mcu_project
import mcu_store

KEEP = 50  # Revisions without a name that are kept for each project.
SAVED, SNAPSHOT, BEFORE = "Saved", "Snapshot", "Before a change"
SKIPPED = ("created", "modified")


@dataclass
class Entry:
    path: object
    time: str
    kind: str
    label: str
    notes: str
    digest: str
    parent: str
    data: dict = None
    problem: str = ""

    @property
    def when(self):
        t = self.time
        return f"{t[:4]}-{t[4:6]}-{t[6:8]} {t[9:11]}:{t[11:13]}:{t[13:15]} UTC"


def folder(project_id):
    return mcu_store.root() / "history" / project_id


def fingerprint(d):
    return mcu_store.digest(json.dumps({k: v for k, v in d.items() if k not in SKIPPED}, sort_keys=True).encode())


def record(d, kind=SAVED, label="", notes=""):
    """Keep a revision. An unchanged save adds nothing. Returns the entry."""
    where = folder(d["project_id"])
    last = next(iter(entries(d["project_id"])), None)
    mark = fingerprint(d)
    if last and last.digest == mark and not last.problem and kind != SNAPSHOT:
        return last
    where.mkdir(parents=True, exist_ok=True)
    stamp = mcu_store.stamp()
    item = dict(format=1, time=stamp, kind=kind, label=label, notes=notes, digest=mark, parent=last.digest if last else "", data=d)
    path = where / (stamp.replace(":", "") + ".json")
    mcu_store.write_atomic(path, json.dumps(item).encode("utf8"))
    for old in expired(d["project_id"]):
        old.path.unlink(missing_ok=True)
    return load(path)


def load(path):
    try:
        item = json.loads(path.read_text(encoding="utf8"))
        entry = Entry(path, *(str(item[k]) for k in ("time", "kind", "label", "notes", "digest", "parent")))
        data = item["data"]
    except (OSError, ValueError, KeyError, TypeError) as exc:
        return Entry(path, path.stem, "Damaged", "", "", "", "", problem=f"This entry cannot be read: {type(exc).__name__}")
    if item.get("format") != 1 or data.get("schema", 0) > mcu_project.SCHEMA:
        entry.problem = "Written by a newer version of Bench Flasher."
    elif fingerprint(data) != entry.digest:
        entry.problem = "The content does not match its checksum."
    else:
        import mcu_model

        try:
            mcu_model.decode(json.dumps(data))
            entry.data = data
        except ValueError as exc:
            entry.problem = str(exc)
    return entry


def entries(project_id):
    """All entries, newest first. Damaged ones are listed with their problem."""
    try:
        files = sorted(folder(project_id).glob("*.json"), reverse=True)
    except OSError:
        return []
    return [load(p) for p in files]


def expired(project_id, keep=KEEP):
    """Entries that a cleanup removes: old saves without a name. Snapshots and damaged entries stay."""
    plain = [e for e in entries(project_id) if e.kind == SAVED and not e.label and not e.problem]
    return plain[keep:]


def size(project_id):
    return sum(p.stat().st_size for p in folder(project_id).glob("*.json"))


# Comparison

GROUPS = dict(signal="Wiring", bus="Buses", component="Parts", variable="Behaviour", rule="Behaviour", link="Protocols", message="Protocols")


def name(kind, key, c):
    if kind == "component":
        return c["profile"]["name"] if "profile" in c else c["type"]
    return c.get("label") or c.get("name") or str(key)


def _short(v):
    text = v if isinstance(v, str) else json.dumps(v)
    return text if len(text) < 90 else text[:87] + "..."


def differences(old, new):
    """Rows (group, name, setting, old, new). A rename or a move is a change, not a removal."""
    out = []
    a = {c["id"]: (k, key, c) for k, key, c in mcu_project.objects(old)}
    b = {c["id"]: (k, key, c) for k, key, c in mcu_project.objects(new)}
    for ident in [*a, *(i for i in b if i not in a)]:
        kind, key, c = (b.get(ident) or a[ident])
        group = GROUPS[kind]
        if ident not in b:
            out.append((group, name(*a[ident]), "Removed", str(key), ""))
        elif ident not in a:
            out.append((group, name(*b[ident]), "Added", "", str(key)))
        else:
            _, before, x = a[ident]
            if kind in ("signal", "bus") and before != key:
                out.append((group, name(kind, key, c), "Pin" if kind == "signal" else "Bus", before, key))
            for field in [*x, *(f for f in c if f not in x)]:
                if x.get(field) != c.get(field) and field not in ("id", "legacy_id", "messages", "registers"):
                    title = {"label": "Name", "name": "Name", "pins": "Pins"}.get(field, field)
                    out.append((group, name(kind, key, c), title, _short(x.get(field, "")), _short(c.get(field, ""))))
    for order in ("rules", "variables", "components"):
        x, y = ([c["id"] for c in d.get(order, []) if c["id"] in a and c["id"] in b] for d in (old, new))
        if x != y:
            out.append(("Behaviour", order.title(), "Order", "", "changed"))
    skipped = {"pins", "buses", "components", "variables", "rules", "links", "schema", *SKIPPED}
    for field in [*old, *(f for f in new if f not in old)]:
        if field not in skipped and old.get(field) != new.get(field):
            group = "Board" if field in ("board", "model", "revision", "family", "framework", "clock", "adc_bits") else "Settings"
            x, y = old.get(field, ""), new.get(field, "")
            if isinstance(x, dict) and isinstance(y, dict):
                out += [(group, field, k, _short(x.get(k, "")), _short(y.get(k, ""))) for k in {**x, **y} if x.get(k) != y.get(k)]
            else:
                out.append((group, field, "", _short(x), _short(y)))
    return sorted(out, key=lambda r: ("Board", "Wiring", "Buses", "Parts", "Behaviour", "Protocols", "Settings").index(r[0]))


def wiring(old, new):
    """Rows (signal, old pin, old contact, new pin, new contact) for everything that is wired differently."""
    import mcu_board
    from mcu_model import roles

    def places(d):
        b, out = mcu_board.of(d), {}
        for p, c in d["pins"].items():
            out[c["id"], ""] = (c["label"] or p, p, b.position(p))
        for bus, c in d["buses"].items():
            wired = [*zip(roles(bus), c["pins"]), *((f"CS{n}", p) for n, p in enumerate(c.get("cs", [])))]
            wired += [(k, c[k]) for k in ("RTS", "CTS") if c.get(k)]
            for role, p in wired:
                out[c["id"], role] = (f"{bus} {role}", p, b.position(p))
        return out

    a, b = places(old), places(new)
    rows = []
    for key in [*a, *(k for k in b if k not in a)]:
        x, y = a.get(key, ("", "", "")), b.get(key, ("", "", ""))
        if x[1:] != y[1:] or old["board"] != new["board"]:
            rows.append((y[0] or x[0], x[1], x[2], y[1], y[2]))
    return rows
