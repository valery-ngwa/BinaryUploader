"""Opening source files in an external editor, finding code of an object, and noticing outside changes.

The editor is chosen by the user or found in its normal install folders. A project can never name a
program to start. Paths are passed as separate arguments, never through a shell.
"""

import os
import re
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

import mcu_logic
import mcu_project
import mcu_store

SOURCES = {".c", ".cc", ".cpp", ".cxx", ".h", ".hh", ".hpp", ".ino", ".s"}
OTHERS = {"platformio.ini", "cmakelists.txt", "sdkconfig", "sdkconfig.defaults", "config.json"}
SKIPPED = {".pio", ".git", ".vscode", "build", "node_modules", "managed_components", "docs", "libdeps"}
LIMIT = 2000
# Editors that understand "-g file:line:column" and "--diff a b".
FAMILY = ("code", "code - insiders", "vscodium", "cursor", "windsurf")
INSTALLS = (
    ("Visual Studio Code", "Microsoft VS Code", "Code.exe"),
    ("Visual Studio Code Insiders", "Microsoft VS Code Insiders", "Code - Insiders.exe"),
    ("VSCodium", "VSCodium", "VSCodium.exe"),
)


def find():
    """Installed editors as (name, path)."""
    bases = []
    if os.environ.get("LOCALAPPDATA"):
        bases.append(Path(os.environ["LOCALAPPDATA"]) / "Programs")
    bases += [Path(os.environ[k]) for k in ("ProgramFiles", "ProgramFiles(x86)") if os.environ.get(k)]
    out = [(name, base / folder / exe) for name, folder, exe in INSTALLS for base in bases]
    script = shutil.which("code")
    if script:
        # The command on PATH is a script next to the program. The program itself needs no command shell.
        out += [("Visual Studio Code", p) for p in (Path(script).parent.parent / "Code.exe", Path(script)) if p.suffix.lower() not in (".cmd", ".bat")]
    seen, found = set(), []
    for name, path in out:
        if path.is_file() and mcu_store.canonical(path) not in seen:
            seen.add(mcu_store.canonical(path))
            found.append((name, str(path)))
    return found


def check(program):
    path = Path(program)
    if not path.is_absolute() or not path.is_file():
        raise ValueError(f"The editor {program} was not found. Choose it again in the editor settings.")
    if os.name == "nt" and path.suffix.lower() != ".exe":
        raise ValueError("Choose the program itself, a file that ends in .exe.")
    return str(path)


def navigates(program):
    return Path(program).stem.lower() in FAMILY


def command(program, folder=None, file=None, line=0, column=0, new=False, diff=None):
    """The argument list for one request."""
    out = [check(program)]
    if not navigates(program):
        return out + [str(x) for x in (diff or [file or folder])]
    if new:
        out.append("--new-window")
    if diff:
        return out + ["--diff", *map(str, diff)]
    if folder:
        out.append(str(folder))
    if file:
        place = f"{file}:{line}" + (f":{column}" if column else "") if line else str(file)
        out += ["--goto", place]
    return out


def launch(args):
    env = {k: v for k, v in os.environ.items() if k != "ELECTRON_RUN_AS_NODE"}
    subprocess.Popen(args, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, close_fds=True)


def reveal(path):
    """Show a file or folder in the file manager."""
    path = Path(path)
    if not path.exists():
        raise ValueError(f"{path} no longer exists.")
    if os.name != "nt":
        return subprocess.Popen(["xdg-open", str(path if path.is_dir() else path.parent)])
    os.startfile(path if path.is_dir() else path.parent)


def inside(folder, path):
    """The real path when it exists inside the folder, else None."""
    try:
        real, base = Path(os.path.realpath(path)), Path(os.path.realpath(folder))
        return real if real.is_file() and real.is_relative_to(base) else None
    except (OSError, ValueError):
        return None


def sources(folder):
    """Source and project files below a folder, without build output. Links are not followed."""
    folder, out = Path(folder), []
    for base, dirs, names in os.walk(folder):
        dirs[:] = sorted(x for x in dirs if x.lower() not in SKIPPED and not os.path.islink(os.path.join(base, x)) and not _junction(os.path.join(base, x)))
        for name in sorted(names):
            if Path(name).suffix.lower() in SOURCES or name.lower() in OTHERS:
                out.append(Path(base, name).relative_to(folder).as_posix())
                if len(out) >= LIMIT:
                    return out
    return out


def _junction(path):
    return os.path.normcase(os.path.realpath(path)) != os.path.normcase(os.path.join(os.path.realpath(os.path.dirname(path)), os.path.basename(path)))


# Code of an object


@dataclass
class Place:
    kind: str  # Definition, Your code, Setup or Use
    path: str
    line: int
    text: str


ORDER = ("Your code", "Definition", "Setup", "Use")


def words(d, ident):
    """Names under which an object can appear in source code."""
    kind, key = mcu_project.ids(d)[ident]
    tail = ident[4:12]
    if kind == "signal":
        label = d["pins"][key]["label"]
        return [f"BENCH_SIG_{tail}", f"0x{tail}", *([f"BF_{label}", label] if label else [f"BF_PIN_{key}", key])]
    if kind == "bus":
        return {"I2C": ["Wire", "i2c_new_master_bus", "i2c_init"], "SPI": ["SPI", "spi_init"]}.get(key.rstrip("1"), [key])
    if kind == "component":
        return [f"bf_part_{key}", f"bf_show_{key}", f"bf_sense_{key}"]
    if kind == "variable":
        return [f"BENCH_VAR_{tail}", f"0x{tail}", d["variables"][key]["name"]]
    if kind == "link":
        return ["bench_links", d["links"][key]["name"]]
    if kind == "message":
        return [f"0x{tail}", mcu_logic.label(d, ident).split(".")[1]]
    rule = d["rules"][key]
    out = [f"0x{tail}", rule["name"]]
    for *_, step in mcu_logic.steps(rule):
        if step["do"] == "Callback":
            out += [f"BENCH_ACT_{step['id'][4:12]}", step["name"]]
    return out


def locate(folder, d, ident, mine=()):
    """Places of an object in the files as they are now, the most useful ones first."""
    pattern = re.compile(r"(?<!\w)(?:" + "|".join(map(re.escape, words(d, ident))) + r")(?:UL?L?)?(?!\w)", re.I)
    out = []
    for name in sources(folder):
        if Path(name).suffix.lower() not in SOURCES or name.endswith(("bench_logic.h", "events_example.h")):
            continue
        path = inside(folder, Path(folder) / name)
        if not path or path.stat().st_size > 2_000_000:
            continue
        for n, line in enumerate(path.read_text(encoding="utf8", errors="replace").splitlines(), 1):
            if not pattern.search(line):
                continue
            if re.search(r"^\s*#\s*define|\b(?:const|constexpr|static|extern)\b.*=", line):
                kind = "Definition"
            elif name in mine or name.endswith("user.h"):
                kind = "Your code"
            else:
                kind = "Setup" if re.search(r"pinMode|begin|_init|config|attach", line, re.I) else "Use"
            out.append(Place(kind, name, n, line.strip()[:200]))
    return sorted(out, key=lambda p: ORDER.index(p.kind))[:200]


def objects_on(d, line):
    """IDs of the objects that a source line mentions."""
    out = []
    for _, _, c in mcu_project.objects(d):
        names = [w for w in words(d, c["id"]) if len(w) > 2]
        if names and re.search(r"(?<!\w)(?:" + "|".join(map(re.escape, names)) + r")(?:UL?L?)?(?!\w)", line, re.I):
            out.append(c["id"])
    return out


DIAGNOSTIC = re.compile(r"^\s*(?:In file included from\s+)?((?:[A-Za-z]:)?[^:*?\"<>|]+?\.\w+):(\d+)(?::(\d+))?[:,]")


def diagnostic(line, folder):
    """(path, line, column) of a compiler message about a file of this project, else None."""
    m = DIAGNOSTIC.match(line)
    if not m or not folder:
        return None
    given = Path(m[1].strip())
    for base in (Path(folder), Path(folder) / "build"):
        path = inside(folder, given if given.is_absolute() else base / given)
        if path:
            return path, int(m[2]), int(m[3] or 0)
    return None


# Changes made by other programs


class Watch:
    """Compares saved files with the last state that was reviewed. Only saved files can be seen."""

    def __init__(self, folder):
        self.folder = Path(folder)
        self.known = {}
        self.later = {}  # Changes that the user has put off.
        self.reset()

    def read(self):
        out = {}
        for name in sources(self.folder):
            path = self.folder / name
            try:
                s = path.stat()
                old = self.known.get(name)
                stamp = (s.st_mtime_ns, s.st_size)
                out[name] = old if old and old[0] == stamp else (stamp, mcu_store.file_digest(path))
            except OSError:
                continue
        return out

    def reset(self):
        self.known = {}
        self.known = self.read()
        self.later = {}

    def changed(self):
        """Names of files that were edited, added or removed. None when the folder is gone."""
        if not self.folder.is_dir():
            return None
        now = self.read()
        return sorted(n for n in {*now, *self.known} if (now.get(n) or (0, ""))[1] != (self.known.get(n) or (0, ""))[1])

    def fresh(self, names):
        """True when these changes include something that was not put off already."""
        now = {n: mcu_store.file_digest(self.folder / n) for n in names}
        return any(self.later.get(n) != v for n, v in now.items())

    def put_off(self, names):
        self.later = {n: mcu_store.file_digest(self.folder / n) for n in names}


def snapshots(name, versions):
    """Private copies for a comparison in the editor. Returns the paths. Older copies are removed."""
    base = mcu_store.root() / "compare"
    base.mkdir(parents=True, exist_ok=True)
    for old in base.iterdir():
        shutil.rmtree(old, ignore_errors=True)  # A copy that is still open is removed next time.
    folder = base / mcu_store.stamp().replace(":", "")
    out = []
    for label, text in versions:
        path = folder / label / Path(name).name
        path.parent.mkdir(parents=True)
        path.write_text(text, encoding="utf8", newline="\n")
        out.append(path)
    return out


def setup_guide(d, folder):
    """What to install and open to build the same project in an editor."""
    fw, key = d["framework"], d["board"]
    lines = [f"Folder to open: {folder or 'export the project first'}", ""]
    if fw == "Pico SDK":
        lines += [
            "Required: Pico SDK, CMake, Ninja and an Arm GCC toolchain.",
            f"Build in a terminal:\n  cmake -S . -B build -G Ninja -DPICO_BOARD={key}\n  cmake --build build",
            "Optional editor extension: Raspberry Pi Pico.",
        ]
    else:
        lines += [
            "Required: PlatformIO Core. Bench Flasher uses the same one.",
            f"Target to select in the editor: env:{key}",
            f"Build in a terminal:\n  pio run -e {key}",
            "Optional editor extension: PlatformIO IDE. Everything also works without it.",
        ]
        if fw == "ESP-IDF":
            lines.append("PlatformIO builds this ESP-IDF project. It has no separate idf.py set-up.")
    lines += [
        "",
        "Suggested .vscode/extensions.json, if you do not have one. Bench Flasher does not write it:",
        '{ "recommendations": ["' + ("raspberry-pi.raspberry-pi-pico" if fw == "Pico SDK" else "platformio.platformio-ide") + '"] }',
        "",
        "Disconnect the serial monitor in Bench Flasher before you upload from the editor.",
        "Bench Flasher sees saved files only. Save your files before you compare or export.",
    ]
    return "\n".join(lines)
