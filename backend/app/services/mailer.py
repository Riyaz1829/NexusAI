"""Outgoing email for password reset.

Backends (NEXUS_MAIL_BACKEND):
- ``file``: development. Each message is written as an .eml file to ``<data_dir>/mail_outbox``, which plays the
  part of an inbox. The folder is inside the git-ignored data directory. Message bodies are never logged.
- ``smtp``: a real mail server (NEXUS_SMTP_*).
- ``disabled``: self-service reset is turned off.
"""

from __future__ import annotations

import logging
import smtplib
import uuid
from datetime import UTC, datetime
from email.message import EmailMessage
from pathlib import Path

from app.core.config import get_settings

log = logging.getLogger(__name__)


class MailNotConfigured(Exception):
    pass


def enabled() -> bool:
    s = get_settings()
    if s.mail_backend == "file":
        # Nobody reads a server's outbox folder in production, so reset would fail silently: report it as off.
        return s.env != "production"
    return s.mail_backend == "smtp" and bool(s.smtp_host)


def build(to: str, subject: str, body: str) -> EmailMessage:
    msg = EmailMessage()
    msg["From"] = get_settings().mail_from
    msg["To"] = to
    msg["Subject"] = subject
    msg["Message-ID"] = f"<{uuid.uuid4()}@nexusai>"
    msg.set_content(body)
    return msg


def outbox_dir() -> Path:
    return get_settings().path("mail_outbox")


def send(msg: EmailMessage) -> None:
    s = get_settings()
    if s.mail_backend == "file":
        name = f"{datetime.now(UTC):%Y%m%dT%H%M%S%f}-{uuid.uuid4().hex[:8]}.eml"
        (outbox_dir() / name).write_bytes(bytes(msg))
        log.info("mail written to the development outbox", extra={"file": name})
        return
    if s.mail_backend == "smtp" and s.smtp_host:
        with smtplib.SMTP(s.smtp_host, s.smtp_port, timeout=15) as smtp:
            if s.smtp_starttls:
                smtp.starttls()
            if s.smtp_username and s.smtp_password:
                smtp.login(s.smtp_username, s.smtp_password.get_secret_value())
            smtp.send_message(msg)
        log.info("mail sent over SMTP")
        return
    raise MailNotConfigured("no mail backend is configured")
