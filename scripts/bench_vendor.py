"""Verified, user-initiated vendor installs for the Windows desktop app."""
import hashlib
import os
import shutil
import tempfile
import threading
import urllib.request
import zipfile
from pathlib import Path
from tkinter import Toplevel, ttk
from tkinter.scrolledtext import ScrolledText

STM = "STM32_Programmer_CLI"
NORDIC = "nrfjprog"
WINGET = {"JLink": "NordicSemiconductor.JLink", "nrfutil": "NordicSemiconductor.nrfutil"}
DOWNLOADS = {
    STM: ("https://developer.st.com/bundles/p/programmer-2.24.0%2Bst.1-x86_64-windows.bundle",
          "768dd58b45edf33c05f8f16b9f39defbc199e2b70681d3205c60f7bc16e1b38e", 34417166),
    NORDIC: ("https://nsscprodmedia.blob.core.windows.net/prod/software-and-other-downloads/desktop-software/nrf-command-line-tools/sw/versions-10-x-x/10-24-2/nrf-command-line-tools-10.24.2-x64.exe",
             "f3bcd0d7209fbd758a5828a8e5b9afcebfd1281554ea0baaa0c60b8c9aa50ea9", 80356048),
}
NOTES = {
    STM: "Download ST's 2.24.0 CLI bundle (33 MiB) for Bench Flasher. Review the licence before installation. "
         "The desktop GUI and USB drivers are separate.",
    NORDIC: "Download and run Nordic's legacy 10.24.2 installer (77 MiB). "
            "Keep your newer J-Link software if the installer offers an older version.",
    "JLink": "Install SEGGER J-Link from Nordic's Windows Package Manager entry. "
             "Follow the setup and driver prompts.",
    "nrfutil": "Install Nordic nRF Util through Windows Package Manager. "
               "Windows may install its Visual C++ runtime dependency.",
}


def stm_path(extras):
    return extras / "st-programmer" / "bin" / "STM32_Programmer_CLI.exe"


def fetch(app, name, destination):
    url, checksum, size = DOWNLOADS[name]
    digest = hashlib.sha256()
    count, progress = 0, -1
    with urllib.request.urlopen(url, timeout=45) as source, destination.open("xb") as output:
        if not source.geturl().lower().startswith("https://"):
            raise RuntimeError("Insecure vendor download redirect.")
        while True:
            app.job.check()
            block = source.read(256 * 1024)
            if not block:
                break
            count += len(block)
            if count > size:
                raise RuntimeError("Unexpected installer size. Installation stopped.")
            digest.update(block)
            output.write(block)
            if count * 10 // size > progress:
                progress = count * 10 // size
                app.events.put(("log", f"Vendor download {progress * 10}%\n"))
    if count != size or digest.hexdigest() != checksum:
        raise RuntimeError("The vendor file failed verification. Installation stopped.")
    app.job.check()


def review_license(app, text):
    answered = threading.Event()
    accepted = threading.Event()
    job = app.job

    def show():
        if job.cancelled:
            answered.set()
            return
        dialog = Toplevel(app.root)
        dialog.title("STM32CubeProgrammer CLI | Licence agreement")
        dialog.transient(app.root)
        body = ScrolledText(dialog, wrap="word", width=90, height=26)
        body.insert("1.0", text)
        body.configure(state="disabled")
        body.pack(fill="both", expand=True, padx=12, pady=12)

        def close(agree=False):
            if agree:
                accepted.set()
            answered.set()
            dialog.destroy()

        dialog.protocol("WM_DELETE_WINDOW", close)
        ttk.Button(dialog, text="Decline", command=close).pack(side="left", padx=12, pady=10)
        ttk.Button(dialog, text="Accept and install", command=lambda: close(True)).pack(side="right", padx=12, pady=10)
        dialog.grab_set()
        dialog.lift()

    app.events.put(("call", show))
    while not answered.wait(0.2):
        job.check()
    job.check()
    return accepted.is_set()


def install_st(app, extras):
    extras.mkdir(exist_ok=True)
    target = extras / "st-programmer"
    if target.exists():
        raise RuntimeError("STM32 bundle directory already exists. Refresh and check the installation.")
    with tempfile.TemporaryDirectory(dir=extras) as folder:
        archive = Path(folder)/"programmer.zip"
        stage = Path(folder)/"st-programmer"
        fetch(app, STM, archive)
        with zipfile.ZipFile(archive) as bundle:
            terms = "\n\n".join(bundle.read(name).decode("utf-8", errors="replace")
                                for name in ("LICENSE", "LICENSE.THIRDPARTY"))
            if not review_license(app, terms):
                raise app.core.Cancelled("Licence declined.")
            bundle.extractall(stage)
        exe = stm_path(Path(folder))
        code, output = app.run_command([str(exe), "--version"])
        if code or "2.24.0" not in output:
            raise RuntimeError("STM32 CLI startup check failed.")
        app.job.check()
        (stage/".bench-st").write_text("2.24.0")
        stage.rename(target)


def remove_st(extras):
    folder = extras / "st-programmer"
    if (folder.resolve() != extras.resolve() / folder.name or not (folder/".bench-st").is_file()
            or extras.resolve() != extras.parent.resolve() / extras.name):
        raise ValueError("Unrecognized STM32 installation. No files removed.")
    shutil.rmtree(folder)
    return "Bench Flasher's STM32 CLI removed."


def winget_command(name):
    exe = Path(os.environ["LOCALAPPDATA"])/"Microsoft/WindowsApps/winget.exe"
    if not exe.is_file():
        raise RuntimeError("Windows Package Manager is unavailable. Install App Installer or use Vendor link.")
    flags = ["--interactive"] if name == "JLink" else []
    return [str(exe), "install", "--id", WINGET[name], "--exact", "--source", "winget",
            *flags, "--disable-interactivity", "--no-upgrade"]


def install(app, name, extras, locate):
    if locate(name):
        raise RuntimeError("Tool already detected. Refresh before continuing.")
    if name == STM:
        install_st(app, extras)
    elif name == NORDIC:
        with tempfile.TemporaryDirectory() as folder:
            exe = Path(folder)/"nrf-command-line-tools-10.24.2-x64.exe"
            fetch(app, name, exe)
            # Use ShellExecute via PowerShell so Windows can show the publisher and UAC prompts.
            shell = Path(os.environ["SystemRoot"])/"System32/WindowsPowerShell/v1.0/powershell.exe"
            script = ("$ErrorActionPreference='Stop'; "
                      "$p=Start-Process -FilePath $env:BENCH_NORDIC_SETUP -Wait -PassThru; exit $p.ExitCode")
            code, _ = app.run_command([str(shell), "-NoProfile", "-NonInteractive", "-Command", script],
                                      env=dict(os.environ, BENCH_NORDIC_SETUP=str(exe)))
            if code not in (0, 3010):
                raise RuntimeError(f"Nordic setup stopped with exit code {code}.")
    elif name in WINGET:
        code, _ = app.run_command(winget_command(name))
        if code:
            raise RuntimeError(f"WinGet returned {code}. See Tool output or use Vendor link.")
    else:
        raise ValueError("Unknown vendor tool.")
    found = locate(name)
    if not found:
        raise RuntimeError("Setup finished but the tool was not detected. Restart Bench Flasher or browse to the executable.")
    return f"Installed {found}"
