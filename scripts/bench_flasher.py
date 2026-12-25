"""Windows desktop tool for developing and testing embedded boards."""

from __future__ import annotations

import bench_tools
import bench_projects
import bench_icons
import csv
import datetime
import importlib
import importlib.util
import json
import logging
import logging.handlers
import os
import queue
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, simpledialog, ttk

# Single source of truth for the version. installer\build_installer.ps1 reads this line.
APP_VERSION = "1.25.0"
APP_NAME = "Bench Flasher"
log = logging.getLogger("bench_flasher")

BACKUP_NAME = "controller-backup.bin"
MAX_FLASH = 128 * 1024 * 1024
CHIPS = (
    "auto",
    "esp8266",
    "esp32",
    "esp32s2",
    "esp32s3",
    "esp32c2",
    "esp32c3",
    "esp32c6",
    "esp32h2",
    "esp32p4",
)
BAUD_RATES = ("9600", "19200", "38400", "57600", "115200", "230400", "460800", "921600")
FLASH_BAUDS = ("115200", "230400", "460800", "921600", "1500000")
DEFAULT_FLASH_BAUD = "921600"
ENDINGS = {"None": b"", "LF": b"\n", "CR": b"\r", "CRLF": b"\r\n"}
MERGED_ERROR = (
    "Choose a merged serial image for address 0x0, such as *-serial.bin. "
    "A standalone .bin needs an explicit flash address: add it under Separate files "
    "or import the build manifest."
)
_ENV = re.compile(r"^\[env:([^\]\s]+)\]", re.MULTILINE)
_FLASH_SIZE = re.compile(r"(?:Detected flash size|Flash size):\s*(\d+)\s*(KB|MB)\b", re.IGNORECASE)
_BUSY_PORT = (
    "could not open port",
    "access is denied",
    "permissionerror",
    "port is busy",
    "resource busy",
    "device not configured",
)
# esptool 5 prints "Chip type:  ESP32-S3 (...)"; esptool 4 prints "Chip is ESP32-S3 (...)".
_CHIP = re.compile(r"^\s*(?:Chip type:|Chip is)\s*(.+?)\s*$", re.MULTILINE)
_MAC = re.compile(r"^\s*MAC:\s*([0-9a-fA-F]{2}(?::[0-9a-fA-F]{2}){5,7})\s*$", re.MULTILINE)
_CRYSTAL = re.compile(r"^\s*Crystal(?: frequency:| is)\s*(\d+)\s*MHz", re.MULTILINE | re.IGNORECASE)
_XTENSA_BACKTRACE = re.compile(r"Backtrace:((?:\s*0x[0-9a-fA-F]{8}:0x[0-9a-fA-F]{8})+)")
_RISCV_REGISTER = re.compile(r"\b(?:MEPC|RA)\s*:\s*(0x[0-9a-fA-F]{8})")
_ERROR_LINE = re.compile(
    r"(\bE \(\d+\)|\berror\b|guru meditation|panic|abort\(\)|assert failed|backtrace:|brownout|\bfail(?:ed|ure)?\b)",
    re.IGNORECASE,
)
_WARN_LINE = re.compile(r"(\bW \(\d+\)|\bwarn(?:ing)?\b)", re.IGNORECASE)
HISTORY_FIELDS = ("time", "action", "result", "port", "chip", "mac", "firmware", "message")
COMMAND_HISTORY_LIMIT = 50


def transfer_baud(baud=None):
    text = DEFAULT_FLASH_BAUD if baud is None else str(baud).strip()
    if text not in FLASH_BAUDS:
        raise ValueError("Select a flash baud: 115200, 230400, 460800, 921600, or 1500000.")
    return text


def esptool_prefix(python, port, chip, baud=None):
    if chip not in CHIPS:
        raise ValueError("Select an ESP chip, or use auto.")
    if isinstance(python, (list, tuple)):
        launch = [str(part) for part in python]
    else:
        launch = [str(python), "-u", "-m", "esptool"]
    command = launch + ["--chip", chip, "--port", normalize_port(port)]
    if baud is not None:
        command += ["--baud", transfer_baud(baud)]
    return command


def backup_command(python, port, chip, flash_size, path, baud=None):
    if not isinstance(flash_size, int) or flash_size <= 0:
        raise ValueError("Detect the device flash size before backing up.")
    return esptool_prefix(python, port, chip, baud if baud is not None else DEFAULT_FLASH_BAUD) + [
        "read-flash",
        "0x0",
        hex(flash_size),
        str(path),
    ]


def restore_command(python, port, chip, path, baud=None):
    return esptool_prefix(python, port, chip, baud if baud is not None else DEFAULT_FLASH_BAUD) + [
        "write-flash",
        "0x0",
        str(path),
    ]


def erase_command(python, port, chip):
    return esptool_prefix(python, port, chip) + ["erase-flash"]


def detect_command(python, port, chip):
    return esptool_prefix(python, port, chip) + ["flash-id"]


def flash_parts_command(python, port, chip, parts, baud=None, erase_all=False):
    return _write_command(python, port, chip, normalized_parts(parts), baud, erase_all)


def _write_command(python, port, chip, parts, baud, erase_all):
    command = esptool_prefix(python, port, chip, baud if baud is not None else DEFAULT_FLASH_BAUD) + [
        "write-flash"
    ]
    if erase_all:
        command.append("--erase-all")
    for address, path in parts:
        command.extend((hex(address), str(path)))
    return command


def verify_command(python, port, chip, parts, baud=None):
    """Read the flash back and compare it with each file (esptool verify-flash)."""
    command = esptool_prefix(python, port, chip, baud if baud is not None else DEFAULT_FLASH_BAUD) + [
        "verify-flash"
    ]
    for address, path in normalized_parts(parts):
        command.extend((hex(address), str(path)))
    return command


def normalized_parts(parts):
    if not parts:
        raise ValueError(
            "Add at least one .bin with a flash address, or import the build manifest. "
            "A standalone .bin is not assumed to belong at 0x0."
        )
    normalized = []
    seen = set()
    for address, file in parts:
        if not isinstance(address, int) or address < 0:
            raise ValueError("Each flash file needs an explicit address, such as 0x10000.")
        if address in seen:
            raise ValueError(
                f"{hex(address)} is used by more than one file. Remove the duplicate before flashing."
            )
        seen.add(address)
        path = Path(file)
        if not path.is_file():
            raise ValueError(f"Flash file is missing: {path}")
        normalized.append((address, path))
    normalized.sort(key=lambda item: item[0])
    return normalized


def merged_flash_command(python, port, chip, path, flash_size=None, baud=None, erase_all=False):
    check_merged_image(path, flash_size)
    return _write_command(python, port, chip, [(0, Path(path))], baud, erase_all)


def platformio_command(executable, project, environment, upload_port=None, upload_speed=None, build=True, *, project_upload=False):
    """Project uploads leave protocol, port and speed to PlatformIO."""
    if not project:
        raise ValueError("Browse to a PlatformIO project folder.")
    if not environment:
        raise ValueError("Select a build environment from platformio.ini.")
    command = [*executable, "run", "-d", str(project), "-e", environment]
    if project_upload:
        if not build:
            command += ["-t", "nobuild"]
        return command + ["-t", "upload"]
    if upload_port:
        if not build:
            command += ["-t", "nobuild"]
        command += ["-t", "upload", "--upload-port", normalize_port(upload_port)]
        if upload_speed is not None:
            transfer_baud(upload_speed)  # validated here, applied by platformio_environment()
    return command


# PlatformIO has no command-line switch for upload_speed (-a is --program-arg, which uploads ignore).
# An extra script, added through PLATFORMIO_EXTRA_SCRIPTS (which appends to the project's own
# extra_scripts), replaces UPLOAD_SPEED. The ESP32 builder reads $UPLOAD_SPEED lazily, so this wins.
UPLOAD_SPEED_SCRIPT = '''# Written by Bench Flasher. Applies the Flash baud chosen in the app to PlatformIO uploads.
Import("env")
import os

_speed = os.environ.get("BENCH_FLASHER_UPLOAD_SPEED")
if _speed:
    env.Replace(UPLOAD_SPEED=_speed)
'''


_INI_OPTION = re.compile(r"^(?P<name>[A-Za-z_]+)\s*=\s*(?P<value>.*)$")


def _ini_files(project):
    """platformio.ini and the files its [platformio] extra_configs load (globs allowed)."""
    project = Path(project)
    main = project / "platformio.ini"
    files = [main]
    try:
        text = main.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return files
    lines = text.splitlines()
    for index, line in enumerate(lines):
        match = _INI_OPTION.match(line.strip())
        if not match or match.group("name") != "extra_configs":
            continue
        values = [match.group("value")]
        for follow in lines[index + 1:]:
            if not follow[:1].isspace() or not follow.strip():
                break
            values.append(follow)
        for value in values:
            for pattern in re.split(r"[,\n]", value):
                pattern = pattern.split(";", 1)[0].strip()
                if pattern:
                    files.extend(sorted(project.glob(pattern)))
    return files


def upload_speed_override_safe(project):
    """(safe, reason). PlatformIO appends PLATFORMIO_EXTRA_SCRIPTS to a project's extra_scripts with a
    newline, and then splits the whole value on newlines only. A project that writes extra_scripts on one
    line separated by commas would see that line as a single file name and fail to build, so the
    override is only used when no extra_scripts value has a comma on its first line."""
    if project and (Path(project) / ".bench-generated.json").is_file():
        return False, "Using the generated board profile's upload speed."
    for path in _ini_files(project):
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        for line in text.splitlines():
            match = _INI_OPTION.match(line.strip())
            if match and match.group("name") == "extra_scripts":
                value = match.group("value").split(";", 1)[0]
                if "," in value:
                    return False, (
                        f"{path.name} lists extra_scripts on one line separated by commas, so the Flash baud "
                        "cannot be added to it. This upload uses the project's own upload_speed. To use the "
                        "Flash baud, put each extra script on its own line."
                    )
    return True, ""


def platformio_environment(upload_speed=None, base=None, project=None):
    """Environment for a PlatformIO run. With upload_speed, uploads use that baud rate, unless the
    project's extra_scripts format makes that unsafe (see upload_speed_override_safe)."""
    env = dict(os.environ if base is None else base)
    if upload_speed is None:
        return env
    if project is not None and not upload_speed_override_safe(project)[0]:
        return env
    speed = transfer_baud(upload_speed)
    script = app_data_dir() / "pio_upload_speed.py"
    try:
        script.parent.mkdir(parents=True, exist_ok=True)
        if not script.is_file() or script.read_text(encoding="utf-8") != UPLOAD_SPEED_SCRIPT:
            script.write_text(UPLOAD_SPEED_SCRIPT, encoding="utf-8")
    except OSError:
        log.exception("Could not write the PlatformIO upload speed script")
        return env
    extra = str(script)
    existing = env.get("PLATFORMIO_EXTRA_SCRIPTS", "")
    env["PLATFORMIO_EXTRA_SCRIPTS"] = f"{existing}\n{extra}" if existing else extra
    env["BENCH_FLASHER_UPLOAD_SPEED"] = speed
    return env


def write_flash_command(python, port, chip, parts, baud=None, erase_all=False):
    """write-flash for any (address, path) parts. Unlike merged_flash_command, no image checks."""
    return _write_command(python, port, chip, normalized_parts(parts), baud, erase_all)


def read_flash_command(python, port, chip, offset, size, path, baud=None):
    if size <= 0:
        raise ValueError("Nothing to read: the size is zero.")
    return esptool_prefix(python, port, chip, baud if baud is not None else DEFAULT_FLASH_BAUD) + [
        "read-flash",
        hex(offset),
        hex(size),
        str(path),
    ]


def erase_region_command(python, port, chip, offset, size):
    if offset % 0x1000 or size % 0x1000:
        raise ValueError("Erase works in 4 KiB sectors: the offset and size must be multiples of 0x1000.")
    return esptool_prefix(python, port, chip) + ["erase-region", hex(offset), hex(size)]


def espefuse_command(port, chip, args):
    """espefuse (read-only use: summary). Frozen builds run it through the bundled esptool.exe."""
    if getattr(sys, "frozen", False):
        exe = bundled_esptool()
        if not exe.is_file():
            raise RuntimeError("esptool.exe is missing from the Bench Flasher installation. Reinstall the application.")
        launch = [str(exe), "--espefuse"]
    else:
        if importlib.util.find_spec("espefuse") is None:
            raise RuntimeError("espefuse is not installed. Run: python -m pip install esptool")
        launch = [sys.executable, "-u", "-m", "espefuse"]
    return launch + ["--chip", chip, "--port", normalize_port(port), *args]


def parse_platformio_envs(text):
    return _ENV.findall(text)


def project_environments(folder):
    ini = Path(folder) / "platformio.ini"
    if not ini.is_file():
        raise ValueError(
            f"No platformio.ini in {folder}. Choose a PlatformIO project folder."
        )
    envs = parse_platformio_envs(ini.read_text(encoding="utf-8", errors="replace"))
    if not envs:
        raise ValueError("platformio.ini has no [env:name] section. Add a build environment and try again.")
    return envs


def parse_flash_size(output):
    match = _FLASH_SIZE.search(output)
    if not match:
        raise ValueError(
            "Could not read the flash size from esptool. "
            "Check the COM port and chip selection, then use Detect flash."
        )
    amount = int(match.group(1))
    unit = match.group(2).upper()
    return amount * 1024 * 1024 if unit == "MB" else amount * 1024


def parse_device_info(output):
    """Chip, MAC, crystal and flash size that esptool printed. Missing values are None."""
    info = {"chip": None, "mac": None, "crystal": None, "flash_size": None}
    chips = _CHIP.findall(output)
    if chips:
        info["chip"] = chips[-1]
    macs = _MAC.findall(output)
    if macs:
        info["mac"] = macs[-1].lower()
    crystal = _CRYSTAL.findall(output)
    if crystal:
        info["crystal"] = f"{crystal[-1]} MHz"
    try:
        info["flash_size"] = parse_flash_size(output)
    except ValueError:
        pass
    return info


def describe_device(info):
    parts = []
    if info.get("chip"):
        parts.append(info["chip"])
    if info.get("mac"):
        parts.append(f"MAC {info['mac']}")
    if info.get("crystal"):
        parts.append(f"crystal {info['crystal']}")
    if info.get("flash_size"):
        parts.append(f"flash {format_size(info['flash_size'])}")
    return " · ".join(parts) if parts else "Not detected"


def parse_address(text):
    raw = str(text).strip()
    if not raw:
        raise ValueError("Enter a flash address, such as 0x10000.")
    try:
        value = int(raw, 0)
    except ValueError as exc:
        raise ValueError(f"Enter a flash address, such as 0x10000. {raw!r} is not a number.") from exc
    if value < 0:
        raise ValueError("Flash address must be zero or positive.")
    return value


def load_flash_manifest(path):
    path = Path(path)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ValueError(
            "That file is not a valid flash manifest. Choose the build's flasher_args.json."
        ) from exc
    files = data.get("flash_files") if isinstance(data, dict) else None
    if not isinstance(files, dict) or not files:
        raise ValueError("That manifest has no flash_files map. Choose the build's flasher_args.json.")
    parts = []
    seen = set()
    for offset, name in files.items():
        try:
            address = parse_address(str(offset))
        except ValueError as exc:
            raise ValueError(f"Manifest address {offset!r} is not valid.") from exc
        if address in seen:
            raise ValueError(f"The manifest lists {hex(address)} more than once.")
        seen.add(address)
        candidate = Path(str(name))
        if not candidate.is_absolute():
            candidate = path.parent / candidate
        if not candidate.is_file():
            raise ValueError(
                f"Manifest file is missing: {candidate}. Build the project, then import the manifest again."
            )
        parts.append((address, candidate))
    parts.sort(key=lambda item: item[0])
    return parts


def check_merged_image(path, flash_size=None):
    path = Path(path)
    size = path.stat().st_size
    if size < 0x10001:
        raise ValueError(MERGED_ERROR)
    if flash_size is not None and size > flash_size:
        raise ValueError(
            f"The merged image is {format_size(size)}, larger than the device flash "
            f"({format_size(flash_size)})."
        )
    if size > MAX_FLASH:
        raise ValueError(MERGED_ERROR)
    with path.open("rb") as image:
        bootloader = image.read(1)
        image.seek(0x8000)
        partition_table = image.read(2)
        image.seek(0x10000)
        application = image.read(1)
    if (bootloader, partition_table, application) != (b"\xe9", b"\xaa\x50", b"\xe9"):
        raise ValueError(MERGED_ERROR)


def check_backup(path, flash_size):
    if not isinstance(flash_size, int) or flash_size <= 0:
        raise ValueError("Detect the device flash size before restoring.")
    size = Path(path).stat().st_size
    if size != flash_size:
        raise ValueError(
            f"Restore failed. This backup is {format_size(size)} ({size} bytes), but the connected "
            f"device reports {format_size(flash_size)} ({flash_size} bytes). "
            "Choose a full backup taken from this device."
        )


def explain_tool_error(action, output, returncode):
    lowered = output.lower()
    if "no module named esptool" in lowered:
        return "esptool is not installed for this Python. Run: python -m pip install esptool"
    if "no module named platformio" in lowered or "is not recognized as an internal" in lowered:
        return (
            "PlatformIO was not found. Set the PlatformIO executable path to platformio.exe and try again."
        )
    if any(phrase in lowered for phrase in _BUSY_PORT):
        return (
            f"{action} failed because the serial port is in use. "
            "Disconnect the serial monitor and close any other program using that port."
        )
    if "failed to connect" in lowered or "no serial data received" in lowered:
        return (
            f"{action} failed to connect to the board. Check the COM port and chip selection. "
            "Hold the boot button if the chip does not enter download mode, then try again."
        )
    if action == "Build":
        return "Build failed. See the log for the PlatformIO error."
    if action == "Upload":
        return (
            "Upload failed. See the log. Check the COM port, the environment, and that the board is connected."
        )
    return f"{action} failed (exit code {returncode}). See the log."


def line_ending_bytes(name):
    try:
        return ENDINGS[name]
    except KeyError as exc:
        raise ValueError("Choose a line ending: None, LF, CR, or CRLF.") from exc


def normalize_port(value):
    port = str(value).split("—", 1)[0].strip().upper()
    if not (port.startswith("COM") and port[3:].isdecimal()):
        raise ValueError("Select a Windows serial port such as COM32.")
    return port


def platformio_candidates():
    scripts = Path.home() / ".platformio" / "penv" / "Scripts"
    found = [scripts / "platformio.exe", scripts / "pio.exe"]
    for name in ("platformio", "pio"):
        located = shutil.which(name)
        if located:
            found.append(Path(located))
    return found


def find_platformio(explicit=None):
    if explicit:
        path = Path(explicit)
        if path.is_file():
            return [str(path)]
        raise FileNotFoundError(
            f"PlatformIO was not found at {explicit}. Browse to platformio.exe. "
            "A typical path is %USERPROFILE%\\.platformio\\penv\\Scripts\\platformio.exe."
        )
    for candidate in platformio_candidates():
        if candidate.is_file():
            return [str(candidate)]
    if bench_tools.portable("platformio"):
        return bench_tools.portable("platformio")
    if not getattr(sys, "frozen", False) and importlib.util.find_spec("platformio") is not None:
        return [sys.executable, "-m", "platformio"]
    raise FileNotFoundError(
        "PlatformIO was not found. Install it, or set the executable path. "
        "A typical path is %USERPROFILE%\\.platformio\\penv\\Scripts\\platformio.exe."
    )


def bundled_esptool():
    return Path(sys.executable).resolve().parent / "esptool.exe"


def esptool_runner():
    if getattr(sys, "frozen", False):
        exe = bundled_esptool()
        if not exe.is_file():
            raise RuntimeError(
                "esptool.exe is missing from the Bench Flasher installation. Reinstall the application."
            )
        return [str(exe)]
    if importlib.util.find_spec("esptool") is None:
        raise RuntimeError("esptool is not installed for this Python. Run: python -m pip install esptool")
    return sys.executable


def esptool_available():
    if getattr(sys, "frozen", False):
        return bundled_esptool().is_file()
    return importlib.util.find_spec("esptool") is not None


def backup_destination(folder):
    return Path(folder) / BACKUP_NAME


def format_size(size):
    if size >= 1024 * 1024:
        return f"{size / (1024 * 1024):.2f} MiB"
    if size >= 1024:
        return f"{size / 1024:.1f} KiB"
    return f"{size} B"


def serial_ports():
    try:
        from serial.tools import list_ports
    except ImportError as exc:
        raise RuntimeError("Install esptool to list serial ports. Run: python -m pip install esptool") from exc
    try:
        infos = list(list_ports.comports())
    except OSError as exc:
        raise RuntimeError(f"Could not list serial ports. {exc}") from exc

    def sort_key(info):
        number = info.device[3:] if info.device.upper().startswith("COM") else ""
        return (0, int(number)) if number.isdecimal() else (1, info.device.upper())

    found = []
    for info in sorted(infos, key=sort_key):
        device = info.device.upper()
        description = (info.description or "").strip()
        suffix = f"({info.device})"
        if description.endswith(suffix):
            description = description[: -len(suffix)].strip()
        if description and description.upper() not in {device, "N/A", "UNKNOWN"}:
            label = f"{device} — {description}"
        else:
            label = device
        found.append((device, label))
    return found


def port_rank(label):
    upper = label.upper()
    if "BLUETOOTH" in upper:
        return 2
    if any(hint in upper for hint in ("CP210", "CH340", "CH910", "FTDI", "USB", "UART", "JTAG")):
        return 0
    return 1


def bin_files(folder):
    files = [path for path in Path(folder).rglob("*") if path.suffix.lower() == ".bin" and path.is_file()]
    return sorted(files, key=lambda path: path.name.lower())


class Cancelled(RuntimeError):
    """The user stopped the running operation."""


def kill_process_tree(process):
    """Stop a process and its children. PlatformIO starts esptool as a child that holds the port."""
    if process.poll() is not None:
        return
    if os.name == "nt":
        subprocess.run(
            [str(Path(os.environ["SystemRoot"]) / "System32/taskkill.exe"), "/T", "/F", "/PID", str(process.pid)],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            check=False,
        )
    try:
        process.kill()
    except OSError:
        pass


class Job:
    """One running operation. Holds its child processes (several for a batch) so they can be cancelled."""

    def __init__(self, title):
        self.title = title
        self.cancel_event = threading.Event()
        self.output = []
        self._processes = set()
        self._lock = threading.Lock()

    @property
    def cancelled(self):
        return self.cancel_event.is_set()

    def started(self, process):
        with self._lock:
            self._processes.add(process)
            cancelled = self.cancelled
        if cancelled:
            kill_process_tree(process)

    def finished(self, process=None):
        with self._lock:
            if process is None:
                self._processes.clear()
            else:
                self._processes.discard(process)

    def cancel(self):
        with self._lock:
            self.cancel_event.set()
            processes = list(self._processes)
        for process in processes:
            kill_process_tree(process)

    def check(self):
        if self.cancelled:
            raise Cancelled(f"{self.title} cancelled.")


def stream_process(command, on_line, on_start=None, env=None):
    try:
        process = subprocess.Popen(
            command,
            shell=False,
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except OSError as exc:
        raise RuntimeError(f"Could not start {command[0]}. {exc}") from exc
    if on_start is not None:
        on_start(process)
    with process:
        for line in process.stdout:
            on_line(line)
        return process.wait()


def open_serial(port, baud):
    try:
        import serial
    except ImportError as exc:
        raise RuntimeError("pyserial is not installed. Run: python -m pip install esptool") from exc
    try:
        return serial.Serial(port, baudrate=int(baud), timeout=0.2)
    except serial.SerialException as exc:
        raise RuntimeError(
            f"Could not open {port}. Close the serial monitor and any other program using that port. {exc}"
        ) from exc


def settings_path():
    base = os.environ.get("APPDATA") or str(Path.home())
    return Path(base) / "BenchFlasher" / "settings.json"


def load_settings():
    """Saved settings. A damaged file is kept as settings.damaged.json and the defaults are used."""
    path = settings_path()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            return data
    except OSError:
        return {}
    except (ValueError, RecursionError):
        pass
    try:
        os.replace(path, path.with_suffix(".damaged.json"))
    except OSError:
        log.warning("Could not set the damaged settings aside")
    return {}


def save_settings(data):
    try:
        path = settings_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        # Written next to it first, so that an interruption cannot damage the saved settings.
        temp = path.with_suffix(".tmp")
        temp.write_text(json.dumps(data, indent=2), encoding="utf-8")
        os.replace(temp, path)
    except OSError:
        return


def app_data_dir():
    """Logs and flash history. Settings stay in %APPDATA% for compatibility."""
    base = os.environ.get("LOCALAPPDATA") or os.environ.get("APPDATA") or str(Path.home())
    return Path(base) / "BenchFlasher"


def log_dir():
    return app_data_dir() / "logs"


def history_path():
    return app_data_dir() / "flash-history.csv"


def setup_logging(directory=None):
    directory = Path(directory) if directory else log_dir()
    try:
        directory.mkdir(parents=True, exist_ok=True)
        handler = logging.handlers.RotatingFileHandler(
            directory / "bench-flasher.log", maxBytes=1_000_000, backupCount=3, encoding="utf-8"
        )
    except OSError:
        return None
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    log.addHandler(handler)
    log.setLevel(logging.INFO)
    log.info("%s %s started (Python %s)", APP_NAME, APP_VERSION, sys.version.split()[0])
    return directory / "bench-flasher.log"


def append_history(row, path=None):
    """Append one operation to the flash history CSV. Returns False when the file cannot be written."""
    path = Path(path) if path else history_path()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        new = not path.exists() or path.stat().st_size == 0
        with path.open("a", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=HISTORY_FIELDS, extrasaction="ignore")
            if new:
                writer.writeheader()
            writer.writerow({field: row.get(field) or "" for field in HISTORY_FIELDS})
    except OSError:
        log.exception("Could not write flash history")
        return False
    return True


def timestamp_lines(text, at_line_start, stamp):
    """Prefix each new line with stamp. Returns the text and whether the next chunk starts a line."""
    if not text:
        return text, at_line_start
    pieces = []
    for piece in text.splitlines(keepends=True):
        if at_line_start:
            pieces.append(stamp)
        pieces.append(piece)
        at_line_start = piece.endswith(("\n", "\r"))
    return "".join(pieces), at_line_start


def classify_line(line):
    if _ERROR_LINE.search(line):
        return "error"
    if _WARN_LINE.search(line):
        return "warn"
    return None


def crash_addresses(text):
    """Program counters from the last ESP crash dump in text (Xtensa backtrace or RISC-V MEPC/RA)."""
    backtraces = _XTENSA_BACKTRACE.findall(text)
    if backtraces:
        pairs = re.findall(r"(0x[0-9a-fA-F]{8}):0x[0-9a-fA-F]{8}", backtraces[-1])
        return [address.lower() for address in pairs]
    found = []
    for address in _RISCV_REGISTER.findall(text):
        address = address.lower()
        if address not in found:
            found.append(address)
    return found


def elf_architecture(path):
    """'xtensa' or 'riscv' from the ELF header, or None."""
    try:
        with Path(path).open("rb") as handle:
            header = handle.read(20)
    except OSError:
        return None
    if len(header) < 20 or header[:4] != b"\x7fELF":
        return None
    machine = int.from_bytes(header[18:20], "little")
    return {94: "xtensa", 243: "riscv"}.get(machine)


def find_addr2line(elf, chip="auto", packages=None):
    """addr2line from the PlatformIO toolchains that matches the ELF architecture."""
    arch = elf_architecture(elf)
    if arch is None:
        raise ValueError(f"{elf} is not an ESP32 ELF file. Choose the build's firmware.elf.")
    packages = Path(packages) if packages else Path.home() / ".platformio" / "packages"
    prefix = "xtensa-" if arch == "xtensa" else "riscv32-"
    candidates = sorted(packages.glob(f"toolchain-*/bin/{prefix}*addr2line*"))
    if not candidates:
        candidates = [Path(found) for found in (shutil.which(f"{prefix}esp-elf-addr2line"),) if found]
    if not candidates:
        raise FileNotFoundError(
            f"No {arch} addr2line was found in {packages}. Build the project once with PlatformIO "
            "so its toolchain is installed."
        )
    if chip and chip != "auto":
        for candidate in candidates:
            if f"-{chip}-elf" in candidate.name:
                return candidate
    for candidate in candidates:
        if candidate.name.startswith(f"{prefix}esp-elf"):
            return candidate
    return candidates[0]


def addr2line_command(tool, elf, addresses):
    return [str(tool), "-pfiaC", "-e", str(elf), *addresses]


def push_history(history, text, limit=COMMAND_HISTORY_LIMIT):
    """Most recent last. A repeated command moves to the end instead of appearing twice."""
    if not text:
        return history
    items = [item for item in history if item != text]
    items.append(text)
    return items[-limit:]


_RESET = object()  # Placed in Monitor.outgoing to pulse the board's reset line.


class Monitor:
    """Serial console whose port can be released for esptool or PlatformIO."""

    def __init__(self, events, open_port=open_serial):
        self.events = events
        self.open_port = open_port
        self.stop = threading.Event()
        self.outgoing = queue.Queue()
        self.thread = None
        self.settings = None
        self.active = False
        self.waiting = False
        self.auto_reconnect = False
        self._serial = None
        self.connection_id = 0
        self._retry_delay = 0.5

    def connect(self, port, baud, ending, retries=1, retry_delay=0.5):
        if ending not in ENDINGS:
            raise ValueError("Choose a line ending: None, LF, CR, or CRLF.")
        if self.thread and self.thread.is_alive():
            raise RuntimeError(
                "The serial monitor is still using the serial port. Disconnect it and try again."
            )
        self.settings = (normalize_port(port), int(baud), ending)
        self._retry_delay = retry_delay
        self.stop.clear()
        while not self.outgoing.empty():
            try:
                self.outgoing.get_nowait()
            except queue.Empty:
                break
        self.thread = threading.Thread(
            target=self._run,
            args=(self.settings[0], self.settings[1], retries),
            daemon=True,
        )
        self.thread.start()

    def disconnect(self):
        self.stop.set()
        serial_port = self._serial
        if serial_port is not None:
            try:
                serial_port.close()
            except Exception:
                pass
        thread = self.thread
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout=3)
        self.thread = None
        self.active = False
        self.waiting = False
        self._serial = None

    def suspend(self):
        if self.thread is None and not self.active:
            return None
        settings = self.settings if (self.active or self.waiting) else None
        self.disconnect()
        return settings

    def send(self, text, ending):
        if not self.active:
            raise RuntimeError("Connect the serial monitor before sending a command.")
        self.outgoing.put(text.encode("utf-8", "replace") + line_ending_bytes(ending))

    def reset_board(self):
        """Restart the board through the USB adapter: EN is pulsed low with RTS, IO0 stays high (DTR off)."""
        if not self.active:
            raise RuntimeError("Connect the serial monitor before resetting the board.")
        self.outgoing.put(_RESET)

    @staticmethod
    def _pulse_reset(serial_port):
        serial_port.dtr = False
        serial_port.rts = True
        time.sleep(0.1)
        serial_port.rts = False

    def _open(self, port, baud, retries):
        last_error = None
        for _attempt in range(max(1, retries)):
            if self.stop.is_set():
                return None
            try:
                return self.open_port(port, baud)
            except Exception as exc:
                last_error = exc
                if self.stop.wait(self._retry_delay):
                    return None
        self.events.put(("monitor-failed", str(last_error)))
        return None

    def _pump(self, serial_port):
        """Read until stopped (returns None) or the port fails (returns the exception)."""
        try:
            while not self.stop.is_set():
                try:
                    payload = self.outgoing.get_nowait()
                except queue.Empty:
                    payload = None
                if payload is _RESET:
                    self._pulse_reset(serial_port)
                elif payload is not None:
                    serial_port.write(payload)
                data = serial_port.readline()
                if data:
                    self.events.put(("monitor", data.decode("utf-8", "replace")))
            return None
        except Exception as exc:
            return None if self.stop.is_set() else exc
        finally:
            self.active = False
            self._serial = None
            try:
                serial_port.close()
            except Exception:
                pass

    def _run(self, port, baud, retries):
        serial_port = self._open(port, baud, retries)
        if serial_port is None:
            return
        message = f"Monitor connected on {port} at {baud}."
        while True:
            if self.stop.is_set():
                try:
                    serial_port.close()
                except Exception:
                    pass
                return
            self._serial = serial_port
            self.connection_id += 1
            self.waiting = False
            self.active = True
            self.events.put(("monitor-connected", message))
            lost = self._pump(serial_port)
            if lost is None:
                return
            if not self.auto_reconnect:
                self.events.put((
                    "monitor-error",
                    f"The serial monitor lost {port}. Close any other program using it and connect again. {lost}",
                ))
                return
            # The board was unplugged or reset its USB: wait for the port to come back.
            self.waiting = True
            self.events.put(("monitor-waiting", f"Lost {port}. Waiting for the board to come back…"))
            serial_port = None
            while serial_port is None:
                if self.stop.wait(1.0):
                    self.waiting = False
                    return
                try:
                    serial_port = self.open_port(port, baud)
                except Exception:
                    serial_port = None
            message = f"Monitor reconnected on {port} at {baud}."


class PortSession:
    """Lets one owner at a time hold the serial port."""

    def __init__(self, monitor):
        self.monitor = monitor
        self.owner = None
        self.manual_failure = True

    def connect_monitor(self, port, baud, ending, retries=1, retry_delay=0.5, manual=True):
        if self.owner == "operation":
            raise RuntimeError(
                "An upload or flash is using the serial port. Wait for it to finish, then connect."
            )
        if self.owner == "monitor" and self.monitor.active:
            raise RuntimeError("The serial monitor is already connected. Disconnect it before connecting again.")
        self.manual_failure = manual
        self.monitor.connect(port, baud, ending, retries=retries, retry_delay=retry_delay)
        self.owner = "monitor"

    def disconnect_monitor(self):
        self.monitor.disconnect()
        if self.owner == "monitor":
            self.owner = None

    def monitor_closed(self):
        if self.owner == "monitor":
            self.owner = None

    def acquire(self):
        if self.owner == "operation":
            raise RuntimeError("Wait for the current operation to finish.")
        resume = None
        if self.owner == "monitor" or self.monitor.active:
            resume = self.monitor.suspend()
            if self.owner == "monitor":
                self.owner = None
        self.owner = "operation"
        return resume

    def release(self, resume):
        if self.owner == "operation":
            self.owner = None
        if not resume:
            return
        try:
            self.connect_monitor(*resume, retries=10, manual=False)
        except RuntimeError as exc:
            self.monitor.events.put(("monitor-failed", f"Could not reconnect the serial monitor. {exc}"))


APP_BG = "#f3f6f9"
HEADER_BG = "#16324f"
HEADER_MUTED = "#b7c9dc"
TEXT = "#1c2430"
MUTED = "#5c6b7a"
CONSOLE_BG = "#15202b"
CONSOLE_FG = "#d6dee8"


TEXT_SIZES = (100, 125, 150)
LIGHT = {
    "bg": APP_BG,
    "text": TEXT,
    "muted": MUTED,
    "accent": HEADER_BG,
    "tab": "#e1e8f0",
    "tab_selected": "#ffffff",
    "tab_active": "#edf2f7",
    "button": "#ffffff",
    "border": "#c5d0dc",
    "pressed": "#e6edf5",
    "hover": "#f7f9fb",
    "disabled": "#eef2f6",
    "disabled_text": "#8b98a6",
    "field": "#ffffff",
    "heading": "#e6edf5",
    "selected": "#d9e6f5",
    "status": "#e6edf5",
    "scroll": "#d5dee8",
    "canvas": "#ffffff",
}
DARK = {
    "bg": "#0f1720",
    "text": "#d6dee8",
    "muted": "#8b9bb0",
    "accent": "#79c0ff",
    "tab": "#1b2633",
    "tab_selected": "#243244",
    "tab_active": "#1f2d3d",
    "button": "#1f2b38",
    "border": "#33475c",
    "pressed": "#2a3a4c",
    "hover": "#26374a",
    "disabled": "#18212b",
    "disabled_text": "#5d6b7a",
    "field": "#16202b",
    "heading": "#1f2b38",
    "selected": "#24527f",
    "status": "#16202b",
    "scroll": "#33475c",
    "canvas": "#16202b",
}


def apply_theme(root, palette=None):
    p = palette or LIGHT
    style = ttk.Style(root)
    style.theme_use("clam")
    style.configure(".", background=p["bg"], foreground=p["text"], font=("Segoe UI", 10))
    style.configure("TFrame", background=p["bg"])
    style.configure("TLabel", background=p["bg"], foreground=p["text"], font=("Segoe UI", 10))
    style.configure("Hint.TLabel", background=p["bg"], foreground=p["muted"], font=("Segoe UI", 9))
    style.configure("TLabelframe", background=p["bg"], bordercolor=p["border"], relief="solid")
    style.configure("TLabelframe.Label", background=p["bg"], foreground=p["text"])
    style.configure("TNotebook", background=p["bg"], borderwidth=0, tabmargins=(2, 6, 2, 0))
    style.layout("Workspace.TNotebook.Tab", [])
    style.configure("Workspace.TNotebook", tabmargins=0, borderwidth=0)
    style.layout("Nav.TRadiobutton", [
        ("Radiobutton.padding", {"sticky": "nswe", "children": [
            ("Radiobutton.focus", {"sticky": "nswe", "children": [
                ("Radiobutton.label", {"sticky": "w"})]})]})])
    style.configure("Sidebar.TFrame", background=p["tab"])
    style.configure("Sidebar.TLabel", background=p["tab"], foreground=p["muted"],
                    font=("Segoe UI", 9, "bold"))
    style.configure("Nav.TRadiobutton", font=("Segoe UI", 10), padding=(10, 5),
                    background=p["tab"], foreground=p["text"], anchor="w")
    style.map("Nav.TRadiobutton", background=[("selected", "#1767ad"), ("active", p["hover"])],
              foreground=[("selected", "#ffffff")])
    style.layout("Sidebar.TButton", [
        ("Button.padding", {"sticky": "nswe", "children": [
            ("Button.focus", {"sticky": "nswe", "children": [
                ("Button.label", {"sticky": "w"})]})]})])
    style.configure("Sidebar.TButton", background=p["tab"], foreground=p["text"],
                    font=("Segoe UI", 10), padding=(10, 5), anchor="w", width=0)
    style.map("Sidebar.TButton", background=[("pressed", p["pressed"]), ("active", p["hover"])])
    style.configure(
        "TNotebook.Tab",
        background=p["tab"],
        foreground=p["text"],
        padding=(11, 7),
        font=("Segoe UI", 10),
        borderwidth=0,
    )
    style.map(
        "TNotebook.Tab",
        background=[("selected", p["tab_selected"]), ("active", p["tab_active"])],
        foreground=[("selected", p["accent"])],
    )
    # Flat controls share one focus ring and spacing across workspaces and dialogs.
    flat = [("Button.padding", {"sticky": "nswe", "children": [
        ("Button.focus", {"sticky": "nswe", "children": [
            ("Button.label", {"sticky": ""})]})]})]
    style.layout("TButton", flat)
    style.configure("Section.TLabel", font=("Segoe UI", 12, "bold"), foreground=p["accent"])
    style.configure("Column.TLabel", font=("Segoe UI", 9, "bold"), foreground=p["muted"])
    style.configure("Strip.TFrame", background=p["button"])
    style.configure("Strip.TLabel", background=p["button"], foreground=p["accent"], font=("Segoe UI", 10, "bold"))
    style.configure("TNotebook", bordercolor=p["border"], lightcolor=p["bg"], darkcolor=p["bg"], tabmargins=(0, 0, 0, 0))
    # The clam tab element paints a raised edge even in dark mode.
    # A flat, stretchable surface keeps the selected tab aligned with its peers.
    if not hasattr(root, "_flat_tabs"):
        root._flat_tabs = [tk.PhotoImage(master=root, width=6, height=6) for _ in range(3)]
        plain, selected, hover = root._flat_tabs
        style.element_create("Flat.tab", "image", plain, ("selected", selected),
                             ("active", hover), border=2, sticky="nswe")
    for image, color in zip(root._flat_tabs, (p["tab"], p["selected"], p["tab_active"])):
        image.put(color, to=(0, 0, 6, 6))
    root._flat_tabs[1].put("#3092e1", to=(0, 4, 6, 6))
    style.layout("TNotebook.Tab", [
        ("Flat.tab", {"sticky": "nswe", "children": [
            ("Notebook.padding", {"sticky": "nswe", "children": [
                ("Notebook.focus", {"sticky": "nswe", "children": [
                    ("Notebook.label", {"sticky": ""})]})]})]})])
    style.configure("TNotebook.Tab", padding=(10, 6), bordercolor=p["bg"], lightcolor=p["bg"], darkcolor=p["bg"])
    style.map("TNotebook.Tab", background=[("selected", p["selected"]), ("active", p["tab_active"])],
              foreground=[("selected", p["accent"])], expand=[("selected", (0, 0, 0, 0))])
    for key, base, fg, active, pressed, weight, pad in (
        ("TButton", p["tab"], p["text"], p["selected"], p["border"], "normal", (10, 5)),
        ("Action.TButton", p["button"], p["accent"], p["tab"], p["selected"], "normal", (8, 4)),
        ("Primary.TButton", "#1767ad", "white", "#125b9b", "#104b80", "bold", (13, 5)),
        ("Danger.TButton", "#a32f36", "white", "#b83c43", "#87242c", "bold", (11, 5)),
    ):
        style.configure(key, background=base, foreground=fg, font=("Segoe UI", 10, weight),
                        width=0, padding=pad, anchor="center")
        style.map(key, background=[("disabled", p["disabled"]), ("pressed", pressed), ("active", active)],
                  foreground=[("disabled", p["disabled_text"])])
    for name in ("TEntry", "TCombobox", "TSpinbox"):
        style.configure(
            name,
            fieldbackground=p["field"],
            foreground=p["text"],
            insertcolor=p["text"],
            bordercolor=p["border"],
            background=p["button"],
            arrowcolor=p["text"],
            lightcolor=p["field"], darkcolor=p["field"],
            padding=5 if name == "TEntry" else 4,
        )
        style.map(
            name,
            fieldbackground=[("readonly", p["field"]), ("disabled", p["disabled"])],
            foreground=[("disabled", p["disabled_text"]), ("readonly", p["text"])],
            selectbackground=[("readonly", p["field"])],
            selectforeground=[("readonly", p["text"])],
        )
    root.option_add("*TCombobox*Listbox.background", p["field"])
    root.option_add("*TCombobox*Listbox.foreground", p["text"])
    root.option_add("*TCombobox*Listbox.selectBackground", p["selected"])
    root.option_add("*TCombobox*Listbox.selectForeground", p["text"])
    style.configure(
        "Treeview",
        background=p["field"],
        fieldbackground=p["field"],
        foreground=p["text"],
        rowheight=max(26, root.winfo_pixels("21p")),
        bordercolor=p["border"], lightcolor=p["border"], darkcolor=p["border"],
        font=("Segoe UI", 10),
    )
    style.configure(
        "Treeview.Heading",
        background=p["heading"],
        foreground=p["accent"],
        font=("Segoe UI", 10, "bold"),
        relief="flat", padding=(6, 5), bordercolor=p["heading"], lightcolor=p["heading"], darkcolor=p["heading"],
    )
    style.map("Treeview", background=[("selected", p["selected"])], foreground=[("selected", p["text"])])
    style.configure("TRadiobutton", background=p["bg"], foreground=p["text"], font=("Segoe UI", 10))
    style.configure("TCheckbutton", background=p["bg"], foreground=p["text"], font=("Segoe UI", 10))
    style.map("TCheckbutton", background=[("active", p["bg"])])
    style.map("TRadiobutton", background=[("active", p["bg"])])
    style.configure("TScrollbar", background=p["scroll"], troughcolor=p["bg"], borderwidth=0)
    style.configure("TProgressbar", background="#2f81f7", troughcolor=p["heading"])
    root.configure(background=p["bg"])


def style_console(widget):
    widget.configure(
        background=CONSOLE_BG,
        foreground=CONSOLE_FG,
        insertbackground=CONSOLE_FG,
        font=("Consolas", 10),
        relief="flat",
        borderwidth=0,
        padx=10,
        pady=8,
        highlightthickness=1,
        highlightbackground="#d5dee8",
        highlightcolor="#24527f",
        selectbackground="#24527f",
        selectforeground="#ffffff",
    )


class Flasher:
    def __init__(self, root):
        self.root = root
        self.events = queue.Queue()
        self.busy = False
        self.ports = []
        self.part_rows = []
        self.saved_port = ""
        self.last_image_dir = None
        self._resume = None
        self._on_success = None
        self._close_when_idle = False
        self.job = None
        self.profiles = {}
        self.command_history = []
        self._history_index = None
        self._monitor_line_start = True
        self.device_info = {}
        self.core = sys.modules[__name__]  # feature modules reach shared helpers through app.core
        self.extra_monitors = []
        self._extra_resume = []
        self._on_done = None
        self._paused_text = []
        self.dropped_elf = None
        self.themed = []
        saved = load_settings()
        size = saved.get("text_size")
        self.text_size = tk.IntVar(value=size if type(size) is int and size in TEXT_SIZES else 100)
        self.base_scaling = float(root.tk.call("tk", "scaling"))
        root.tk.call("tk", "scaling", self.base_scaling * self.text_size.get() / 100)
        self.dark = tk.BooleanVar(value=False)
        self.palette = LIGHT
        self.session = PortSession(Monitor(self.events))
        self.readonly_widgets = []
        self.normal_widgets = []
        apply_theme(root)
        root.title(f"{APP_NAME} {APP_VERSION}")
        root.geometry("1220x960")
        root.minsize(1100, 820)
        from bench_update import Updater

        self.updater = Updater(self)
        self._build_menu()
        header = self.header = tk.Frame(root, bg=HEADER_BG, padx=16, pady=9)
        header.pack(fill="x")
        header.columnconfigure(1, weight=1)
        brand = tk.Frame(header, bg=HEADER_BG)
        brand.grid(row=0, column=0, sticky="w")
        title_row = tk.Frame(brand, bg=HEADER_BG)
        title_row.pack(fill="x")
        tk.Label(
            title_row,
            text=APP_NAME,
            bg=HEADER_BG,
            fg="#ffffff",
            font=("Segoe UI", 15, "bold"),
        ).pack(side="left")
        tk.Label(
            title_row,
            text=f"v{APP_VERSION}",
            bg=HEADER_BG,
            fg=HEADER_MUTED,
            font=("Segoe UI", 9),
        ).pack(side="left", padx=(8, 0), pady=(8, 0))
        self.current_page = tk.StringVar(value="Build & Upload")
        tk.Label(brand, textvariable=self.current_page, bg=HEADER_BG, fg=HEADER_MUTED,
                 font=("Segoe UI", 10), anchor="w").pack(fill="x")
        self._build_device_bar(header)
        body = ttk.Frame(root)
        body.pack(fill="both", expand=True)
        outer = self.workspace = ttk.Frame(body, padding=(12, 12, 12, 8))
        outer.pack(fill="both", expand=True)
        self.notebook = ttk.Notebook(outer, style="Workspace.TNotebook", takefocus=False)
        self.notebook.pack(fill="x", pady=(0, 8))
        self.notebook.bind("<<NotebookTabChanged>>", self.fit_notebook)
        self._build_build_tab()
        self._build_flash_tab()
        self._build_monitor_tab()
        self._build_feature_tabs()
        self.projects = bench_projects.Projects(self)
        self.navigation = bench_projects.Navigation(self, body)
        self.decorate_actions()
        self.tool_label = ttk.Frame(outer, style="Strip.TFrame", padding=(9, 3))
        self.tool_label.pack(fill="x")
        ttk.Label(self.tool_label, text="Tool output", style="Strip.TLabel").pack(side="left")
        self.output_actions = {}
        for title, callback in (("Clear", self.clear_log), ("Save", self.save_output), ("Copy", self.copy_output)):
            control = ttk.Button(self.tool_label, text=title, style="Action.TButton", command=callback)
            control.pack(side="right", padx=2)
            self.output_actions[title] = bench_icons.decorate(control, title, self.palette["accent"])
        self.clear_output_button = self.output_actions["Clear"]
        self.tool_frame = ttk.Frame(outer)
        self.tool_frame.pack(fill="both", expand=True)
        log_frame = self.tool_frame
        self.log = tk.Text(log_frame, state="disabled", wrap="word", height=8)
        style_console(self.log)
        log_scroll = ttk.Scrollbar(log_frame, command=self.log.yview)
        self.log.configure(yscrollcommand=log_scroll.set)
        self.theme_widget(self.log, highlightbackground="border")
        self.log.pack(side="left", fill="both", expand=True)
        log_scroll.pack(side="right", fill="y")
        status_bar = tk.Frame(root, bg="#e6edf5")
        # Packed at the bottom before the content, so a tall tab can never push it off the window.
        status_bar.pack(fill="x", side="bottom", before=body)
        self.status_bar = status_bar
        self.activity = ttk.Progressbar(status_bar, mode="indeterminate", length=95)
        self.theme_widget(status_bar, bg="status")
        # Not registered with _remember: it is the one control that works while busy.
        self.cancel_button = ttk.Button(
            status_bar, text="Cancel", style="Danger.TButton", command=self.cancel_operation, state="disabled"
        )
        self.cancel_button.pack(side="right", padx=(0, 16), pady=4)
        self.status = tk.Label(
            status_bar,
            text="Select the bench controller port. The monitor releases it during upload, flash, erase, backup, and restore.",
            bg="#e6edf5",
            fg=TEXT,
            anchor="w",
            justify="left",
            font=("Segoe UI", 9),
            padx=16,
            pady=8,
            wraplength=820,
        )
        self.status.pack(side="left", fill="x", expand=True)
        self.theme_widget(self.status, bg="status", fg="text")
        self._apply_settings(saved)
        self._bind_shortcuts()
        root.protocol("WM_DELETE_WINDOW", self.close)
        root.after(10, self.fit_notebook)
        root.after(50, self.refresh_ports)
        root.after(50, lambda: self.locate_platformio(silent=True))
        root.after(75, self.poll)
        root.after(1500, self.watch_ports)
        root.after(200, self._enable_drop)
        # At most once a day, in the background, a few seconds after the window opens.
        root.after(4000, self.updater.startup_check)

    def _build_feature_tabs(self):
        # Imported here so the core of this module stays importable on its own (tests, esptool helpers).
        from bench_batch import BatchTab
        from bench_device import DeviceTab
        from bench_library import LibraryTab
        from bench_nvs import ConfigTab
        from bench_ota import OtaTab
        from bench_plot import GraphTab
        from bench_tests import TestsTab

        self.graph_tab = GraphTab(self.notebook, self)
        self.tests_tab = TestsTab(self.notebook, self)
        self.batch_tab = BatchTab(self.notebook, self)
        self.config_tab = ConfigTab(self.notebook, self)
        self.ota_tab = OtaTab(self.notebook, self)
        self.library_tab = LibraryTab(self.notebook, self)
        self.device_tab = DeviceTab(self.notebook, self)
        self.theme_widget(self.tests_tab.verdict, bg="bg")
        self.theme_widget(self.batch_tab.banner, bg="bg")
        self.theme_widget(self.device_tab.map, background="canvas")
        # Tabs that fill the window and hide Tool output.
        self.full_tabs = {str(self.monitor_tab), str(self.graph_tab.frame), str(self.tests_tab.frame)}

    def theme_widget(self, widget, **options):
        """Keep a plain Tk widget's colours (option=palette key) in step with the theme."""
        self.themed.append((widget, options))
        widget.configure(**{option: self.palette[key] for option, key in options.items()})

    def text_size_changed(self):
        messagebox.showinfo(APP_NAME, "The new text size is used after you restart Bench Flasher.")

    def set_theme(self, dark=None):
        if dark is not None:
            self.dark.set(dark)
        self.palette = DARK if self.dark.get() else LIGHT
        apply_theme(self.root, self.palette)
        self.navigation.refresh_icons()
        for title, widget in self.output_actions.items():
            bench_icons.decorate(widget, title, self.palette["accent"])
        self.decorate_actions()
        editor = getattr(self, "mcu_editor", None)
        if editor and editor.win.winfo_exists():
            editor.theme()
        for widget, options in list(self.themed):
            try:
                widget.configure(**{option: self.palette[key] for option, key in options.items()})
            except tk.TclError:
                self.themed.remove((widget, options))
        self.device_tab.draw_map()

    def _bind_shortcuts(self):
        self.root.bind("<Control-b>", lambda event: self.navigation.toggle())
        def key(handler):
            def run(_event=None):
                handler()
                return "break"
            return run

        self.root.bind("<F5>", key(self.start_build))
        self.root.bind("<F6>", key(self.start_upload_only))
        self.root.bind("<F7>", key(self.start_upload))
        self.root.bind("<F8>", key(self.start_flash))
        self.root.bind("<Control-l>", key(self.clear_current_output))
        self.root.bind("<Control-L>", key(self.clear_current_output))

    def copy_output(self):
        text = self.log.get("1.0", "end-1c")
        if text:
            self.root.clipboard_clear()
            self.root.clipboard_append(text)

    def save_output(self):
        path = filedialog.asksaveasfilename(parent=self.root, title="Save tool output",
            defaultextension=".log", filetypes=[("Log", "*.log"), ("Text", "*.txt")])
        if path:
            try:
                Path(path).write_text(self.log.get("1.0", "end-1c"), encoding="utf-8")
            except OSError as exc:
                messagebox.showerror("Save tool output", str(exc), parent=self.root)

    def clear_current_output(self):
        if self.notebook.select() == str(self.monitor_tab):
            self.clear_monitor()
        else:
            self.clear_log()

    def fit_notebook(self, _event=None):
        if hasattr(self, "navigation"):
            self.navigation.sync()
        selected = self.notebook.select()
        if not selected:
            return
        self.current_page.set(self.notebook.tab(selected, "text"))
        monitor = selected in getattr(self, "full_tabs", {str(self.monitor_tab)})
        if monitor:
            if self.tool_frame.winfo_manager():
                self.tool_label.pack_forget()
                self.tool_frame.pack_forget()
            self.notebook.pack_configure(fill="both", expand=True)
        else:
            self.notebook.pack_configure(fill="x", expand=False)
            if not self.tool_frame.winfo_manager():
                self.tool_label.pack(fill="x")
                self.tool_frame.pack(fill="both", expand=True)
        tab = self.notebook.nametowidget(selected)
        tab.update_idletasks()
        wanted = max(tab.winfo_reqheight() + 28, 220)
        top = self.notebook.winfo_rooty() - self.root.winfo_rooty()
        reserve = self.status_bar.winfo_reqheight() + (16 if monitor else 150)
        room = self.root.winfo_height() - top - reserve
        if room > 260:
            wanted = room if monitor else min(wanted, room)
        self.notebook.configure(height=wanted)

    def decorate_actions(self):
        icons = {
            "Build": "Build", "Build & Upload": "Build & Upload", "Upload": "Build & Upload",
            "Flash": "Flash", "Refresh": "Refresh", "Save log": "Save", "Send": "Run",
            "Browse BINs": "Firmware library", "Open folder": "Open", "Load file": "Open",
            "Add file": "New", "Detect": "Device details", "Backup": "Save", "Restore": "Undo",
            "Export CSV": "Export", "Run tests": "Run", "Save report": "Report",
            "Start": "Run", "Refresh ports": "Refresh", "Load CSV": "Open", "Save CSV": "Save",
            "Write to board": "Flash", "Upload over Wi-Fi": "Wi-Fi OTA", "Find boards": "Refresh",
            "Add current build": "Build", "Add files": "Open", "Read board": "Device details",
            "Flash selected": "Flash", "Read from board": "Device details", "Load partitions.bin": "Open",
            "Add folder": "Open", "Save current": "Save", "Open": "Open",
        }
        def visit(parent):
            for widget in parent.winfo_children():
                if isinstance(widget, ttk.Button):
                    name = icons.get(widget.cget("text"))
                    if name:
                        color = "#ffffff" if widget.cget("style") == "Primary.TButton" else self.palette["accent"]
                        bench_icons.decorate(widget, name, color)
                elif not isinstance(widget, tk.Toplevel):
                    visit(widget)
        visit(self.header)
        visit(self.notebook)

    def _remember(self, widget, readonly=False):
        if readonly:
            self.readonly_widgets.append(widget)
        else:
            self.normal_widgets.append(widget)
        return widget

    def _build_device_bar(self, parent):
        bar = tk.Frame(parent, bg=HEADER_BG)
        bar.grid(row=0, column=1, sticky="ew", padx=(32, 0))
        bar.columnconfigure(1, weight=1)
        def label(text):
            return tk.Label(bar, text=text, bg=HEADER_BG, fg="white", font=("Segoe UI", 10))

        label("Serial port").grid(row=0, column=0, sticky="w")
        self.port_value = tk.StringVar(self.root)
        self.port = self._remember(ttk.Combobox(bar, textvariable=self.port_value, state="readonly", width=24), readonly=True)
        self.port.grid(row=0, column=1, sticky="ew", padx=8)
        self.refresh_button = self._remember(ttk.Button(bar, text="Refresh", command=self.refresh_ports))
        self.refresh_button.grid(row=0, column=2, sticky="e")
        label("Chip").grid(row=0, column=3, sticky="w", padx=(16, 0))
        self.chip = self._remember(ttk.Combobox(bar, state="readonly", width=12, values=CHIPS), readonly=True)
        self.chip.set("auto")
        self.chip.grid(row=0, column=4, sticky="e", padx=(8, 0))
        label("Flash baud").grid(row=0, column=5, sticky="w", padx=(16, 0))
        self.flash_baud = self._remember(
            ttk.Combobox(bar, state="readonly", width=10, values=FLASH_BAUDS),
            readonly=True,
        )
        self.flash_baud.set(DEFAULT_FLASH_BAUD)
        self.flash_baud.grid(row=0, column=6, sticky="e", padx=(8, 0))

        def position(event):
            # Keep the controls in the header even when large display fonts require a second line.
            brand = parent.grid_slaves(row=0, column=0)[0]
            wrap = event.width < brand.winfo_reqwidth() + bar.winfo_reqwidth() + 68
            if wrap != bool(bar.grid_info()["row"]):
                bar.grid_configure(row=int(wrap), column=0 if wrap else 1, columnspan=2 if wrap else 1,
                                   padx=0 if wrap else (32, 0), pady=(8, 0) if wrap else 0)

        parent.bind("<Configure>", position)

    def open_shell(self):
        from bench_shell import ShellWindow
        if self.shell_window is None:
            self.shell_window = ShellWindow(self)
        self.shell_window.win.deiconify()
        self.shell_window.win.lift()
        self.shell_window.entry.focus_set()

    def _build_menu(self):
        self.shell_window = None
        menubar = tk.Menu(self.root)
        file_menu = tk.Menu(menubar, tearoff=False)
        file_menu.add_command(label="Open flash history", command=self.open_history)
        file_menu.add_command(label="Open log folder", command=self.open_log_folder)
        file_menu.add_separator()
        file_menu.add_command(label="Exit", command=self.close)
        menubar.add_cascade(label="File", menu=file_menu)
        view_menu = tk.Menu(menubar, tearoff=False)
        view_menu.add_checkbutton(label="Dark theme", variable=self.dark, command=self.set_theme)
        text_menu = tk.Menu(view_menu, tearoff=False)
        for size in TEXT_SIZES:
            text_menu.add_radiobutton(label=f"{size} %", value=size, variable=self.text_size, command=self.text_size_changed)
        view_menu.add_cascade(label="Text size", menu=text_menu)
        view_menu.add_command(label="New serial monitor window", command=self.new_monitor_window)
        menubar.add_cascade(label="View", menu=view_menu)
        help_menu = tk.Menu(menubar, tearoff=False)
        help_menu.add_command(
            label="Keyboard shortcuts",
            command=lambda: messagebox.showinfo(
                "Keyboard shortcuts",
                "F5  Build\nF6  Upload (no build)\nF7  Build & Upload\nF8  Flash\n"
                "Ctrl+F  Find in the serial monitor\nCtrl+L  Clear the current output\n\n"
                "Drop files on the window: a merged .bin, separate .bin files, flasher_args.json, "
                "a test plan .json, an NVS .csv, a firmware .elf, partitions.bin, or a project folder.",
                parent=self.root,
            ),
        )
        help_menu.add_separator()
        help_menu.add_command(label="Check for updates", command=lambda: self.updater.check(manual=True))
        help_menu.add_checkbutton(label="Check for updates automatically", variable=self.updater.auto_check)
        help_menu.add_separator()
        help_menu.add_command(label=f"About {APP_NAME}", command=self.show_about)
        menubar.add_cascade(label="Help", menu=help_menu)
        self.root.configure(menu=menubar)

    def _build_build_tab(self):
        tab = ttk.Frame(self.notebook, padding=12)
        tab.columnconfigure(1, weight=1)
        self.notebook.add(tab, text="Build & Upload")
        ttk.Label(tab, text="Profile").grid(row=0, column=0, sticky="w", pady=4)
        self.profile = self._remember(ttk.Combobox(tab, state="readonly"), readonly=True)
        self.profile.grid(row=0, column=1, sticky="ew", padx=8, pady=4)
        self.profile.bind("<<ComboboxSelected>>", lambda _event: self.apply_profile(self.profile.get()))
        profile_buttons = ttk.Frame(tab)
        profile_buttons.grid(row=0, column=2, sticky="e", pady=4)
        self.save_profile_button = self._remember(
            ttk.Button(profile_buttons, text="Save profile", command=self.save_profile)
        )
        self.save_profile_button.pack(side="left")
        self.delete_profile_button = self._remember(
            ttk.Button(profile_buttons, text="Delete", command=self.delete_profile)
        )
        self.delete_profile_button.pack(side="left", padx=(4, 0))
        ttk.Label(tab, text="Project").grid(row=1, column=0, sticky="w", pady=4)
        self.project_path = self._remember(ttk.Entry(tab))
        self.project_path.grid(row=1, column=1, sticky="ew", padx=8, pady=4)
        self.project_button = self._remember(
            ttk.Button(tab, text="Browse", command=self.browse_project)
        )
        self.project_button.grid(row=1, column=2, sticky="e", pady=4)
        ttk.Label(tab, text="Environment").grid(row=2, column=0, sticky="w", pady=4)
        self.environment = self._remember(ttk.Combobox(tab, state="readonly"), readonly=True)
        self.environment.grid(row=2, column=1, sticky="ew", padx=8, pady=4)
        ttk.Label(tab, text="PlatformIO").grid(row=3, column=0, sticky="w", pady=4)
        self.pio_path = self._remember(ttk.Entry(tab))
        self.pio_path.grid(row=3, column=1, sticky="ew", padx=8, pady=4)
        self.pio_button = self._remember(ttk.Button(tab, text="Browse", command=self.browse_pio))
        self.pio_button.grid(row=3, column=2, sticky="e", pady=4)
        self.pio_hint = ttk.Label(
            tab, text="Looking for PlatformIO…", style="Hint.TLabel", wraplength=760, justify="left"
        )
        self.pio_hint.grid(row=4, column=0, columnspan=3, sticky="w", pady=(4, 8))
        actions = ttk.Frame(tab)
        actions.grid(row=5, column=0, columnspan=3, sticky="w")
        self.build_button = self._remember(ttk.Button(actions, text="Build", command=self.start_build))
        self.build_button.pack(side="left")
        self.upload_only_button = self._remember(
            ttk.Button(actions, text="Upload", command=self.start_upload_only)
        )
        self.upload_only_button.pack(side="left", padx=(8, 0))
        self.upload_button = self._remember(
            ttk.Button(actions, text="Build & Upload", style="Primary.TButton", command=self.start_upload)
        )
        self.upload_button.pack(side="left", padx=(8, 0))
        for label, callback in (
            ("Build & pick OTA BIN", lambda: self._start_platformio(False, pick_ota=True)),
            ("Browse BINs", self.browse_bins),
        ):
            self._remember(ttk.Button(actions, text=label, command=callback)).pack(side="left", padx=(8, 0))
        self.monitor_after_upload = tk.BooleanVar(value=False)
        self.monitor_after_check = self._remember(
            ttk.Checkbutton(
                tab, text="Open monitor after COM upload", variable=self.monitor_after_upload
            )
        )
        self.monitor_after_check.grid(row=6, column=1, columnspan=2, sticky="e", pady=(8, 0))
        self.project_upload = tk.BooleanVar(value=False)
        self._remember(ttk.Checkbutton(
            tab, text="Use project uploader (ignore COM and baud)", variable=self.project_upload
        )).grid(row=6, column=0, columnspan=2, sticky="w", pady=(8, 0))
        ttk.Label(
            tab,
            text=(
                "Choose a PlatformIO environment. Upload reuses its last build. For probes, USB or network uploads, "
                "use the project uploader and configure the destination in platformio.ini. "
                "Build & pick OTA BIN opens ArduinoOTA after you choose an application image."
            ),
            style="Hint.TLabel",
            wraplength=860,
            justify="left",
        ).grid(row=7, column=0, columnspan=3, sticky="w", pady=(12, 0))

    def _build_flash_tab(self):
        tab = ttk.Frame(self.notebook, padding=12)
        tab.columnconfigure(1, weight=1)
        self.notebook.add(tab, text="Flash from Files")
        self.flash_tab = tab
        self.flash_mode = tk.StringVar(value="merged")
        modes = ttk.Frame(tab)
        ttk.Label(modes, text="ESP only").pack(side="left", padx=(0, 8))
        modes.grid(row=0, column=0, columnspan=3, sticky="w", pady=(0, 4))
        self.merged_mode = self._remember(
            ttk.Radiobutton(modes, text="Merged image at 0x0", value="merged", variable=self.flash_mode)
        )
        self.merged_mode.pack(side="left")
        self.parts_mode = self._remember(
            ttk.Radiobutton(modes, text="Separate files", value="parts", variable=self.flash_mode)
        )
        self.parts_mode.pack(side="left", padx=(12, 0))
        ttk.Label(tab, text="Merged image").grid(row=1, column=0, sticky="w", pady=4)
        self.image_path = self._remember(ttk.Entry(tab))
        self.image_path.grid(row=1, column=1, sticky="ew", padx=8, pady=4)
        image_buttons = ttk.Frame(tab)
        image_buttons.grid(row=1, column=2, sticky="e")
        self.load_button = self._remember(ttk.Button(image_buttons, text="Load file", command=self.load_file))
        self.load_button.pack(side="left")
        self.folder_button = self._remember(
            ttk.Button(image_buttons, text="Open folder", command=self.open_folder)
        )
        self.folder_button.pack(side="left", padx=(4, 0))
        files = ttk.Frame(tab)
        files.grid(row=2, column=0, columnspan=3, sticky="nsew", pady=(8, 4))
        files.columnconfigure(0, weight=1)
        tab.rowconfigure(2, weight=1)
        self.files = ttk.Treeview(files, columns=("address", "file"), show="headings", height=5)
        self.files.heading("address", text="Address")
        self.files.heading("file", text="File")
        self.files.column("address", width=110, stretch=False)
        self.files.column("file", width=640, stretch=True)
        file_scroll = ttk.Scrollbar(files, command=self.files.yview)
        self.files.configure(yscrollcommand=file_scroll.set)
        self.files.grid(row=0, column=0, sticky="nsew")
        file_scroll.grid(row=0, column=1, sticky="ns")
        file_buttons = ttk.Frame(tab)
        file_buttons.grid(row=3, column=0, columnspan=3, sticky="w")
        self.add_button = self._remember(ttk.Button(file_buttons, text="Add file", command=self.add_flash_file))
        self.add_button.pack(side="left")
        self.remove_button = self._remember(ttk.Button(file_buttons, text="Remove", command=self.remove_flash_file))
        self.remove_button.pack(side="left", padx=(4, 0))
        self.import_button = self._remember(
            ttk.Button(file_buttons, text="Import manifest", command=self.import_manifest)
        )
        self.import_button.pack(side="left", padx=(4, 0))
        ttk.Label(tab, text="Device").grid(row=4, column=0, sticky="w", pady=4)
        size_row = ttk.Frame(tab)
        size_row.grid(row=4, column=1, columnspan=2, sticky="ew", padx=8, pady=4)
        size_row.columnconfigure(0, weight=1)
        self.flash_size_value = ttk.Label(size_row, text="Not detected", wraplength=640, justify="left")
        self.flash_size_value.grid(row=0, column=0, sticky="w")
        self.detect_button = self._remember(ttk.Button(size_row, text="Detect", command=self.detect_flash))
        self.detect_button.grid(row=0, column=1, sticky="e", padx=(12, 0))
        ttk.Label(tab, text="Backup folder").grid(row=5, column=0, sticky="w", pady=4)
        self.backup_folder = self._remember(ttk.Entry(tab))
        self.backup_folder.grid(row=5, column=1, sticky="ew", padx=8, pady=4)
        backup_buttons = ttk.Frame(tab)
        backup_buttons.grid(row=5, column=2, sticky="e")
        self.backup_dir_button = self._remember(
            ttk.Button(backup_buttons, text="Select folder", command=self.select_backup_folder)
        )
        self.backup_dir_button.pack(side="left")
        self.backup_button = self._remember(ttk.Button(backup_buttons, text="Backup", command=self.start_backup))
        self.backup_button.pack(side="left", padx=(4, 0))
        ttk.Label(tab, text="Restore file").grid(row=6, column=0, sticky="w", pady=4)
        self.restore_file = self._remember(ttk.Entry(tab))
        self.restore_file.grid(row=6, column=1, sticky="ew", padx=8, pady=4)
        self.restore_load_button = self._remember(
            ttk.Button(tab, text="Load backup", command=self.load_backup)
        )
        self.restore_load_button.grid(row=6, column=2, sticky="e")
        options = ttk.Frame(tab)
        options.grid(row=7, column=0, columnspan=3, sticky="w", pady=(8, 0))
        self.erase_before_flash = tk.BooleanVar(value=False)
        self.erase_before_check = self._remember(
            ttk.Checkbutton(options, text="Erase all flash before writing", variable=self.erase_before_flash)
        )
        self.erase_before_check.pack(side="left")
        self.verify_after_flash = tk.BooleanVar(value=True)
        self.verify_after_check = self._remember(
            ttk.Checkbutton(options, text="Verify by reading back after writing", variable=self.verify_after_flash)
        )
        self.verify_after_check.pack(side="left", padx=(16, 0))
        self.warn_downgrade = tk.BooleanVar(value=False)
        self.warn_downgrade_check = self._remember(
            ttk.Checkbutton(options, text="Warn before flashing an older version", variable=self.warn_downgrade)
        )
        self.warn_downgrade_check.pack(side="left", padx=(16, 0))
        actions = ttk.Frame(tab)
        actions.grid(row=8, column=0, columnspan=3, sticky="w", pady=(8, 0))
        self.restore_button = self._remember(ttk.Button(actions, text="Restore", command=self.start_restore))
        self.restore_button.pack(side="left")
        self.erase_button = self._remember(
            ttk.Button(actions, text="Erase", style="Danger.TButton", command=self.start_erase)
        )
        self.erase_button.pack(side="left", padx=(4, 0))
        self.flash_button = self._remember(
            ttk.Button(actions, text="Flash", style="Primary.TButton", command=self.start_flash)
        )
        self.flash_button.pack(side="left", padx=(4, 0))
        ttk.Label(
            tab,
            text=(
                "A merged image is checked, then written at 0x0. Separate files are written only at the "
                "addresses shown above. Backup is optional. Erase is a separate full-chip erase. "
                "Backup and restore use the flash size reported by the connected device. "
                "Detect reads the chip, MAC address, and flash size without writing anything."
            ),
            style="Hint.TLabel",
            wraplength=860,
            justify="left",
        ).grid(row=9, column=0, columnspan=3, sticky="w", pady=(12, 0))

    def _build_monitor_tab(self):
        tab = ttk.Frame(self.notebook, padding=12)
        tab.columnconfigure(1, weight=1)
        tab.rowconfigure(2, weight=1)
        self.notebook.add(tab, text="Serial Monitor")
        self.monitor_tab = tab
        controls = ttk.Frame(tab)
        controls.grid(row=0, column=0, columnspan=2, sticky="ew", pady=(0, 8))
        ttk.Label(controls, text="Baud").pack(side="left")
        self.baud_value = tk.StringVar(self.root)
        self.ending_value = tk.StringVar(self.root)
        self.baud = self._remember(
            ttk.Combobox(controls, state="readonly", textvariable=self.baud_value, width=10, values=BAUD_RATES),
            readonly=True,
        )
        self.baud.set("115200")
        self.baud.pack(side="left", padx=(8, 12))
        ttk.Label(controls, text="Line ending").pack(side="left")
        self.ending = self._remember(
            ttk.Combobox(controls, state="readonly", textvariable=self.ending_value, width=8, values=tuple(ENDINGS)),
            readonly=True,
        )
        self.ending.set("LF")
        self.ending.pack(side="left", padx=(8, 12))
        self.connect_button = self._remember(
            ttk.Button(controls, text="Connect", style="Primary.TButton", command=self.connect_clicked)
        )
        self.connect_button.pack(side="left")
        self.disconnect_button = self._remember(
            ttk.Button(controls, text="Disconnect", command=self.disconnect_clicked)
        )
        self.disconnect_button.pack(side="left", padx=(4, 12))
        self.clear_button = self._remember(ttk.Button(controls, text="Clear", command=self.clear_monitor))
        self.clear_button.pack(side="left")
        self.save_log_button = self._remember(ttk.Button(controls, text="Save log", command=self.save_monitor))
        self.save_log_button.pack(side="left", padx=(4, 0))
        self.reset_button = self._remember(ttk.Button(controls, text="Reset board", command=self.reset_board))
        self.reset_button.pack(side="left", padx=(12, 0))
        self.auto_reconnect = tk.BooleanVar(value=True)
        # View tools: none of these touch the port, so they stay usable while busy.
        view = ttk.Frame(tab)
        view.grid(row=1, column=0, columnspan=2, sticky="ew", pady=(0, 8))
        ttk.Checkbutton(view, text="Reconnect", variable=self.auto_reconnect,
                        command=self._auto_reconnect_changed).pack(side="left", padx=(0, 10))
        self.timestamps = tk.BooleanVar(value=False)
        ttk.Checkbutton(view, text="Timestamps", variable=self.timestamps).pack(side="left")
        self.autoscroll = tk.BooleanVar(value=True)
        ttk.Checkbutton(view, text="Auto-scroll", variable=self.autoscroll).pack(side="left", padx=(12, 0))
        self.monitor_paused = tk.BooleanVar(value=False)
        ttk.Checkbutton(view, text="Pause", variable=self.monitor_paused, command=self._pause_changed).pack(
            side="left", padx=(12, 0)
        )
        ttk.Label(view, text="Find").pack(side="left", padx=(20, 6))
        self.find_entry = ttk.Entry(view, width=15)
        self.find_entry.pack(side="left")
        self.find_entry.bind("<Return>", lambda _event: self.find_next())
        self.find_entry.bind("<Shift-Return>", lambda _event: self.find_next(backwards=True))
        ttk.Button(view, text="Next", command=self.find_next).pack(side="left", padx=(4, 0))
        ttk.Button(view, text="Previous", command=lambda: self.find_next(backwards=True)).pack(
            side="left", padx=(4, 0)
        )
        ttk.Button(view, text="Decode crash", command=self.decode_crash).pack(side="right")
        monitor_frame = ttk.Frame(tab)
        monitor_frame.grid(row=2, column=0, columnspan=2, sticky="nsew")
        monitor_frame.rowconfigure(0, weight=1)
        monitor_frame.columnconfigure(0, weight=1)
        self.monitor_log = tk.Text(monitor_frame, state="disabled", wrap="word", height=10)
        style_console(self.monitor_log)
        self.monitor_log.tag_configure("error", foreground="#ff7b72")
        self.monitor_log.tag_configure("warn", foreground="#e3b341")
        self.monitor_log.tag_configure("sent", foreground="#79c0ff")
        self.monitor_log.tag_configure("found", background="#e3b341", foreground="#15202b")
        self.monitor_log.tag_raise("found")
        monitor_scroll = ttk.Scrollbar(monitor_frame, command=self.monitor_log.yview)
        self.monitor_log.configure(yscrollcommand=monitor_scroll.set)
        self.monitor_log.grid(row=0, column=0, sticky="nsew")
        monitor_scroll.grid(row=0, column=1, sticky="ns")
        send_row = ttk.Frame(tab)
        send_row.grid(row=3, column=0, columnspan=2, sticky="ew", pady=(8, 0))
        send_row.columnconfigure(0, weight=1)
        self.command = self._remember(ttk.Entry(send_row))
        self.command.grid(row=0, column=0, sticky="ew")
        self.command.bind("<Return>", lambda _event: self.send_command())
        self.command.bind("<Up>", lambda _event: self.recall_command(-1))
        self.command.bind("<Down>", lambda _event: self.recall_command(1))
        self.root.bind("<Control-f>", self.focus_find)
        self.send_button = self._remember(
            ttk.Button(send_row, text="Send", style="Primary.TButton", command=self.send_command)
        )
        self.send_button.grid(row=0, column=1, padx=(8, 0))
        self.send_file_button = self._remember(ttk.Button(send_row, text="Send file", command=self.send_file))
        self.send_file_button.grid(row=0, column=2, padx=(4, 0))

    def _apply_settings(self, data):
        self.pico_sdk=str(data.get("pico_sdk") or "")
        self.picotool=str(data.get("picotool") or "")
        width = data.get("mcu_code_width")
        self.mcu_code_width = width if type(width) is int and width >= 340 else 0
        self.mcu_editor_path = str(data.get("mcu_editor") or "")
        self.mcu_editor_new = data.get("mcu_editor_new") is True
        recent = data.get("mcu_recent", [])
        self.mcu_recent = [p for p in recent if isinstance(p, str)][:8] if isinstance(recent, list) else []
        self.saved_port = str(data.get("port") or "")
        chip = str(data.get("chip") or "auto")
        if chip in CHIPS:
            self.chip.set(chip)
        baud = str(data.get("baud") or "115200")
        if baud in BAUD_RATES:
            self.baud.set(baud)
        flash_baud = str(data.get("flash_baud") or DEFAULT_FLASH_BAUD)
        if flash_baud in FLASH_BAUDS:
            self.flash_baud.set(flash_baud)
        ending = str(data.get("ending") or "LF")
        if ending in ENDINGS:
            self.ending.set(ending)
        for widget, key in (
            (self.pio_path, "pio"),
            (self.project_path, "project"),
            (self.backup_folder, "backup_folder"),
            (self.restore_file, "restore_file"),
            (self.image_path, "image"),
        ):
            value = str(data.get(key) or "")
            if value:
                widget.insert(0, value)
        project = self.project_path.get().strip()
        if project and (Path(project) / "platformio.ini").is_file():
            try:
                envs = project_environments(project)
            except (OSError, ValueError):
                envs = []
            if envs:
                self.environment.configure(values=envs)
                saved_env = str(data.get("env") or "")
                self.environment.set(saved_env if saved_env in envs else envs[0])
        profiles = data.get("profiles")
        if isinstance(profiles, dict):
            self.profiles = {str(name): value for name, value in profiles.items() if isinstance(value, dict)}
        self.refresh_profiles(str(data.get("profile") or ""))
        history = data.get("command_history")
        if isinstance(history, list):
            self.command_history = [str(item) for item in history][-COMMAND_HISTORY_LIMIT:]
        for variable, key in (
            (self.monitor_after_upload, "monitor_after_upload"),
            (self.erase_before_flash, "erase_before_flash"),
            (self.verify_after_flash, "verify_after_flash"),
            (self.timestamps, "timestamps"),
            (self.autoscroll, "autoscroll"),
            (self.auto_reconnect, "auto_reconnect"),
            (self.warn_downgrade, "warn_downgrade"),
        ):
            if isinstance(data.get(key), bool):
                variable.set(data[key])
        self.session.monitor.auto_reconnect = self.auto_reconnect.get()
        for tab, key in self._stateful_tabs():
            state = data.get(key)
            if isinstance(state, dict):
                try:
                    tab.restore(state)
                except (tk.TclError, TypeError, ValueError, KeyError):
                    log.warning("Could not restore saved %s settings", key)
        if data.get("dark") is True:
            self.set_theme(True)

    def _stateful_tabs(self):
        return (
            (self.navigation, "sidebar"),
            (self.projects, "projects"),
            (self.graph_tab, "graph"),
            (self.tests_tab, "tests"),
            (self.batch_tab, "batch"),
            (self.config_tab, "board_config"),
            (self.ota_tab, "ota"),
            (self.updater, "updates"),
        )

    def current_settings(self):
        tabs = {key: tab.state() for tab, key in self._stateful_tabs()}
        return {
            **tabs,
            "dark": self.dark.get(),
            "text_size": self.text_size.get(),
            "auto_reconnect": self.auto_reconnect.get(),
            "warn_downgrade": self.warn_downgrade.get(),
            "profiles": self.profiles,
            "mcu_recent": self.mcu_recent,
            "mcu_code_width": self.mcu_code_width,
            "mcu_editor": self.mcu_editor_path,
            "mcu_editor_new": self.mcu_editor_new,
            "pico_sdk": self.pico_sdk,
            "picotool": self.picotool,
            "profile": self.profile.get(),
            "command_history": self.command_history,
            "monitor_after_upload": self.monitor_after_upload.get(),
            "erase_before_flash": self.erase_before_flash.get(),
            "verify_after_flash": self.verify_after_flash.get(),
            "timestamps": self.timestamps.get(),
            "autoscroll": self.autoscroll.get(),
            "port": self.selected_port(),
            "chip": self.chip.get(),
            "baud": self.baud.get(),
            "flash_baud": self.flash_baud.get(),
            "ending": self.ending.get(),
            "pio": self.pio_path.get().strip(),
            "project": self.project_path.get().strip(),
            "env": self.environment.get().strip(),
            "backup_folder": self.backup_folder.get().strip(),
            "restore_file": self.restore_file.get().strip(),
            "image": self.image_path.get().strip(),
        }

    def set_busy(self, busy):
        self.busy = busy
        readonly = "disabled" if busy else "readonly"
        normal = "disabled" if busy else "normal"
        for widget in self.readonly_widgets:
            widget.configure(state=readonly)
        for widget in self.normal_widgets:
            widget.configure(state=normal)
        self.cancel_button.configure(state="normal" if busy else "disabled")
        if busy:
            self.activity.pack(side="right", padx=8, before=self.status)
            self.activity.start(18)
        else:
            self.activity.stop()
            self.activity.pack_forget()
        editor = getattr(self, "mcu_editor", None)
        if editor and editor.win.winfo_exists():
            editor.set_busy(busy)

    def close(self):
        if self.busy:
            if self._close_when_idle:
                return
            if not messagebox.askyesno(
                "Operation in progress",
                f"{self.job.title if self.job else 'An operation'} is still running.\n\n"
                "Cancel it and exit? A cancelled flash or upload can leave the board without working "
                "firmware until you flash it again.",
                parent=self.root,
            ):
                return
            self._close_when_idle = True
            self.cancel_operation(confirm=False)
            return
        if getattr(self, "mcu_editor", None) and self.mcu_editor.win.winfo_exists():
            if not self.mcu_editor.discard():
                return
        if self.shell_window and not self.shell_window.close():
            return
        self.session.disconnect_monitor()
        save_settings(self.current_settings())
        for window in list(self.extra_monitors):
            window.close()
        if self.tests_tab.running:
            self.tests_tab.stop()
        log.info("%s closed", APP_NAME)
        editor = getattr(self, "mcu_editor", None)
        if editor and editor.win.winfo_exists():
            editor.end_draft()  # The user already answered the save question.
        self.root.destroy()

    def cancel_operation(self, confirm=True):
        job = self.job
        if not self.busy or job is None or job.cancelled:
            return
        if confirm and not messagebox.askyesno(
            "Cancel",
            f"Stop {job.title}?\n\nStopping a flash, upload, erase, or restore part way can leave the board "
            "without working firmware until you flash it again.",
            parent=self.root,
        ):
            return
        log.info("Cancel requested for %s", job.title)
        self.append_log(f"\nCancelling {job.title}…\n")
        self.status.configure(text=f"Cancelling {job.title}…")
        self.cancel_button.configure(state="disabled")
        editor = getattr(self, "mcu_editor", None)
        if editor and editor.win.winfo_exists():
            editor.actions["Cancel"].state(["disabled"])
        threading.Thread(target=job.cancel, daemon=True).start()

    def append_text(self, widget, segments, limit=200_000, follow=True):
        """segments is a string, or a list of (text, tag-or-None) pairs."""
        if isinstance(segments, str):
            segments = [(segments, None)]
        widget.configure(state="normal")
        for text, tag in segments:
            if tag:
                widget.insert("end", text, tag)
            else:
                widget.insert("end", text)
        try:
            counted = widget.count("1.0", "end-1c", "chars")
            total = counted[0] if isinstance(counted, tuple) else counted
        except tk.TclError:
            total = None
        if total and total > limit:
            widget.delete("1.0", f"1.0 + {total - limit} chars")
        if follow:
            widget.see("end")
        widget.configure(state="disabled")

    def append_log(self, text):
        self.append_text(self.log, text)
        editor = getattr(self, "mcu_editor", None)
        if editor and editor.win.winfo_exists():
            editor.log(text)

    def append_monitor(self, text, tag=None):
        """Serial data: optional timestamps per line, and error / warning lines coloured."""
        if self.monitor_paused.get():
            # Keep what arrives while paused (up to ~1 MB) and show it on resume.
            if sum(len(item[0]) for item in self._paused_text) < 1_000_000:
                self._paused_text.append((text, tag))
            return
        if self.timestamps.get():
            stamp = datetime.datetime.now().strftime("[%H:%M:%S.%f")[:-3] + "] "
            text, self._monitor_line_start = timestamp_lines(text, self._monitor_line_start, stamp)
        elif text:
            self._monitor_line_start = text.endswith(("\n", "\r"))
        segments = [(line, tag or classify_line(line)) for line in text.splitlines(keepends=True)]
        self.append_text(self.monitor_log, segments, follow=self.autoscroll.get())
        editor = getattr(self, "mcu_editor", None)
        if editor and editor.win.winfo_exists() and hasattr(editor, "serial_log"):
            self.append_text(editor.serial_log, segments, follow=self.autoscroll.get())

    def poll(self):
        try:
            if not self.root.winfo_exists():
                return
        except tk.TclError:
            return
        while True:
            try:
                kind, payload = self.events.get_nowait()
            except queue.Empty:
                break
            if kind == "log":
                self.append_log(payload)
            elif kind == "monitor":
                self.append_monitor(payload)
                editor = getattr(self, "mcu_editor", None)
                if editor and editor.win.winfo_exists():
                    editor.feed(payload)
                self.graph_tab.feed(payload)
                self.tests_tab.feed(payload)
            elif kind == "monitor-sent":
                self.append_monitor(f"> {payload}\n", tag="sent")
            elif kind == "monitor-waiting":
                self.append_monitor(f"\n{payload}\n")
                self.status.configure(text=payload)
            elif kind == "call":
                try:
                    payload()
                except tk.TclError:
                    pass
            elif kind == "ask":
                title, question, answer, answered = payload
                answer["yes"] = messagebox.askyesno(title, question, icon="warning", parent=self.root)
                answered.set()
            elif kind == "monitor-connected":
                self.append_monitor(payload + "\n")
                self.status.configure(text=payload)
            elif kind == "monitor-failed":
                self.session.monitor_closed()
                self.append_log(payload + "\n")
                self.status.configure(text=payload)
                if self.session.manual_failure and not self.busy:
                    messagebox.showerror("Serial monitor", payload, parent=self.root)
            elif kind == "monitor-error":
                self.append_monitor(f"\n{payload}\n")
                self.status.configure(text=payload)
                self.session.disconnect_monitor()
            elif kind == "flash-size":
                self.show_device({"flash_size": payload})
            elif kind == "device":
                self.show_device(payload)
            elif kind == "done":
                message, ok = payload
                self.append_log(message + "\n")
                self.status.configure(text=message)
                resume = self._resume
                on_success = self._on_success
                on_done = self._on_done
                extra = self._extra_resume
                self._resume = None
                self._on_success = None
                self._on_done = None
                self._extra_resume = []
                self.job = None
                self.set_busy(False)
                self.session.release(resume)
                for window, settings in extra:
                    window.resume(settings)
                if self._close_when_idle:
                    self.close()
                    return
                if on_done is not None:
                    on_done(ok, message)
                if ok and on_success is not None:
                    on_success()
        try:
            self.root.after(75, self.poll)
        except tk.TclError:
            return

    def begin(self, title, header, work, uses_port, record=None, on_success=None, on_done=None, ports=None):
        """Run work() on a thread. record = {"action", "firmware"} writes a flash-history row.

        on_success() runs on the Tk thread after success; on_done(ok, message) after any outcome.
        ports lists the serial ports the work uses (default: the selected port), so extra monitor
        windows on them are released and reconnected afterwards."""
        if self.busy:
            messagebox.showinfo(
                "Busy",
                "Wait for the current operation to finish.",
                parent=self.root,
            )
            return
        resume = None
        if uses_port:
            try:
                resume = self.session.acquire()
            except RuntimeError as exc:
                messagebox.showerror("Serial port", str(exc), parent=self.root)
                return
        self._resume = resume
        self._on_success = on_success
        self._on_done = on_done
        self._extra_resume = []
        if uses_port:
            used = set(ports or [self.selected_port()])
            for window in list(self.extra_monitors):
                for port in used:
                    settings = window.suspend_for(port)
                    if settings:
                        self._extra_resume.append((window, settings))
        self.job = Job(title)
        if record is not None:
            record = {"port": self.selected_port(), "chip": self.chip.get(), **record}
        self.append_log(header)
        if resume:
            self.append_log(f"Released {resume[0]} so {title} can use the port.\n")
        self.set_busy(True)
        self.status.configure(text=f"{title} in progress…")
        log.info("%s started: %s", title, header.strip().replace("\n", " | "))
        threading.Thread(target=self._worker, args=(self.job, work, record), daemon=True).start()

    def _worker(self, job, work, record=None):
        ok = False
        try:
            message = work()
            job.check()
            ok = True
        except Cancelled:
            message = f"{job.title} cancelled."
        except (OSError, RuntimeError, ValueError) as exc:
            message = f"{job.title} cancelled." if job.cancelled else str(exc)
        except Exception as exc:  # Unexpected: keep the app usable and leave a trace in the log file.
            log.exception("%s crashed", job.title)
            message = f"{job.title} failed unexpectedly: {exc}. Details are in the log file."
        result = "ok" if ok else "cancelled" if job.cancelled else "failed"
        log.info("%s %s: %s", job.title, result, message)
        if record is not None:
            info = parse_device_info("".join(job.output))
            append_history({
                **record,
                "time": datetime.datetime.now().isoformat(timespec="seconds"),
                "result": result,
                "chip": info["chip"] or record.get("chip"),
                "mac": info["mac"],
                "message": message,
            })
        self.events.put(("done", (message, ok)))

    def run_command(self, command, env=None):
        job = self.job
        if job is not None:
            job.check()
        lines = []

        def on_line(line):
            lines.append(line)
            if job is not None:
                job.output.append(line)
            self.events.put(("log", line))

        try:
            code = stream_process(command, on_line, on_start=job.started if job is not None else None, env=env)
        finally:
            if job is not None:
                job.finished()
        if job is not None:
            job.check()
        output = "".join(lines)
        info = parse_device_info(output)
        if info["chip"] or info["mac"]:
            self.events.put(("device", info))
        return code, output

    def refresh_ports(self):
        previous = self.selected_port() or self.saved_port
        try:
            self.ports = serial_ports()
        except RuntimeError as exc:
            self.ports = []
            self.port.configure(values=[])
            self.port.set("")
            self.status.configure(text=str(exc))
            return
        labels = [label for _device, label in self.ports]
        self.port.configure(values=labels)
        if not labels:
            self.port.set("")
            self.status.configure(text="No serial ports found. Connect the controller and refresh.")
            return
        current = next((label for device, label in self.ports if device == previous), None)
        self.port.set(current or min(self.ports, key=lambda item: port_rank(item[1]))[1])
        if str(self.status.cget("text")).startswith("No serial ports"):
            self.status.configure(text="Select the bench controller port.")

    def selected_port(self):
        label = self.port.get().strip()
        for device, item in self.ports:
            if item == label:
                return device
        token = label.split("—", 1)[0].strip().upper()
        if token.startswith("COM") and token[3:].isdecimal():
            return token
        return ""

    def require_port(self):
        return normalize_port(self.selected_port())

    def require_chip(self):
        chip = self.chip.get().strip().lower()
        if chip not in CHIPS:
            raise ValueError("Select an ESP chip, or use auto.")
        return chip

    def guard_esptool(self):
        if esptool_available():
            return True
        if getattr(sys, "frozen", False):
            detail = "esptool.exe is missing from the Bench Flasher installation. Reinstall the application."
        else:
            detail = "esptool is not installed for this Python.\n\nRun: python -m pip install esptool"
        messagebox.showerror("esptool", detail, parent=self.root)
        return False

    def target(self):
        port = self.require_port()
        chip = self.require_chip()
        return port, chip

    def locate_platformio(self, silent=True):
        explicit = self.pio_path.get().strip()
        try:
            command = find_platformio(explicit or None)
        except FileNotFoundError as exc:
            self.pio_hint.configure(text=str(exc))
            if not silent:
                messagebox.showerror("PlatformIO", str(exc), parent=self.root)
            return None
        if not explicit and len(command) == 1:
            self.pio_path.insert(0, command[0])
        if len(command) == 1:
            self.pio_hint.configure(text=f"Using {command[0]}")
        else:
            self.pio_hint.configure(text=f"Using {command[0]} -m platformio")
        return command

    def browse_project(self):
        current = self.project_path.get().strip()
        folder = filedialog.askdirectory(
            parent=self.root,
            title="PlatformIO project folder",
            initialdir=current or None,
            mustexist=True,
        )
        if folder:
            self.set_project(folder)

    def browse_pio(self):
        name = filedialog.askopenfilename(
            parent=self.root,
            title="PlatformIO executable",
            filetypes=[("Executable", "*.exe"), ("All files", "*.*")],
        )
        if not name:
            return
        self.pio_path.delete(0, "end")
        self.pio_path.insert(0, name)
        self.locate_platformio(silent=True)

    def start_build(self):
        self._start_platformio(upload=False)

    def start_upload(self):
        self._start_platformio(upload=True)

    def start_upload_only(self):
        self._start_platformio(upload=True, build=False)

    def browse_bins(self):
        folder = filedialog.askdirectory(parent=self.root, title="Find BINs including subfolders",
                                         initialdir=self.project_path.get() or self.last_image_dir)
        if folder:
            self.choose_bin(Path(folder))

    def choose_bin(self, folder, ota_only=False):
        try:
            files = bin_files(folder)
            if not files:
                messagebox.showinfo("BIN files", f"No BIN files found in {folder}. Try Browse BINs for custom outputs.",
                                    parent=self.root)
                return
            path = self.pick_file(folder, files, route=not ota_only)
        except OSError as exc:
            messagebox.showerror("BIN files", str(exc), parent=self.root)
            return
        if path:
            ota = self.ota_tab
            ota.file.delete(0, "end")
            ota.file.insert(0, str(path))
            ota.source.set("file")
            ota.target.set("firmware")
            ota.build_first.set(False)
            self.select_tab(ota.frame)

    def _start_platformio(self, upload, build=True, pick_ota=False):
        project = self.project_path.get().strip()
        environment = self.environment.get().strip()
        try:
            executable = self.locate_platformio(silent=False)
            if executable is None:
                return
            if not project or not (Path(project) / "platformio.ini").is_file():
                raise ValueError("Browse to a PlatformIO project folder that contains platformio.ini.")
            if not environment:
                raise ValueError("Select a build environment from platformio.ini.")
            project_upload = upload and self.project_upload.get()
            port = self.require_port() if upload and not project_upload else None
        except (OSError, ValueError, FileNotFoundError) as exc:
            title = "PlatformIO" if isinstance(exc, FileNotFoundError) else "Build"
            messagebox.showerror(title, str(exc), parent=self.root)
            return
        label = ("Build & Upload" if build else "Upload") if upload else "Build"
        destination = "Project uploader (configured or auto-detected target)" if project_upload else port
        if upload and not messagebox.askyesno(
            label,
            f"{project}\n{environment}\n{destination}\n\n"
            + ("Upload this environment to the bench controller.\n" if build else
               "Upload the last build of this environment without compiling again.\n")
            + "This replaces the firmware on the board.\n\nContinue?",
            parent=self.root,
        ):
            return
        command = platformio_command(
            executable,
            project,
            environment,
            port,
            self.flash_baud.get() if port else None,
            build=build, project_upload=project_upload,
        )
        action = "Upload" if upload else "Build"
        env = platformio_environment(self.flash_baud.get(), project=project) if port else None
        speed_note = upload_speed_override_safe(project)[1] if port else ""

        def work():
            if speed_note:
                self.events.put(("log", f"Note: {speed_note}\n"))
            code, output = self.run_command(command, env=env)
            if code:
                raise RuntimeError(explain_tool_error(action, output, code))
            return f"{label} completed."

        where = f" to {port}" if port else ""
        record = {"action": label, "firmware": f"{project} [{environment}]"} if upload else None
        on_success = self.open_monitor_after_upload if port else None
        if project_upload:
            record["port"] = "PlatformIO"
        if pick_ota:
            folder = Path(project) / ".pio" / "build" / environment
            on_success = lambda: self.choose_bin(folder, ota_only=True)
        self.begin(
            label,
            f"\n{label} {environment}{where}\n{project}\n",
            work,
            uses_port=upload,
            record=record,
            on_success=on_success,
        )

    def open_monitor_after_upload(self):
        run_tests = self.tests_tab.run_after_upload.get() and self.tests_tab.path.get().strip()
        if not self.monitor_after_upload.get() and not run_tests:
            return
        if run_tests:
            self.notebook.select(self.tests_tab.frame)
            self.fit_notebook()
            # Give the board a moment to restart after the upload before the first step.
            self.root.after(500, lambda: self.tests_tab.run(automatic=True))
            return
        self.notebook.select(self.monitor_tab)
        self.fit_notebook()
        # A monitor that was open before the upload is reconnected by PortSession.release.
        if self.session.owner != "monitor":
            self.connect_clicked()

    def ensure_monitor(self):
        """Connect the serial monitor if it is not connected. Returns False if that failed."""
        if self.session.owner == "monitor":
            return True
        try:
            port = self.require_port()
            self.session.connect_monitor(port, int(self.baud.get()), self.ending.get(), retries=5, manual=True)
        except (RuntimeError, ValueError) as exc:
            messagebox.showerror("Serial monitor", str(exc), parent=self.root)
            return False
        return True

    def ask_from_worker(self, title, question):
        """Ask a yes/no question on the Tk thread from a worker thread. Cancel counts as no."""
        answer = {}
        answered = threading.Event()
        self.events.put(("ask", (title, question, answer, answered)))
        job = self.job
        while not answered.wait(0.1):
            if job is not None and job.cancelled:
                return False
        return answer.get("yes", False)

    def load_file(self):
        name = filedialog.askopenfilename(
            parent=self.root,
            title="Load merged image",
            initialdir=self.last_image_dir,
            filetypes=[("Binary image", "*.bin"), ("All files", "*.*")],
        )
        if name:
            self.set_merged_image(Path(name))

    def open_folder(self):
        folder = filedialog.askdirectory(
            parent=self.root,
            title="Open a folder and load a file",
            initialdir=self.last_image_dir,
            mustexist=True,
        )
        if not folder:
            return
        self.last_image_dir = folder
        try:
            files = bin_files(folder)
        except OSError as exc:
            messagebox.showerror("Open folder", str(exc), parent=self.root)
            return
        if not files:
            messagebox.showinfo("Open folder", "That folder has no .bin files.", parent=self.root)
            return
        chosen = self.pick_file(folder, files)
        if chosen is not None:
            self.set_merged_image(chosen)

    def pick_file(self, folder, files, route=False):
        dialog = tk.Toplevel(self.root)
        dialog.title("Load a file")
        dialog.transient(self.root)
        dialog.geometry("640x360")
        dialog.minsize(420, 240)
        dialog.columnconfigure(0, weight=1)
        dialog.rowconfigure(1, weight=1)
        ttk.Label(dialog, text=str(folder)).grid(row=0, column=0, sticky="w", padx=12, pady=(12, 4))
        frame = ttk.Frame(dialog, padding=(12, 0, 12, 0))
        frame.grid(row=1, column=0, sticky="nsew")
        frame.rowconfigure(0, weight=1)
        frame.columnconfigure(0, weight=1)
        listbox = tk.Listbox(frame, activestyle="dotbox", exportselection=False)
        scroll = ttk.Scrollbar(frame, command=listbox.yview)
        listbox.configure(yscrollcommand=scroll.set)
        listbox.grid(row=0, column=0, sticky="nsew")
        scroll.grid(row=0, column=1, sticky="ns")
        for path in files:
            listbox.insert("end", f"{path.relative_to(folder)}   {format_size(path.stat().st_size)}")
        listbox.selection_set(0)
        listbox.activate(0)
        listbox.focus_set()
        chosen = []

        def accept(_event=None):
            selection = listbox.curselection()
            if not selection:
                return
            chosen.append(files[selection[0]])
            dialog.destroy()

        listbox.bind("<Double-Button-1>", accept)
        dialog.bind("<Return>", accept)
        dialog.bind("<Escape>", lambda _event: dialog.destroy())
        buttons = ttk.Frame(dialog, padding=12)
        buttons.grid(row=2, column=0, sticky="e")
        if route:
            def add_part():
                if listbox.curselection():
                    path = files[listbox.curselection()[0]]
                    dialog.destroy()
                    self.select_tab(self.flash_tab)
                    self.add_part_at_address(path)

            ttk.Button(buttons, text="ESP address...", command=add_part).pack(side="left", padx=6)
        ttk.Button(buttons, text="Wi-Fi OTA" if route else "Load", command=accept).pack(side="right")
        ttk.Button(buttons, text="Cancel", command=dialog.destroy).pack(side="right", padx=(0, 8))
        dialog.grab_set()
        self.root.wait_window(dialog)
        return chosen[0] if chosen else None

    def set_merged_image(self, path):
        try:
            check_merged_image(path)
        except (OSError, ValueError) as exc:
            messagebox.showerror("Image", str(exc), parent=self.root)
            return
        self.image_path.delete(0, "end")
        self.image_path.insert(0, str(path))
        self.flash_mode.set("merged")
        self.last_image_dir = str(Path(path).parent)
        self.status.configure(text=f"Loaded merged image {Path(path).name} for address 0x0.")

    def add_flash_file(self):
        name = filedialog.askopenfilename(
            parent=self.root,
            title="Add a flash file",
            initialdir=self.last_image_dir,
            filetypes=[("Binary image", "*.bin"), ("All files", "*.*")],
        )
        if not name:
            return
        self.add_part_at_address(name)

    def add_part_at_address(self, name):
        address_text = simpledialog.askstring(
            "Flash address",
            "Enter the flash address for this file, such as 0x0, 0x8000, or 0x10000.\n"
            "A standalone .bin is not written unless you enter its address.",
            parent=self.root,
        )
        if address_text is None:
            return
        try:
            address = parse_address(address_text)
        except ValueError as exc:
            messagebox.showerror("Flash address", str(exc), parent=self.root)
            return
        if any(existing == address for existing, _path in self.part_rows):
            messagebox.showerror(
                "Flash address",
                f"{hex(address)} is already used. Remove that file or choose another address.",
                parent=self.root,
            )
            return
        path = Path(name)
        self.last_image_dir = str(path.parent)
        self.part_rows.append((address, path))
        self.flash_mode.set("parts")
        self.refresh_parts()
        self.status.configure(text=f"Added {path.name} at {hex(address)}.")

    def remove_flash_file(self):
        selection = self.files.selection()
        if not selection:
            return
        del self.part_rows[self.files.index(selection[0])]
        self.refresh_parts()

    def refresh_parts(self):
        self.part_rows.sort(key=lambda item: item[0])
        children = self.files.get_children()
        if children:
            self.files.delete(*children)
        for address, path in self.part_rows:
            self.files.insert("", "end", values=(hex(address), str(path)))

    def built_manifest(self):
        project = self.project_path.get().strip()
        environment = self.environment.get().strip()
        if not project or not environment:
            return None
        candidate = Path(project) / ".pio" / "build" / environment / "flasher_args.json"
        return candidate if candidate.is_file() else None

    def import_manifest(self):
        path = self.built_manifest()
        if path is None:
            chosen = filedialog.askopenfilename(
                parent=self.root,
                title="Import flash manifest",
                filetypes=[("PlatformIO flash manifest", "flasher_args.json"), ("JSON", "*.json")],
            )
            if not chosen:
                return
            path = Path(chosen)
        try:
            parts = load_flash_manifest(path)
        except (OSError, ValueError) as exc:
            messagebox.showerror("Manifest", str(exc), parent=self.root)
            return
        self.part_rows = parts
        self.flash_mode.set("parts")
        self.refresh_parts()
        listing = ", ".join(hex(address) for address, _path in parts)
        self.status.configure(text=f"Imported {len(parts)} files from {path.name}: {listing}")

    def select_backup_folder(self):
        current = self.backup_folder.get().strip()
        folder = filedialog.askdirectory(
            parent=self.root,
            title="Select backup folder",
            initialdir=current or None,
            mustexist=True,
        )
        if not folder:
            return
        self.backup_folder.delete(0, "end")
        self.backup_folder.insert(0, folder)
        self.status.configure(text=f"Backup folder: {folder}")

    def load_backup(self):
        current = self.restore_file.get().strip()
        initial = str(Path(current).parent) if current else None
        name = filedialog.askopenfilename(
            parent=self.root,
            title="Load full flash backup",
            initialdir=initial,
            filetypes=[("Binary image", "*.bin"), ("All files", "*.*")],
        )
        if not name:
            return
        self.restore_file.delete(0, "end")
        self.restore_file.insert(0, name)
        self.status.configure(text=f"Restore file: {Path(name).name}")

    def detect_flash(self):
        if not self.guard_esptool():
            return
        try:
            port, chip = self.target()
        except ValueError as exc:
            messagebox.showerror("Serial port", str(exc), parent=self.root)
            return
        command = detect_command(esptool_runner(), port, chip)

        def work():
            code, output = self.run_command(command)
            if code:
                raise RuntimeError(explain_tool_error("Detect flash", output, code))
            parse_flash_size(output)
            return f"Device: {describe_device(parse_device_info(output))}."

        self.begin("Detect", f"\nDetect device on {port} ({chip})\n", work, uses_port=True)

    def start_backup(self):
        if not self.guard_esptool():
            return
        try:
            port, chip = self.target()
        except ValueError as exc:
            messagebox.showerror("Serial port", str(exc), parent=self.root)
            return
        folder = self.backup_folder.get().strip()
        if not folder:
            self.select_backup_folder()
            folder = self.backup_folder.get().strip()
            if not folder:
                return
        if not Path(folder).is_dir():
            messagebox.showerror("Backup folder", "Select a folder for the backup.", parent=self.root)
            return
        dest = backup_destination(folder)
        if dest.exists() and not messagebox.askyesno(
            "Backup",
            f"{dest.name} already exists in that folder.\n\nOverwrite it?",
            parent=self.root,
        ):
            return
        python = esptool_runner()
        baud = self.flash_baud.get()

        def work():
            code, output = self.run_command(detect_command(python, port, chip))
            if code:
                raise RuntimeError(explain_tool_error("Detect flash", output, code))
            size = parse_flash_size(output)
            self.events.put(("flash-size", size))
            temporary = None
            try:
                with tempfile.NamedTemporaryFile(dir=dest.parent, suffix=".partial", delete=False) as handle:
                    temporary = Path(handle.name)
                code, output = self.run_command(backup_command(python, port, chip, size, temporary, baud))
                if code:
                    raise RuntimeError(explain_tool_error("Backup", output, code))
                actual = temporary.stat().st_size
                if actual != size:
                    raise RuntimeError(
                        f"Backup failed. The read was incomplete ({actual} bytes, expected {size}). "
                        "Check the connection and try again."
                    )
                os.replace(temporary, dest)
                temporary = None
            finally:
                if temporary is not None:
                    temporary.unlink(missing_ok=True)
            return f"Backup completed ({format_size(size)})."

        self.begin(
            "Backup",
            f"\nBackup on {port} ({chip}) → {dest}\n",
            work,
            uses_port=True,
            record={"action": "Backup", "firmware": str(dest)},
        )

    def start_restore(self):
        if not self.guard_esptool():
            return
        try:
            port, chip = self.target()
        except ValueError as exc:
            messagebox.showerror("Serial port", str(exc), parent=self.root)
            return
        name = self.restore_file.get().strip()
        path = Path(name) if name else None
        if path is None or not path.is_file():
            messagebox.showerror("Restore", "Load a full flash backup to restore.", parent=self.root)
            return
        if not messagebox.askyesno(
            "Restore",
            f"{port}\n{chip}\n{path}\n\n"
            "Overwrite all internal flash with this backup.\n"
            "The file size is checked against the connected device before anything is written.\n\n"
            "Continue?",
            parent=self.root,
        ):
            return
        python = esptool_runner()
        baud = self.flash_baud.get()

        def work():
            code, output = self.run_command(detect_command(python, port, chip))
            if code:
                raise RuntimeError(explain_tool_error("Detect flash", output, code))
            size = parse_flash_size(output)
            self.events.put(("flash-size", size))
            check_backup(path, size)
            code, output = self.run_command(restore_command(python, port, chip, path, baud))
            if code:
                raise RuntimeError(explain_tool_error("Restore", output, code))
            return "Restore completed."

        self.begin(
            "Restore",
            f"\nRestore on {port} ({chip}) · {path}\n",
            work,
            uses_port=True,
            record={"action": "Restore", "firmware": str(path)},
        )

    def start_erase(self):
        if not self.guard_esptool():
            return
        try:
            port, chip = self.target()
        except ValueError as exc:
            messagebox.showerror("Serial port", str(exc), parent=self.root)
            return
        if not messagebox.askyesno(
            "Erase",
            f"{port}\n{chip}\n\nErase all internal flash, including firmware and saved settings.\n\nContinue?",
            parent=self.root,
        ):
            return
        command = erase_command(esptool_runner(), port, chip)

        def work():
            code, output = self.run_command(command)
            if code:
                raise RuntimeError(explain_tool_error("Erase", output, code))
            return "Erase completed."

        self.begin(
            "Erase", f"\nErase on {port} ({chip})\n", work, uses_port=True, record={"action": "Erase"}
        )

    def start_flash(self):
        if not self.guard_esptool():
            return
        erase_all = self.erase_before_flash.get()
        verify = self.verify_after_flash.get()
        try:
            port, chip = self.target()
            if self.flash_mode.get() == "merged":
                name = self.image_path.get().strip()
                path = Path(name) if name else None
                if path is None or not path.is_file():
                    raise ValueError(
                        "Load a merged serial image, or switch to Separate files and set an address for each .bin."
                    )
                check_merged_image(path)
                parts = [(0, path)]
            elif self.flash_mode.get() == "parts":
                if not self.part_rows:
                    raise ValueError(
                        "Add .bin files with flash addresses, or import the build manifest. "
                        "A standalone .bin is not written at 0x0 unless you enter that address."
                    )
                parts = normalized_parts(self.part_rows)
            else:
                raise ValueError("Choose a merged image or separate files.")
        except (OSError, ValueError) as exc:
            messagebox.showerror("Flash", str(exc), parent=self.root)
            return
        listing = "\n".join(f"{hex(address)}  {path}" for address, path in parts)
        notes = []
        if erase_all:
            notes.append("All flash is erased first, including saved settings.")
        if verify:
            notes.append("The flash is read back and compared after writing.")
        if self.warn_downgrade.get():
            notes.append("The board is read first, and you are warned if this is an older version.")
        note = ("\n" + "\n".join(notes)) if notes else ""
        if not messagebox.askyesno(
            "Flash",
            f"{port}\n{chip}\n\n{listing}\n{note}\n\nWrite these files?\n\nContinue?",
            parent=self.root,
        ):
            return
        self.flash_parts(parts, check_downgrade=self.warn_downgrade.get())

    def flash_parts(self, parts, title="Flash", label=None, new_version=None, check_downgrade=False,
                    erase_all=None, verify=None):
        """Write (address, path) parts. Options default to the Flash tab. The caller confirms first."""
        if not self.guard_esptool():
            return
        try:
            port, chip = self.target()
            runner = esptool_runner()
            erase_all = self.erase_before_flash.get() if erase_all is None else erase_all
            verify = self.verify_after_flash.get() if verify is None else verify
            baud = self.flash_baud.get()
            command = write_flash_command(runner, port, chip, parts, baud, erase_all=erase_all)
            check = verify_command(runner, port, chip, parts, baud) if verify else None
        except (OSError, ValueError, RuntimeError) as exc:
            messagebox.showerror(title, str(exc), parent=self.root)
            return
        listing = "\n".join(f"{hex(address)}  {path}" for address, path in sorted(parts))

        def work():
            if check_downgrade:
                self._check_downgrade(runner, port, chip, baud, parts, new_version)
            code, output = self.run_command(command)
            if code:
                raise RuntimeError(explain_tool_error(title, output, code))
            if check is None:
                return f"{title} completed."
            code, output = self.run_command(check)
            if code:
                raise RuntimeError(
                    f"{title} was written, but verification failed: the flash does not match the files. "
                    "See Tool output, then flash again."
                    if "verification failed" in output.lower()
                    else explain_tool_error("Verify", output, code)
                )
            return f"{title} completed and verified."

        self.begin(
            title,
            f"\n{title} on {port} ({chip})\n{listing}\n",
            work,
            uses_port=True,
            record={"action": title, "firmware": label or "; ".join(f"{hex(a)}={p}" for a, p in sorted(parts))},
        )

    def _check_downgrade(self, runner, port, chip, baud, parts, new_version=None):
        """Read the board's firmware and ask before flashing an older version. Runs on the worker thread."""
        from bench_library import downgrade_warning, effective_version, list_entries, read_board_app
        from bench_partitions import app_description_from_parts, describe_app

        try:
            desc, _partition, _partitions = read_board_app(self, runner, port, chip, baud)
        except RuntimeError as exc:
            self.events.put(("log", f"Could not read the board's firmware ({exc}). Flashing without the version check.\n"))
            return
        entries = list_entries(app_data_dir() / "library")
        board_version = effective_version(desc, entries)
        new = new_version or effective_version(app_description_from_parts(parts), entries)
        known = f", version {board_version}" if board_version else ", version unknown"
        self.events.put(("log", f"Board runs {describe_app(desc)}{known}.\n"))
        warning = downgrade_warning(new, board_version)
        if warning and not self.ask_from_worker("Older firmware", f"{warning}\n\nFlash it anyway?"):
            raise RuntimeError(f"Flash stopped: the board already runs version {board_version}.")

    def connect_clicked(self):
        if self.busy:
            messagebox.showerror(
                "Serial monitor",
                "Wait for the upload or flash to finish before opening the serial port.",
                parent=self.root,
            )
            return
        try:
            port = self.require_port()
            baud = int(self.baud.get())
            ending = self.ending.get()
            line_ending_bytes(ending)
            self.session.connect_monitor(port, baud, ending, retries=1, manual=True)
        except (RuntimeError, ValueError) as exc:
            messagebox.showerror("Serial monitor", str(exc), parent=self.root)

    def disconnect_clicked(self):
        if self.busy:
            messagebox.showinfo(
                "Busy",
                "Wait for the current operation to finish.",
                parent=self.root,
            )
            return
        self.session.disconnect_monitor()
        self.append_monitor("\nDisconnected.\n")
        self.status.configure(text="Serial monitor disconnected.")

    @staticmethod
    def clear_text(widget):
        widget.configure(state="normal")
        widget.delete("1.0", "end")
        widget.configure(state="disabled")

    def clear_monitor(self):
        self.clear_text(self.monitor_log)
        editor = getattr(self, "mcu_editor", None)
        if editor and editor.win.winfo_exists():
            self.clear_text(editor.serial_log)

    def clear_log(self):
        self.clear_text(self.log)

    def save_monitor(self):
        name = filedialog.asksaveasfilename(
            parent=self.root,
            title="Save serial log",
            defaultextension=".txt",
            initialfile="serial-log.txt",
            filetypes=[("Text", "*.txt"), ("All files", "*.*")],
        )
        if not name:
            return
        text = self.monitor_log.get("1.0", "end-1c")
        try:
            Path(name).write_text(text, encoding="utf-8")
        except OSError as exc:
            messagebox.showerror("Save log", str(exc), parent=self.root)
            return
        self.status.configure(text=f"Saved serial log to {name}")

    def send_command(self, entry=None):
        entry = self.command if entry is None else entry
        ending = self.ending.get()
        text = entry.get()
        try:
            self.session.monitor.send(text, ending)
        except (RuntimeError, ValueError) as exc:
            messagebox.showerror("Serial monitor", str(exc), parent=self.root)
            return
        visible = {"None": "", "LF": "\\n", "CR": "\\r", "CRLF": "\\r\\n"}[ending]
        self.append_monitor(f"> {text}{visible}\n", tag="sent")
        self.command_history = push_history(self.command_history, text)
        self._history_index = None
        entry.delete(0, "end")

    def recall_command(self, step):
        """Up / Down in the command box walk through previously sent commands."""
        if not self.command_history:
            return "break"
        if self._history_index is None:
            index = len(self.command_history) if step < 0 else None
        else:
            index = self._history_index
        if index is None:
            return "break"
        index += step
        self.command.delete(0, "end")
        if index >= len(self.command_history):
            self._history_index = None
            return "break"
        index = max(0, index)
        self._history_index = index
        self.command.insert(0, self.command_history[index])
        return "break"

    # Device

    def show_device(self, info):
        merged = dict(self.device_info)
        merged.update({key: value for key, value in info.items() if value})
        self.device_info = merged
        text = describe_device(merged)
        if merged.get("flash_size"):
            text += f" ({merged['flash_size']} bytes)"
        self.flash_size_value.configure(text=text)

    # Profiles

    def refresh_profiles(self, selected=""):
        names = sorted(self.profiles, key=str.lower)
        self.profile.configure(values=names)
        self.profile.set(selected if selected in self.profiles else "")

    def profile_values(self):
        return {
            "project": self.project_path.get().strip(),
            "env": self.environment.get().strip(),
            "chip": self.chip.get(),
            "flash_baud": self.flash_baud.get(),
            "baud": self.baud.get(),
            "ending": self.ending.get(),
        }

    def save_profile(self):
        values = self.profile_values()
        if not values["project"] or not values["env"]:
            messagebox.showerror(
                "Save profile", "Choose a project and environment before saving a profile.", parent=self.root
            )
            return
        suggestion = self.profile.get() or f"{Path(values['project']).name} ({values['env']})"
        name = simpledialog.askstring(
            "Save profile",
            "Profile name, for example Cold room or Drying room.\n"
            "It stores the project, environment, chip, flash baud, monitor baud, and line ending.",
            initialvalue=suggestion,
            parent=self.root,
        )
        name = (name or "").strip()
        if not name:
            return
        if name in self.profiles and name != self.profile.get() and not messagebox.askyesno(
            "Save profile", f"Replace the existing profile {name!r}?", parent=self.root
        ):
            return
        self.profiles[name] = values
        self.refresh_profiles(name)
        save_settings(self.current_settings())
        self.status.configure(text=f"Saved profile {name}.")

    def delete_profile(self):
        name = self.profile.get()
        if not name:
            messagebox.showinfo("Delete profile", "Select a profile to delete.", parent=self.root)
            return
        if not messagebox.askyesno("Delete profile", f"Delete the profile {name!r}?", parent=self.root):
            return
        self.profiles.pop(name, None)
        self.refresh_profiles()
        save_settings(self.current_settings())
        self.status.configure(text=f"Deleted profile {name}.")

    def apply_profile(self, name):
        self.projects.remember()
        values = self.profiles.get(name)
        if not values:
            return
        project = str(values.get("project") or "")
        try:
            envs = project_environments(project)
        except (OSError, ValueError) as exc:
            messagebox.showerror("Profile", f"{name}: {exc}", parent=self.root)
            return
        self.project_path.delete(0, "end")
        self.project_path.insert(0, project)
        self.environment.configure(values=envs)
        env = str(values.get("env") or "")
        self.environment.set(env if env in envs else envs[0])
        for widget, key, allowed in (
            (self.chip, "chip", CHIPS),
            (self.flash_baud, "flash_baud", FLASH_BAUDS),
            (self.baud, "baud", BAUD_RATES),
            (self.ending, "ending", tuple(ENDINGS)),
        ):
            value = str(values.get(key) or "")
            if value in allowed:
                widget.set(value)
        note = "" if env in envs else f" Environment {env!r} is gone; using {envs[0]}."
        self.status.configure(text=f"Profile {name}: {Path(project).name} [{self.environment.get()}].{note}")

    # Monitor search and crash decoding

    def focus_find(self, _event=None):
        self.notebook.select(self.monitor_tab)
        self.fit_notebook()
        self.find_entry.focus_set()
        self.find_entry.select_range(0, "end")
        return "break"

    def find_next(self, backwards=False):
        pattern = self.find_entry.get()
        widget = self.monitor_log
        widget.tag_remove("found", "1.0", "end")
        if not pattern:
            return False
        ranges = [str(index) for index in widget.tag_ranges("sel")]
        if backwards:
            start = ranges[0] if ranges else "end"
            index = widget.search(pattern, start, backwards=True, nocase=True)
        else:
            start = ranges[1] if ranges else widget.index("insert")
            index = widget.search(pattern, start, nocase=True, stopindex="end") or widget.search(
                pattern, "1.0", nocase=True
            )
        if not index:
            self.status.configure(text=f"{pattern!r} was not found in the serial monitor.")
            return False
        end = f"{index} + {len(pattern)} chars"
        widget.tag_remove("sel", "1.0", "end")
        widget.tag_add("sel", index, end)
        widget.tag_add("found", index, end)
        widget.mark_set("insert", end)
        widget.see(index)
        self.autoscroll.set(False)
        return True

    def firmware_elf(self):
        if self.dropped_elf is not None and Path(self.dropped_elf).is_file():
            return Path(self.dropped_elf)
        project = self.project_path.get().strip()
        environment = self.environment.get().strip()
        if project and environment:
            candidate = Path(project) / ".pio" / "build" / environment / "firmware.elf"
            if candidate.is_file():
                return candidate
        name = filedialog.askopenfilename(
            parent=self.root,
            title="Choose the firmware .elf that is running on the board",
            filetypes=[("ELF", "*.elf"), ("All files", "*.*")],
        )
        return Path(name) if name else None

    def decode_crash(self):
        try:
            text = self.monitor_log.get("sel.first", "sel.last")
        except tk.TclError:
            text = self.monitor_log.get("1.0", "end-1c")
        addresses = crash_addresses(text)
        if not addresses:
            messagebox.showinfo(
                "Decode crash",
                "No crash dump was found. Select the Backtrace line (or the MEPC / RA registers on RISC-V "
                "chips), or let the board print a crash in the monitor first.",
                parent=self.root,
            )
            return
        elf = self.firmware_elf()
        if elf is None:
            return
        try:
            tool = find_addr2line(elf, self.chip.get())
            result = subprocess.run(
                addr2line_command(tool, elf, addresses),
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=30,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                check=False,
            )
        except (OSError, ValueError, FileNotFoundError, subprocess.TimeoutExpired) as exc:
            messagebox.showerror("Decode crash", str(exc), parent=self.root)
            return
        output = (result.stdout + result.stderr).strip() or "addr2line returned nothing."
        log.info("Decoded crash with %s against %s", tool.name, elf)
        self.show_text(
            "Decoded crash",
            f"{elf}\n{' '.join(addresses)}\n\n{output}\n\n"
            "The ELF must be the exact build that is running on the board, or the lines will be wrong.",
        )

    def show_text(self, title, text):
        dialog = tk.Toplevel(self.root)
        dialog.title(title)
        dialog.transient(self.root)
        dialog.geometry("820x420")
        dialog.columnconfigure(0, weight=1)
        dialog.rowconfigure(0, weight=1)
        body = tk.Text(dialog, wrap="none")
        style_console(body)
        body.insert("1.0", text)
        body.configure(state="disabled")
        body.grid(row=0, column=0, sticky="nsew", padx=12, pady=(12, 0))
        buttons = ttk.Frame(dialog, padding=12)
        buttons.grid(row=1, column=0, sticky="e")

        def copy():
            self.root.clipboard_clear()
            self.root.clipboard_append(text)

        ttk.Button(buttons, text="Copy", command=copy).pack(side="left")
        ttk.Button(buttons, text="Close", command=dialog.destroy).pack(side="left", padx=(8, 0))
        dialog.bind("<Escape>", lambda _event: dialog.destroy())

    # Monitor extras

    def reset_board(self):
        try:
            self.session.monitor.reset_board()
        except RuntimeError as exc:
            messagebox.showerror("Reset board", str(exc), parent=self.root)
            return
        self.append_monitor("\n--- Board reset ---\n", tag="sent")

    def _auto_reconnect_changed(self):
        self.session.monitor.auto_reconnect = self.auto_reconnect.get()

    def _pause_changed(self):
        if self.monitor_paused.get():
            self.status.configure(text="Serial monitor paused. Data keeps arriving and is shown when you resume.")
            return
        pending, self._paused_text = self._paused_text, []
        for text, tag in pending:
            self.append_monitor(text, tag)
        self.status.configure(text="Serial monitor resumed.")

    def send_file(self):
        monitor = self.session.monitor
        if not monitor.active:
            messagebox.showerror("Send file", "Connect the serial monitor first.", parent=self.root)
            return
        name = filedialog.askopenfilename(parent=self.root, title="Send a text file line by line")
        if not name:
            return
        delay = simpledialog.askinteger(
            "Send file",
            "Pause between lines in milliseconds.\nIncrease it if the board drops lines.",
            initialvalue=20,
            minvalue=0,
            maxvalue=5000,
            parent=self.root,
        )
        if delay is None:
            return
        try:
            lines = Path(name).read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError as exc:
            messagebox.showerror("Send file", str(exc), parent=self.root)
            return
        ending = self.ending.get()
        self.status.configure(text=f"Sending {len(lines)} lines from {Path(name).name}…")

        def work():
            sent = 0
            for line in lines:
                if not monitor.active:
                    break
                monitor.send(line, ending)
                sent += 1
                time.sleep(delay / 1000)
            message = f"Sent {sent} of {len(lines)} lines from {Path(name).name}."
            self.events.put(("call", lambda: self.status.configure(text=message)))

        threading.Thread(target=work, daemon=True).start()

    def new_monitor_window(self):
        from bench_monitors import MonitorWindow

        self.extra_monitors.append(MonitorWindow(self))

    def port_in_use_by_main(self, port):
        monitor = self.session.monitor
        if self.session.owner == "monitor" and monitor.settings and monitor.settings[0] == port:
            return True
        return self.busy and self.selected_port() == port

    # Ports appearing and disappearing

    def watch_ports(self):
        try:
            ports = serial_ports()
        except RuntimeError:
            ports = None
        if ports is not None:
            before = {device for device, _label in self.ports}
            after = {device for device, _label in ports}
            if before != after:
                self.port_changes(before, after, ports)
            if hasattr(self, "batch_tab"):
                self.batch_tab.ports_changed(ports)
        try:
            self.root.after(1500, self.watch_ports)
        except tk.TclError:
            return

    def port_changes(self, before, after, ports):
        added = sorted(after - before)
        removed = sorted(before - after)
        selected = self.selected_port()
        self.ports = ports
        labels = [label for _device, label in ports]
        self.port.configure(values=labels)
        if selected in after:
            self.port.set(next(label for device, label in ports if device == selected))
        elif not selected and labels:
            self.port.set(min(ports, key=lambda item: port_rank(item[1]))[1])
        if self.busy:
            return
        notes = []
        for device in added:
            label = next(label for d, label in ports if d == device)
            notes.append(f"{label} connected.")
        for device in removed:
            notes.append(f"{device} disconnected." + (" It was the selected port." if device == selected else ""))
        if notes:
            self.status.configure(text=" ".join(notes))
            log.info("Ports changed: %s", " ".join(notes))

    # Drag and drop

    def _enable_drop(self):
        from bench_dnd import enable

        try:
            enable(self.root, self.handle_drop)
        except Exception:  # Drag and drop is a convenience; never let it stop the app.
            log.exception("Could not enable drag and drop")

    def set_project(self, folder):
        self.projects.remember()
        try:
            envs = project_environments(folder)
        except (OSError, ValueError) as exc:
            messagebox.showerror("Project", str(exc), parent=self.root)
            return False
        self.project_path.delete(0, "end")
        self.project_path.insert(0, str(folder))
        self.environment.configure(values=envs)
        saved = self.projects.folders.get(Path(folder))
        self.environment.set(saved if saved in envs else envs[0])
        self.status.configure(text=f"Loaded {Path(folder).name}. Environments: {', '.join(envs)}")
        return True

    def select_tab(self, tab):
        self.notebook.select(tab)
        self.fit_notebook()

    def handle_drop(self, paths):
        """Files dropped on the window: each goes where it belongs."""
        if self.busy:
            messagebox.showinfo("Drop", "Wait for the current operation to finish.", parent=self.root)
            return
        from bench_tests import PlanError, load_plan

        for raw in paths:
            path = Path(raw)
            suffix = path.suffix.lower()
            if path.is_dir():
                if (path / "platformio.ini").is_file():
                    if self.set_project(path):
                        self.select_tab(self.notebook.tabs()[0])
                else:
                    self.status.configure(text=f"{path.name} is not a PlatformIO project (no platformio.ini).")
            elif path.name.lower() == "platformio.ini":
                if self.set_project(path.parent):
                    self.select_tab(self.notebook.tabs()[0])
            elif path.name.lower() == "partitions.bin":
                self.device_tab.load_file(path)
                self.select_tab(self.device_tab.frame)
            elif suffix == ".bin":
                self.drop_bin(path)
            elif suffix == ".json":
                try:
                    parts = load_flash_manifest(path)
                except (OSError, ValueError):
                    parts = None
                if parts:
                    self.part_rows = parts
                    self.flash_mode.set("parts")
                    self.refresh_parts()
                    self.select_tab(self.flash_tab)
                    self.status.configure(text=f"Imported {len(parts)} files from {path.name}.")
                    continue
                try:
                    load_plan(path)
                except (OSError, PlanError) as exc:
                    messagebox.showerror("Drop", f"{path.name} is neither a flash manifest nor a test plan. {exc}", parent=self.root)
                    continue
                self.tests_tab.set_path(path)
                self.select_tab(self.tests_tab.frame)
            elif suffix == ".csv":
                self.config_tab.load_csv(path)
                self.select_tab(self.config_tab.frame)
            elif suffix == ".elf":
                self.dropped_elf = path
                self.status.configure(text=f"Decode crash will use {path.name}.")
            else:
                self.status.configure(text=f"{path.name}: drop .bin, .json, .csv, .elf files or a project folder.")

    def drop_bin(self, path):
        try:
            check_merged_image(path)
        except (OSError, ValueError):
            pass
        else:
            self.set_merged_image(path)
            self.select_tab(self.flash_tab)
            return
        address_text = simpledialog.askstring(
            "Flash address",
            f"{path.name} is not a merged image.\nEnter its flash address, such as 0x10000, to add it under Separate files.",
            parent=self.root,
        )
        if address_text is None:
            return
        try:
            address = parse_address(address_text)
        except ValueError as exc:
            messagebox.showerror("Flash address", str(exc), parent=self.root)
            return
        self.part_rows = [(a, p) for a, p in self.part_rows if a != address] + [(address, path)]
        self.flash_mode.set("parts")
        self.refresh_parts()
        self.select_tab(self.flash_tab)
        self.status.configure(text=f"Added {path.name} at {hex(address)}.")

    # Menu actions

    def open_path(self, path):
        try:
            os.startfile(str(path))  # Windows only, which is the only platform this tool targets.
        except (OSError, AttributeError) as exc:
            messagebox.showerror(APP_NAME, f"Could not open {path}. {exc}", parent=self.root)

    def open_history(self):
        path = history_path()
        if not path.is_file():
            messagebox.showinfo(
                "Flash history",
                f"Nothing has been recorded yet.\n\nUploads, flashes, erases, backups and restores are "
                f"recorded in:\n{path}",
                parent=self.root,
            )
            return
        self.open_path(path)

    def open_log_folder(self):
        folder = log_dir()
        try:
            folder.mkdir(parents=True, exist_ok=True)
        except OSError:
            pass
        self.open_path(folder)

    def show_about(self):
        messagebox.showinfo(
            f"About {APP_NAME}",
            f"{APP_NAME} {APP_VERSION}\n\n"
            "Build, flash, and monitor PlatformIO boards.\n\n"
            f"Settings: {settings_path()}\n"
            f"Logs: {log_dir()}\n"
            f"Flash history: {history_path()}",
            parent=self.root,
        )


def main():
    setup_logging()
    if sys.argv[1:] == ["--install-tools"]:
        try:
            if not bench_tools.portable("platformio"):
                bench_tools.install()
        except Exception:
            log.exception("Offline pack installation failed")
            raise
        return
    window = tk.Tk()
    app = Flasher(window)

    def report(exc_type, exc, tb):
        log.error("Unhandled error", exc_info=(exc_type, exc, tb))
        messagebox.showerror(
            APP_NAME,
            f"Something went wrong: {exc}\n\nDetails were written to the log in {log_dir()}.",
            parent=window,
        )

    window.report_callback_exception = report
    try:
        window.mainloop()
    finally:
        if app.session.monitor.active:
            app.session.disconnect_monitor()


if __name__ == "__main__":
    main()
