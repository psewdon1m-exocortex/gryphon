import ipaddress
import runpy
import socket
import unittest
from pathlib import Path
from unittest.mock import patch


SOURCE = runpy.run_path(str(Path(__file__).with_name("compose-up.py")))
compose_port = SOURCE["compose_port"]
check_port = SOURCE["check_port"]


class ComposePreflightTest(unittest.TestCase):
    def test_configured_origins_and_headless_template(self):
        for environment in (
            {},
            {"GRYPHON_KERNEL_URL": "https://kernel.qa.test", "GRYPHON_PUBLIC_ORIGIN": "https://[::1]:18443/",
             "TELEGRAM_API_BASE_URL": "http://127.0.0.1:18444/mock/"},
        ):
            with self.subTest(environment=environment):
                host, port, target = compose_port({"environment": environment, "ports": [{
                    "host_ip": "127.0.0.1", "published": "18380", "target": 18380,
                }]})
                self.assertTrue(host.is_loopback)
                self.assertEqual((port, target), (18380, 18380))

    def test_structural_placeholders_and_bad_origins(self):
        for value in ("https://kernel.example.com", "https://<host>", "https://kernel.qa.test:xyz",
                      "kernel.qa.test", "https://user:private@kernel.qa.test"):
            with self.subTest(value=value), self.assertRaisesRegex(ValueError, "^GRYPHON_KERNEL_URL must"):
                compose_port({"environment": {"GRYPHON_KERNEL_URL": value}})

    def test_rejects_public_bind_and_mismatched_target(self):
        for host, target in (("0.0.0.0", 18380), ("127.0.0.1", 18100)):
            with self.subTest(host=host, target=target), self.assertRaisesRegex(ValueError, "loopback TCP mapping"):
                compose_port({"ports": [{"host_ip": host, "published": "18380", "target": target}]})

    def test_docker_owner_is_compared_with_the_running_project(self):
        port = 18380
        host = ipaddress.ip_address("127.0.0.1")
        inspection = '"id1"\t"/other"\t{"18380/tcp":[{"HostIp":"127.0.0.1","HostPort":"18380"}]}'
        for own in ("id2", "id1"):
            outputs = iter((own, "id1", inspection))
            with self.subTest(own=own), patch.dict(check_port.__globals__, {"docker_output": lambda *_: next(outputs)}):
                if own == "id2":
                    with self.assertRaisesRegex(ValueError, "published by Docker container /other"):
                        check_port(["docker", "compose"], host, port, port)
                else:
                    check_port(["docker", "compose"], host, port, port)

    @unittest.skipUnless(Path("/proc/net/tcp").is_file(), "requires Linux socket semantics")
    def test_local_listener_is_a_conflict(self):
        with socket.socket() as listener:
            listener.bind(("127.0.0.1", 0))
            listener.listen()
            host, port = listener.getsockname()
            with patch.dict(check_port.__globals__, {"docker_output": lambda *_: ""}):
                with self.assertRaisesRegex((ValueError, OSError), "already in use|Only one usage"):
                    check_port(["docker", "compose"], ipaddress.ip_address(host), port, port)


if __name__ == "__main__":
    unittest.main()
