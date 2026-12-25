from pathlib import Path
import socket
import unittest
from unittest.mock import patch

import check_env


class TestCheckEnv(unittest.TestCase):
    def test_python_version_check(self):
        ok, _ = check_env.check_python_version((3, 13, 5))
        self.assertTrue(ok)
        ok_310, _ = check_env.check_python_version((3, 10, 0))
        self.assertTrue(ok_310)
        bad_old, msg = check_env.check_python_version((3, 9, 18))
        self.assertFalse(bad_old)
        self.assertIn("3.10", msg)

    def test_packages_check_detects_missing_package(self):
        ok, _ = check_env.check_packages(importer=lambda name: object())
        self.assertTrue(ok)

        def fail_waitress(name):
            if name == "waitress":
                raise ImportError("No module named 'waitress'")
            return object()

        missing, msg = check_env.check_packages(importer=fail_waitress)
        self.assertFalse(missing)
        self.assertIn("waitress", msg)

    def test_local_ports_check_finds_available_port_when_5000_busy(self):
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.bind(("127.0.0.1", 0))
        sock.listen(1)
        busy_port = sock.getsockname()[1]
        try:
            ok, port, _ = check_env.check_local_ports(
                start_port=busy_port, end_port=busy_port + 3
            )
            self.assertTrue(ok)
            self.assertIsNotNone(port)
            self.assertGreater(port, busy_port)
        finally:
            sock.close()

    def test_port25_check_handles_banner_and_timeout(self):
        class FakeSocket:
            def __init__(self, banner):
                self.banner = banner

            def recv(self, n):
                return self.banner

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

        with patch.object(
            check_env.socket,
            "create_connection",
            return_value=FakeSocket(b"220 mx.google.com ESMTP\r\n"),
        ):
            ok, msg = check_env.check_port_25()
        self.assertTrue(ok)
        self.assertIn("220", msg)

        with patch.object(
            check_env.socket,
            "create_connection",
            side_effect=TimeoutError("timed out"),
        ):
            ok_fail, msg_fail = check_env.check_port_25()
        self.assertFalse(ok_fail)
        self.assertIn("25", msg_fail)

    def test_batch_files_are_ascii_and_crlf_only(self):
        root = Path(__file__).resolve().parent.parent
        for rel in ("start.bat", "check_env.bat", "share/Start.bat"):
            raw = (root / rel).read_bytes()
            self.assertTrue(raw.isascii(), f"{rel} contains non-ASCII characters")
            self.assertIn(b"\r\n", raw, f"{rel} must use CRLF line endings")
            self.assertNotIn(
                b"\n",
                raw.replace(b"\r\n", b""),
                f"{rel} contains bare LF line endings",
            )


if __name__ == "__main__":
    unittest.main()
