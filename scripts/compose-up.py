#!/usr/bin/env python3
"""Validate the standalone Gryphon Compose deployment before Docker creates anything."""

import errno
import ipaddress
import json
import re
import shutil
import socket
import subprocess
import sys
from urllib.parse import urlsplit


ORIGINS = ("GRYPHON_PUBLIC_ORIGIN", "GRYPHON_KERNEL_URL", "KERNEL_URL", "TELEGRAM_API_BASE_URL")
EXAMPLE_DOMAINS = ("example", "example.com", "example.net", "example.org", "invalid")
HOST_LABEL = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$", re.IGNORECASE)


def valid_origin(name, value):
    try:
        address = urlsplit(value)
        host = (address.hostname or "").rstrip(".")
        port = address.port
        schemes = ("http", "https") if name == "TELEGRAM_API_BASE_URL" else ("https",)
        if (address.scheme not in schemes or address.username is not None or address.password is not None
                or address.query or address.fragment or port == 0
                or any(char.isspace() or char in "<>\\{}" for char in value)
                or (name != "TELEGRAM_API_BASE_URL" and address.path not in ("", "/"))):
            return False
        try:
            ipaddress.ip_address(host)
            return True
        except ValueError:
            labels = host.encode("idna").decode("ascii").lower()
            example = any(labels == suffix or labels.endswith("." + suffix) for suffix in EXAMPLE_DOMAINS)
            return not example and all(HOST_LABEL.fullmatch(label) for label in labels.split("."))
    except (UnicodeError, ValueError):
        return False


def compose_port(service):
    environment = service.get("environment") or {}
    for name in ORIGINS:
        value = (environment.get(name) or "").strip()
        if value and not valid_origin(name, value):
            raise ValueError(f"{name} must use a valid configured origin")
    ports = service.get("ports") or []
    if len(ports) != 1:
        raise ValueError("Gryphon requires one published loopback TCP port")
    port = ports[0]
    try:
        host = ipaddress.ip_address(port["host_ip"])
        published = int(port["published"])
        target = int(port["target"])
        app_port = int(environment.get("GRYPHON_PUBLIC_PORT") or 18380)
        if not host.is_loopback or port.get("protocol", "tcp") != "tcp" or not 1 <= published <= 65535 or target != app_port:
            raise ValueError
    except (KeyError, TypeError, ValueError):
        raise ValueError("Gryphon requires a loopback TCP mapping to GRYPHON_PUBLIC_PORT") from None
    return host, published, target


def docker_output(*args):
    return subprocess.run(args, check=True, stdout=subprocess.PIPE, text=True).stdout


def check_port(compose, host, published, target):
    own = docker_output(*compose, "ps", "--status", "running", "-q", "gryphon").split()
    running = docker_output("docker", "ps", "--no-trunc", "-q").split()
    mapping = "{{json .Id}}\t{{json .Name}}\t{{json .NetworkSettings.Ports}}"
    owns_port = False
    if running:
        for line in docker_output("docker", "inspect", "--format", mapping, *running).splitlines():
            identifier, name, ports = map(json.loads, line.split("\t"))
            for key, entries in (ports or {}).items():
                if not key.endswith("/tcp"):
                    continue
                for entry in entries or []:
                    address = ipaddress.ip_address(entry["HostIp"])
                    if int(entry["HostPort"]) != published or (
                        address != host and not (address.is_unspecified and address.version == host.version)
                    ):
                        continue
                    if address == host and key == f"{target}/tcp" and any(identifier.startswith(item) for item in own):
                        owns_port = True
                    else:
                        raise ValueError(f"TCP {host}:{published} is already published by Docker container {name}")
    if owns_port:
        return
    family = socket.AF_INET6 if host.version == 6 else socket.AF_INET
    with socket.socket(family, socket.SOCK_STREAM) as probe:
        probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            probe.bind((str(host), published))
            probe.listen(1)
        except OSError as error:
            if error.errno == errno.EADDRINUSE:
                listener = ""
                if shutil.which("ss"):
                    listener = subprocess.run(
                        ["ss", "-H", "-ltnp", "sport", "=", f":{published}"],
                        stdout=subprocess.PIPE, text=True, check=False,
                    ).stdout.strip()
                detail = f"\n{listener}" if listener else ""
                raise ValueError(f"TCP {host}:{published} is already in use{detail}") from None
            raise


def main():
    compose = ["docker", "compose", *sys.argv[1:]]
    try:
        rendered = json.loads(docker_output(*compose, "config", "--format", "json"))
        host, published, target = compose_port(rendered["services"]["gryphon"])
        check_port(compose, host, published, target)
    except (KeyError, ValueError, OSError, subprocess.CalledProcessError) as error:
        sys.exit(f"Gryphon Compose preflight: {error}")
    return subprocess.run([*compose, "up", "-d", "--wait", "gryphon"], check=False).returncode


if __name__ == "__main__":
    sys.exit(main())
