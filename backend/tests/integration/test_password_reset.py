"""Self-service password reset: emailed single-use links, no account enumeration, sessions ended."""

from __future__ import annotations

import re
from datetime import UTC, datetime, timedelta
from email import message_from_bytes
from email.message import Message

from sqlalchemy import select

from app.core.config import get_settings
from app.db import models as m
from app.db.session import SessionLocal
from app.services import mailer
from tests.conftest import PASSWORD

NEW = "a-brand-new-password"
FORGOT = "/api/v1/auth/forgot-password"
RESET = "/api/v1/auth/reset-password"


def mails_to(address: str) -> list[Message]:
    out = []
    for f in sorted(mailer.outbox_dir().glob("*.eml")):
        msg = message_from_bytes(f.read_bytes())
        if msg["To"] == address:
            out.append(msg)
    return out


def token_from(msg: Message) -> str:
    body = msg.get_payload(decode=True)
    assert isinstance(body, bytes)
    match = re.search(r"/reset-password#token=([A-Za-z0-9_-]+)", body.decode())
    assert match, "reset link missing from the email"
    return match.group(1)


def test_reset_flow_end_to_end(client, make_user):
    u = make_user()
    r = client.post(FORGOT, json={"email": u["email"].upper()})
    assert r.status_code == 202
    [msg] = mails_to(u["email"])
    assert msg["Subject"] == "Reset your NexusAI password"
    token = token_from(msg)
    assert get_settings().public_app_url in msg.get_payload(decode=True).decode()

    with SessionLocal() as db:  # only a keyed hash is stored
        row = db.execute(select(m.PasswordResetToken).where(m.PasswordResetToken.user_id == u["id"])).scalar_one()
        assert token not in row.token_hash and len(row.token_hash) == 64

    assert client.post(RESET, json={"token": token, "new_password": NEW}).status_code == 204
    assert client.post("/api/v1/auth/login", json={"email": u["email"], "password": PASSWORD}).status_code == 401
    assert client.post("/api/v1/auth/login", json={"email": u["email"], "password": NEW}).status_code == 200
    assert client.get("/api/v1/auth/me", headers=u["headers"]).status_code == 401  # old session ended
    again = client.post(RESET, json={"token": token, "new_password": "yet-another-password"})
    assert again.status_code == 422 and again.json()["error"]["code"] == "invalid_reset_token"


def test_unknown_address_gets_the_same_answer_and_no_email(client, make_user):
    u = make_user()
    known = client.post(FORGOT, json={"email": u["email"]})
    unknown = client.post(FORGOT, json={"email": "nobody-here@example.com"})
    assert known.status_code == unknown.status_code == 202
    assert known.json() == unknown.json()
    assert mails_to("nobody-here@example.com") == []


def test_expired_and_replaced_links_are_refused(client, make_user):
    u = make_user()
    client.post(FORGOT, json={"email": u["email"]})
    first = token_from(mails_to(u["email"])[-1])
    client.post(FORGOT, json={"email": u["email"]})
    second = token_from(mails_to(u["email"])[-1])
    assert first != second
    assert client.post(RESET, json={"token": first, "new_password": NEW}).status_code == 422  # replaced

    with SessionLocal() as db:
        row = db.execute(select(m.PasswordResetToken).where(m.PasswordResetToken.user_id == u["id"])).scalar_one()
        row.expires_at = datetime.now(UTC) - timedelta(seconds=1)
        db.commit()
    assert client.post(RESET, json={"token": second, "new_password": NEW}).status_code == 422  # expired
    assert client.post("/api/v1/auth/login", json={"email": u["email"], "password": PASSWORD}).status_code == 200


def test_reset_emails_are_limited_per_address(client, make_user):
    u = make_user()
    codes = [client.post(FORGOT, json={"email": u["email"]}).status_code for _ in range(4)]
    assert codes == [202, 202, 202, 202]  # the answer never changes
    assert len(mails_to(u["email"])) == get_settings().password_reset_per_email


def test_inactive_account_gets_no_email(client, make_user):
    u = make_user()
    with SessionLocal() as db:
        user = db.get(m.User, u["id"])
        assert user is not None
        user.is_active = False
        db.commit()
    assert client.post(FORGOT, json={"email": u["email"]}).status_code == 202
    assert mails_to(u["email"]) == []


def test_bad_input_and_disabled_backend(client, monkeypatch):
    assert client.post(RESET, json={"token": "x" * 40, "new_password": "short"}).status_code == 422
    assert client.post(RESET, json={"token": "x" * 40, "new_password": NEW}).status_code == 422
    assert client.post(FORGOT, json={"email": "not-an-email"}).status_code == 422
    monkeypatch.setattr(get_settings(), "mail_backend", "disabled")
    r = client.post(FORGOT, json={"email": "someone@example.com"})
    assert r.status_code == 503 and r.json()["error"]["code"] == "password_reset_unavailable"
