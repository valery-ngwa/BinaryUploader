"""Tests for the GitHub Releases updater. No real network access: GitHub is replaced by fakes."""

import datetime
import hashlib
import io
import json
import sys
import tempfile
import threading
import unittest
import urllib.error
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))

import bench_update as update
from test_bench_flasher import close_window, make_app

INSTALLER = b"MZ" + b"\x90" * 5000


def release_json(tag="v1.3.0", data=INSTALLER, digest=True, **extra):
    asset = {
        "name": "BenchFlasher-Setup.exe",
        "size": len(data),
        "browser_download_url": "https://github.com/x/y/releases/download/v1.3.0/BenchFlasher-Setup.exe",
    }
    if digest:
        asset["digest"] = "sha256:" + hashlib.sha256(data).hexdigest()
    return {
        "tag_name": tag,
        "name": f"Bench Flasher {tag}",
        "body": "Alarms on the Live Graph.",
        "html_url": "https://github.com/x/y/releases/tag/" + tag,
        "assets": [{"name": "notes.txt"}, asset],
        **extra,
    }


class FakeResponse(io.BytesIO):
    def __init__(self, data, headers=None):
        super().__init__(data)
        self.headers = headers or {}


def opener_for(body=None, status=None, chunks=None):
    def opener(request, timeout):
        if status is not None:
            raise urllib.error.HTTPError(request.full_url, status, "error", {}, None)
        if body is not None:
            return FakeResponse(json.dumps(body).encode())
        return FakeResponse(chunks)

    return opener


class ReleaseTests(unittest.TestCase):
    def test_newer_release_is_offered(self):
        release = update.parse_release(release_json("v1.3.0"), "1.2.0")
        self.assertEqual(release["version"], "1.3.0")
        self.assertEqual(release["size"], len(INSTALLER))
        self.assertEqual(release["sha256"], hashlib.sha256(INSTALLER).hexdigest())
        self.assertIn("Alarms", release["notes"])

    def test_same_older_draft_prerelease_or_no_installer(self):
        self.assertIsNone(update.parse_release(release_json("v1.2.0"), "1.2.0"))
        self.assertIsNone(update.parse_release(release_json("v1.1.9"), "1.2.0"))
        self.assertIsNone(update.parse_release(release_json(draft=True), "1.2.0"))
        self.assertIsNone(update.parse_release(release_json(prerelease=True), "1.2.0"))
        no_asset = release_json()
        no_asset["assets"] = [{"name": "notes.txt"}]
        self.assertIsNone(update.parse_release(no_asset, "1.2.0"))
        self.assertIsNone(update.parse_release(release_json("nightly"), "1.2.0"))

    def test_check_handles_github_answers(self):
        self.assertEqual(update.check("1.2.0", opener=opener_for(release_json()))["version"], "1.3.0")
        self.assertIsNone(update.check("1.2.0", opener=opener_for(status=404)))  # no release yet
        with self.assertRaises(update.UpdateError) as caught:
            update.check("1.2.0", opener=opener_for(status=403))
        self.assertIn("rate limit", str(caught.exception))

        def offline(request, timeout):
            raise urllib.error.URLError("no network")

        with self.assertRaises(update.UpdateError):
            update.check("1.2.0", opener=offline)

    def test_daily_check(self):
        now = datetime.datetime(2026, 11, 19, 12, 0)
        self.assertTrue(update.due(None, now))
        self.assertTrue(update.due("garbage", now))
        self.assertFalse(update.due("2026-11-19T08:00:00", now))
        self.assertTrue(update.due("2026-11-18T11:00:00", now))


class DownloadTests(unittest.TestCase):
    def test_verified_download(self):
        release = update.parse_release(release_json(), "1.2.0")
        with tempfile.TemporaryDirectory() as folder:
            progress = []
            path = update.download(
                release, folder, lambda done, total: progress.append(done), opener=opener_for(chunks=INSTALLER)
            )
            self.assertEqual(path.read_bytes(), INSTALLER)
            self.assertEqual(path.name, "BenchFlasher-Setup-1.3.0.exe")
            self.assertEqual(progress[-1], len(INSTALLER))
            self.assertEqual(list(Path(folder).glob("*.partial")), [])

    def test_bad_downloads_are_deleted(self):
        with tempfile.TemporaryDirectory() as folder:
            cases = (
                (update.parse_release(release_json(), "1.2.0"), b"MZ" + b"\x00" * 5000, "checksum"),
                (update.parse_release(release_json(), "1.2.0"), INSTALLER[:100], "incomplete"),
                (update.parse_release(release_json(data=b"PK" + b"\x00" * 10, digest=False), "1.2.0"),
                 b"PK" + b"\x00" * 10, "not a Windows installer"),
            )
            for release, served, message in cases:
                with self.assertRaises(update.UpdateError) as caught:
                    update.download(release, folder, opener=opener_for(chunks=served))
                self.assertIn(message, str(caught.exception))
            self.assertEqual(list(Path(folder).iterdir()), [])

    def test_insecure_link_and_cancel(self):
        release = update.parse_release(release_json(), "1.2.0")
        with tempfile.TemporaryDirectory() as folder:
            with self.assertRaises(update.UpdateError):
                update.download(dict(release, url="http://example.com/x.exe"), folder, opener=opener_for(chunks=INSTALLER))
            cancel = threading.Event()
            cancel.set()
            with self.assertRaises(update.UpdateError):
                update.download(release, folder, cancel=cancel, opener=opener_for(chunks=INSTALLER))
            self.assertEqual(list(Path(folder).iterdir()), [])

    def test_installer_runs_silently(self):
        command = update.installer_command(Path("setup.exe"))
        self.assertIn("/SILENT", command)
        self.assertIn("/SUPPRESSMSGBOXES", command)


class UpdaterWindowTests(unittest.TestCase):
    def setUp(self):
        self.root, self.app = make_app()

    def tearDown(self):
        close_window(self.root)

    def test_settings_and_skip(self):
        updater = self.app.updater
        updater.skipped = "1.3.0"
        updater.last_check = "2026-11-19T08:00:00"
        state = self.app.current_settings()["updates"]
        self.assertEqual(state["skipped"], "1.3.0")
        root, restored = make_app({"updates": state})
        try:
            self.assertEqual(restored.updater.skipped, "1.3.0")
            self.assertFalse(update.due(restored.updater.last_check, datetime.datetime(2026, 11, 19, 9, 0)))
        finally:
            close_window(root)

    def test_skipped_version_is_not_offered_automatically(self):
        updater = self.app.updater
        updater.skipped = "1.3.0"
        release = update.parse_release(release_json(), "1.2.0")
        with patch("bench_update.UpdateDialog") as dialog:
            updater.checked(release, None, manual=False)
            dialog.assert_not_called()
            updater.checked(release, None, manual=True)
            dialog.assert_called_once()

    def test_install_downloads_runs_installer_and_closes(self):
        release = update.parse_release(release_json(), "1.2.0")
        with tempfile.TemporaryDirectory() as folder, patch.object(
            self.app.core, "app_data_dir", return_value=Path(folder)
        ), patch.object(self.app.core.sys, "frozen", True, create=True), patch(
            "bench_update.download", side_effect=lambda r, f, p, c: Path(folder) / "setup.exe"
        ), patch("bench_update.subprocess.Popen") as popen, patch.object(self.app, "close") as close:
            dialog = update.UpdateDialog(self.app.updater, release)
            self.assertEqual(dialog.install_button.cget("text"), "Install now")
            dialog.install()
            for _ in range(100):
                self.app.poll()
                self.root.update()
                if popen.called:
                    break
                threading.Event().wait(0.02)
            popen.assert_called_once()
            self.assertIn("/SILENT", popen.call_args[0][0])
            close.assert_called_once()


if __name__ == "__main__":
    unittest.main()
