"""Standalone programming and signed update packages. No shell command strings."""
import os
import re
import shutil
import bench_tools as tools
import struct
import tempfile
import zipfile
from pathlib import Path
from tkinter import Toplevel, filedialog, messagebox, ttk

STM, NRF, PICO, DFU, MCU, SDK = (
    "STM32 / ST-LINK", "Nordic / J-Link", "RP2040 / BOOTSEL",
    "USB DFU", "MCUboot signed image", "Nordic nRF5 SDK DFU ZIP")
TOOLS = {STM: "STM32_Programmer_CLI", NRF: "nrfjprog", PICO: "", DFU: "dfu-util",
         MCU: "imgtool", SDK: "nrfutil"}
FORMATS = {STM: ".bin .hex .elf", NRF: ".hex", PICO: ".uf2", DFU: ".dfu",
           MCU: ".bin", SDK: ".hex .bin"}
FIELDS = {
    STM: ("ST-LINK serial", "BIN address (hex)"),
    NRF: ("Probe serial", "Family (NRF51/52/53/91)"),
    PICO: ("BOOTSEL drive (E:)",),
    DFU: ("USB VID:PID", "Alternate setting", "USB serial (optional)"),
    MCU: ("Version (1.0.0+1)", "Header bytes", "Slot bytes", "Alignment", "Signing key"),
    SDK: ("Application version", "Hardware version", "SoftDevice ID", "Signing key"),
}
ARM = "ARM / pyOCD"
TOOLS[ARM] = "pyocd"
FORMATS[ARM] = ".bin .hex .elf"
FIELDS[ARM] = ("Probe UID", "Target ID", "BIN address (hex)")
SCANS = {ARM: ["list"], STM: ["-l", "st-link"], NRF: ["--ids"], DFU: ["-l"]}


def check_hex(data):
    eof = payload = False
    base = 0
    ranges = []
    for line in data.decode("ascii").splitlines():
        if not line.strip():
            continue
        record = bytes.fromhex(line[1:])
        if (eof or not line.startswith(":") or len(record) < 5 or len(record) != record[0] + 5
                or sum(record) % 256):
            raise ValueError("Invalid Intel HEX record or checksum.")
        count, offset, kind = struct.unpack_from(">BHB", record)
        if kind == 0 and count:
            start = base + offset
            ranges.append((start, start + count))
            payload = True
        elif kind in (2, 4) and count == 2 and not offset:
            base = int.from_bytes(record[4:6], "big") << (4 if kind == 2 else 16)
        elif kind == 1 and not count and not offset:
            eof = True
        elif kind not in (3, 5) or count != 4 or offset:
            raise ValueError("Unsupported Intel HEX record.")
    if not eof or not payload:
        raise ValueError("Missing Intel HEX payload or end record.")
    end = 0
    for start, stop in sorted(ranges):
        if start < end or stop > 2**32:
            raise ValueError("Overlapping or invalid HEX addresses.")
        end = stop
    return f"HEX address span {min(ranges)[0]:#x} to {end - 1:#x}"


def check_image(mode, path, args):
    ext = path.suffix.lower()
    if ext not in FORMATS[mode].split() or not path.is_file():
        raise ValueError("Choose an existing " + FORMATS[mode] + " file.")
    if not 0 < path.stat().st_size <= 128 * 1024 * 1024:
        raise ValueError("Choose a nonempty image up to 128 MiB.")
    data = path.read_bytes()
    if ext == ".hex":
        return check_hex(data)
    if ext == ".elf":
        if (len(data) < 52 or data[:7] != b"\x7fELF\x01\x01\x01"
                or struct.unpack_from("<HH", data, 16) != (2, 40)):
            raise ValueError("Expected a 32-bit little-endian ARM executable.")
        off = struct.unpack_from("<I", data, 28)[0]
        size, count = struct.unpack_from("<HH", data, 42)
        if size != 32 or not count or off + size * count > len(data):
            raise ValueError("Invalid ELF program table.")
        loads = []
        for i in range(count):
            kind, pos, _, address, length = struct.unpack_from("<5I", data, off + i * size)
            if kind == 1 and length:
                if pos + length > len(data):
                    raise ValueError("Truncated ELF segment.")
                loads.append(hex(address))
        if not loads:
            raise ValueError("No loadable ELF data.")
        return "ARM ELF segments at " + ", ".join(loads[:8])
    if ext == ".uf2":
        if len(data) % 512:
            raise ValueError("Incomplete UF2 block.")
        addresses = set()
        for i in range(0, len(data), 512):
            a, b, flags, addr, n, index, total, family = struct.unpack_from("<8I", data, i)
            if ((a, b, flags, n, index, total, family) !=
                    (0x0A324655, 0x9E5D5157, 0x2000, 256, i // 512, len(data) // 512, 0xE48BFF56)
                    or data[i+508:i+512] != b"0o\xb1\x0a" or addr % 256
                    or not 0x10000000 <= addr < 0x11000000 or addr in addresses):
                raise ValueError("Expected ordered, non-overlapping RP2040 flash UF2 blocks.")
            addresses.add(addr)
        return f"RP2040 UF2 at {min(addresses):#x} to {max(addresses)+255:#x}"
    if ext == ".dfu":
        import zlib
        if len(data) <= 16 or data[-8:-4] != b"UFD\x10" or (
                zlib.crc32(data[:-4]) ^ 0xffffffff) != int.from_bytes(data[-4:], "little"):
            raise ValueError("Missing DFU suffix or invalid CRC.")
        if not re.fullmatch(r"[\da-fA-F]{4}:[\da-fA-F]{4}", args[0]):
            raise ValueError("Enter VID:PID as four hex digits each.")
        pid, vid = struct.unpack_from("<HH", data, len(data)-14)
        if any(x not in (0xffff, int(y, 16)) for x, y in zip((vid, pid), args[0].split(":"))):
            raise ValueError("DFU suffix does not match the selected USB device.")
        return "DFU suffix and CRC checked (wildcard IDs allowed)"
    if data.startswith((b"\x7fELF", b"UF2\n", b"PK\x03\x04", b"\x3d\xb8\xf3\x96")):
        raise ValueError("Expected a raw binary, not a container or signed MCUboot image.")
    return "Raw BIN has no reliable board identity."


def bootsel(drive):
    if not re.fullmatch("[A-Za-z]:", drive):
        return False
    try:
        info = (Path(drive + "/") / "INFO_UF2.TXT").read_text(errors="replace")
        return "Board-ID: RPI-RP2" in info and "RP2350" not in info
    except OSError:
        return False


def number(value, maximum=0xffffffff):
    result = int(value, 0)
    if not 0 <= result <= maximum:
        raise ValueError("Numeric parameter out of range.")
    return result


def arguments(mode, path, values, output=None):
    first, *rest = values
    if mode == ARM:
        target, address = rest
        if not first or not re.fullmatch(r"[a-zA-Z0-9_.-]+", target) or target.lower() == "cortex_m":
            raise ValueError("Choose a probe UID and a supported target ID.")
        args = ["load", "--uid", first, "--target", target, "--erase", "sector"]
        if path.suffix.lower() == ".bin":
            start = int(address, 16)
            if not 0 <= start <= 2**32 - path.stat().st_size or start % 4:
                raise ValueError("Enter an aligned 32-bit BIN address.")
            args.extend(["--base-address", hex(start)])
        return args + [str(path)]
    if mode == STM:
        if not re.fullmatch("[0-9A-Fa-f]+", first):
            raise ValueError("Enter the ST-LINK serial shown by Scan.")
        address = []
        if path.suffix.lower() == ".bin":
            start = int(rest[0], 16)
            if not 0 <= start <= 2**32 - path.stat().st_size or start % 4:
                raise ValueError("Enter an aligned 32-bit flash address.")
            address = [hex(start)]
        return ["-c", "port=SWD", "sn=" + first, "-w", str(path), *address, "-v", "-rst"]
    if mode == NRF:
        family = rest[0].upper()
        if not first.isdecimal() or family not in ("NRF51", "NRF52", "NRF53", "NRF91"):
            raise ValueError("Enter the probe number and family, e.g. NRF52.")
        return ["--snr", first, "-f", family, "--program", str(path), "--sectorerase", "--verify", "--reset"]
    if mode == DFU:
        alt, serial = rest
        return ["-d", first, "-a", str(number(alt, 255)), *(["-S", serial] if serial else []), "-D", str(path)]
    if mode == PICO:
        if not bootsel(first):
            raise ValueError("Connect an RP2040 in BOOTSEL mode and select its drive.")
        return []
    key = Path(values[-1]).resolve()
    if not key.is_file() or key == path:
        raise ValueError("Choose the signing key trusted by the bootloader.")
    if mode == MCU:
        header, slot, align = map(number, rest[:3])
        if (not re.fullmatch(r"\d+\.\d+\.\d+(?:\+\d+)?", first) or align not in (1, 2, 4, 8, 16, 32)
                or header < 32 or header % align or slot <= header + path.stat().st_size):
            raise ValueError("Check version, alignment, header and slot size.")
        return ["sign", "--key", str(key), "--version", first, "--align", str(align),
                "--header-size", str(header), "--pad-header", "--slot-size", str(slot), str(path), str(output)]
    return ["nrf5sdk-tools", "pkg", "generate", "--application", str(path),
            "--application-version", str(number(first)), "--hw-version", str(number(rest[0])),
            "--sd-req", hex(number(rest[1], 65535)), "--key-file", str(key), str(output)]


def detect():
    from serial.tools import list_ports
    hints = {0x0483: "STMicroelectronics", 0x1915: "Nordic", 0x2e8a: "Raspberry Pi",
             0x1366: "SEGGER J-Link", 0x303a: "Espressif"}
    lines = []
    drives = []
    if os.name == "nt":
        import ctypes
        api = ctypes.windll.kernel32
        mask = api.GetLogicalDrives()
        for i in range(26):
            drive = chr(65+i) + ":"
            if mask & (1 << i) and api.GetDriveTypeW(drive + "/") == 2 and bootsel(drive):
                drives.append(drive)
                lines.append(f"{drive} RP2040 BOOTSEL")
    for p in list_ports.comports():
        lines.append(f"{p.device}  {hints.get(p.vid, 'Serial')}  {p.description}")
    return drives, lines


def run_tool(app, cmd):
    code, output = app.run_command(cmd)
    if code:
        raise RuntimeError(f"{Path(cmd[0]).name} exited with {code}. See Tool output.")
    return output


def nordic_family(output):
    match = re.search(r"\bNRF(51|52|53|91)\d*", output, re.I)
    return "NRF" + match[1] if match else ""


def check_nordic(app, exe, values):
    output = run_tool(app, [exe, "--deviceversion", "--snr", values[0]])
    family = nordic_family(output)
    if not family or family != values[1].upper():
        raise ValueError(f"Detected {family or 'unknown device'}. Expected {values[1]}. Flash stopped.")


def package(app, mode, exe, path, values, destination):
    prefix = exe if isinstance(exe, list) else [exe]
    with tempfile.TemporaryDirectory(dir=destination.parent) as folder:
        staged = Path(folder) / destination.name
        run_tool(app, [*prefix, *arguments(mode, path, values, staged)])
        if not staged.is_file() or not staged.stat().st_size:
            raise RuntimeError("The tool did not create a package.")
        if mode == MCU:
            run_tool(app, [*prefix, "verify", "-k", values[-1], str(staged)])
        else:
            if not zipfile.is_zipfile(staged):
                raise RuntimeError("Invalid Nordic ZIP.")
            with zipfile.ZipFile(staged) as archive:
                if "manifest.json" not in archive.namelist() or archive.testzip():
                    raise RuntimeError("Missing manifest or corrupt Nordic ZIP.")
        if destination.exists():
            raise ValueError("Choose a new output filename.")
        staged.rename(destination)


class TargetWindow:
    def __init__(self, app):
        self.app = app
        self.win = Toplevel(app.root)
        self.win.title("Controllers and OTA packages")
        self.win.transient(app.root)
        header = ttk.Frame(self.win, padding=(14,12,14,0))
        header.pack(fill="x")
        ttk.Label(header, text="Controllers and OTA packages", style="Section.TLabel").pack(anchor="w")
        body = ttk.Frame(self.win, padding=14)
        body.pack(fill="both", expand=True)
        body.columnconfigure(1, weight=1)
        self.mode = ttk.Combobox(body, state="readonly", values=list(TOOLS), width=40)
        self.mode.grid(row=0, column=1, sticky="ew", padx=6)
        self.mode.current(0)
        self.mode.bind("<<ComboboxSelected>>", self.refresh)
        ttk.Label(body, text="Operation").grid(row=0, column=0, sticky="w")
        ttk.Button(body, text="Detect devices", command=self.scan).grid(row=0, column=2)
        self.info = ttk.Label(body, wraplength=580, justify="left")
        self.info.grid(row=1, column=0, columnspan=3, sticky="w", pady=8)
        self.form = ttk.Frame(body)
        self.form.grid(row=2, column=0, columnspan=3, sticky="ew")
        self.form.columnconfigure(1, weight=1)
        self.action = ttk.Button(body, command=self.start, style="Primary.TButton")
        self.action.grid(row=3, column=2, pady=8)
        self.status = ttk.Label(body, wraplength=420)
        self.status.grid(row=3, column=0, columnspan=2, sticky="w")
        self.tools = {}
        self.drives, lines = detect()
        self.status.configure(text="\n".join(lines[:4]) or "No serial or BOOTSEL devices detected.")
        if self.drives:
            self.mode.set(PICO)
        self.refresh()

    def field(self, name, default="", pattern=None):
        row = self.form.grid_size()[1]
        ttk.Label(self.form, text=name).grid(row=row, column=0, sticky="w")
        entry = ttk.Entry(self.form, width=48)
        entry.insert(0, default)
        entry.grid(row=row, column=1, sticky="ew", pady=4, padx=6)
        if pattern:
            def choose():
                value = filedialog.askopenfilename(parent=self.win, filetypes=[(name, pattern), ("All", "*.*")])
                if value:
                    entry.delete(0, "end")
                    entry.insert(0, value)
            ttk.Button(self.form, text="Browse", command=choose).grid(row=row, column=2)
        return entry

    def refresh(self, event=None):
        for child in self.form.winfo_children():
            child.destroy()
        mode = self.mode.get()
        tool = TOOLS[mode]
        bundled = mode in (MCU, ARM) and tools.portable(tool)
        default = self.tools.get(mode) or ("Bundled" if bundled else tools.locate(tool) if tool else "") or tool
        pattern = "*.exe *.py" if mode == MCU else "*.exe"
        self.exe = self.field("Tool", default, pattern) if tool else None
        if mode == MCU:
            self.python = self.field("Python for .py only", "", "*.exe")
        self.image = self.field("Input", "", " ".join("*"+ext for ext in FORMATS[mode].split()))
        self.values = []
        for name in FIELDS[mode]:
            initial = self.drives[0] if mode == PICO and len(self.drives) == 1 else ""
            self.values.append(self.field(name, initial, "*.pem" if name == "Signing key" else None))
        signing = mode in (SDK, MCU)
        note = {
            ARM: "Detect devices lists probe UIDs in Tool output. Enter the exact pyOCD target ID. Some chips require a CMSIS pack.",
            STM: "Connect over SWD. Detect devices lists ST-LINK probes in Tool output.",
            NRF: "Detect devices lists probe IDs and attached controller versions in Tool output.",
            PICO: "Hold BOOTSEL when connecting. The board resets after accepting the UF2.",
            DFU: "Detect devices lists DFU interfaces in Tool output. Use the bootloader USB IDs.",
            MCU: "Use an unpadded application BIN. Enter sizes in decimal or 0x hex. Use a non-interactive key.",
            SDK: "Requires nrfutil with nrf5sdk-tools and the nRF5 Secure DFU signing key.",
        }[mode]
        self.info.configure(text=f"{FORMATS[mode]}   {note}")
        self.action.configure(text="Create package" if signing else "Review flash")

    def executable(self):
        if self.exe is None:
            return ""
        command = self.exe.get().strip()
        if command == "Bundled" and self.mode.get() in (MCU, ARM):
            prefix = tools.portable("bench_imgtool" if self.mode.get() == MCU else "pyocd")
            if not prefix:
                raise ValueError("Install the offline pack in Programming tools.")
            return prefix
        if self.mode.get() == MCU and Path(command).suffix.lower() == ".py":
            python = Path(self.python.get().strip())
            if not Path(command).is_file() or not python.is_file() or python.suffix.lower() != ".exe":
                raise ValueError("Choose imgtool.py and its SDK Python executable.")
            return [str(python.resolve()), str(Path(command).resolve())]
        exe = shutil.which(command) if command else None
        if not exe or Path(exe).suffix.lower() != ".exe":
            raise ValueError(f"Locate {TOOLS[self.mode.get()]}.exe using Browse.")
        self.tools[self.mode.get()] = exe
        return exe

    def scan(self):
        mode = self.mode.get()
        self.drives, lines = detect()
        if mode == PICO:
            self.refresh()
        self.status.configure(text="\n".join(lines[:4]) or "No serial or BOOTSEL devices detected.")
        if mode not in SCANS:
            return
        try:
            exe = self.executable()
        except ValueError as exc:
            messagebox.showerror("Detect devices", str(exc), parent=self.win)
            return

        found = []

        def work():
            prefix = exe if isinstance(exe, list) else [exe]
            output = run_tool(self.app, [*prefix, *SCANS[mode]])
            if mode == NRF:
                for serial in re.findall(r"(?m)^\s*(\d+)\s*$", output):
                    code, device = self.app.run_command([exe, "--deviceversion", "--snr", serial])
                    found.append((serial, nordic_family(device) if not code else ""))
            elif mode == STM:
                for serial in re.findall(r"ST-LINK SN\s*:\s*([a-f0-9]+)", output, re.I):
                    code, device = self.app.run_command([exe, "-c", "port=SWD", "sn="+serial, "mode=HOTPLUG"])
                    chip = re.search(r"Device name\s*:\s*(.+)", device, re.I)
                    found.append((serial, chip[1].strip() if not code and chip else ""))
            elif mode == DFU:
                found.extend(re.findall(r'Found DFU: \[([\da-fA-F:]+)\].*?alt=(\d+).*?serial="([^"]*)"', output))
            return "Detection finished. See Tool output."

        def show():
            if not self.win.winfo_exists() or self.mode.get() != mode:
                return
            self.status.configure(text="\n".join("  ".join(row) for row in found[:5]) or
                                  "No target identified. See Tool output.")
            if len(found) == 1:
                for field, value in zip(self.values, found[0][:1] if mode == STM else found[0]):
                    field.delete(0, "end")
                    field.insert(0, value)

        self.app.select_tab(self.app.notebook.tabs()[0])
        self.app.begin("Detect devices", f"\nDetecting {mode}\n", work, uses_port=False, on_success=show)

    def start(self):
        mode = self.mode.get()
        values = [item.get().strip() for item in self.values]
        signing = mode in (MCU, SDK)
        try:
            path = Path(self.image.get().strip()).resolve()
            summary = check_image(mode, path, values)
            exe = self.executable()
            destination = None
            if signing:
                ext = ".zip" if mode == SDK else ".bin"
                name = filedialog.asksaveasfilename(parent=self.win, defaultextension=ext,
                                                    initialfile=path.stem + ".signed" + ext)
                if not name:
                    return
                destination = Path(name)
                if destination.exists() or destination.suffix.lower() != ext:
                    raise ValueError("Choose a new " + ext + " filename.")
            args = arguments(mode, path, values, destination)
        except (ValueError, OSError) as exc:
            messagebox.showerror(mode, str(exc), parent=self.win)
            return
        if not signing:
            details = " ".join(args) if args else values[0]
            if not messagebox.askyesno(mode, f"{path}\n{summary}\n{details}\n\n"
                    "Confirm the board, memory layout and firmware match. Flash memory will be overwritten. Continue?",
                    parent=self.win, default="no"):
                return

        def work():
            if signing:
                package(self.app, mode, exe, path, values, destination)
                return f"Created {destination}"
            check_image(mode, path, values)
            if mode == PICO:
                arguments(mode, path, values)
                with path.open("rb") as src, (Path(values[0]+"/") / "UPDATE.UF2").open("xb") as dst:
                    shutil.copyfileobj(src, dst)
                return "UF2 copied. Check that the board rebooted into the new firmware."
            if mode == NRF:
                check_nordic(self.app, exe, values)
            prefix = exe if isinstance(exe, list) else [exe]
            run_tool(self.app, [*prefix, *args])
            return f"{mode} programming completed."

        self.app.select_tab(self.app.notebook.tabs()[0])
        record = None if signing else dict(action="Flash", chip=mode, port=values[0], firmware=str(path))
        self.app.begin(mode, f"\n{mode} {path}\n", work, uses_port=False, record=record)
        self.win.destroy()
