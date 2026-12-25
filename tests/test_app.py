import datetime
import io
import json
import logging
import os
import socket
import threading
import unittest
import urllib.error
from unittest.mock import patch

import app as app_module


class _FakeHTTPResponse:
    def __init__(self, payload, status=200):
        self._body = json.dumps(payload).encode("utf-8")
        self.status = status

    def read(self):
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False


class TestApp(unittest.TestCase):
    def setUp(self):
        app_module.app.config["TESTING"] = True
        app_module.app.config.pop("BIND_HOST", None)
        self.client = app_module.app.test_client()
        app_module._quota = app_module.DailyQuota()

    def _post_check(self, payload, **kwargs):
        kwargs.setdefault("buffered", True)
        return self.client.post("/api/check", json=payload, **kwargs)

    def test_limits_pc_mode_vs_public_mode(self):
        self.assertEqual(app_module.LOCAL_MAX_BATCH, 100)
        self.assertEqual(app_module.LOCAL_MAX_PER_DAY, 500)
        self.assertEqual(app_module.PUBLIC_MAX_BATCH, 20)
        self.assertEqual(app_module.PUBLIC_MAX_PER_IP_PER_DAY, 50)
        self.assertEqual(app_module.PUBLIC_MAX_TOTAL_PER_DAY, 1000)

        with patch.dict(os.environ, {}, clear=True):
            self.assertFalse(app_module.is_public_mode())
            self.assertEqual(app_module.get_limits(), (100, 500, 500))

            # Non-loopback bind host switches to public limits
            app_module.app.config["BIND_HOST"] = "0.0.0.0"
            self.assertTrue(app_module.is_public_mode())
            self.assertEqual(app_module.get_limits(), (20, 50, 1000))
            app_module.app.config.pop("BIND_HOST", None)

            # Each public env flag switches to public limits
            for key, val in (
                ("PUBLIC_MODE", "1"),
                ("TURNSTILE_REQUIRED", "1"),
                ("TURNSTILE_SITEKEY", "sitekey"),
                ("TURNSTILE_SECRET", "secret"),
                ("TRUST_CF_TUNNEL", "1"),
                ("TUNNEL_SHARED_SECRET", "shared"),
            ):
                with patch.dict(os.environ, {key: val}, clear=True):
                    self.assertTrue(app_module.is_public_mode(), f"{key} should enable public limits")
                    self.assertEqual(app_module.get_limits(), (20, 50, 1000))

    def test_index_returns_html_with_pc_limits_when_unconfigured(self):
        with patch.dict(os.environ, {}, clear=True):
            resp = self.client.get("/")
        self.assertEqual(resp.status_code, 200)
        self.assertIn("text/html", resp.content_type)
        html = resp.get_data(as_text=True)
        self.assertNotIn("challenges.cloudflare.com/turnstile", html)
        self.assertIn('data-max-batch="100"', html)
        self.assertIn('data-max-per-ip="500"', html)

    def test_index_includes_turnstile_when_sitekey_configured(self):
        with patch.dict(os.environ, {"TURNSTILE_SITEKEY": "1x00000000000000000000AA"}):
            resp = self.client.get("/")
        self.assertEqual(resp.status_code, 200)
        html = resp.get_data(as_text=True)
        self.assertIn("challenges.cloudflare.com/turnstile/v0/api.js", html)
        self.assertIn("1x00000000000000000000AA", html)

    def test_check_normalizes_deduplicates_and_streams_ndjson(self):
        seen_batches = []

        def fake_check_batch(emails):
            seen_batches.append(list(emails))
            for email in emails:
                if email == "me@yahoo.com":
                    yield email, "invalid", "Not a Gmail address"
                else:
                    yield email, "active", "250 2.1.5 OK"

        with patch.object(app_module, "check_batch", side_effect=fake_check_batch):
            resp = self._post_check(
                {
                    "emails": [
                        "  Alice@GMAIL.com ",
                        "",
                        "alice@gmail.com",
                        "  BOB@Gmail.com\n",
                        "me@yahoo.com",
                    ]
                },
            )

        self.assertEqual(resp.status_code, 200)
        self.assertIn("application/x-ndjson", resp.content_type)
        lines = [line for line in resp.get_data(as_text=True).splitlines() if line.strip()]
        payloads = [json.loads(line) for line in lines]

        self.assertEqual(seen_batches, [["alice@gmail.com", "bob@gmail.com", "me@yahoo.com"]])
        self.assertEqual(
            payloads,
            [
                {"email": "alice@gmail.com", "status": "active", "detail": "250 2.1.5 OK"},
                {"email": "bob@gmail.com", "status": "active", "detail": "250 2.1.5 OK"},
                {"email": "me@yahoo.com", "status": "invalid", "detail": "Not a Gmail address"},
            ],
        )

    def test_pc_mode_allows_100_and_rejects_101(self):
        def fake_check_batch(emails):
            for email in emails:
                yield email, "active", "250 2.1.5 OK"

        with patch.dict(os.environ, {}, clear=True), patch.object(
            app_module, "check_batch", side_effect=fake_check_batch
        ):
            ok_100 = [f"user{i}@gmail.com" for i in range(100)] + ["USER0@GMAIL.COM"]
            resp = self._post_check({"emails": ok_100})
            self.assertEqual(resp.status_code, 200)
            lines = [line for line in resp.get_data(as_text=True).splitlines() if line.strip()]
            self.assertEqual(len(lines), 100)

            too_many = [f"extra{i}@gmail.com" for i in range(101)]
            resp_over = self._post_check({"emails": too_many})
            self.assertEqual(resp_over.status_code, 400)
            data = resp_over.get_json()
            self.assertIn("100", data["error"])
            self.assertEqual(data.get("code"), "max_batch")

    def test_pc_mode_daily_limit_returns_personal_limit_not_service_limit(self):
        def ok_batch(emails):
            return [(e, "active", "250 OK") for e in emails]

        with patch.dict(os.environ, {}, clear=True), patch.object(
            app_module, "check_batch", side_effect=ok_batch
        ), patch.object(app_module, "LOCAL_MAX_PER_DAY", 25):
            r1 = self._post_check({"emails": [f"u{i}@gmail.com" for i in range(25)]})
            self.assertEqual(r1.status_code, 200)

            r2 = self._post_check({"emails": ["extra@gmail.com"]})
            self.assertEqual(r2.status_code, 429)
            data = r2.get_json()
            self.assertEqual(data["code"], "daily_ip_limit")
            self.assertIn("Daily limit reached", data["error"])
            self.assertNotIn("service limit", data["error"].lower())

    def test_public_mode_max_batch_limit_20_returns_400(self):
        with patch.dict(os.environ, {"TRUST_CF_TUNNEL": "1"}, clear=True):
            too_many = [f"user{i}@gmail.com" for i in range(21)]
            resp = self._post_check({"emails": too_many})
            self.assertEqual(resp.status_code, 400)
            data = resp.get_json()
            self.assertIn("20", data["error"])
            self.assertEqual(data.get("code"), "max_batch")

    def test_public_mode_deduplicated_under_max_batch_is_allowed(self):
        batch = [f"user{i}@gmail.com" for i in range(20)] + ["USER0@GMAIL.COM", "user1@gmail.com"]

        def fake_check_batch(emails):
            for email in emails:
                yield email, "active", "250 2.1.5 OK"

        with patch.dict(os.environ, {"TRUST_CF_TUNNEL": "1"}, clear=True), patch.object(
            app_module, "check_batch", side_effect=fake_check_batch
        ):
            resp = self._post_check({"emails": batch})

        self.assertEqual(resp.status_code, 200)
        lines = [line for line in resp.get_data(as_text=True).splitlines() if line.strip()]
        self.assertEqual(len(lines), 20)

    def test_invalid_payload_returns_400(self):
        for payload in [{}, {"emails": "a@gmail.com"}, {"emails": []}, {"emails": ["   "]}, {"emails": [123]}]:
            resp = self._post_check(payload)
            self.assertEqual(resp.status_code, 400, f"Expected 400 for {payload}")
            self.assertIn("error", resp.get_json())

    def test_per_ip_daily_limit_and_remaining_preservation(self):
        def ok_batch(emails):
            return [(e, "active", "250 OK") for e in emails]

        with patch.object(app_module, "check_batch", side_effect=ok_batch), patch.dict(
            os.environ, {"TRUST_CF_TUNNEL": "1"}
        ):
            # 20 + 20 + 5 = 45 from visitor 198.51.100.10
            for size in (20, 20, 5):
                resp = self._post_check(
                    {"emails": [f"u{i}@gmail.com" for i in range(size)]},
                    headers={"CF-Connecting-IP": "198.51.100.10"},
                    environ_base={"REMOTE_ADDR": "127.0.0.1"},
                )
                self.assertEqual(resp.status_code, 200)

            # Requesting 10 when 5 remain must fail cleanly without consuming the 5
            resp_over = self._post_check(
                {"emails": [f"x{i}@gmail.com" for i in range(10)]},
                headers={"CF-Connecting-IP": "198.51.100.10"},
                environ_base={"REMOTE_ADDR": "127.0.0.1"},
            )
            self.assertEqual(resp_over.status_code, 429)
            over_data = resp_over.get_json()
            self.assertEqual(over_data["code"], "daily_ip_limit")
            self.assertEqual(over_data["remaining"], 5)
            self.assertIn("50", over_data["error"])

            # Requesting the remaining 5 still succeeds
            resp_exact = self._post_check(
                {"emails": [f"y{i}@gmail.com" for i in range(5)]},
                headers={"CF-Connecting-IP": "198.51.100.10"},
                environ_base={"REMOTE_ADDR": "127.0.0.1"},
            )
            self.assertEqual(resp_exact.status_code, 200)

            # Next 1 address from same IP fails with 0 remaining
            resp_zero = self._post_check(
                {"emails": ["z@gmail.com"]},
                headers={"CF-Connecting-IP": "198.51.100.10"},
                environ_base={"REMOTE_ADDR": "127.0.0.1"},
            )
            self.assertEqual(resp_zero.status_code, 429)
            self.assertEqual(resp_zero.get_json()["remaining"], 0)

            # A different visitor IP still has full quota
            resp_other = self._post_check(
                {"emails": ["other@gmail.com"]},
                headers={"CF-Connecting-IP": "198.51.100.20"},
                environ_base={"REMOTE_ADDR": "127.0.0.1"},
            )
            self.assertEqual(resp_other.status_code, 200)

    def test_total_daily_limit_blocks_new_ips(self):
        def ok_batch(emails):
            return [(e, "active", "250 OK") for e in emails]

        with patch.object(app_module, "check_batch", side_effect=ok_batch), patch.object(
            app_module, "PUBLIC_MAX_TOTAL_PER_DAY", 35
        ), patch.dict(os.environ, {"TRUST_CF_TUNNEL": "1"}):
            resp1 = self._post_check(
                {"emails": [f"a{i}@gmail.com" for i in range(20)]},
                headers={"CF-Connecting-IP": "198.51.100.1"},
                environ_base={"REMOTE_ADDR": "127.0.0.1"},
            )
            self.assertEqual(resp1.status_code, 200)

            resp2 = self._post_check(
                {"emails": [f"b{i}@gmail.com" for i in range(15)]},
                headers={"CF-Connecting-IP": "198.51.100.2"},
                environ_base={"REMOTE_ADDR": "127.0.0.1"},
            )
            self.assertEqual(resp2.status_code, 200)

            resp3 = self._post_check(
                {"emails": ["c@gmail.com"]},
                headers={"CF-Connecting-IP": "198.51.100.3"},
                environ_base={"REMOTE_ADDR": "127.0.0.1"},
            )
            self.assertEqual(resp3.status_code, 429)
            data = resp3.get_json()
            self.assertEqual(data["code"], "daily_total_limit")
            self.assertEqual(data["remaining"], 0)

    def test_daily_quota_resets_on_new_day(self):
        day = [datetime.date(2026, 12, 25)]

        def ok_batch(emails):
            return [(e, "active", "250 OK") for e in emails]

        with patch.object(app_module, "check_batch", side_effect=ok_batch), patch.object(
            app_module, "_current_utc_date", side_effect=lambda: day[0]
        ), patch.object(app_module, "LOCAL_MAX_PER_DAY", 5):
            r1 = self._post_check({"emails": [f"a{i}@gmail.com" for i in range(5)]})
            self.assertEqual(r1.status_code, 200)
            r2 = self._post_check({"emails": ["b@gmail.com"]})
            self.assertEqual(r2.status_code, 429)

            day[0] = datetime.date(2026, 12, 26)
            r3 = self._post_check({"emails": ["b@gmail.com"]})
            self.assertEqual(r3.status_code, 200)

    def test_cf_connecting_ip_trust_rules(self):
        def ok_batch(emails):
            return [(e, "active", "250 OK") for e in emails]

        # 1. Default local mode: CF-Connecting-IP ignored (falls back to remote_addr)
        with patch.object(app_module, "check_batch", side_effect=ok_batch), patch.object(
            app_module, "LOCAL_MAX_PER_DAY", 2
        ), patch.dict(os.environ, {}, clear=False):
            os.environ.pop("TRUST_CF_TUNNEL", None)
            os.environ.pop("TUNNEL_SHARED_SECRET", None)
            for idx, spoofed in enumerate(["203.0.113.1", "203.0.113.2"]):
                r = self._post_check(
                    {"emails": [f"u{idx}@gmail.com"]},
                    headers={"CF-Connecting-IP": spoofed},
                    environ_base={"REMOTE_ADDR": "127.0.0.1"},
                )
                self.assertEqual(r.status_code, 200)
            # 3rd request even with another spoofed header hits 127.0.0.1's limit
            r_blocked = self._post_check(
                {"emails": ["u3@gmail.com"]},
                headers={"CF-Connecting-IP": "203.0.113.3"},
                environ_base={"REMOTE_ADDR": "127.0.0.1"},
            )
            self.assertEqual(r_blocked.status_code, 429)

        app_module._quota = app_module.DailyQuota()

        # 2. Untrusted remote_addr with TRUST_CF_TUNNEL=1: CF-Connecting-IP ignored
        with patch.object(app_module, "check_batch", side_effect=ok_batch), patch.object(
            app_module, "PUBLIC_MAX_PER_IP_PER_DAY", 1
        ), patch.dict(os.environ, {"TRUST_CF_TUNNEL": "1"}):
            r1 = self._post_check(
                {"emails": ["a@gmail.com"]},
                headers={"CF-Connecting-IP": "203.0.113.10"},
                environ_base={"REMOTE_ADDR": "10.0.0.5"},
            )
            self.assertEqual(r1.status_code, 200)
            r2 = self._post_check(
                {"emails": ["b@gmail.com"]},
                headers={"CF-Connecting-IP": "203.0.113.11"},
                environ_base={"REMOTE_ADDR": "10.0.0.5"},
            )
            self.assertEqual(r2.status_code, 429)

        app_module._quota = app_module.DailyQuota()

        # 3. TUNNEL_SHARED_SECRET requires valid X-Tunnel-Secret even from 127.0.0.1
        with patch.object(app_module, "check_batch", side_effect=ok_batch), patch.object(
            app_module, "PUBLIC_MAX_PER_IP_PER_DAY", 1
        ), patch.dict(
            os.environ, {"TRUST_CF_TUNNEL": "1", "TUNNEL_SHARED_SECRET": "topsecret"}
        ):
            # Missing secret -> falls back to 127.0.0.1 and consumes 127.0.0.1 quota
            r1 = self._post_check(
                {"emails": ["a@gmail.com"]},
                headers={"CF-Connecting-IP": "203.0.113.50"},
                environ_base={"REMOTE_ADDR": "127.0.0.1"},
            )
            self.assertEqual(r1.status_code, 200)
            r2 = self._post_check(
                {"emails": ["b@gmail.com"]},
                headers={"CF-Connecting-IP": "203.0.113.51", "X-Tunnel-Secret": "wrong"},
                environ_base={"REMOTE_ADDR": "127.0.0.1"},
            )
            self.assertEqual(r2.status_code, 429)

            # Valid secret -> trusts CF-Connecting-IP 203.0.113.51
            r3 = self._post_check(
                {"emails": ["c@gmail.com"]},
                headers={"CF-Connecting-IP": "203.0.113.51", "X-Tunnel-Secret": "topsecret"},
                environ_base={"REMOTE_ADDR": "127.0.0.1"},
            )
            self.assertEqual(r3.status_code, 200)

    def test_turnstile_verification_enforced_and_fail_closed(self):
        env = {
            "TURNSTILE_SITEKEY": "sitekey-123",
            "TURNSTILE_SECRET": "secret-xyz",
            "TURNSTILE_HOSTNAMES": "checker.example.com",
        }

        def ok_batch(emails):
            return [(e, "active", "250 OK") for e in emails]

        with patch.dict(os.environ, env), patch.object(app_module, "check_batch", side_effect=ok_batch):
            # Missing token -> 403 without calling siteverify
            with patch.object(app_module.urllib.request, "urlopen") as mock_open:
                r_missing = self._post_check({"emails": ["a@gmail.com"]})
                self.assertEqual(r_missing.status_code, 403)
                self.assertEqual(r_missing.get_json()["code"], "turnstile_failed")
                mock_open.assert_not_called()

            # Overlong token -> 403 without calling siteverify
            with patch.object(app_module.urllib.request, "urlopen") as mock_open:
                r_long = self._post_check(
                    {"emails": ["a@gmail.com"], "cf-turnstile-response": "x" * 2049},
                )
                self.assertEqual(r_long.status_code, 403)
                mock_open.assert_not_called()

            # Siteverify failure -> 403
            with patch.object(
                app_module.urllib.request,
                "urlopen",
                return_value=_FakeHTTPResponse({"success": False, "error-codes": ["invalid-input-response"]}),
            ):
                r_bad = self._post_check(
                    {"emails": ["a@gmail.com"], "cf-turnstile-response": "tok"},
                )
                self.assertEqual(r_bad.status_code, 403)

            # Action mismatch -> 403
            with patch.object(
                app_module.urllib.request,
                "urlopen",
                return_value=_FakeHTTPResponse(
                    {"success": True, "action": "other", "hostname": "checker.example.com"}
                ),
            ):
                r_action = self._post_check(
                    {"emails": ["a@gmail.com"], "cf-turnstile-response": "tok"},
                )
                self.assertEqual(r_action.status_code, 403)

            # Hostname mismatch -> 403
            with patch.object(
                app_module.urllib.request,
                "urlopen",
                return_value=_FakeHTTPResponse(
                    {"success": True, "action": "check", "hostname": "evil.example.com"}
                ),
            ):
                r_host = self._post_check(
                    {"emails": ["a@gmail.com"], "cf-turnstile-response": "tok"},
                )
                self.assertEqual(r_host.status_code, 403)

            # Network error reaching siteverify -> fail closed 403
            with patch.object(
                app_module.urllib.request,
                "urlopen",
                side_effect=urllib.error.URLError("timeout"),
            ):
                r_net = self._post_check(
                    {"emails": ["a@gmail.com"], "cf-turnstile-response": "tok"},
                )
                self.assertEqual(r_net.status_code, 403)

            # Valid token matching action and hostname -> 200
            with patch.object(
                app_module.urllib.request,
                "urlopen",
                return_value=_FakeHTTPResponse(
                    {"success": True, "action": "check", "hostname": "checker.example.com"}
                ),
            ):
                r_ok = self._post_check(
                    {"emails": ["a@gmail.com"], "cf-turnstile-response": "tok"},
                )
                self.assertEqual(r_ok.status_code, 200)

    def test_public_mode_fails_closed_when_turnstile_unconfigured(self):
        with patch.dict(os.environ, {"PUBLIC_MODE": "1"}):
            os.environ.pop("TURNSTILE_SECRET", None)
            os.environ.pop("TURNSTILE_HOSTNAMES", None)
            resp = self._post_check(
                {"emails": ["a@gmail.com"], "cf-turnstile-response": "tok"},
            )
            self.assertEqual(resp.status_code, 403)
            self.assertEqual(resp.get_json()["code"], "turnstile_failed")

    def test_concurrent_request_returns_429_and_releases_lock_after_stream(self):
        entered = threading.Event()
        release = threading.Event()

        def slow_check_batch(emails):
            entered.set()
            release.wait(timeout=5)
            for email in emails:
                yield email, "active", "250 2.1.5 OK"

        first_result = {}

        def run_first():
            client1 = app_module.app.test_client()
            resp = client1.post("/api/check", json={"emails": ["a@gmail.com"]}, buffered=False)
            first_result["status"] = resp.status_code
            first_result["body"] = resp.get_data(as_text=True)

        with patch.object(app_module, "check_batch", side_effect=slow_check_batch):
            thread = threading.Thread(target=run_first)
            thread.start()
            self.assertTrue(entered.wait(timeout=5), "First batch did not start")

            resp_busy = self.client.post("/api/check", json={"emails": ["b@gmail.com"]})
            self.assertEqual(resp_busy.status_code, 429)
            self.assertEqual(resp_busy.get_json()["code"], "busy")
            self.assertIn("Another check is running", resp_busy.get_json()["error"])

            release.set()
            thread.join(timeout=5)

        self.assertEqual(first_result.get("status"), 200)

        # Busy rejection did not consume quota; only 1 address used so far
        with patch.object(
            app_module,
            "check_batch",
            side_effect=lambda emails: [(e, "active", "250 OK") for e in emails],
        ):
            resp_after = self._post_check({"emails": ["c@gmail.com"]})
        self.assertEqual(resp_after.status_code, 200)

    def test_early_stream_close_releases_lock(self):
        entered = threading.Event()
        release = threading.Event()

        def blocking_batch(emails):
            entered.set()
            yield emails[0], "active", "250 OK"
            release.wait(timeout=5)
            yield emails[1], "active", "250 OK"

        with patch.object(app_module, "check_batch", side_effect=blocking_batch):
            resp = self.client.post(
                "/api/check",
                json={"emails": ["a@gmail.com", "b@gmail.com"]},
                buffered=False,
            )
            self.assertEqual(resp.status_code, 200)
            first_chunk = next(resp.response)
            self.assertIn(b"a@gmail.com", first_chunk)
            resp.close()
            release.set()

        with patch.object(
            app_module,
            "check_batch",
            side_effect=lambda emails: [(e, "active", "250 OK") for e in emails],
        ):
            resp_after = self._post_check({"emails": ["c@gmail.com"]})
        self.assertEqual(resp_after.status_code, 200)

    def test_emails_and_ips_are_never_logged(self):
        records = []

        class CaptureHandler(logging.Handler):
            def emit(self, record):
                records.append(self.format(record))

        handler = CaptureHandler()
        root_logger = logging.getLogger()
        root_logger.addHandler(handler)
        try:
            with patch.object(
                app_module,
                "check_batch",
                side_effect=lambda emails: [(e, "active", "250 OK") for e in emails],
            ), patch.dict(os.environ, {"TRUST_CF_TUNNEL": "1"}):
                resp = self._post_check(
                    {"emails": ["secretaddress@gmail.com"]},
                    headers={"CF-Connecting-IP": "198.51.100.77"},
                    environ_base={"REMOTE_ADDR": "127.0.0.1"},
                )
            self.assertEqual(resp.status_code, 200)
        finally:
            root_logger.removeHandler(handler)

        joined_logs = "\n".join(records)
        self.assertNotIn("secretaddress@gmail.com", joined_logs)
        self.assertNotIn("198.51.100.77", joined_logs)

    def test_bind_server_falls_back_when_port_is_busy(self):
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.bind(("127.0.0.1", 0))
        sock.listen(1)
        busy_port = sock.getsockname()[1]
        server = None
        try:
            server, chosen_port = app_module.bind_server(
                "127.0.0.1", start_port=busy_port, end_port=busy_port + 5
            )
            self.assertNotEqual(chosen_port, busy_port)
            self.assertGreater(chosen_port, busy_port)
            self.assertLessEqual(chosen_port, busy_port + 5)
        finally:
            if server is not None:
                for channel in list(getattr(server, "_map", {}).values()):
                    try:
                        channel.close()
                    except OSError:
                        pass
                server.close()
                if hasattr(server, "task_dispatcher"):
                    server.task_dispatcher.shutdown()
            sock.close()

    def test_bind_server_raises_when_all_ports_busy(self):
        socks = []
        try:
            base = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            base.bind(("127.0.0.1", 0))
            base.listen(1)
            socks.append(base)
            busy_port = base.getsockname()[1]
            with self.assertRaises(OSError):
                app_module.bind_server("127.0.0.1", start_port=busy_port, end_port=busy_port)
        finally:
            for s in socks:
                s.close()

    def test_main_opens_browser_on_chosen_fallback_port(self):
        class FakeServer:
            def __init__(self):
                self.ran = False

            def run(self):
                self.ran = True

        fake_server = FakeServer()
        opened_urls = []
        with patch.object(
            app_module, "bind_server", return_value=(fake_server, 5002)
        ) as mock_bind, patch.object(
            app_module.webbrowser, "open", side_effect=opened_urls.append
        ), patch("sys.argv", ["app.py", "--open"]):
            app_module.main()

        mock_bind.assert_called_once_with("127.0.0.1", start_port=5000, end_port=5010)
        self.assertTrue(fake_server.ran)
        self.assertEqual(opened_urls, ["http://127.0.0.1:5002"])


if __name__ == "__main__":
    unittest.main()
