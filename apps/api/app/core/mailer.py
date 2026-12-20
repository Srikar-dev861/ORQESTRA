"""Outbound email over SMTP. Sent only after the database transaction that created the reason for it
has committed, so a rolled-back step never emails anyone. A failed send is logged and never fails a run:
the in-app notification is already saved. With no SMTP_HOST set, the message is written to the log."""
import asyncio
import logging
import smtplib
from email.message import EmailMessage

from .config import get_settings

log = logging.getLogger("mint.mail")


def _send_sync(to: str, subject: str, text: str) -> None:
    st = get_settings()
    msg = EmailMessage()
    msg["From"], msg["To"], msg["Subject"] = st.mail_from, to, subject
    msg.set_content(text)
    with smtplib.SMTP(st.smtp_host, st.smtp_port, timeout=10) as smtp:
        if st.smtp_starttls:
            smtp.starttls()
        if st.smtp_username:
            smtp.login(st.smtp_username, st.smtp_password)
        smtp.send_message(msg)


async def send_email(to: str, subject: str, text: str) -> bool:
    if not get_settings().smtp_host:
        log.info("email (SMTP_HOST not set, logged only) to=%s subject=%r", to, subject)
        return False
    try:
        await asyncio.to_thread(_send_sync, to, subject, text)
        log.info("email sent to=%s subject=%r", to, subject)
        return True
    except (OSError, smtplib.SMTPException) as e:
        log.warning("email to %s failed: %s", to, e)
        return False
