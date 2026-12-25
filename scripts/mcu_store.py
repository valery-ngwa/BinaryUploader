"""Protected writes for project files: locks, backups, rollback and recoverable drafts.

Everything kept here lives in %LOCALAPPDATA%\\BenchFlasher\\mcu, outside the project folder.
    locks    one lock per project folder. Windows releases it when the process ends, even after a crash.
    backups  one folder per write, with the previous files and a journal
    drafts   unsaved edits of each open configurator window
"""

import hashlib
import json
import os
import shutil
import tempfile
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

KEEP = 20  # finished backups per project folder
LOCK_AT = 1 << 20  # Locked byte, past the text so that other processes can still read the owner.


class Busy(ValueError):
    """Another window or process is writing to this project."""


class Stale(ValueError):
    """A file changed after it was read."""


class Interrupted(ValueError):
    """An earlier write to this folder did not finish."""


def root():
    base = os.environ.get("BENCH_FLASHER_STATE")
    if base:
        return Path(base)
    base = os.environ.get("LOCALAPPDATA") or os.environ.get("APPDATA") or str(Path.home())
    return Path(base) / "BenchFlasher" / "mcu"


def stamp():
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S.%fZ")


def canonical(path):
    """One spelling for a folder, whatever letter case, link or relative path was used to reach it."""
    return os.path.normcase(os.path.realpath(path))


def key(path):
    return hashlib.sha256(canonical(path).encode()).hexdigest()[:16]


def digest(data):
    return hashlib.sha256(data).hexdigest()


def file_digest(path):
    """Digest of a file, or "" when it does not exist."""
    try:
        return digest(Path(path).read_bytes())
    except FileNotFoundError:
        return ""


def encode(text):
    """The bytes Path.write_text would produce, so existing projects keep their line endings."""
    return text.replace("\n", os.linesep).encode("utf8")


def _byte_lock(fd, on):
    os.lseek(fd, LOCK_AT, os.SEEK_SET)
    if os.name == "nt":
        import msvcrt

        msvcrt.locking(fd, msvcrt.LK_NBLCK if on else msvcrt.LK_UNLCK, 1)
    else:
        import fcntl

        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB if on else fcntl.LOCK_UN)


class FileLock:
    def __init__(self, path):
        self.path = Path(path)
        self.fd = None

    def acquire(self):
        """Return False when another holder has the lock."""
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(self.path, os.O_RDWR | os.O_CREAT)
        try:
            _byte_lock(fd, True)
        except OSError:
            os.close(fd)
            return False
        os.ftruncate(fd, 0)
        os.lseek(fd, 0, os.SEEK_SET)
        os.write(fd, str(os.getpid()).encode())
        self.fd = fd
        return True

    def owner(self):
        try:
            return self.path.read_bytes()[:20].decode("ascii", "replace").strip()
        except OSError:
            return ""

    def release(self):
        if self.fd is None:
            return
        fd, self.fd = self.fd, None
        os.ftruncate(fd, 0)
        _byte_lock(fd, False)
        os.close(fd)


@contextmanager
def lock(folder):
    """Hold the write lock of a project folder. Reading never needs it."""
    held = FileLock(root() / "locks" / (key(folder) + ".lock"))
    if not held.acquire():
        owner = held.owner()
        raise Busy(
            f"Another Bench Flasher window{f' (process {owner})' if owner else ''} is writing to {folder}. "
            "Try again when it has finished."
        )
    try:
        yield
    finally:
        held.release()


def write_atomic(path, data):
    """Replace a file in one step. An interruption leaves either the old or the new content."""
    path = Path(path)
    handle, temp = tempfile.mkstemp(dir=path.parent, prefix=".bench-", suffix=".tmp")
    try:
        with os.fdopen(handle, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.replace(temp, path)
    except BaseException:
        Path(temp).unlink(missing_ok=True)
        raise


def _journals(folder):
    base = root() / "backups" / key(folder)
    return sorted(base.glob("*/journal.json")) if base.is_dir() else []


def _read(journal):
    try:
        data = json.loads(journal.read_text(encoding="utf8"))
        return data if isinstance(data, dict) and isinstance(data.get("files"), list) else {}
    except (OSError, ValueError):
        return {}


def _set_state(journal, data, state):
    data["state"] = state
    write_atomic(journal, json.dumps(data, indent=2).encode("utf8"))


def pending(folder):
    """The journal of an interrupted write to this folder, or None."""
    for journal in _journals(folder):
        if _read(journal).get("state") == "applying":
            return journal
    return None


def backups(folder):
    """Finished backups of a folder, newest first, as (journal, data)."""
    items = [(j, _read(j)) for j in reversed(_journals(folder))]
    return [(j, data) for j, data in items if data.get("state") == "done"]


def _prune(folder):
    for journal, _ in backups(folder)[KEEP:]:
        shutil.rmtree(journal.parent, ignore_errors=True)


def _undo(journal, data):
    """Put the previous files back. Return the names that someone else changed in the meantime."""
    folder = Path(data["folder"])
    kept = []
    for item in reversed(data["files"]):
        path = folder / item["name"]
        current = file_digest(path)
        if current == item["old"]:
            continue
        if current != item["new"]:
            kept.append(item["name"])
        elif item["old"]:
            saved = (journal.parent / "old" / item["name"]).read_bytes()
            if digest(saved) != item["old"]:
                raise OSError(f"The backup of {item['name']} is damaged. No file was replaced by it.")
            write_atomic(path, saved)
        else:
            path.unlink()
    for name in reversed(data["created"]):
        try:
            (folder / name).rmdir()
        except OSError:
            pass  # Not empty, or already gone.
    _set_state(journal, data, "rolled back")
    return kept


def roll_back(journal):
    """Undo an interrupted or finished write. Later edits by other programs are kept and returned."""
    data = _read(Path(journal))
    if not data:
        raise ValueError("The backup record cannot be read.")
    with lock(data["folder"]):
        return _undo(Path(journal), data)


def apply(folder, writes, expected):
    """Write several files as one operation and return the journal of its backup.

    writes maps relative names to bytes. expected maps relative names to the digest seen when the write
    was planned, or "" for a missing file. Every expected file is checked, also those not written.
    """
    folder = Path(folder)
    with lock(folder):
        if pending(folder):
            raise Interrupted(f"An earlier write to {folder} was interrupted. Restore it first.")
        changed = [name for name, value in expected.items() if file_digest(folder / name) != value]
        if changed:
            raise Stale(
                "Changed on disk since the preview: " + ", ".join(changed) + ". Nothing was written."
            )
        work = root() / "backups" / key(folder) / f"{stamp()}-{uuid.uuid4().hex[:6]}"
        files, created = [], []
        for name, data in writes.items():
            path = folder / name
            old = path.read_bytes() if path.exists() else None
            if old is not None:
                saved = work / "old" / name
                saved.parent.mkdir(parents=True, exist_ok=True)
                saved.write_bytes(old)
                if saved.read_bytes() != old:
                    raise OSError(f"Could not verify the backup of {name}. Nothing was written.")
            files.append(dict(name=name, old=digest(old) if old is not None else "", new=digest(data)))
            parent = path.parent
            while not parent.exists():
                relative = os.path.relpath(parent, folder)
                if relative not in created:
                    created.append(relative)
                parent = parent.parent
                if folder not in (parent, *parent.parents):
                    break
        created.sort(key=lambda name: (name != ".", name.count(os.sep)))
        journal = work / "journal.json"
        record = dict(folder=str(folder), time=stamp(), files=files, created=created)
        work.mkdir(parents=True, exist_ok=True)
        _set_state(journal, record, "applying")
        try:
            for item in files:
                path = folder / item["name"]
                path.parent.mkdir(parents=True, exist_ok=True)
                write_atomic(path, writes[item["name"]])
            for item in files:
                if file_digest(folder / item["name"]) != item["new"]:
                    raise OSError(f"{item['name']} does not match what was written.")
        except Exception:
            _undo(journal, record)
            raise
        _set_state(journal, record, "done")
        _prune(folder)
        return journal


def save(path, text, expected=None):
    """Save one project file and return its digest.

    expected is the digest from when the file was read. None accepts whatever is there, for a name the
    user just confirmed. The previous content always goes to the backups.
    """
    path = Path(path)
    data = encode(text)
    current = file_digest(path)
    if expected is not None and current != expected:
        raise Stale(f"{path} changed on disk after it was opened.")
    if current != digest(data):
        apply(path.parent, {path.name: data}, {path.name: current})
    return digest(data)


class Draft:
    """Unsaved edits of one window. The lock shows other windows that this one is still alive."""

    def __init__(self):
        self.path = root() / "drafts" / (uuid.uuid4().hex + ".json")
        self.held = FileLock(self.path.with_suffix(".lock"))
        self.held.acquire()

    def write(self, data, source, baseline):
        record = dict(time=stamp(), source=str(source or ""), baseline=baseline or "", data=data)
        write_atomic(self.path, json.dumps(record).encode("utf8"))

    def clear(self):
        self.path.unlink(missing_ok=True)

    def close(self):
        self.clear()
        self.held.release()
        self.held.path.unlink(missing_ok=True)


def abandoned():
    """Drafts whose window is gone, newest first, as (path, record)."""
    found = []
    folder = root() / "drafts"
    for path in folder.glob("*.json") if folder.is_dir() else ():
        held = FileLock(path.with_suffix(".lock"))
        if not held.acquire():
            continue
        held.release()
        try:
            record = json.loads(path.read_text(encoding="utf8"))
        except (OSError, ValueError):
            continue
        if isinstance(record, dict) and isinstance(record.get("data"), dict):
            found.append((path, record))
    return sorted(found, key=lambda item: str(item[1].get("time")), reverse=True)


def discard(path):
    Path(path).unlink(missing_ok=True)
    Path(path).with_suffix(".lock").unlink(missing_ok=True)
