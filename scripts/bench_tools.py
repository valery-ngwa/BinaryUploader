"""Installer-owned portable tools and optional vendor integrations."""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import webbrowser
import zipfile
import bench_vendor as vendor
from pathlib import Path
from tkinter import Toplevel, messagebox, ttk
import bench_icons

BASE = Path(sys.executable).parent if getattr(sys, "frozen", False) else Path(__file__).resolve().parents[1] / "dist" / "BenchFlasher"
ARCHIVE = BASE / "programming-tools.zip"
PACK = BASE / "programming-tools"
PYTHON = PACK / "python.exe"
MARKER = ".bench-tool-pack"
EXTRAS = BASE / "programming-addons"
VENDORS = {
    "STM32_Programmer_CLI": ("STM32CubeProgrammer", "ST-LINK vendor flashing", "https://www.st.com/en/development-tools/stm32cubeprog.html"),
    "nrfjprog": ("Nordic command line tools", "Nordic vendor flashing", "https://www.nordicsemi.com/Products/Development-tools/nRF-Command-Line-Tools"),
    "JLink": ("SEGGER J-Link", "J-Link probes", "https://www.segger.com/downloads/jlink/"),
    "nrfutil": ("nRF Util", "Nordic Secure DFU ZIP", "https://www.nordicsemi.com/Products/Development-tools/nRF-Util"),
    "dfu-util": ("dfu-util", "USB DFU programming", "https://dfu-util.sourceforge.net/"),
}


def locate(name):
    if name == vendor.STM and vendor.stm_path(EXTRAS).is_file():
        return str(vendor.stm_path(EXTRAS))
    if name == "dfu-util" and managed_dfu():
        return str(managed_dfu())
    path = shutil.which(name)
    if path:
        return path
    patterns = {
        "STM32_Programmer_CLI": "STMicroelectronics/STM32Cube/STM32CubeProgrammer/bin/STM32_Programmer_CLI.exe",
        "JLink": "SEGGER/JLink*/JLink.exe",
        "nrfjprog": "Nordic Semiconductor/nrf-command-line-tools/bin/nrfjprog.exe",
    }
    if name in patterns:
        for var in ("ProgramFiles", "ProgramFiles(x86)"):
            if os.environ.get(var):
                for candidate in sorted(Path(os.environ[var]).glob(patterns[name]), reverse=True):
                    if candidate.is_file():
                        return str(candidate)
    if name == "dfu-util":
        folder = Path(os.environ.get("PLATFORMIO_CORE_DIR", Path.home()/".platformio")) / "packages/tool-dfuutil"
        return next((str(p) for p in folder.rglob("dfu-util.exe") if p.is_file()), None)
    if name == "nrfutil":
        link = Path(os.environ.get("LOCALAPPDATA", Path.home()))/"Microsoft/WinGet/Links/nrfutil.exe"
        if link.is_file():
            return str(link)
        exe = Path.home()/".nrfutil/bin/nrfutil.exe"
        if exe.is_file():
            return str(exe)
    return None


def managed_dfu():
    return next((p for p in (EXTRAS/"tool-dfuutil").rglob("dfu-util.exe") if p.is_file()), None)


def dfu_command(verb):
    EXTRAS.mkdir(exist_ok=True)
    return portable("platformio") + ["pkg", verb, "--global", "--storage-dir", str(EXTRAS),
                                    "--tool", "platformio/tool-dfuutil"]


def portable(name):
    if PYTHON.is_file() and (PACK / MARKER).is_file():
        return [str(PYTHON), "-m", name]
    return None


def install():
    if PACK.exists():
        raise ValueError("Remove the existing tool pack before installing.")
    with tempfile.TemporaryDirectory(dir=BASE) as temp:
        target = Path(temp) / "pack"
        with zipfile.ZipFile(ARCHIVE) as archive:
            archive.extractall(target)
        if not (target/"python.exe").is_file() or not (target/MARKER).is_file():
            raise ValueError("Invalid tool pack. Run the Bench Flasher installer again.")
        target.rename(PACK)
    return "Offline tools installed."


def remove():
    if PACK.is_symlink() or PACK.resolve() != BASE.resolve()/PACK.name or not (PACK/MARKER).is_file():
        raise ValueError("This folder is not a managed tool pack.")
    shutil.rmtree(PACK)
    return "Offline tools removed. Projects and vendor installations are unchanged."


def versions():
    folder = PACK/"Lib/site-packages"
    names = ("platformio", "imgtool", "pyocd")
    return " / ".join(next((p.name.removesuffix(".dist-info").split("-")[1]
                            for p in folder.glob(name+"-*.dist-info")), "?") for name in names)


REQUIREMENTS = ["platformio>=6.1.19", "imgtool>=2.2.0", "pyocd>=0.38.0", "pip", "setuptools<81"]
DFU_CHECK = """
import sys
from platformio.package.manager.tool import ToolPackageManager
manager = ToolPackageManager(sys.argv[1])
result = manager.outdated(manager.get_package('platformio/tool-dfuutil'))
if not result.latest:
    raise RuntimeError('No compatible DFU version found')
print('DFU_NEW' if result.is_outdated(allow_incompatible=False) else 'DFU_CURRENT')
"""


def available(app, title):
    def read(command):
        code, output = app.run_command(command)
        if code:
            raise RuntimeError("Version check failed. See Tool output.")
        return output

    if title == "Offline pack":
        with tempfile.TemporaryDirectory(dir=BASE) as temp:
            report = Path(temp)/"versions.json"
            output = read(portable("pip") + ["install", "--disable-pip-version-check", "--no-user",
                "--dry-run", "--upgrade", "--only-binary=:all:", "--report", str(report), *REQUIREMENTS])
            if re.search(r"(?i)retrying|could not fetch|connection error|no matching distribution", output):
                raise RuntimeError("Could not reach the package index reliably. Retry the check.")
            changes = json.loads(report.read_text(encoding="utf-8"))["install"]
            return any(item["metadata"]["name"].lower() in ("platformio", "imgtool", "pyocd")
                       for item in changes)
    if title == "dfu-util":
        result = read([str(PYTHON), "-c", DFU_CHECK, str(EXTRAS)])
        if "DFU_CURRENT" in result:
            return False
        if "DFU_NEW" in result:
            return True
        raise RuntimeError("Could not determine dfu-util version.")
    cli = locate("nrfutil")
    if not cli:
        raise RuntimeError("Could not find nRF Util.")
    output = read([cli, "list", "--outdated", "nrf5sdk-tools"])
    count = re.search(r"Found (\d+) upgradeable", output)
    if not count or re.search(r"(?i)failed|unavailable|could not|offline", output):
        raise RuntimeError("Could not check Nordic releases. See Tool output.")
    return int(count[1]) > 0


def update_pack(app):
    """Resolve into a clean staging tree. Keep the working pack until all CLIs start."""
    with tempfile.TemporaryDirectory(dir=BASE) as temp:
        stage = Path(temp)/"new"
        with zipfile.ZipFile(ARCHIVE) as archive:
            for name in archive.namelist():
                if not name.startswith("Lib/"):
                    archive.extract(name, stage)
        command = portable("pip") + ["install", "--no-user", "--disable-pip-version-check",
            "--only-binary=:all:", "--no-compile", "--target", str(stage/"Lib/site-packages"),
            *REQUIREMENTS]
        if app.run_command(command)[0]:
            raise RuntimeError("Download failed. Existing tools retained. See Tool output.")
        for module, option in (("platformio", "--version"), ("bench_imgtool", "version"),
                               ("pyocd", "--version"), ("pip", "--version")):
            if app.run_command([str(stage/"python.exe"), "-m", module, option])[0]:
                raise RuntimeError(f"{module} failed its startup check. Existing tools retained.")
        previous = Path(temp)/"previous"
        PACK.rename(previous)
        try:
            stage.rename(PACK)
        except OSError:
            previous.rename(PACK)
            raise
    return "Updated PlatformIO / imgtool / pyOCD to " + versions()


def addon():
    return Path(os.environ.get("NRFUTIL_HOME", Path.home()/".nrfutil")) / "bin/nrfutil-nrf5sdk-tools.exe"


MANAGED = ("Offline pack", "dfu-util", "nrf5sdk-tools")


def update_managed(app, title):
    if title == "Offline pack":
        return update_pack(app)
    if title == "dfu-util":
        if not managed_dfu() or not portable("platformio"):
            raise RuntimeError("Managed dfu-util or PlatformIO is missing.")
        command = dfu_command("update")
    elif title == "nrf5sdk-tools":
        cli = locate("nrfutil")
        if not cli or not addon().is_file():
            raise RuntimeError("Nordic extension is missing.")
        command = [cli, "upgrade", "nrf5sdk-tools"]
    else:
        raise ValueError("Unsupported managed tool.")
    if app.run_command(command)[0]:
        raise RuntimeError(f"{title} update failed. See Tool output.")
    return f"{title} updated."


def update_batch(app, titles):
    results = []
    failed = []
    for index, title in enumerate(titles, 1):
        app.job.check()
        app.events.put(("log", f"\n[{index}/{len(titles)}] Updating {title}\n"))
        try:
            result = update_managed(app, title)
        except app.core.Cancelled:
            raise
        except (OSError, RuntimeError, ValueError, zipfile.BadZipFile) as exc:
            failed.append(title)
            result = f"{title} failed: {exc}"
        app.events.put(("log", result + "\n"))
        results.append(result)
    if failed:
        raise RuntimeError("Update All failed for " + ", ".join(failed) + ". See Tool output.")
    return " ".join(results)


class VersionProbe:
    """Run read-only checks independently of the current flash or build job."""
    @staticmethod
    def run_command(command):
        result = subprocess.run(command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, encoding="utf-8", errors="replace",
                                timeout=60, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        return result.returncode, result.stdout


class ToolManager:
    def __init__(self, app):
        self.app = app
        self.win = Toplevel(app.root)
        self.win.title("Programming tools")
        self.win.transient(app.root)
        caption = ttk.Frame(self.win, padding=(16, 12, 16, 0))
        caption.pack(fill="x")
        ttk.Label(caption, text="Programming tools", style="Section.TLabel").pack(side="left")
        self.body = ttk.Frame(self.win, padding=(16, 8, 16, 14))
        self.body.columnconfigure(1, weight=1)
        self.body.columnconfigure(4, minsize=132)
        self.body.pack(fill="both", expand=True)
        self.pending = set()
        self.updating = False
        self.refresh()

    def refresh(self):
        if not self.win.winfo_exists():
            return
        if self.pending or self.updating:
            return
        self.available_tools = set()
        for child in self.body.winfo_children():
            child.destroy()
        def row(title, purpose, state, action="", callback=None, secondary=None, update=None, website=None):
            i = self.body.grid_size()[1]
            for j, text in enumerate((title, purpose, state)):
                style = "Column.TLabel" if not i else "Hint.TLabel" if j == 1 else "TLabel"
                ttk.Label(self.body, text=text, style=style).grid(row=i, column=j, sticky="w", padx=7, pady=9)
            if action:
                control = ttk.Button(self.body, text=action, command=callback, style="Action.TButton" if i else "TButton")
                control.grid(row=i, column=3, sticky="ew", padx=4, pady=2)
                if action == "Refresh":
                    self.refresh_button = bench_icons.decorate(control, "Refresh", self.app.palette["accent"])
            if secondary:
                ttk.Button(self.body, text="Windows apps", style="Action.TButton", command=lambda: os.startfile("ms-settings:appsfeatures")).grid(row=i,column=4,sticky="ew")
            if website:
                ttk.Button(self.body, text="Vendor link", style="Action.TButton", command=lambda: webbrowser.open(website)).grid(row=i,column=4,sticky="ew")
            if update:
                button = ttk.Button(self.body)
                button.grid(row=i, column=4, sticky="ew", pady=2)
                self.check(title, button, update)
        row("Programming tool", "Used for", "Status", "Refresh", self.refresh)
        self.all_button = ttk.Button(self.body, text="Update All", style="Primary.TButton", command=self.update_all, state="disabled")
        self.all_button.grid(row=0, column=4, sticky="ew")
        if self.app.updater.auto_check.get():
            row("Bench Flasher", "Application and installer", self.app.core.APP_VERSION,
                update=lambda: self.app.updater.check(manual=True))
        else:
            row("Bench Flasher", "Application and installer", self.app.core.APP_VERSION,
                "Check updates", lambda: self.app.updater.check(manual=True))
        row("ESP / ArduinoOTA / RP2040", "Serial, Wi-Fi, BOOTSEL", "Built in")
        import mcu_pico
        row("Pico SDK", "Pico / Pico 2 offline builds", "2.2.0 bundled" if mcu_pico.bundled() else "Run setup")
        ready = bool(portable("platformio"))
        row("Offline pack", "PlatformIO, imgtool, pyOCD", versions() if ready else "Available" if ARCHIVE.is_file() else "Run setup",
            "Remove pack" if ready else "Install pack" if ARCHIVE.is_file() else "",
            lambda: self.change("Remove offline tools" if ready else "Install offline tools", remove if ready else install),
            update=(lambda: self.change("Update offline tools", lambda: update_managed(self.app, "Offline pack"),
                "Download compatible releases from PyPI. Remove and reinstall to restore bundled versions.")) if ready else None)
        for name, (title, use, url) in VENDORS.items():
            path = locate(name)
            if name == "dfu-util" and ready and (not path or managed_dfu()):
                if path:
                    row(title, use, "Installed", "Remove", lambda: self.cli("Remove dfu-util", dfu_command("uninstall")),
                        update=lambda: self.change("Update dfu-util", lambda: update_managed(self.app, "dfu-util")))
                else:
                    row(title, use, "Optional", "Download", lambda: self.cli("Download dfu-util", dfu_command("install")))
            elif not path and name in vendor.NOTES:
                row(title, use, "Not installed", "Install",
                    lambda key=name: self.install_vendor(key), website=url)
            elif name == vendor.STM and path == str(vendor.stm_path(EXTRAS)):
                row(title, use, "CLI 2.24.0", "Remove",
                    lambda: self.change("Remove STM32 CLI", lambda: vendor.remove_st(EXTRAS)), website=url)
            else:
                row(title, use, "External" if path else "Not found", "Vendor link" if path else "Download link",
                    lambda link=url: webbrowser.open(link), bool(path) and name != "dfu-util")
        cli = locate("nrfutil")
        if ready:
            row("pyOCD targets", "Supported controller IDs", "Built in", "List targets",
                lambda: self.cli("List pyOCD targets in Tool output", portable("pyocd")+["list", "--targets"]))
        has = addon().is_file()
        verb = "uninstall" if has else "install"
        row("nrf5sdk-tools", "nRF Util extension", "Detected" if has else "Missing" if cli else "Get nRF Util first",
            ("Remove" if has else "Download") if cli else "",
            lambda: self.cli(verb.title()+" nrf5sdk-tools", [cli, verb, "nrf5sdk-tools"]),
            update=(lambda: self.change("Update nrf5sdk-tools", lambda: update_managed(self.app, "nrf5sdk-tools"))) if cli and has else None)
        ttk.Label(self.body, text="Update All installs available managed tool updates. Bench Flasher updates separately because it restarts.\n"
                  "Install downloads the selected tool. Follow any setup prompts. Vendor link opens the publisher's website.",
                  style="Hint.TLabel", justify="left").grid(row=self.body.grid_size()[1], column=0, columnspan=5, sticky="w", pady=(14,0))

    def install_vendor(self, name):
        if self.pending or self.updating or self.app.busy:
            messagebox.showinfo("Install", "Wait for the current checks or operation to finish.", parent=self.win)
            return
        title = "Install " + VENDORS[name][0]
        if not messagebox.askyesno(title, vendor.NOTES[name] + "\n\nContinue?", parent=self.win):
            return
        self.updating = True
        self.refresh_button.configure(state="disabled")
        self.all_button.configure(state="disabled")
        self.app.select_tab(self.app.notebook.tabs()[0])

        def finished(ok, message):
            self.updating = False
            self.refresh()
            if self.win.winfo_exists():
                notify = messagebox.showinfo if ok else messagebox.showwarning
                notify(title, message, parent=self.win)

        self.app.begin(title, f"\n{title}\n", lambda: vendor.install(self.app, name, EXTRAS, locate),
                       uses_port=False, on_done=finished)

    def update_all(self):
        titles = tuple(name for name in MANAGED if name in self.available_tools)
        if not titles or self.pending or self.updating or self.app.busy:
            return
        detail = "\n".join(f"  - {name}" for name in titles)
        if not messagebox.askyesno("Update All", f"Install these updates?\n\n{detail}\n\n"
                                   "Other tools will continue if one fails.", parent=self.win):
            return
        self.updating = True
        self.all_button.configure(state="disabled", text="Updating...")
        self.refresh_button.configure(state="disabled")

        def finished(ok, message):
            self.updating = False
            self.refresh()
            if self.win.winfo_exists():
                show = messagebox.showinfo if ok else messagebox.showwarning
                show("Update All", message, parent=self.win)

        self.app.begin("Update All", "\nUpdating managed tools\n", lambda: update_batch(self.app, titles),
                       uses_port=False, on_done=finished)

    def check(self, title, button, update):
        import bench_update
        current, repo = self.app.core.APP_VERSION, self.app.updater.repo
        if self.updating:
            return
        self.pending.add(title)
        self.all_button.configure(state="disabled")
        self.refresh_button.configure(state="disabled")
        button.configure(text="Checking...", state="disabled")

        def work():
            try:
                if title == "Bench Flasher":
                    newer = bench_update.check(current, repo) is not None
                else:
                    newer = available(VersionProbe(), title)
            except Exception as exc:
                self.app.events.put(("log", f"{title} version check failed: {exc}\n"))
                newer = None
            self.app.events.put(("call", lambda: done(newer)))

        def done(newer):
            self.pending.discard(title)
            if not button.winfo_exists():
                return
            if newer and title in MANAGED:
                self.available_tools.add(title)
            if not self.pending:
                self.refresh_button.configure(state="normal")
                if self.available_tools:
                    self.all_button.configure(state="normal", text=f"Update All ({len(self.available_tools)})")
            button.configure(state="normal")
            if newer is None:
                button.configure(text="Retry check", command=lambda: self.check(title, button, update))
            elif newer:
                button.configure(text="Review release" if title == "Bench Flasher" else "Update", style="Primary.TButton", command=update)
            else:
                button.configure(text="Up to date", state="disabled")

        threading.Thread(target=work, daemon=True).start()

    def cli(self, label, command):
        def work():
            if self.app.run_command(command)[0]:
                raise RuntimeError(label+" failed. See Tool output.")
            return label+" completed."
        self.change(label, work, " ".join(command))

    def change(self, label, work, detail=""):
        if self.updating:
            return
        if self.pending:
            messagebox.showinfo(label, "Wait for the version checks to finish.", parent=self.win)
            return
        if messagebox.askyesno(label, label + "?\n" + detail, parent=self.win):
            self.app.begin(label, "\n"+label+"\n", work, uses_port=False, on_success=self.refresh)

