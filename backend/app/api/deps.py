"""Authentication, authorisation and rate-limit dependencies."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime

from fastapi import Depends, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core import ratelimit
from app.core.config import get_settings
from app.core.context import actor_var
from app.core.errors import Forbidden, TooManyRequests, Unauthorized
from app.core.principal import ROLE_SCOPES, Principal
from app.core.security import TokenError, api_key_matches, decode_access_token, parse_api_key
from app.db import models as m
from app.db.session import get_db
from app.services.audit import audit

SOURCE_HEADER = "X-Nexus-Source"  # set by the MCP server / A2A bridge; only honoured for API keys


def _as_utc(dt: datetime) -> datetime:
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


def _principal_for_user(user: m.User, *, scopes: frozenset[str] | None = None, api_key_id: int | None = None,
                        source: str = "ui") -> Principal:
    role_scopes = ROLE_SCOPES[user.role]
    owner = user.viewer_of_id if user.role == "viewer" and user.viewer_of_id else user.id
    return Principal(
        user_id=user.id,
        role=user.role,
        owner_id=owner,
        email=user.email,
        scopes=role_scopes if scopes is None else (scopes & role_scopes),
        api_key_id=api_key_id,
        source=source,
    )


def authenticate_api_key(db: Session, full_key: str, source: str = "api") -> Principal:
    prefix = parse_api_key(full_key)
    if not prefix:
        raise Unauthorized("invalid API key", code="invalid_api_key")
    key = db.execute(select(m.ApiKey).where(m.ApiKey.key_prefix == prefix)).scalar_one_or_none()
    now = datetime.now(UTC)
    if key is None or not api_key_matches(full_key, key.key_hash):
        audit("api_key.auth_failed", details={"prefix": prefix})
        raise Unauthorized("invalid API key", code="invalid_api_key")
    if key.revoked_at is not None:
        audit("api_key.auth_failed", actor_user_id=key.owner_id, target_type="api_key", target_id=key.id,
              details={"reason": "revoked"})
        raise Unauthorized("API key revoked", code="api_key_revoked")
    if _as_utc(key.expires_at) <= now:
        audit("api_key.auth_failed", actor_user_id=key.owner_id, target_type="api_key", target_id=key.id,
              details={"reason": "expired"})
        raise Unauthorized("API key expired", code="api_key_expired")
    user = db.get(m.User, key.owner_id)
    if user is None or not user.is_active:
        raise Unauthorized("API key owner inactive", code="invalid_api_key")
    if not ratelimit.hit(f"{key.rate_limit_per_minute}/minute", f"key:{key.id}"):
        raise TooManyRequests("API key rate limit exceeded")
    key.last_used_at = now
    db.commit()
    source = source if source in ("mcp", "a2a", "api") else "api"
    return _principal_for_user(user, scopes=frozenset(key.scopes), api_key_id=key.id, source=source)


def _issued_before_password_change(claims: dict[str, object], user: m.User) -> bool:
    """Sessions end when the password changes (tokens carry their issue time in milliseconds)."""
    changed = user.password_changed_at
    if changed is None:
        return False
    changed = changed if changed.tzinfo else changed.replace(tzinfo=UTC)
    iat_ms = claims.get("iat_ms")
    if isinstance(iat_ms, int):
        return iat_ms < int(changed.timestamp() * 1000)
    iat = claims.get("iat")
    return not isinstance(iat, int) or iat <= int(changed.timestamp())


def get_principal(request: Request, db: Session = Depends(get_db)) -> Principal:
    auth = request.headers.get("authorization", "")
    api_key = request.headers.get("x-api-key")
    token = auth[7:].strip() if auth.lower().startswith("bearer ") else None
    if token and token.startswith("nxs_"):
        api_key, token = token, None
    if api_key:
        principal = authenticate_api_key(db, api_key, request.headers.get(SOURCE_HEADER, "api").lower())
    elif token:
        try:
            claims = decode_access_token(token)
        except TokenError:
            raise Unauthorized("invalid or expired token", code="invalid_token") from None
        user = db.get(m.User, int(claims["sub"]))
        if user is None or not user.is_active or _issued_before_password_change(claims, user):
            raise Unauthorized("invalid or expired token", code="invalid_token")
        principal = _principal_for_user(user)
    else:
        raise Unauthorized("authentication required")
    request.state.principal = principal
    actor_var.set(principal.label)
    if not ratelimit.hit(get_settings().rate_default, f"p:{principal.label}"):
        raise TooManyRequests("rate limit exceeded")
    return principal


def require(scope: str) -> Callable[..., Principal]:
    def dep(principal: Principal = Depends(get_principal)) -> Principal:
        if not principal.has(scope):
            raise Forbidden(f"missing scope: {scope}", code="insufficient_scope")
        return principal

    dep.__name__ = f"require_{scope.replace(':', '_')}"
    return dep


def require_admin(principal: Principal = Depends(get_principal)) -> Principal:
    if not principal.is_admin or principal.api_key_id is not None:
        raise Forbidden("admin only")
    return principal


def require_human(principal: Principal = Depends(get_principal)) -> Principal:
    """Endpoints that must not be reachable with an API key (e.g. creating keys, approvals)."""
    if principal.api_key_id is not None:
        raise Forbidden("this action requires an interactive user session", code="human_required")
    return principal


def limit(name: str) -> Callable[..., None]:
    def dep(request: Request) -> None:
        s = get_settings()
        rate = {"login": s.rate_login, "reset": s.rate_password_reset, "upload": s.rate_upload,
                "llm": s.rate_llm}[name]
        principal: Principal | None = getattr(request.state, "principal", None)
        ident = principal.label if principal else (request.client.host if request.client else "unknown")
        if not ratelimit.hit(rate, f"{name}:{ident}"):
            raise TooManyRequests(f"rate limit exceeded for {name}")

    return dep
