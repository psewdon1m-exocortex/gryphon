"""Validate both archive identities and execute the exact AMD64 release."""
import argparse
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import socket
import subprocess
import tarfile
import tempfile
import time


spec = importlib.util.spec_from_file_location("published", Path(__file__).with_name("verify-published-assets.py"))
published = importlib.util.module_from_spec(spec)
spec.loader.exec_module(published)


def digest(path):
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def check_bundle(directory, version, runtime):
    archive = directory / f"gryphon-linux-{runtime}.tar.gz"
    path = directory / f"gryphon-linux-release-{runtime}.json"
    manifest = json.loads(path.read_bytes())
    if manifest != {
        "schema": "exocortex.gryphon.release.v1", "product": "gryphon-linux",
        "version": version, "runtime": runtime, "artifact": archive.name, "sha256": digest(archive),
    }:
        raise ValueError(f"Archive identity or digest does not match {path.name}")
    published.validate_archive(archive, version, runtime)
    return archive


def check_linux_runtime(archive, version):
    with tempfile.TemporaryDirectory(prefix="gryphon-candidate-") as temporary:
        directory = Path(temporary)
        with tarfile.open(archive, "r:gz") as payload:
            payload.extractall(directory, filter="data")
        runtime = directory / "runtime/node"
        cli = directory / "dist/cli.js"
        admin = directory / "admin.sock"
        client = directory / "client.sock"
        with socket.socket() as listener:
            listener.bind(("127.0.0.1", 0))
            port = listener.getsockname()[1]
        env = {
            "PATH": os.environ["PATH"], "GRYPHON_PUBLIC_PORT": str(port),
            "GRYPHON_DATA_DIR": str(directory / "data"), "GRYPHON_CLIENTS_DIR": str(directory / "clients"),
            "GRYPHON_ADMIN_SOCKET": str(admin), "GRYPHON_CLIENT_SOCKET": str(client),
        }
        result = subprocess.check_output([runtime, "--jitless", cli, "version"], env=env, text=True, timeout=5)
        if result.strip() != version:
            raise ValueError("Packaged Gryphon CLI version differs from the candidate")
        log = directory / "gryphon.log"
        with log.open("wb") as output, subprocess.Popen(
            [runtime, "--jitless", directory / "dist/main.js"], env=env, stdout=output, stderr=subprocess.STDOUT,
        ) as process:
            try:
                deadline = time.monotonic() + 15
                while True:
                    if admin.exists() and client.exists():
                        try:
                            with socket.create_connection(("127.0.0.1", port), timeout=0.2):
                                break
                        except OSError:
                            pass
                    if process.poll() is not None or time.monotonic() >= deadline:
                        raise ValueError("Packaged Gryphon did not expose its sockets and loopback listener")
                    time.sleep(0.1)
                status = json.loads(subprocess.check_output(
                    [runtime, "--jitless", cli, "status"], env=env, timeout=5,
                ))
                if status.get("schema") != "exocortex.gryphon.status.v1" or status.get("version") != version:
                    raise ValueError("Running Gryphon identity differs from the manifest")
                for route, options in (
                    (f"http://127.0.0.1:{port}/health/live", []),
                    ("http://localhost/v1/health", ["--unix-socket", str(client)]),
                ):
                    health = json.loads(subprocess.check_output(
                        ["curl", "-qfsS", "--noproxy", "*", "--max-time", "3", *options, route], timeout=5,
                    ))
                    if health.get("status") != "ok":
                        raise ValueError("Running Gryphon health response differs from the contract")
            finally:
                if process.poll() is None:
                    process.terminate()
                    try:
                        process.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        process.kill()
                        process.wait(timeout=5)
        if process.returncode != 0:
            raise ValueError("Packaged Gryphon did not cleanly exit")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("version")
    args = parser.parse_args()
    amd64 = check_bundle(args.directory, args.version, "linux-x64")
    check_bundle(args.directory, args.version, "linux-arm64")
    check_linux_runtime(amd64, args.version)
    print("Both archive identities and checksums verified; native AMD64 CLI, health and shutdown passed")
