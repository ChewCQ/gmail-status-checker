import re
import smtplib

MX_HOST = "gmail-smtp-in.l.google.com"
GMAIL_RE = re.compile(r"^[a-z0-9.]{1,64}(\+[a-z0-9._-]*)?@(gmail|googlemail)\.com$")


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


def check_batch(emails):
    """Yield (email, status, detail). Sends no message: it stops before DATA."""
    smtp, blocked = None, None
    try:
        for email in emails:
            if not GMAIL_RE.match(email):
                yield email, "invalid", "Not a Gmail address"
                continue
            if blocked:
                yield email, "unknown", blocked
                continue
            try:
                if smtp is None:
                    smtp = smtplib.SMTP(MX_HOST, 25, local_hostname="localhost", timeout=12)
                    smtp.ehlo()
                smtp.rset()
                code, msg = smtp.mail("")
                if code == 250:
                    code, msg = smtp.rcpt(email)
                text = msg.decode("utf-8", "ignore")
                status = classify(code, text)
                if code == 421 or "5.7." in text or "4.7." in text:
                    blocked = "Google is limiting this connection. Try again later."
                yield email, status, f"{code} {text.splitlines()[0]}"
            except (OSError, smtplib.SMTPException) as e:
                blocked = f"Could not reach Google's mail server on port 25 ({type(e).__name__})"
                yield email, "unknown", blocked
    finally:
        if smtp is not None:
            try:
                smtp.quit()
            except (OSError, smtplib.SMTPException):
                pass
