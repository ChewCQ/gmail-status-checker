import re
import smtplib
import time

MX_HOST = "gmail-smtp-in.l.google.com"
GMAIL_RE = re.compile(r"^[a-z0-9.]{1,64}(\+[a-z0-9._-]*)?@(gmail|googlemail)\.com$")
SESSION_SIZE = 8  # Google ends a connection after 10 checks (measured 2026-12-26)
PAUSE = 0.3  # seconds between addresses
LIMITED = "Google is limiting this connection. Try again later."


def classify(code, text):
    t = text.lower()
    if code in (250, 251):
        return "active"
    if "5.1.1" in t or "nosuchuser" in t:
        return "not_found"
    # 5.2.1 is also used for "receiving mail too fast", so check the wording too
    if "5.2.1" in t and ("disableduser" in t or "inactive" in t):
        return "disabled"
    if "4.2.2" in t or "5.2.2" in t:
        return "full"
    return "unknown"


def _connect():
    smtp = smtplib.SMTP(MX_HOST, 25, local_hostname="localhost", timeout=12)
    smtp.ehlo()
    return smtp


def _close(smtp):
    if smtp is not None:
        try:
            smtp.quit()
        except (OSError, smtplib.SMTPException):
            pass


def _ask(smtp, email):
    """Return Google's reply for one address, or the first refusal before it."""
    code, msg = smtp.rset()
    if code == 250:
        code, msg = smtp.mail("")
    if code == 250:
        code, msg = smtp.rcpt(email)
    return code, msg.decode("utf-8", "ignore")


def check_batch(emails):
    """Yield (email, status, detail). Sends no message: it stops before DATA."""
    smtp, used, blocked = None, 0, None
    try:
        for email in emails:
            if not GMAIL_RE.match(email):
                yield email, "invalid", "Not a Gmail address"
                continue
            if blocked:
                yield email, "unknown", blocked
                continue
            if used >= SESSION_SIZE:
                _close(smtp)
                smtp, used = None, 0

            # A dropped or finished connection gets one retry on a new one.
            for last_try in (False, True):
                code, text = None, ""
                try:
                    if smtp is None:
                        smtp, used = _connect(), 0
                except smtplib.SMTPException:
                    blocked = LIMITED  # Google answered, but refused the connection
                    break
                except OSError as e:
                    blocked = f"Could not reach Google's mail server on port 25 ({type(e).__name__})"
                    break
                try:
                    code, text = _ask(smtp, email)
                    used += 1
                except (OSError, smtplib.SMTPException):
                    pass
                if code is not None and code != 421:
                    break
                _close(smtp)
                smtp, used = None, 0
                if last_try:
                    blocked = LIMITED

            if blocked:
                yield email, "unknown", blocked
                continue
            if "5.7." in text or "4.7." in text:
                blocked = LIMITED
            yield email, classify(code, text), f"{code} {text.splitlines()[0]}"
            time.sleep(PAUSE)
    finally:
        _close(smtp)
