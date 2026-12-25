import smtplib
import unittest
from unittest.mock import patch

import checker


class ConnectionSession:
    def __init__(self, responses, fail_after=None):
        self.responses = responses
        self.fail_after = fail_after
        self.calls = []
        self.rcpt_calls = []
        self.closed = False

    def ehlo(self):
        self.calls.append(("ehlo",))
        return (250, b"mx.google.com at your service")

    def rset(self):
        self.calls.append(("rset",))
        return (250, b"2.1.5 Flushed")

    def mail(self, sender):
        self.calls.append(("mail", sender))
        return (250, b"2.1.0 OK")

    def rcpt(self, recipient):
        self.calls.append(("rcpt", recipient))
        self.rcpt_calls.append(recipient)
        if self.fail_after is not None and len(self.rcpt_calls) > self.fail_after:
            return (
                421,
                b"4.7.0 Too many rejected transactions on this connection. Try again with a new session.",
            )
        reply = self.responses[recipient]
        if isinstance(reply, list):
            outcome = reply.pop(0) if len(reply) > 1 else reply[0]
        else:
            outcome = reply
        if isinstance(outcome, BaseException):
            raise outcome
        return outcome

    def data(self, msg):
        raise AssertionError("DATA must never be called")

    def sendmail(self, *args, **kwargs):
        raise AssertionError("sendmail must never be called")

    def send_message(self, *args, **kwargs):
        raise AssertionError("send_message must never be called")

    def quit(self):
        self.closed = True
        self.calls.append(("quit",))
        return (221, b"2.0.0 closing connection")


class FakeSMTPFactory:
    def __init__(self, responses, connect_error=None, fail_after=None):
        self.responses = dict(responses)
        self.connect_error = connect_error
        self.fail_after = fail_after
        self.sessions = []
        self.init_args = []

    def __call__(self, host, port, local_hostname=None, timeout=None):
        self.init_args.append((host, port, local_hostname, timeout))
        if self.connect_error is not None:
            if isinstance(self.connect_error, list):
                err = self.connect_error.pop(0)
            else:
                err = self.connect_error
            if err is not None:
                raise err
        session = ConnectionSession(self.responses, fail_after=self.fail_after)
        self.sessions.append(session)
        return session

    @property
    def all_rcpt_calls(self):
        out = []
        for s in self.sessions:
            out.extend(s.rcpt_calls)
        return out


class TestChecker(unittest.TestCase):
    def setUp(self):
        self.sleep_patch = patch.object(checker.time, "sleep", return_value=None)
        self.sleep_patch.start()
        self.addCleanup(self.sleep_patch.stop)

    def test_status_table_classifications(self):
        cases = [
            ("active250@gmail.com", (250, b"2.1.5 OK"), "active"),
            ("active251@gmail.com", (251, b"2.1.5 User not local; will forward"), "active"),
            ("user.name+tag@gmail.com", (250, b"2.1.5 OK"), "active"),
            ("alias@googlemail.com", (250, b"2.1.5 OK"), "active"),
            (
                "missing1@gmail.com",
                (550, b"5.1.1 The email account that you tried to reach does not exist."),
                "not_found",
            ),
            ("missing2@gmail.com", (550, b"NoSuchUser"), "not_found"),
            (
                "disabled1@gmail.com",
                (550, b"5.2.1 The email account that you tried to reach is inactive."),
                "disabled",
            ),
            ("disabled2@gmail.com", (550, b"5.2.1 DisabledUser"), "disabled"),
            (
                "ratelimited521@gmail.com",
                (
                    550,
                    b"5.2.1 The user you are trying to contact is receiving mail at a rate that prevents additional messages.",
                ),
                "unknown",
            ),
            ("full422@gmail.com", (452, b"4.2.2 Over quota"), "full"),
            ("full522@gmail.com", (552, b"5.2.2 The email account that you tried to reach is over quota."), "full"),
            ("other@gmail.com", (450, b"4.2.1 Temporary failure"), "unknown"),
        ]

        fake = FakeSMTPFactory({email: reply for email, reply, _ in cases})
        with patch.object(checker.smtplib, "SMTP", fake):
            results = list(checker.check_batch([email for email, _, _ in cases]))

        self.assertEqual(len(results), len(cases))
        for (email, _, expected_status), (res_email, res_status, detail) in zip(cases, results):
            self.assertEqual(res_email, email)
            self.assertEqual(res_status, expected_status, f"Unexpected status for {email}: {detail}")
        self.assertTrue(all(s.closed for s in fake.sessions))
        self.assertEqual(fake.init_args[0], (checker.MX_HOST, 25, "localhost", 12))
        self.assertTrue(
            all(call[1] == "" for s in fake.sessions for call in s.calls if call[0] == "mail")
        )

    def test_invalid_addresses_never_touch_smtp(self):
        fake = FakeSMTPFactory({})
        bad_inputs = ["me@yahoo.com", "bad_user@gmail.com", "not-an-email", "user@gmail.com "]
        with patch.object(checker.smtplib, "SMTP", fake):
            results = list(checker.check_batch(bad_inputs))

        self.assertEqual(
            results,
            [(addr, "invalid", "Not a Gmail address") for addr in bad_inputs],
        )
        self.assertEqual(fake.init_args, [])
        self.assertEqual(fake.all_rcpt_calls, [])

    def test_100_addresses_checked_with_max_8_per_connection(self):
        # Server fails with 421 if more than 10 addresses run on a single connection
        emails = [f"user{i}@gmail.com" for i in range(100)]
        responses = {}
        expected = []
        for idx, email in enumerate(emails):
            mod = idx % 3
            if mod == 0:
                responses[email] = (250, b"2.1.5 OK")
                expected.append("active")
            elif mod == 1:
                responses[email] = (550, b"5.2.1 DisabledUser")
                expected.append("disabled")
            else:
                responses[email] = (550, b"5.1.1 NoSuchUser")
                expected.append("not_found")

        fake = FakeSMTPFactory(responses, fail_after=10)
        with patch.object(checker.smtplib, "SMTP", fake):
            results = list(checker.check_batch(emails))

        self.assertEqual(len(results), 100)
        self.assertEqual([status for _, status, _ in results], expected)
        self.assertEqual(len(fake.sessions), 13)  # ceil(100 / 8)
        self.assertTrue(all(len(s.rcpt_calls) <= 8 for s in fake.sessions))
        self.assertTrue(all(s.closed for s in fake.sessions))

    def test_421_stops_further_requests_and_marks_remaining_unknown(self):
        # 421 on first connection and also on the one retry connection
        fake = FakeSMTPFactory(
            {
                "first@gmail.com": [
                    (421, b"4.7.0 Try again later\nClosing connection"),
                    (421, b"4.7.0 Still limited"),
                ],
                "second@gmail.com": (250, b"2.1.5 OK"),
                "third@gmail.com": (250, b"2.1.5 OK"),
            }
        )
        with patch.object(checker.smtplib, "SMTP", fake):
            results = list(
                checker.check_batch(
                    ["first@gmail.com", "second@gmail.com", "me@yahoo.com", "third@gmail.com"]
                )
            )

        self.assertEqual(results[0], ("first@gmail.com", "unknown", checker.LIMITED))
        self.assertEqual(results[1], ("second@gmail.com", "unknown", checker.LIMITED))
        self.assertEqual(results[2], ("me@yahoo.com", "invalid", "Not a Gmail address"))
        self.assertEqual(results[3], ("third@gmail.com", "unknown", checker.LIMITED))
        self.assertEqual(fake.all_rcpt_calls, ["first@gmail.com", "first@gmail.com"])
        self.assertTrue(all(s.closed for s in fake.sessions))

    def test_5_7_reply_stops_further_requests(self):
        fake = FakeSMTPFactory(
            {
                "first@gmail.com": (550, b"5.7.1 Service unavailable"),
                "second@gmail.com": (250, b"2.1.5 OK"),
            }
        )
        with patch.object(checker.smtplib, "SMTP", fake):
            results = list(checker.check_batch(["first@gmail.com", "second@gmail.com"]))

        self.assertEqual(results[0], ("first@gmail.com", "unknown", "550 5.7.1 Service unavailable"))
        self.assertEqual(results[1], ("second@gmail.com", "unknown", checker.LIMITED))
        self.assertEqual(fake.all_rcpt_calls, ["first@gmail.com"])

    def test_connection_failure_vs_smtp_refusal_messages(self):
        # OSError -> mentions port 25
        fake_os = FakeSMTPFactory({}, connect_error=OSError("Connection timed out"))
        with patch.object(checker.smtplib, "SMTP", fake_os):
            results_os = list(checker.check_batch(["a@gmail.com", "b@gmail.com"]))

        self.assertEqual(
            results_os,
            [
                ("a@gmail.com", "unknown", "Could not reach Google's mail server on port 25 (OSError)"),
                ("b@gmail.com", "unknown", "Could not reach Google's mail server on port 25 (OSError)"),
            ],
        )

        # SMTPException on connect -> Google refused connection (LIMITED)
        fake_smtp = FakeSMTPFactory(
            {},
            connect_error=smtplib.SMTPConnectError(421, b"4.7.0 Service unavailable"),
        )
        with patch.object(checker.smtplib, "SMTP", fake_smtp):
            results_smtp = list(checker.check_batch(["a@gmail.com", "b@gmail.com"]))

        self.assertEqual(
            results_smtp,
            [
                ("a@gmail.com", "unknown", checker.LIMITED),
                ("b@gmail.com", "unknown", checker.LIMITED),
            ],
        )

    def test_dropped_connection_retries_once_and_gets_answer(self):
        fake = FakeSMTPFactory(
            {
                "ok@gmail.com": (250, b"2.1.5 OK"),
                "drop@gmail.com": [
                    smtplib.SMTPServerDisconnected("Connection unexpectedly closed"),
                    (550, b"5.1.1 NoSuchUser"),
                ],
                "after@gmail.com": (250, b"2.1.5 OK"),
            }
        )
        with patch.object(checker.smtplib, "SMTP", fake):
            results = list(checker.check_batch(["ok@gmail.com", "drop@gmail.com", "after@gmail.com"]))

        self.assertEqual(results[0], ("ok@gmail.com", "active", "250 2.1.5 OK"))
        self.assertEqual(results[1], ("drop@gmail.com", "not_found", "550 5.1.1 NoSuchUser"))
        self.assertEqual(results[2], ("after@gmail.com", "active", "250 2.1.5 OK"))
        self.assertEqual(len(fake.sessions), 2)
        self.assertTrue(all(s.closed for s in fake.sessions))

    def test_smtp_exception_mid_batch_marks_remaining_unknown(self):
        # Drop on first connection AND drop on retry -> marks remaining LIMITED without more retries
        fake = FakeSMTPFactory(
            {
                "ok@gmail.com": (250, b"2.1.5 OK"),
                "drop@gmail.com": [
                    smtplib.SMTPServerDisconnected("Connection unexpectedly closed"),
                    smtplib.SMTPServerDisconnected("Connection unexpectedly closed again"),
                ],
                "after@gmail.com": (250, b"2.1.5 OK"),
            }
        )
        with patch.object(checker.smtplib, "SMTP", fake):
            results = list(checker.check_batch(["ok@gmail.com", "drop@gmail.com", "after@gmail.com"]))

        self.assertEqual(results[0], ("ok@gmail.com", "active", "250 2.1.5 OK"))
        self.assertEqual(results[1], ("drop@gmail.com", "unknown", checker.LIMITED))
        self.assertEqual(results[2], ("after@gmail.com", "unknown", checker.LIMITED))
        self.assertEqual(fake.all_rcpt_calls, ["ok@gmail.com", "drop@gmail.com", "drop@gmail.com"])
        self.assertTrue(all(s.closed for s in fake.sessions))


if __name__ == "__main__":
    unittest.main()
