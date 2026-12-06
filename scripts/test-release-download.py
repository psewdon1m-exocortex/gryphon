"""Regressions for retry deadlines and incomplete public release downloads."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import release_download as release


class ReleaseDownload(unittest.TestCase):
    url = "https://release.example.invalid/asset"

    def test_retry_after_and_atomic_install(self):
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "asset"
            results = iter([(22, 503), (0, 200)])

            def serve(_url, body, headers, _maximum, _remaining):
                result = next(results)
                body.write_bytes(b"complete" if result[0] == 0 else b"interrupted")
                headers.write_text("HTTP/1.1 503 Failure\nRetry-After: 3\n")
                self.assertFalse(target.exists())
                return result

            with patch.object(release, "fetch_once", side_effect=serve), patch.object(release.time, "sleep") as sleep:
                release.download(self.url, target, 12, 20)
            self.assertEqual(target.read_bytes(), b"complete")
            sleep.assert_called_once_with(3)

    def test_permanent_error_leaves_no_file(self):
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "asset"
            with patch.object(release, "fetch_once", return_value=(22, 404)) as call:
                with self.assertRaisesRegex(ValueError, "HTTP 404"):
                    release.download(self.url, target, 12, 20)
            call.assert_called_once()
            self.assertFalse(target.exists())

    def test_retry_after_cannot_overrun_deadline(self):
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "asset"
            with patch.object(release, "fetch_once", return_value=(22, 429)) as call, \
                    patch.object(release, "retry_after", return_value=120):
                with self.assertRaisesRegex(ValueError, "HTTP 429"):
                    release.download(self.url, target, 12, 5)
            call.assert_called_once()
            self.assertFalse(target.exists())

    def test_attempt_count_is_bounded(self):
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "asset"
            with patch.object(release, "fetch_once", return_value=(56, 0)) as call, \
                    patch.object(release.time, "sleep"):
                with self.assertRaisesRegex(ValueError, "curl 56"):
                    release.download(self.url, target, 12, 20)
            self.assertEqual(call.call_count, 4)
            self.assertFalse(target.exists())

    def test_non_https_and_credentials_are_rejected(self):
        for url in ("file:///test", "http://release.example.invalid", "https://x:y@release.example.invalid"):
            with self.assertRaisesRegex(ValueError, "Public HTTPS"):
                release.download(url, Path("unused"), 12, 20)


if __name__ == "__main__":
    unittest.main()
