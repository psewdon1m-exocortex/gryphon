#!/usr/bin/env python3
"""Render the exact helper bootstrap with pinned release and Updater trust."""
import base64
from pathlib import Path
import re
import sys

helper, version, public_key, output = sys.argv[1:]
root = Path(__file__).resolve().parents[1]
assert helper in ("neptune", "gryphon")
assert re.fullmatch(r"\d+\.\d+\.\d+", version)
updater_version = (root / ".release/servitor.version").read_text().strip()
servitor_tag = (root / ".release/servitor.tag").read_text().strip()
updater_sha = (root / ".release/servitor-bootstrap.sha256").read_text().strip()
assert re.fullmatch(r"\d+\.\d+\.\d+", updater_version)
assert servitor_tag in (f"servitor-v{updater_version}", f"updater-v{updater_version}")
assert re.fullmatch(r"[a-f0-9]{64}", updater_sha)
source = (root / "bootstrap.sh").read_text()
for before, after in {
    "__HOST_HELPER__": helper,
    "__HOST_HELPER_VERSION__": version,
    "__HOST_HELPER_PUBLIC_KEY_BASE64__": base64.b64encode(Path(public_key).read_bytes()).decode(),
    "__SERVITOR_TAG__": servitor_tag,
    "__UPDATER_BOOTSTRAP_SHA256__": updater_sha,
    "__RELEASE_DOWNLOAD_SOURCE__": (root / "scripts/release_download.py").read_text().rstrip(),
}.items():
    assert before in source
    source = source.replace(before, after)
assert "__HOST_HELPER_" not in source and "__UPDATER_" not in source and "__SERVITOR_TAG__" not in source and "__RELEASE_DOWNLOAD_" not in source
Path(output).write_text(source, encoding="utf-8", newline="\n")
