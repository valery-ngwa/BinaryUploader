"""Firmware releases, batches and device records. Everything stays on this computer. Nothing is published.

releases/<project>/<release>/   release.json and the files. A release is never changed after it was made.
deployments/<project>/devices.jsonl   one line for each finished device, only appended
deployments/<project>/batches/        one file for each batch, so an interrupted batch can go on
"""

import json
import os
import re
import shutil
import struct
import uuid
from collections import Counter
from pathlib import Path

import bench_partitions as partitions
import mcu_catalog
import mcu_debug
import mcu_editor
import mcu_logic
import mcu_model as model
import mcu_project
import mcu_store
from mcu_devices import BOARDS

FORMAT = 1
ID = re.compile(r"(rel|bat)_[0-9a-f]{16}")
VERSION = re.compile(r"\d{1,5}(\.\d{1,5}){1,3}(-[A-Za-z0-9.]{1,20})?")
APP, BOOT, TABLE, SELECT, SYMBOLS, HEX, UF2 = "Application", "Bootloader", "Partition table", "Boot selector", "Symbols", "Flash file", "UF2 file"
CHIPS = {"esp32": 0, "esp32s2": 2, "esp32c3": 5, "esp32s3": 9, "esp32c6": 13}
WAITING, RUNNING, WRITTEN, STARTED, FAILED, CANCELLED = "Waiting", "Running", "Verified transfer", "Started", "Failed", "Cancelled"
DONE = (WRITTEN, STARTED)
SECRET = re.compile(rb"-----BEGIN [A-Z ]*PRIVATE KEY-----")


def _home(kind, project_id):
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,80}", project_id):
        raise ValueError("The project has no valid ID.")
    return mcu_store.root() / kind / project_id


def chip_of(board):
    b = BOARDS[board]
    return (b.chip or "esp32") if b.family == "ESP" else ""


def chip_key(text):
    """esp32s3 from "ESP32-S3 (QFN56)" as the flashing tool prints it."""
    found = re.search(r"ESP32(?:-?(S2|S3|C2|C3|C5|C6|H2|P4))?", text.upper())
    return "esp32" + (found[1] or "").lower() if found else ""


# Making a release


def artifacts(d, folder, elf, core=()):
    """[(role, path, address or None, how it reaches the board)] of a build. core lists PlatformIO folders."""
    out, build = [], Path(elf).parent
    family = BOARDS[d["board"]].family
    if family == "ESP":
        chip = chip_of(d["board"])
        table = build / "partitions.bin"
        if not table.is_file() or not (build / "bootloader.bin").is_file():
            raise ValueError("The build has no bootloader or partition table. Build it again with Bench Flasher.")
        found = partitions.parse_partition_table(table.read_bytes())
        app = next((p for p in found if p.is_app), None)
        if app is None:
            raise ValueError("The partition table has no place for an application.")
        out.append((BOOT, build / "bootloader.bin", 0x1000 if chip in ("esp32", "esp32s2") else 0, "Cable"))
        out.append((TABLE, table, 0x8000, "Cable"))
        select = partitions.find_partition(found, type_=1, subtype=0)
        if select:
            boot = build / "ota_data_initial.bin"
            if not boot.is_file():
                boot = next((p for c in core if (p := Path(c) / "packages/framework-arduinoespressif32/tools/partitions/boot_app0.bin").is_file()), None)
            if boot is None:
                raise ValueError("The file that selects the first application slot was not found. Build the project once with PlatformIO.")
            out.append((SELECT, boot, select.offset, "Cable"))
        out.append((APP, build / "firmware.bin", app.offset, "Cable or OTA"))
    elif family == "Pico":
        out.append((UF2, build / "bench.uf2", None, "Copy to the drive of the board in BOOTSEL mode"))
    elif (build / "firmware.hex").is_file():
        out.append((HEX, build / "firmware.hex", None, "Other targets, or Build and upload"))
    elif (build / "firmware.bin").is_file():
        address = 0x08000000 if family in ("STM32", "Nucleo") else None
        out.append((APP, build / "firmware.bin", address, "Other targets, or Build and upload"))
    out.append((SYMBOLS, Path(elf), None, "Not for a board. It is used to debug and to decode crashes"))
    missing = [str(p.name) for _, p, *_ in out if not p.is_file()]
    if missing:
        raise ValueError(f"The build is not complete. Missing: {', '.join(missing)}")
    return out


def settings(d):
    """Text that decides whether stored values of one version can be read by another."""
    kept = [(v["id"], v["type"], *mcu_logic.bounds(v)) for v in mcu_logic.variables(d) if v.get("keep")]
    return mcu_store.digest(json.dumps(kept).encode()) if kept else ""


def source_digest(folder):
    lines = [f"{n} {mcu_store.file_digest(Path(folder) / n)}" for n in mcu_editor.sources(folder) if not n.startswith(("docs/", "debug/"))]
    return mcu_store.digest("\n".join(lines).encode())


def seal(r):
    return mcu_store.digest(json.dumps({k: v for k, v in r.items() if k != "seal"}, sort_keys=True).encode())


def create(d, folder, elf, version, notes="", floor="", signing="", core=()):
    """Copy a verified build into a new release. Refuses a build that does not match the configuration."""
    import mcu_history

    version, floor = version.strip(), floor.strip()
    if not VERSION.fullmatch(version) or floor and not VERSION.fullmatch(floor):
        raise ValueError("Use a version such as 1.4.0 or 1.4.0-rc1.")
    if floor and partitions.compare_versions(version, floor) < 0:
        raise ValueError("The oldest allowed version cannot be newer than this release.")
    if SECRET.search((notes + signing).encode()):
        raise ValueError("The text contains a private key. Only write the name of the key.")
    reasons = mcu_debug.mismatches(d, folder, elf)
    if reasons:
        raise ValueError("\n".join(reasons))
    found, damaged = releases(d["project_id"])
    if any(r["version"] == version for r in found):
        raise ValueError(f"Version {version} already exists. A release is never replaced, so use a new version.")
    if any(level == "Error" for level, *_ in model.validate(d)):
        raise ValueError("The configuration has errors. Correct them first.")
    b, files = BOARDS[d["board"]], []
    home = _home("releases", d["project_id"])
    ident = "rel_" + uuid.uuid4().hex[:16]
    home.mkdir(parents=True, exist_ok=True)
    temp = home / f".{ident}"
    temp.mkdir()
    try:
        for role, path, address, route in artifacts(d, folder, elf, core):
            data = Path(path).read_bytes()
            if SECRET.search(data):
                raise ValueError(f"{Path(path).name} contains a private key. It is not stored.")
            (temp / Path(path).name).write_bytes(data)
            files.append(dict(role=role, file=Path(path).name, address=address, size=len(data), sha256=mcu_store.digest(data), route=route))
        r = dict(
            format=FORMAT, id=ident, project_id=d["project_id"], name=d["name"], version=version, created=mcu_store.stamp(),
            profile="Development" if d["diagnostic"] else "Production", notes=notes, floor=floor, signing=signing,
            token=mcu_project.token(d), configuration=mcu_history.fingerprint(d), sources=source_digest(folder),
            board=d["board"], chip=chip_of(d["board"]), framework=d["framework"], platform=b.platform,
            libraries=[t for t, *_ in mcu_catalog.requirements(d, b)], settings=settings(d), files=files, data=d,
        )
        r["seal"] = seal(r)
        (temp / "release.json").write_text(json.dumps(r, indent=1), encoding="utf8")
        for path in temp.iterdir():
            os.chmod(path, 0o444)
        temp.rename(home / ident)
    except BaseException:
        for path in temp.glob("*"):
            os.chmod(path, 0o666)
        shutil.rmtree(temp, ignore_errors=True)
        raise
    return load(home / ident)


def load(folder):
    folder = Path(folder)
    try:
        r = json.loads((folder / "release.json").read_text(encoding="utf8"))
        if r["format"] != FORMAT or not ID.fullmatch(r["id"]) or r["id"] != folder.name:
            raise ValueError
        good = r["seal"] == seal(r)
        assert r["board"] in BOARDS and all(f["file"] == Path(f["file"]).name for f in r["files"])
    except (OSError, ValueError, KeyError, TypeError, AssertionError):
        raise ValueError(f"The release in {folder.name} cannot be read.") from None
    if not good:
        raise ValueError(f"Release {r['version']} was changed after it was made. It is not used.")
    r["folder"] = folder
    return r


def releases(project_id):
    """(releases, newest first; problems)."""
    out, bad = [], []
    home = _home("releases", project_id)
    for path in sorted(home.glob("rel_*")) if home.is_dir() else []:
        try:
            out.append(load(path))
        except ValueError as exc:
            bad.append(str(exc))
    return sorted(out, key=lambda r: r["created"], reverse=True), bad


def verify(r):
    """Files that are missing or differ from their recorded checksum."""
    return [f["file"] for f in r["files"] if mcu_store.file_digest(r["folder"] / f["file"]) != f["sha256"]]


def pick(r, role):
    return next((f for f in r["files"] if f["role"] == role), None)


def parts(r):
    """(address, path) for the flashing tool, after a check of every file."""
    wrong = verify(r)
    if wrong:
        raise ValueError(f"{', '.join(wrong)} of release {r['version']} changed or is missing.")
    return [(f["address"], r["folder"] / f["file"]) for f in r["files"] if r["chip"] and f["address"] is not None]


# Compatibility


def table(r):
    f = pick(r, TABLE)
    return partitions.parse_partition_table((r["folder"] / f["file"]).read_bytes()) if f else []


def misfits(r, info):
    """Reasons why a detected device cannot take this release."""
    if not r["chip"]:
        return ["This board is not programmed here. Use Other targets or Build and upload, then enter the result."]
    out = []
    chip = chip_key(info.get("chip") or "")
    if not chip:
        out.append("The chip was not identified.")
    elif chip != r["chip"]:
        out.append(f"The release is for {r['chip']}, but the device is {chip}.")
    need = max((p.end for p in table(r)), default=0)
    if info.get("flash_size") and info["flash_size"] < need:
        out.append(f"The device has {info['flash_size'] >> 20} MB of flash. The partition table needs {need / (1 << 20):g} MB.")
    if not info.get("mac"):
        out.append("The device did not report its address, so it cannot be recorded.")
    return out


def ota_problems(r, current=None, image=None):
    """Reasons against an update over the network. current is the release on the device, image another file to check."""
    f = pick(r, APP)
    if not r["chip"] or not f:
        return ["This board has no OTA update in Bench Flasher."]
    found = table(r)
    slots = [p for p in found if p.is_app and 0x10 <= p.subtype < 0x20]
    out = []
    if len(slots) < 2 or not partitions.find_partition(found, type_=1, subtype=0):
        out.append("The partition table has no two OTA slots.")
    if not r["data"]["system"].get("ota"):
        out.append("The configuration does not have OTA slots switched on.")
    data = Path(image).read_bytes() if image else (r["folder"] / f["file"]).read_bytes()
    if len(data) < 24 or data[0] != 0xE9:
        out.append("The file is not an application image for an ESP32.")
    elif struct.unpack_from("<H", data, 12)[0] != CHIPS.get(r["chip"], -1):
        out.append("The image is for another chip.")
    if slots and len(data) > min(p.size for p in slots):
        out.append(f"The image has {len(data)} bytes, but a slot has {min(p.size for p in slots)}.")
    if current is None:
        out.append("The firmware on the device is not known, so its partition table is not known either.")
    else:
        if current["board"] != r["board"]:
            out.append("The device runs a release for another board.")
        for role in (TABLE, BOOT):
            a, b = pick(current, role), pick(r, role)
            if a and b and a["sha256"] != b["sha256"]:
                out.append(f"The {role.lower()} differs from the one on the device. An OTA update cannot change it.")
        out += version_problems(r, current)
    return out


def version_problems(new, current):
    """The version rule of the installed release, and stored values."""
    out = []
    if current["floor"] and partitions.compare_versions(new["version"], current["floor"]) < 0:
        out.append(f"Version {current['version']} does not allow versions before {current['floor']}.")
    if current["settings"] and current["settings"] != new["settings"]:
        out.append("The two versions store their values differently.")
    return out


def rollback(current, found):
    """(release or None, reasons): the newest earlier release that can replace the current one."""
    older = [r for r in found if partitions.compare_versions(r["version"], current["version"]) < 0]
    older.sort(key=lambda r: partitions.version_key(r["version"]), reverse=True)
    reasons = []
    for r in older:
        why = version_problems(r, current)
        if r["board"] != current["board"] or r["framework"] != current["framework"]:
            why.append("It is for another board or framework.")
        a, b = pick(r, BOOT), pick(current, BOOT)
        if a and b and a["sha256"] != b["sha256"]:
            why.append("It has another bootloader.")
        a, b = pick(r, TABLE), pick(current, TABLE)
        if a and b and a["sha256"] != b["sha256"]:
            why.append("It has another partition table.")
        if not why:
            why = [f"{n} changed or is missing." for n in verify(r)]
        if not why:
            return r, []
        reasons.append(f"{r['version']}: {' '.join(why)}")
    return None, reasons or ["There is no earlier release."]


# Device records


def _records(project_id):
    return _home("deployments", project_id) / "devices.jsonl"


def records(project_id):
    """Finished deployments, oldest first. A line that was cut off by a crash is skipped."""
    try:
        lines = _records(project_id).read_text(encoding="utf8").splitlines()
    except FileNotFoundError:
        return []
    out = []
    for line in lines:
        try:
            r = json.loads(line)
            if isinstance(r, dict) and isinstance(r["device"], str) and isinstance(r["release"], str) and isinstance(r["batch"], str):
                out.append(r)
        except (ValueError, KeyError):
            continue
    return out


def record(r, device, result, message="", batch="", port="", route="Cable", attempts=1):
    """Append one result. A batch never records the same device twice. Returns False for a repeat."""
    device = device.strip().lower()
    if not device or len(device) > 80 or not device.isprintable():
        raise ValueError("Enter the serial number or address of the device.")
    old = records(r["project_id"])
    if batch and any(x["batch"] == batch and x["device"] == device and x["result"] in DONE for x in old):
        return False
    before = next((x["version"] for x in reversed(old) if x["device"] == device and x["result"] in DONE), "")
    row = dict(
        time=mcu_store.stamp(), device=device, release=r["id"], version=r["version"], result=result, message=message, batch=batch,
        port=port, route=route, attempts=attempts, before=before,
    )
    path = _records(r["project_id"])
    path.parent.mkdir(parents=True, exist_ok=True)
    broken = path.exists() and path.stat().st_size and not path.read_bytes().endswith(b"\n")
    with path.open("a", encoding="utf8", newline="\n") as f:
        f.write("\n" * bool(broken) + json.dumps(row) + "\n")
        f.flush()
        os.fsync(f.fileno())
    return True


def installed(project_id):
    """{device: last good record}."""
    return {x["device"]: x for x in records(project_id) if x["result"] in DONE}


# Batches


def new_batch(r, ports, pilot=True, stop_after=1):
    if not ports or len(set(ports)) != len(ports):
        raise ValueError("Choose each port once.")
    if not 0 <= stop_after <= 1000:
        raise ValueError("Stop after 0 to 1000 failures. 0 never stops.")
    if not r["chip"]:
        raise ValueError(misfits(r, {})[0])
    batch = dict(
        format=FORMAT, id="bat_" + uuid.uuid4().hex[:16], project_id=r["project_id"], release=r["id"], version=r["version"], created=mcu_store.stamp(),
        pilot=bool(pilot), approved=not pilot, stop_after=stop_after,
        devices=[dict(port=p, mac="", state=WAITING, message="", attempts=0) for p in ports],
    )
    save_batch(batch)
    return batch


def save_batch(batch):
    folder = _home("deployments", batch["project_id"]) / "batches"
    folder.mkdir(parents=True, exist_ok=True)
    mcu_store.write_atomic(folder / (batch["id"] + ".json"), json.dumps(batch, indent=1).encode("utf8"))


def batches(project_id):
    out = []
    for path in (_home("deployments", project_id) / "batches").glob("bat_*.json"):
        try:
            batch = json.loads(path.read_text(encoding="utf8"))
            if batch["format"] == FORMAT and batch["id"] == path.stem and isinstance(batch["devices"], list):
                for x in batch["devices"]:
                    if x["state"] == RUNNING:  # The program ended during this device.
                        x.update(state=FAILED, message="Interrupted. The content of its flash is unknown.")
                out.append(batch)
        except (OSError, ValueError, KeyError, TypeError):
            continue
    return sorted(out, key=lambda b: b["created"], reverse=True)


def open_devices(batch):
    return [x for x in batch["devices"] if x["state"] not in DONE]


def summary(batch):
    counts = Counter(x["state"] for x in batch["devices"])
    return ", ".join(f"{n} {k.lower()}" for k, n in counts.items())


def run(batch, r, ops, cancelled=lambda: False, changed=lambda device: None):
    """Program the open devices one after the other. Returns why it ended.

    ops: identify(port) -> info, write(port, info) -> (ok, message), started(port) -> True, False or None when unknown.
    """
    parts(r)  # Refuse changed files before the first device.
    failures = 0

    def put(x, state, message=""):
        x.update(state=state, message=message)
        save_batch(batch)
        changed(x)

    for x in open_devices(batch):
        if cancelled():
            return "Cancelled. The other devices were not touched."
        if not batch["approved"] and x is not batch["devices"][0]:
            return "The pilot device is finished. Check it, then continue with the others."
        x["attempts"] += 1
        put(x, RUNNING, "Reading the device")
        touched = False
        try:
            info = ops.identify(x["port"])
            x["mac"] = (info.get("mac") or "").lower()
            why = misfits(r, info)
            twin = next((o for o in batch["devices"] if o is not x and o["mac"] == x["mac"] and o["state"] in DONE), None) if x["mac"] else None
            if twin:
                why = [f"This device was already programmed in this batch on {twin['port']}."]
            if why:
                raise ValueError(" ".join(why))
            if cancelled():
                put(x, CANCELLED, "Cancelled before writing.")
                return "Cancelled. The other devices were not touched."
            touched = True
            put(x, RUNNING, "Writing")
            ok, message = ops.write(x["port"], info)
            if not ok:
                raise ValueError(message)
            put(x, RUNNING, "Checking the start")
            state = ops.started(x["port"])
            if state is False:
                raise ValueError("The files were written and verified, but this build did not answer after the restart.")
            text = "The running build answered with its number." if state else "Written and verified. This build has no diagnostics, so its start was not checked."
            put(x, STARTED if state else WRITTEN, text)
            record(r, x["mac"], x["state"], text, batch["id"], x["port"], attempts=x["attempts"])
        except (OSError, ValueError, RuntimeError) as exc:
            if cancelled():
                put(x, CANCELLED, "Cancelled during writing. Program it again before use." if touched else "Cancelled before writing.")
                return "Cancelled. Continue the batch to program the open devices."
            put(x, FAILED, str(exc))
            if touched:
                record(r, x["mac"], FAILED, str(exc), batch["id"], x["port"], attempts=x["attempts"])
            failures += 1
            if not batch["approved"]:
                return "The pilot device failed, so no other device was touched."
            if batch["stop_after"] and failures >= batch["stop_after"]:
                return f"Stopped after {failures} failure{'s' * (failures != 1)}. Continue the batch to try the open devices again."
    return "All devices are finished." if not open_devices(batch) else "The batch ended with open devices."


def approve(batch):
    if batch["devices"][0]["state"] not in DONE:
        raise ValueError("The pilot device is not finished.")
    batch["approved"] = True
    save_batch(batch)


# The real device


class Device:
    """Uses the flashing tool and serial port of Bench Flasher. Runs on a worker thread."""

    def __init__(self, core, job, runner, r, baud, emit):
        self.core, self.job, self.runner, self.r, self.baud, self.emit = core, job, runner, r, baud, emit

    def identify(self, port):
        lines = []

        def on_line(line):
            lines.append(line)
            self.emit(f"[{port}] {line}")

        code = self.core.stream_process(self.core.detect_command(self.runner, port, "auto"), on_line, on_start=self.job.started)
        if code:
            raise RuntimeError(self.core.explain_tool_error("Detect", "".join(lines), code))
        return self.core.parse_device_info("".join(lines))

    def write(self, port, info):
        from bench_batch import flash_one

        ok, message, again = flash_one(self.core, self.job, self.runner, port, self.r["chip"], parts(self.r), self.baud, False, True, self.emit)
        if ok and again.get("mac") and again["mac"].lower() != info["mac"].lower():
            return False, "Another device was connected during writing."
        return ok, message

    def started(self, port, seconds=12):
        if not self.r["data"]["diagnostic"]:
            return None
        import time

        end, text = time.monotonic() + seconds, b""
        while time.monotonic() < end and not self.job.cancelled:
            try:
                with self.core.open_serial(port, 115200) as s:
                    while time.monotonic() < end and not self.job.cancelled:
                        s.write(b"BF1 HELLO\n")
                        text = (text + s.read(512))[-4096:]
                        if f"BF1 READY {self.r['token']}".encode() in text:
                            return True
            except (OSError, RuntimeError):  # A USB port disappears during the restart.
                time.sleep(0.5)
        return False
