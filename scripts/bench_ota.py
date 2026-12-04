"""Wi-Fi OTA tab: uploads firmware to boards running ArduinoOTA (the espota protocol).

The protocol matches espota.py from Arduino-ESP32:
  1. UDP invitation to the board (port 3232): "<command> <local port> <size> <md5>\\n"
  2. Optional MD5 challenge when the board has an OTA password ("AUTH <nonce>")
  3. The board connects back over TCP and receives the image in 1 KiB chunks.
"""

from __future__ import annotations

import hashlib
import os
import socket
import threading
import time
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

FLASH = 0
FILESYSTEM = 100
AUTH = 200
DEFAULT_PORT = 3232
CHUNK = 1024
SERVICE = "_arduino._tcp.local."


class OtaError(RuntimeError):
    pass


def invitation(command, local_port, size, md5):
    return f"{command} {local_port} {size} {md5}\n".encode()


def auth_response(password, nonce, size, md5, host, salt=None):
    """The (cnonce, result) pair ArduinoOTA expects for password authentication."""
    salt = salt if salt is not None else f"{time.time()}{os.getpid()}"
    cnonce = hashlib.md5(f"{salt}{size}{md5}{host}".encode()).hexdigest()
    passmd5 = hashlib.md5(password.encode()).hexdigest()
    result = hashlib.md5(f"{passmd5}:{nonce}:{cnonce}".encode()).hexdigest()
    return cnonce, result


def upload(
    host,
    path,
    port=DEFAULT_PORT,
    password="",
    command=FLASH,
    on_progress=None,
    cancel=None,
    invite_timeout=2.0,
    invite_tries=5,
    connect_timeout=15.0,
):
    """Send an image to an ArduinoOTA board. Raises OtaError with a readable message."""
    data = Path(path).read_bytes()
    if not data:
        raise OtaError(f"{path} is empty.")
    md5 = hashlib.md5(data).hexdigest()
    on_progress = on_progress or (lambda done, total: None)
    cancel = cancel or threading.Event()
    try:
        address = socket.getaddrinfo(host, port, socket.AF_INET, socket.SOCK_DGRAM)[0][4]
    except OSError as exc:
        raise OtaError(f"Could not find {host} on the network. Check the address and that the board is on Wi-Fi.") from exc
    server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        server.bind(("0.0.0.0", 0))
        server.listen(1)
        local_port = server.getsockname()[1]
        udp = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            udp.settimeout(invite_timeout)
            reply = None
            for _attempt in range(invite_tries):
                if cancel.is_set():
                    raise OtaError("OTA upload cancelled.")
                udp.sendto(invitation(command, local_port, len(data), md5), address)
                try:
                    reply = udp.recv(64).decode(errors="replace").strip()
                    break
                except socket.timeout:
                    continue
            if reply is None:
                raise OtaError(
                    f"{host} did not answer the OTA invitation on UDP port {port}. Check that the firmware "
                    "calls ArduinoOTA.begin() and ArduinoOTA.handle(), and that the board is on the same network."
                )
            if reply.startswith("AUTH"):
                if not password:
                    raise OtaError("The board asks for an OTA password. Enter it and try again.")
                nonce = reply.split()[1] if len(reply.split()) > 1 else ""
                cnonce, result = auth_response(password, nonce, len(data), md5, host)
                udp.sendto(f"{AUTH} {cnonce} {result}\n".encode(), address)
                udp.settimeout(10)
                try:
                    reply = udp.recv(64).decode(errors="replace").strip()
                except socket.timeout as exc:
                    raise OtaError("The board did not answer the password check.") from exc
                if reply != "OK":
                    raise OtaError("The OTA password was refused.")
            elif reply != "OK":
                raise OtaError(f"The board refused the OTA upload: {reply!r}.")
        finally:
            udp.close()
        server.settimeout(connect_timeout)
        try:
            connection, _peer = server.accept()
        except socket.timeout as exc:
            raise OtaError(
                "The board accepted the invitation but did not connect back. Windows Firewall may be blocking "
                "Bench Flasher: allow it on private networks, then try again."
            ) from exc
        with connection:
            connection.settimeout(10)
            sent = 0
            last_ok = False
            while sent < len(data):
                if cancel.is_set():
                    raise OtaError("OTA upload cancelled. The board keeps its current firmware.")
                chunk = data[sent:sent + CHUNK]
                try:
                    connection.sendall(chunk)
                    response = connection.recv(32)
                except OSError as exc:
                    raise OtaError(f"The connection dropped after {sent} of {len(data)} bytes. {exc}") from exc
                sent += len(chunk)
                last_ok = b"OK" in response
                on_progress(sent, len(data))
            if last_ok:
                return len(data)
            connection.settimeout(60)
            for _attempt in range(5):
                try:
                    response = connection.recv(32)
                except OSError as exc:
                    raise OtaError(f"No result from the board after sending the image. {exc}") from exc
                if b"OK" in response:
                    return len(data)
                if b"ERROR" in response or not response:
                    break
            raise OtaError("The board reported an error after receiving the image. It keeps its current firmware.")
    finally:
        server.close()


def discover(timeout=3.0):
    """ArduinoOTA boards announced over mDNS: list of dicts with name, host, address, port, board, auth."""
    try:
        from zeroconf import ServiceBrowser, Zeroconf
    except ImportError as exc:
        raise OtaError("Device discovery needs the zeroconf package. Run: python -m pip install zeroconf") from exc
    found = {}
    lock = threading.Lock()

    class Listener:
        def add_service(self, zc, type_, name):
            info = zc.get_service_info(type_, name, timeout=1500)
            if info is None:
                return
            addresses = info.parsed_addresses()
            props = {
                (k.decode(errors="replace") if isinstance(k, bytes) else str(k)): (
                    v.decode(errors="replace") if isinstance(v, bytes) else str(v or "")
                )
                for k, v in (info.properties or {}).items()
            }
            with lock:
                found[name] = {
                    "name": name.replace("." + type_, ""),
                    "host": (info.server or "").rstrip("."),
                    "address": addresses[0] if addresses else "",
                    "port": info.port or DEFAULT_PORT,
                    "board": props.get("board", ""),
                    "auth": props.get("auth_upload", "") == "yes",
                }

        def update_service(self, zc, type_, name):
            self.add_service(zc, type_, name)

        def remove_service(self, zc, type_, name):
            return None

    zc = Zeroconf()
    try:
        ServiceBrowser(zc, SERVICE, Listener())
        time.sleep(timeout)
    finally:
        zc.close()
    with lock:
        return sorted(found.values(), key=lambda item: item["name"].lower())


class OtaTab:
    def __init__(self, notebook, app):
        self.app = app
        frame = ttk.Frame(notebook, padding=12)
        frame.columnconfigure(1, weight=1)
        frame.rowconfigure(5, weight=1)
        self.frame = frame
        notebook.add(frame, text="Wi-Fi OTA")
        ttk.Label(frame, text="Board address").grid(row=0, column=0, sticky="w", pady=4)
        address_row = ttk.Frame(frame)
        address_row.grid(row=0, column=1, columnspan=2, sticky="ew", padx=8, pady=4)
        address_row.columnconfigure(0, weight=1)
        self.host = ttk.Entry(address_row)
        self.host.grid(row=0, column=0, sticky="ew")
        ttk.Label(address_row, text="Port").grid(row=0, column=1, padx=(12, 6))
        self.port = ttk.Entry(address_row, width=7)
        self.port.insert(0, str(DEFAULT_PORT))
        self.port.grid(row=0, column=2)
        ttk.Label(address_row, text="Password").grid(row=0, column=3, padx=(12, 6))
        self.password = ttk.Entry(address_row, width=16, show="•")
        self.password.grid(row=0, column=4)
        ttk.Label(frame, text="Image").grid(row=1, column=0, sticky="w", pady=4)
        self.source = tk.StringVar(value="build")
        source_row = ttk.Frame(frame)
        source_row.grid(row=1, column=1, columnspan=2, sticky="ew", padx=8, pady=4)
        source_row.columnconfigure(3, weight=1)
        ttk.Radiobutton(source_row, text="Project build (firmware.bin)", value="build", variable=self.source).grid(
            row=0, column=0, sticky="w"
        )
        ttk.Radiobutton(source_row, text="File", value="file", variable=self.source).grid(
            row=0, column=1, sticky="w", padx=(12, 6)
        )
        self.file = ttk.Entry(source_row)
        self.file.grid(row=0, column=3, sticky="ew")
        ttk.Button(source_row, text="Browse", command=self.browse).grid(row=0, column=4, padx=(6, 0))
        options = ttk.Frame(frame)
        options.grid(row=2, column=0, columnspan=3, sticky="w", pady=4)
        self.target = tk.StringVar(value="firmware")
        ttk.Radiobutton(options, text="Firmware", value="firmware", variable=self.target).pack(side="left")
        ttk.Radiobutton(options, text="Filesystem image (SPIFFS / LittleFS)", value="filesystem", variable=self.target).pack(
            side="left", padx=(12, 0)
        )
        self.build_first = tk.BooleanVar(value=False)
        ttk.Checkbutton(options, text="Build the project first", variable=self.build_first).pack(side="left", padx=(24, 0))
        actions = ttk.Frame(frame)
        actions.grid(row=3, column=0, columnspan=3, sticky="w", pady=(8, 8))
        self.upload_button = ttk.Button(actions, text="Upload over Wi-Fi", style="Primary.TButton", command=self.start)
        self.upload_button.pack(side="left")
        self.discover_button = ttk.Button(actions, text="Find boards", command=self.find)
        self.discover_button.pack(side="left", padx=(8, 0))
        self.progress = ttk.Progressbar(actions, length=260, maximum=100)
        self.progress.pack(side="left", padx=(16, 0))
        self.progress_label = ttk.Label(actions, text="", style="Hint.TLabel")
        self.progress_label.pack(side="left", padx=(8, 0))
        ttk.Label(frame, text="Boards found on the network (double-click to use)", style="Hint.TLabel").grid(
            row=4, column=0, columnspan=3, sticky="w"
        )
        table = ttk.Frame(frame)
        table.grid(row=5, column=0, columnspan=3, sticky="nsew", pady=(4, 0))
        table.columnconfigure(0, weight=1)
        table.rowconfigure(0, weight=1)
        self.tree = ttk.Treeview(table, columns=("name", "address", "port", "board", "auth"), show="headings", height=5)
        for column, title, width in (
            ("name", "Name", 220),
            ("address", "Address", 140),
            ("port", "Port", 60),
            ("board", "Board", 160),
            ("auth", "Password", 80),
        ):
            self.tree.heading(column, text=title)
            self.tree.column(column, width=width, stretch=column == "name")
        self.tree.grid(row=0, column=0, sticky="nsew")
        self.tree.bind("<Double-1>", self.use_selected)
        ttk.Label(
            frame,
            text=(
                "Works with firmware that runs ArduinoOTA. The board must be on the same network. "
                "Windows asks once to let Bench Flasher through the firewall; allow private networks. "
                "A failed or cancelled OTA upload leaves the board on its current firmware."
            ),
            style="Hint.TLabel",
            wraplength=900,
            justify="left",
        ).grid(row=6, column=0, columnspan=3, sticky="w", pady=(8, 0))

    def state(self):
        # The OTA password is deliberately not saved.
        return {
            "host": self.host.get().strip(),
            "port": self.port.get().strip(),
            "source": self.source.get(),
            "file": self.file.get().strip(),
            "target": self.target.get(),
            "build_first": self.build_first.get(),
        }

    def restore(self, data):
        for entry, key in ((self.host, "host"), (self.port, "port"), (self.file, "file")):
            if data.get(key):
                entry.delete(0, "end")
                entry.insert(0, str(data[key]))
        if data.get("source") in ("build", "file"):
            self.source.set(data["source"])
        if data.get("target") in ("firmware", "filesystem"):
            self.target.set(data["target"])
        if isinstance(data.get("build_first"), bool):
            self.build_first.set(data["build_first"])

    def browse(self):
        name = filedialog.askopenfilename(
            parent=self.frame, title="Image to upload", filetypes=[("Binary image", "*.bin"), ("All files", "*.*")]
        )
        if name:
            self.file.delete(0, "end")
            self.file.insert(0, name)
            self.source.set("file")

    def use_selected(self, _event=None):
        selection = self.tree.selection()
        if not selection:
            return
        name, address, port, _board, _auth = self.tree.item(selection[0], "values")
        self.host.delete(0, "end")
        self.host.insert(0, address or name)
        self.port.delete(0, "end")
        self.port.insert(0, str(port))

    def find(self):
        self.discover_button.configure(state="disabled")
        self.app.status.configure(text="Looking for ArduinoOTA boards on the network…")

        def work():
            try:
                boards = discover()
                error = None
            except (OtaError, OSError) as exc:
                boards, error = [], str(exc)
            self.app.events.put(("call", lambda: self.found(boards, error)))

        threading.Thread(target=work, daemon=True).start()

    def found(self, boards, error):
        self.discover_button.configure(state="normal")
        self.tree.delete(*self.tree.get_children())
        if error:
            messagebox.showerror("Find boards", error, parent=self.frame)
            return
        for board in boards:
            self.tree.insert(
                "", "end",
                values=(board["name"], board["address"], board["port"], board["board"], "yes" if board["auth"] else "no"),
            )
        self.app.status.configure(
            text=f"Found {len(boards)} OTA board(s)." if boards else
            "No OTA boards answered. Check that they run ArduinoOTA and are on this network."
        )

    def image_path(self):
        if self.source.get() == "file":
            name = self.file.get().strip()
            if not name or not Path(name).is_file():
                raise ValueError("Choose the image file to upload.")
            return Path(name)
        project = self.app.project_path.get().strip()
        environment = self.app.environment.get().strip()
        if not project or not environment:
            raise ValueError("Choose the project and environment on the Build & Upload tab.")
        name = "firmware.bin" if self.target.get() == "firmware" else None
        build = Path(project) / ".pio" / "build" / environment
        if name:
            return build / name
        for candidate in ("littlefs.bin", "spiffs.bin", "fatfs.bin"):
            if (build / candidate).is_file():
                return build / candidate
        raise ValueError(
            f"No filesystem image in {build}. Run PlatformIO 'Build Filesystem Image' first, or choose a file."
        )

    def start(self):
        host = self.host.get().strip()
        try:
            if not host:
                raise ValueError("Enter the board's IP address or hostname, or use Find boards.")
            port = int(self.port.get().strip() or DEFAULT_PORT)
            path = self.image_path()
            build_first = self.build_first.get() and self.source.get() == "build"
            if not build_first and not path.is_file():
                raise ValueError(f"{path} was not found. Build the project first, or tick Build the project first.")
            pio = self.app.locate_platformio(silent=False) if build_first else None
            if build_first and pio is None:
                return
        except ValueError as exc:
            messagebox.showerror("Wi-Fi OTA", str(exc), parent=self.frame)
            return
        password = self.password.get()
        command = FLASH if self.target.get() == "firmware" else FILESYSTEM
        what = "firmware" if command == FLASH else "filesystem image"
        if not messagebox.askyesno(
            "Wi-Fi OTA",
            f"{host}:{port}\n{path}\n\nUpload this {what} over Wi-Fi?\nThe board restarts when it is done.",
            parent=self.frame,
        ):
            return
        core = self.app.core
        project = self.app.project_path.get().strip()
        environment = self.app.environment.get().strip()
        self.progress.configure(value=0)
        self.progress_label.configure(text="")

        def progress(done, total):
            percent = done * 100 / total
            self.app.events.put(("call", lambda: self._progress(percent, done, total)))

        def work():
            job = self.app.job
            if build_first:
                code, output = self.app.run_command(core.platformio_command(pio, project, environment))
                if code:
                    raise RuntimeError(core.explain_tool_error("Build", output, code))
                if not path.is_file():
                    raise RuntimeError(f"The build did not produce {path}.")
            self.app.events.put(("log", f"Sending {path.name} ({path.stat().st_size} bytes) to {host}:{port}\n"))
            try:
                upload(host, path, port, password, command, on_progress=progress, cancel=job.cancel_event)
            except OtaError as exc:
                raise RuntimeError(str(exc)) from exc
            return f"OTA upload to {host} completed. The board is restarting."

        self.app.begin(
            "OTA upload",
            f"\nOTA upload {path.name} → {host}:{port}\n",
            work,
            uses_port=False,
            record={"action": "OTA upload", "firmware": str(path), "port": host},
        )

    def _progress(self, percent, done, total):
        self.progress.configure(value=percent)
        self.progress_label.configure(text=f"{percent:.0f}%  ({done // 1024} / {total // 1024} KiB)")
