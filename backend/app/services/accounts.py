"""Users and API keys (docs §7.2 and §8.3)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.errors import Conflict, Forbidden, ValidationFailed
from app.core.principal import ALL_SCOPES, ROLE_SCOPES, Principal
from app.core.security import generate_api_key, hash_api_key, hash_password
from app.db import models as m
from app.db.ownership import NotFound
from app.services.audit import audit


def create_user(db: Session, email: str, password: str, full_name: str = "", role: str = "analyst",
                viewer_of_id: int | None = None) -> m.User:
    email = email.lower()
    if db.execute(select(m.User).where(m.User.email == email)).scalar_one_or_none():
        raise Conflict("an account with this email already exists", code="email_taken")
    if role == "viewer":
        target = db.get(m.User, viewer_of_id) if viewer_of_id else None
        if target is None or target.role == "viewer":
            raise ValidationFailed("a viewer must be attached to an existing analyst or admin (viewer_of_id)")
    elif viewer_of_id:
        raise ValidationFailed("only viewers can have viewer_of_id")
    user = m.User(email=email, hashed_password=hash_password(password), full_name=full_name, role=role,
                  viewer_of_id=viewer_of_id if role == "viewer" else None)
    db.add(user)
    db.commit()
    return user


def active_admins(db: Session) -> int:
    return int(db.execute(select(func.count()).select_from(m.User)
                          .where(m.User.role == "admin", m.User.is_active.is_(True))).scalar() or 0)


def update_user(db: Session, admin: Principal, user: m.User, role: str | None, is_active: bool | None,
                viewer_of_id: int | None) -> m.User:
    demoting = user.role == "admin" and ((role and role != "admin") or is_active is False)
    if demoting and active_admins(db) <= 1:
        raise Conflict("cannot demote or deactivate the last active admin", code="last_admin")
    before = {"role": user.role, "is_active": user.is_active, "viewer_of_id": user.viewer_of_id}
    if role:
        user.role = role
    if is_active is not None:
        user.is_active = is_active
    if user.role == "viewer":
        vid = viewer_of_id if viewer_of_id is not None else user.viewer_of_id
        target = db.get(m.User, vid) if vid else None
        if target is None or target.role == "viewer" or target.id == user.id:
            raise ValidationFailed("a viewer must be attached to an analyst or admin (viewer_of_id)")
        user.viewer_of_id = vid
    else:
        user.viewer_of_id = None
    db.commit()
    audit("admin.user_updated", admin, target_type="user", target_id=user.id, target_owner_id=user.id,
          details={"before": before, "after": {"role": user.role, "is_active": user.is_active,
                                               "viewer_of_id": user.viewer_of_id}})
    return user


def create_api_key(db: Session, p: Principal, name: str, scopes: list[str], expires_in_days: int | None,
                   rate: int | None, rotated_from: m.ApiKey | None = None) -> tuple[str, m.ApiKey]:
    s = get_settings()
    unknown = set(scopes) - ALL_SCOPES
    if unknown:
        raise ValidationFailed(f"unknown scopes: {sorted(unknown)}", code="unknown_scope")
    exceeding = set(scopes) - ROLE_SCOPES[p.role]
    if exceeding:
        raise Forbidden(f"scopes exceed your role: {sorted(exceeding)}", code="scope_exceeds_role")
    days = expires_in_days or s.api_key_default_days
    if days > s.api_key_max_days:
        raise ValidationFailed(f"maximum lifetime is {s.api_key_max_days} days")
    full, prefix = generate_api_key()
    key = m.ApiKey(owner_id=p.user_id, name=name, key_prefix=prefix, key_hash=hash_api_key(full),
                   scopes=sorted(set(scopes)), rate_limit_per_minute=rate or s.api_key_default_rate_per_minute,
                   expires_at=datetime.now(UTC) + timedelta(days=days),
                   rotated_from_id=rotated_from.id if rotated_from else None)
    db.add(key)
    db.commit()
    audit("api_key.created" if not rotated_from else "api_key.rotated", p, target_type="api_key", target_id=key.id,
          target_owner_id=p.user_id, details={"prefix": prefix, "scopes": key.scopes, "days": days,
                                              "rotated_from": rotated_from.id if rotated_from else None})
    return full, key


def _own_key(db: Session, p: Principal, key_id: int) -> m.ApiKey:
    key = db.get(m.ApiKey, key_id)
    if key is None or (key.owner_id != p.user_id and not p.is_admin):
        raise NotFound("ApiKey")
    return key


def rotate_api_key(db: Session, p: Principal, key_id: int) -> tuple[str, m.ApiKey]:
    old = db.get(m.ApiKey, key_id)
    if old is None or old.owner_id != p.user_id:  # admins may revoke, never mint keys for others
        raise NotFound("ApiKey")
    if old.revoked_at:
        raise Conflict("key is revoked")
    remaining = (old.expires_at.replace(tzinfo=old.expires_at.tzinfo or UTC) - datetime.now(UTC)).days
    full, new = create_api_key(db, p, old.name, old.scopes, max(1, remaining) if remaining > 0 else None,
                               old.rate_limit_per_minute, rotated_from=old)
    grace = datetime.now(UTC) + timedelta(hours=get_settings().api_key_rotation_grace_hours)
    exp = old.expires_at if old.expires_at.tzinfo else old.expires_at.replace(tzinfo=UTC)
    old.expires_at = min(exp, grace)
    old.revoke_reason = "rotated (grace period)"
    db.commit()
    return full, new


def revoke_api_key(db: Session, p: Principal, key_id: int, reason: str = "revoked") -> m.ApiKey:
    key = _own_key(db, p, key_id)
    if key.revoked_at is None:
        key.revoked_at = datetime.now(UTC)
        key.revoke_reason = reason
        db.commit()
        audit("api_key.revoked", p, target_type="api_key", target_id=key.id, target_owner_id=key.owner_id,
              details={"prefix": key.key_prefix, "cross_user": key.owner_id != p.user_id})
    return key


def list_keys(db: Session, p: Principal) -> list[m.ApiKey]:
    return list(db.execute(select(m.ApiKey).where(m.ApiKey.owner_id == p.user_id)
                           .order_by(m.ApiKey.created_at.desc())).scalars())


