import smtplib
import unittest
from unittest.mock import patch

import checker


class FakeSMTP:
    def __init__(self, responses, connect_error=None):
        self.responses = dict(responses)
        self.connect_error = connect_error
        self.calls = []
        self.rcpt_calls = []
        self.data_called = False
        self.quit_called = False
        self.init_args = None

    def __call__(self, host, port, local_hostname=None, timeout=None):
        self.init_args = (host, port, local_hostname, timeout)
        if self.connect_error is not None:
            raise self.connect_error
        return self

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
        reply = self.responses[recipient]
        if isinstance(reply, BaseException):
            raise reply
        return reply

    def data(self, msg):
        self.data_called = True
        raise AssertionError("DATA must never be called")

    def sendmail(self, *args, **kwargs):
        self.data_called = True
        raise AssertionError("sendmail must never be called")

    def send_message(self, *args, **kwargs):
        self.data_called = True
        raise AssertionError("send_message must never be called")

    def quit(self):
        self.quit_called = True
        self.calls.append(("quit",))
        return (221, b"2.0.0 closing connection")


class TestChecker(unittest.TestCase):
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

        fake = FakeSMTP({email: reply for email, reply, _ in cases})
        with patch.object(checker.smtplib, "SMTP", fake):
            results = list(checker.check_batch([email for email, _, _ in cases]))

        self.assertEqual(len(results), len(cases))
        for (email, _, expected_status), (res_email, res_status, detail) in zip(cases, results):
            self.assertEqual(res_email, email)
            self.assertEqual(res_status, expected_status, f"Unexpected status for {email}: {detail}")
        self.assertFalse(fake.data_called)
        self.assertTrue(fake.quit_called)
        self.assertEqual(fake.init_args, (checker.MX_HOST, 25, "localhost", 12))
        self.assertTrue(all(call[1] == "" for call in fake.calls if call[0] == "mail"))

    def test_invalid_addresses_never_touch_smtp(self):
        fake = FakeSMTP({})
        bad_inputs = ["me@yahoo.com", "bad_user@gmail.com", "not-an-email", "user@gmail.com "]
        with patch.object(checker.smtplib, "SMTP", fake):
            results = list(checker.check_batch(bad_inputs))

        self.assertEqual(
            results,
            [(addr, "invalid", "Not a Gmail address") for addr in bad_inputs],
        )
        self.assertIsNone(fake.init_args)
        self.assertEqual(fake.rcpt_calls, [])

    def test_421_stops_further_requests_and_marks_remaining_unknown(self):
        fake = FakeSMTP(
            {
                "first@gmail.com": (421, b"4.7.0 Try again later\nClosing connection"),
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

        self.assertEqual(results[0], ("first@gmail.com", "unknown", "421 4.7.0 Try again later"))
        self.assertEqual(
            results[1],
            ("second@gmail.com", "unknown", "Google is limiting this connection. Try again later."),
        )
        self.assertEqual(results[2], ("me@yahoo.com", "invalid", "Not a Gmail address"))
        self.assertEqual(
            results[3],
            ("third@gmail.com", "unknown", "Google is limiting this connection. Try again later."),
        )
        self.assertEqual(fake.rcpt_calls, ["first@gmail.com"])
        self.assertFalse(fake.data_called)
        self.assertTrue(fake.quit_called)

    def test_5_7_reply_stops_further_requests(self):
        fake = FakeSMTP(
            {
                "first@gmail.com": (550, b"5.7.1 Service unavailable"),
                "second@gmail.com": (250, b"2.1.5 OK"),
            }
        )
        with patch.object(checker.smtplib, "SMTP", fake):
            results = list(checker.check_batch(["first@gmail.com", "second@gmail.com"]))

        self.assertEqual(results[0], ("first@gmail.com", "unknown", "550 5.7.1 Service unavailable"))
        self.assertEqual(
            results[1],
            ("second@gmail.com", "unknown", "Google is limiting this connection. Try again later."),
        )
        self.assertEqual(fake.rcpt_calls, ["first@gmail.com"])
        self.assertFalse(fake.data_called)

    def test_connection_failure_returns_unknown_without_crash(self):
        fake = FakeSMTP({}, connect_error=OSError("Connection timed out"))
        with patch.object(checker.smtplib, "SMTP", fake):
            results = list(checker.check_batch(["a@gmail.com", "b@gmail.com"]))

        self.assertEqual(
            results,
            [
                ("a@gmail.com", "unknown", "Could not reach Google's mail server on port 25 (OSError)"),
                ("b@gmail.com", "unknown", "Could not reach Google's mail server on port 25 (OSError)"),
            ],
        )
        self.assertFalse(fake.data_called)

    def test_smtp_exception_mid_batch_marks_remaining_unknown(self):
        fake = FakeSMTP(
            {
                "ok@gmail.com": (250, b"2.1.5 OK"),
                "drop@gmail.com": smtplib.SMTPServerDisconnected("Connection unexpectedly closed"),
                "after@gmail.com": (250, b"2.1.5 OK"),
            }
        )
        with patch.object(checker.smtplib, "SMTP", fake):
            results = list(checker.check_batch(["ok@gmail.com", "drop@gmail.com", "after@gmail.com"]))

        self.assertEqual(results[0], ("ok@gmail.com", "active", "250 2.1.5 OK"))
        self.assertEqual(
            results[1],
            (
                "drop@gmail.com",
                "unknown",
                "Could not reach Google's mail server on port 25 (SMTPServerDisconnected)",
            ),
        )
        self.assertEqual(
            results[2],
            (
                "after@gmail.com",
                "unknown",
                "Could not reach Google's mail server on port 25 (SMTPServerDisconnected)",
            ),
        )
        self.assertEqual(fake.rcpt_calls, ["ok@gmail.com", "drop@gmail.com"])
        self.assertFalse(fake.data_called)
        self.assertTrue(fake.quit_called)


if __name__ == "__main__":
    unittest.main()
