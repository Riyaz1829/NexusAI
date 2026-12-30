"""Self-service password reset with single-use, expiring email links.

- The response to a reset request is the same whether or not the address has an account, and the work
  (token creation and email) runs after the response is sent, so timing does not reveal it either.
- Only an HMAC of the token is stored. A new request replaces earlier unused links.
- A successful reset sets ``password_changed_at``, which ends every session issued before it.
"""

from __future__ import annotations

import hashlib
import hmac
import logging
import secrets
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.core import ratelimit
from app.core.config import get_settings
from app.core.errors import ValidationFailed
from app.core.security import hash_password
from app.db import models as m
from app.db.session import session_scope
from app.services import mailer
from app.services.audit import audit

log = logging.getLogger(__name__)
INVALID = "this reset link is invalid or has expired; request a new one"


def hash_token(token: str) -> str:
    pepper = get_settings().api_key_pepper.get_secret_value().encode()
    return hmac.new(pepper, b"password-reset:" + token.encode(), hashlib.sha256).hexdigest()


def _aware(dt: datetime) -> datetime:
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


def reset_link(token: str) -> str:
    return f"{get_settings().public_app_url.rstrip('/')}/reset-password#token={token}"


def request_reset(email: str, client_ip: str | None) -> None:
    """Background task: create a token and email it, if the address belongs to an active account."""
    s = get_settings()
    email = email.lower()
    email_key = "reset-email:" + hashlib.sha256(email.encode()).hexdigest()
    if not ratelimit.hit(f"{s.password_reset_per_email} per 15 minutes", email_key):
        audit("auth.password_reset_throttled", client_ip=client_ip)
        return
    try:
        with session_scope() as db:
            user = db.execute(select(m.User).where(m.User.email == email)).scalar_one_or_none()
            if user is None or not user.is_active:
                target = None
            else:
                target = (user.id, user.email, user.full_name)
                token = secrets.token_urlsafe(32)
                db.execute(delete(m.PasswordResetToken).where(m.PasswordResetToken.user_id == user.id,
                                                              m.PasswordResetToken.used_at.is_(None)))
                db.add(m.PasswordResetToken(
                    user_id=user.id, token_hash=hash_token(token),
                    expires_at=datetime.now(UTC) + timedelta(minutes=s.password_reset_minutes)))
        if target is None:
            audit("auth.password_reset_requested", client_ip=client_ip, details={"matched": False})
            return
        uid, address, name = target
        body = (
            f"Hello{' ' + name if name else ''},\n\n"
            "Someone asked to reset the password for your NexusAI account. To choose a new password, open this "
            f"link within {s.password_reset_minutes} minutes:\n\n{reset_link(token)}\n\n"
            "The link works once. If you did not ask for this, ignore this email; your password stays the same.\n"
        )
        mailer.send(mailer.build(address, "Reset your NexusAI password", body))
        audit("auth.password_reset_requested", actor_user_id=uid, target_type="user", target_id=uid,
              client_ip=client_ip, details={"matched": True})
    except Exception:  # the requester has already had the same answer; never surface details to them
        log.exception("password reset email failed")


def reset_password(db: Session, token: str, new_password: str, client_ip: str | None) -> m.User:
    row = db.execute(select(m.PasswordResetToken)
                     .where(m.PasswordResetToken.token_hash == hash_token(token))).scalar_one_or_none()
    now = datetime.now(UTC)
    if row is None or row.used_at is not None or _aware(row.expires_at) <= now:
        audit("auth.password_reset_failed", client_ip=client_ip,
              details={"reason": "unknown" if row is None else "used" if row.used_at else "expired"})
        raise ValidationFailed(INVALID, code="invalid_reset_token")
    user = db.get(m.User, row.user_id)
    if user is None or not user.is_active:
        raise ValidationFailed(INVALID, code="invalid_reset_token")
    user.hashed_password = hash_password(new_password)
    user.password_changed_at = now
    row.used_at = now
    db.execute(delete(m.PasswordResetToken).where(m.PasswordResetToken.user_id == user.id,
                                                  m.PasswordResetToken.id != row.id))
    db.commit()
    audit("auth.password_reset", actor_user_id=user.id, target_type="user", target_id=user.id, client_ip=client_ip)
    return user
