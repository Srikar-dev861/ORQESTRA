"""Task-assignment email goes out over SMTP with the configured sender; without SMTP it is only logged."""
import smtplib

from app.core import mailer
from app.core.config import get_settings


class FakeSMTP:
    sent: list = []

    def __init__(self, host, port, timeout):
        self.host, self.port = host, port

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def starttls(self):
        FakeSMTP.sent.append("starttls")

    def login(self, u, p):
        FakeSMTP.sent.append(("login", u))

    def send_message(self, msg):
        FakeSMTP.sent.append(msg)


async def test_sends_over_smtp(monkeypatch):
    st = get_settings()
    monkeypatch.setattr(st, "smtp_host", "mail.test")
    monkeypatch.setattr(st, "smtp_starttls", False)
    monkeypatch.setattr(smtplib, "SMTP", FakeSMTP)
    FakeSMTP.sent = []
    assert await mailer.send_email("asha@acme.test", "Task assigned: X", "Open it")
    msg = FakeSMTP.sent[-1]
    assert msg["To"] == "asha@acme.test" and msg["Subject"] == "Task assigned: X" and msg["From"] == st.mail_from


async def test_failure_never_raises(monkeypatch):
    st = get_settings()
    monkeypatch.setattr(st, "smtp_host", "mail.test")

    def boom(*a, **k):
        raise OSError("connection refused")
    monkeypatch.setattr(smtplib, "SMTP", boom)
    assert await mailer.send_email("asha@acme.test", "s", "t") is False


async def test_without_smtp_host_it_only_logs(monkeypatch):
    monkeypatch.setattr(get_settings(), "smtp_host", "")
    assert await mailer.send_email("asha@acme.test", "s", "t") is False
