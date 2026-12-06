"""Fetch one public immutable asset with bounded, HTTPS-only retries."""
import argparse
import email.utils
import os
from pathlib import Path
import random
import subprocess
import tempfile
import time
from urllib.parse import urlsplit


TRANSIENT_HTTP = {408, 429, 500, 502, 503, 504}
TRANSIENT_CURL = {5, 6, 7, 18, 28, 52, 55, 56, 92}


def retry_after(headers):
    value = None
    if not headers.is_file():
        return 0
    for line in headers.read_text(encoding="iso-8859-1").splitlines():
        if line.startswith("HTTP/"):
            value = None
        elif line.lower().startswith("retry-after:"):
            value = line.split(":", 1)[1].strip()
    if not value:
        return 0
    if value.isdecimal():
        return int(value) if len(value) <= 9 else float("inf")
    try:
        return max(0, email.utils.parsedate_to_datetime(value).timestamp() - time.time())
    except (TypeError, ValueError, OverflowError):
        return 0


def fetch_once(url, body, headers, maximum, remaining):
    command = [
        "curl", "-q", "--fail", "--silent", "--location", "--proto", "=https",
        "--proto-redir", "=https", "--user-agent", "gryphon-release-assets",
        "--header", "Cache-Control: no-cache", "--connect-timeout", "10",
        "--max-time", f"{remaining:.3f}", "--max-filesize", str(maximum),
        "--dump-header", str(headers), "--write-out", "%{stderr}%{http_code}", "--", url,
    ]
    with subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE) as request:
        try:
            with body.open("xb") as output:
                available = maximum
                while chunk := request.stdout.read1(min(available + 1, 65536)):
                    available -= len(chunk)
                    if available < 0:
                        request.kill()
                        return 63, 0
                    output.write(chunk)
            _, status = request.communicate()
            return request.returncode, int(status) if status.isdigit() else 0
        finally:
            if request.poll() is None:
                request.kill()


def download(url, target, maximum, budget, attempts=4):
    origin = urlsplit(url)
    if origin.scheme != "https" or not origin.hostname or origin.username is not None:
        raise ValueError("Public HTTPS asset URL required")
    if maximum <= 0 or budget <= 0 or attempts < 1:
        raise ValueError("Positive byte, time and attempt limits required")
    target = Path(target)
    deadline = time.monotonic() + budget
    status = "unknown"
    with tempfile.TemporaryDirectory(dir=target.parent) as directory:
        body = Path(directory) / "body"
        headers = Path(directory) / "headers"
        for attempt in range(attempts):
            remaining = deadline - time.monotonic()
            if remaining < 0.1:
                break
            headers.unlink(missing_ok=True)
            body.unlink(missing_ok=True)
            exit_code, code = fetch_once(url, body, headers, maximum, remaining)
            status = f"HTTP {code}, curl {exit_code}" if code else f"curl {exit_code}"
            if exit_code == 0 and code == 200:
                os.link(body, target)
                return
            if code not in TRANSIENT_HTTP and exit_code not in TRANSIENT_CURL:
                break
            delay = max(retry_after(headers), 2 ** attempt + random.uniform(0, 0.5))
            if attempt + 1 == attempts or delay >= deadline - time.monotonic():
                break
            time.sleep(delay)
    raise ValueError(f"Asset download from {origin.hostname} failed ({status})")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("url")
    parser.add_argument("target", type=Path)
    parser.add_argument("maximum", type=int)
    parser.add_argument("budget", type=int)
    args = parser.parse_args()
    download(args.url, args.target, args.maximum, args.budget)
