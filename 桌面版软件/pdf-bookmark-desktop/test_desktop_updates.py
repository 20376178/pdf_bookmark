import hashlib
import io
import json
import queue
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import pdf_bookmark_desktop as desktop


class DesktopUpdateTests(unittest.TestCase):
    def setUp(self):
        self.app = Mock(events=queue.Queue(), t=lambda key: key)
        self.payload = b"example release asset"
        self.manifest = {
            "app": "PDFBookmarkAssistant",
            "version": "1.2.10",
            "download_url": desktop.desktop_download_url("1.2.10"),
            "sha256": hashlib.sha256(self.payload).hexdigest(),
        }

    def check(self, current):
        response = io.BytesIO(json.dumps(self.manifest).encode())
        with patch.object(desktop, "APP_VERSION", current), patch(
            "urllib.request.urlopen", return_value=response
        ) as request:
            desktop.PdfBookmarkApp.check_update_worker(self.app, silent=True)
        request.assert_called_once_with(desktop.UPDATE_MANIFEST_URL, timeout=12)
        return self.app.events.get_nowait()

    def test_only_newer_versions_prompt(self):
        self.assertEqual(self.check("1.2.9"), ("update_available", self.manifest))
        self.assertEqual(self.check("1.2.10"), ("update_none", True))
        self.assertEqual(self.check("1.3.0"), ("update_none", True))

    def test_rejects_wrong_channel_version_or_missing_checksum(self):
        for field, value in [
            ("app", "OtherApp"),
            ("version", "1.2.10-beta"),
            ("download_url", self.manifest["download_url"].replace("win-v", "xpi-v")),
            ("download_url", self.manifest["download_url"].replace("https:", "http:")),
            ("download_url", desktop.desktop_download_url("1.2.9")),
            ("sha256", ""),
        ]:
            with self.subTest(field=field), patch.dict(self.manifest, {field: value}):
                self.assertEqual(self.check("1.2.9"), ("update_error", (True, "update_manifest_error")))

    def download(self, payload, folder):
        with patch("tempfile.gettempdir", return_value=folder), patch(
            "urllib.request.urlopen", return_value=io.BytesIO(payload)
        ) as request, patch("sys.frozen", True, create=True):
            desktop.PdfBookmarkApp.download_update_worker(self.app, self.manifest)
        request.assert_called_once_with(self.manifest["download_url"], timeout=60)
        return self.app.events.get_nowait()

    def test_verified_package_can_be_installed(self):
        with tempfile.TemporaryDirectory() as folder:
            kind, (_, version) = self.download(self.payload, folder)
            self.assertEqual((kind, version), ("update_ready", "1.2.10"))
            downloaded, _ = self.app.write_update_script.call_args.args
            self.assertEqual(downloaded.read_bytes(), self.payload)

    def test_mismatched_file_is_discarded_before_install(self):
        with tempfile.TemporaryDirectory() as folder:
            event = self.download(b"wrong file", folder)
            self.assertEqual(event, ("update_error", (False, "update_hash_error")))
            self.app.write_update_script.assert_not_called()
            self.assertEqual(list(Path(folder).iterdir()), [])
