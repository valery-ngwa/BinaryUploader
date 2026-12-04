"""Auto-update from GitHub Releases.

The app asks the GitHub API for the latest release of the repository, compares its tag (v1.3.0) with
APP_VERSION, and offers to download BenchFlasher-Setup.exe. The download is checked (size, Windows
executable header, and the SHA-256 digest GitHub publishes for release assets when present), then the
installer runs silently, replaces the app, and starts the new version.
"""

from __future__ import annotations

import datetime
import hashlib
import json
import os
import subprocess
import threading
import tkinter as tk
import urllib.error
import urllib.request
from pathlib import Path
from tkinter import ttk

from bench_partitions import compare_versions

DEFAULT_REPO = "valery-ngwa/BinaryUploader"
ASSET_NAME = "BenchFlasher-Setup.exe"
USER_AGENT = "BenchFlasher-Updater"  # generic: no user or machine details are sent
CHECK_INTERVAL = datetime.timedelta(days=1)
TIMEOUT = 15


class UpdateError(RuntimeError):
    pass


def latest_release_url(repo):
    return f"https://api.github.com/repos/{repo}/releases/latest"


def fetch_json(url, opener=urllib.request.urlopen):
    request = urllib.request.Request(
        url, headers={"User-Agent": USER_AGENT, "Accept": "application/vnd.github+json"}
    )
    try:
        with opener(request, timeout=TIMEOUT) as response:
            return json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            return None  # no release published yet (or the repository is private)
        if exc.code == 403:
            raise UpdateError("GitHub refused the update check (rate limit). Try again in an hour.") from exc
        raise UpdateError(f"GitHub answered {exc.code} to the update check.") from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise UpdateError("Could not reach GitHub to check for updates. Check the internet connection.") from exc
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise UpdateError("GitHub sent an answer the updater could not read.") from exc


def parse_release(data, current_version):
    """None when there is no newer release, otherwise a dict describing it."""
    if not isinstance(data, dict) or data.get("draft") or data.get("prerelease"):
        return None
    tag = str(data.get("tag_name") or "")
    version = tag[1:] if tag[:1] in ("v", "V") else tag
    if compare_versions(version, current_version) != 1:
        return None
    asset = next(
        (item for item in data.get("assets") or [] if item.get("name") == ASSET_NAME), None
    )
    if asset is None:
        return None  # a release without the installer cannot be installed
    digest = str(asset.get("digest") or "")
    return {
        "version": version,
        "tag": tag,
        "name": data.get("name") or tag,
        "notes": (data.get("body") or "").strip(),
        "page": data.get("html_url") or "",
        "url": asset.get("browser_download_url") or "",
        "size": int(asset.get("size") or 0),
        "sha256": digest.split(":", 1)[1].lower() if digest.startswith("sha256:") else None,
        "published": data.get("published_at") or "",
    }


def check(current_version, repo=DEFAULT_REPO, opener=urllib.request.urlopen):
    return parse_release(fetch_json(latest_release_url(repo), opener), current_version)


def download(release, folder, on_progress=None, cancel=None, opener=urllib.request.urlopen):
    """Download and verify the installer. Returns its path."""
    if not release.get("url", "").startswith("https://") and not release.get("allow_http"):
        raise UpdateError("The update address is not a secure https link. The update was not downloaded.")
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / f"BenchFlasher-Setup-{release['version']}.exe"
    partial = target.with_suffix(".partial")
    digest = hashlib.sha256()
    received = 0
    request = urllib.request.Request(release["url"], headers={"User-Agent": USER_AGENT})
    try:
        with opener(request, timeout=TIMEOUT) as response, partial.open("wb") as handle:
            total = release.get("size") or int(response.headers.get("Content-Length") or 0)
            while True:
                if cancel is not None and cancel.is_set():
                    raise UpdateError("Download cancelled.")
                block = response.read(1 << 16)
                if not block:
                    break
                handle.write(block)
                digest.update(block)
                received += len(block)
                if on_progress:
                    on_progress(received, total)
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        partial.unlink(missing_ok=True)
        raise UpdateError(f"The download stopped. Check the internet connection and try again. {exc}") from exc
    except UpdateError:
        partial.unlink(missing_ok=True)
        raise
    try:
        if release.get("size") and received != release["size"]:
            raise UpdateError(f"The download is incomplete ({received} of {release['size']} bytes).")
        if release.get("sha256") and digest.hexdigest() != release["sha256"]:
            raise UpdateError("The downloaded installer does not match the checksum GitHub published. It was deleted.")
        with partial.open("rb") as handle:
            if handle.read(2) != b"MZ":
                raise UpdateError("The download is not a Windows installer. It was deleted.")
    except UpdateError:
        partial.unlink(missing_ok=True)
        raise
    os.replace(partial, target)
    return target


def installer_command(path):
    """Inno Setup: silent install with a progress window, then the [Run] entry restarts the app."""
    return [str(path), "/SILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/CLOSEAPPLICATIONS"]


def due(last_check, now=None):
    if not last_check:
        return True
    try:
        previous = datetime.datetime.fromisoformat(str(last_check))
    except ValueError:
        return True
    return (now or datetime.datetime.now()) - previous >= CHECK_INTERVAL


class Updater:
    """Update checks and the update dialog for the main window."""

    def __init__(self, app):
        self.app = app
        self.repo = DEFAULT_REPO
        self.auto_check = tk.BooleanVar(value=True)
        self.last_check = None
        self.skipped = None
        self.checking = False

    def state(self):
        return {
            "auto_check": self.auto_check.get(),
            "last_check": self.last_check,
            "skipped": self.skipped,
            "repo": self.repo,
        }

    def restore(self, data):
        if isinstance(data.get("auto_check"), bool):
            self.auto_check.set(data["auto_check"])
        self.last_check = data.get("last_check") or None
        self.skipped = data.get("skipped") or None
        repo = str(data.get("repo") or "")
        if repo.count("/") == 1:
            self.repo = repo

    def startup_check(self):
        if self.auto_check.get() and due(self.last_check):
            self.check(manual=False)

    def check(self, manual=True):
        if self.checking:
            return
        self.checking = True
        if manual:
            self.app.status.configure(text="Checking for updates…")
        current = self.app.core.APP_VERSION

        def work():
            try:
                release, error = check(current, self.repo), None
            except UpdateError as exc:
                release, error = None, str(exc)
            self.app.events.put(("call", lambda: self.checked(release, error, manual)))

        threading.Thread(target=work, daemon=True).start()

    def checked(self, release, error, manual):
        self.checking = False
        core = self.app.core
        if error:
            core.log.info("Update check failed: %s", error)
            if manual:
                core.messagebox.showerror("Check for updates", error, parent=self.app.root)
            return
        self.last_check = datetime.datetime.now().isoformat(timespec="seconds")
        if release is None:
            core.log.info("Update check: %s is the latest version", core.APP_VERSION)
            if manual:
                core.messagebox.showinfo(
                    "Check for updates",
                    f"You have the latest version, {core.APP_VERSION}.",
                    parent=self.app.root,
                )
                self.app.status.configure(text=f"Bench Flasher {core.APP_VERSION} is up to date.")
            return
        core.log.info("Update available: %s", release["version"])
        if not manual and release["version"] == self.skipped:
            return
        self.app.status.configure(text=f"Bench Flasher {release['version']} is available. Help > Check for updates.")
        UpdateDialog(self, release)


class UpdateDialog:
    def __init__(self, updater, release):
        self.updater = updater
        self.app = updater.app
        self.release = release
        self.cancel = threading.Event()
        window = tk.Toplevel(self.app.root)
        self.window = window
        window.title("Update available")
        window.transient(self.app.root)
        window.geometry("620x440")
        window.minsize(480, 320)
        window.columnconfigure(0, weight=1)
        window.rowconfigure(1, weight=1)
        window.configure(background=self.app.palette["bg"])
        core = self.app.core
        ttk.Label(
            window,
            text=f"Bench Flasher {release['version']} is available. You have {core.APP_VERSION}.",
            font=("Segoe UI", 11, "bold"),
            padding=(14, 14, 14, 6),
        ).grid(row=0, column=0, sticky="w")
        notes = tk.Text(window, wrap="word", height=10)
        core.style_console(notes)
        notes.insert("1.0", release["notes"] or "No release notes.")
        notes.configure(state="disabled")
        notes.grid(row=1, column=0, sticky="nsew", padx=14)
        self.progress = ttk.Progressbar(window, maximum=100)
        self.progress.grid(row=2, column=0, sticky="ew", padx=14, pady=(10, 0))
        self.message = ttk.Label(window, text=self.size_text(), style="Hint.TLabel", padding=(14, 4, 14, 0))
        self.message.grid(row=3, column=0, sticky="w")
        buttons = ttk.Frame(window, padding=14)
        buttons.grid(row=4, column=0, sticky="e")
        frozen = getattr(core.sys, "frozen", False)
        self.install_button = ttk.Button(
            buttons,
            text="Install now" if frozen else "Open release page",
            style="Primary.TButton",
            command=self.install if frozen else self.open_page,
        )
        self.install_button.pack(side="left")
        ttk.Button(buttons, text="Later", command=self.close).pack(side="left", padx=(8, 0))
        ttk.Button(buttons, text="Skip this version", command=self.skip).pack(side="left", padx=(8, 0))
        if not frozen:
            self.message.configure(text="Running from source: update the code with git pull instead of the installer.")
        window.protocol("WM_DELETE_WINDOW", self.close)

    def size_text(self):
        size = self.release.get("size") or 0
        return f"Installer: {self.app.core.format_size(size)}." if size else ""

    def close(self):
        self.cancel.set()
        self.window.destroy()

    def skip(self):
        self.updater.skipped = self.release["version"]
        self.close()

    def open_page(self):
        import webbrowser

        webbrowser.open(self.release["page"] or f"https://github.com/{self.updater.repo}/releases/latest")
        self.close()

    def install(self):
        core = self.app.core
        if self.app.busy:
            core.messagebox.showinfo("Update", "Wait for the current operation to finish.", parent=self.window)
            return
        self.install_button.configure(state="disabled")
        self.message.configure(text="Downloading…")
        folder = core.app_data_dir() / "updates"

        def progress(done, total):
            percent = done * 100 / total if total else 0
            text = f"Downloading… {core.format_size(done)}" + (f" of {core.format_size(total)}" if total else "")
            self.app.events.put(("call", lambda: self._progress(percent, text)))

        def work():
            try:
                path = download(self.release, folder, progress, self.cancel)
            except UpdateError as exc:
                message = str(exc)
                self.app.events.put(("call", lambda: self.failed(message)))
                return
            self.app.events.put(("call", lambda: self.run_installer(path)))

        threading.Thread(target=work, daemon=True).start()

    def _progress(self, percent, text):
        if self.window.winfo_exists():
            self.progress.configure(value=percent)
            self.message.configure(text=text)

    def failed(self, message):
        self.app.core.log.info("Update download failed: %s", message)
        if self.window.winfo_exists():
            self.message.configure(text=message)
            self.install_button.configure(state="normal")

    def run_installer(self, path):
        core = self.app.core
        if self.cancel.is_set():
            return
        if self.app.busy:
            self.failed("An operation started. Install the update when it has finished.")
            return
        core.log.info("Starting update installer %s", path)
        try:
            subprocess.Popen(installer_command(path), close_fds=True)
        except OSError as exc:
            self.failed(f"Could not start the installer. {exc}")
            return
        self.window.destroy()
        # Close so the installer can replace the files; it starts the new version when done.
        self.app.close()
