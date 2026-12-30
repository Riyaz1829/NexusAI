from __future__ import annotations

from datetime import UTC, datetime

from fastapi import APIRouter, BackgroundTasks, Depends, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_principal, limit, require_human
from app.core.config import get_settings
from app.core.errors import AppError, Unauthorized
from app.core.principal import Principal
from app.core.security import create_access_token, hash_password, verify_password
from app.db import models as m
from app.db.session import get_db
from app.schemas.common import (
    ForgotPasswordIn,
    LoginIn,
    PasswordChangeIn,
    ProfileIn,
    RegisterIn,
    ResetPasswordIn,
    TokenOut,
    UserOut,
)
from app.services import accounts, mailer, password_reset
from app.services.audit import audit

router = APIRouter(prefix="/auth", tags=["auth"])
DUMMY_HASH = hash_password("timing-equaliser-password")
RESET_ACCEPTED = ("If an account uses that address, we have sent it a link to reset the password. "
                  "The link expires in {minutes} minutes and works once.")


class ResetUnavailable(AppError):
    status_code = 503
    code = "password_reset_unavailable"


def _ip(request: Request) -> str | None:
    return request.client.host if request.client else None


@router.post("/register", response_model=TokenOut, status_code=201, dependencies=[Depends(limit("login"))])
def register(body: RegisterIn, db: Session = Depends(get_db)) -> TokenOut:
    user = accounts.create_user(db, body.email, body.password, body.full_name, "analyst")
    audit("auth.registered", actor_user_id=user.id, target_type="user", target_id=user.id)
    token, exp = create_access_token(user.id, user.role)
    return TokenOut(access_token=token, expires_in=exp, user=UserOut.model_validate(user))


@router.post("/login", response_model=TokenOut, dependencies=[Depends(limit("login"))])
def login(body: LoginIn, request: Request, db: Session = Depends(get_db)) -> TokenOut:
    user = db.execute(select(m.User).where(m.User.email == body.email.lower())).scalar_one_or_none()
    ok = verify_password(body.password, user.hashed_password if user else DUMMY_HASH)
    if not user or not ok or not user.is_active:
        audit("auth.login_failed", actor_user_id=user.id if user else None,
              client_ip=request.client.host if request.client else None,
              details={"reason": "inactive" if user and ok else "bad_credentials"})
        raise Unauthorized("invalid email or password", code="invalid_credentials")
    audit("auth.login", actor_user_id=user.id, client_ip=request.client.host if request.client else None)
    token, exp = create_access_token(user.id, user.role)
    return TokenOut(access_token=token, expires_in=exp, user=UserOut.model_validate(user))


@router.get("/me", response_model=UserOut)
def me(p: Principal = Depends(get_principal), db: Session = Depends(get_db)) -> m.User:
    user = db.get(m.User, p.user_id)
    assert user is not None
    return user


@router.get("/me/permissions")
def permissions(p: Principal = Depends(get_principal)) -> dict[str, object]:
    return {"role": p.role, "scopes": sorted(p.scopes), "owner_id": p.owner_id, "via_api_key": p.api_key_id is not None}


@router.patch("/me", response_model=UserOut)
def update_me(body: ProfileIn, p: Principal = Depends(require_human), db: Session = Depends(get_db)) -> m.User:
    user = db.get(m.User, p.user_id)
    assert user is not None
    user.full_name = body.full_name
    db.commit()
    return user


@router.post("/change-password", response_model=TokenOut)
def change_password(body: PasswordChangeIn, p: Principal = Depends(require_human),
                    db: Session = Depends(get_db)) -> TokenOut:
    """Changes the password and ends every other session. Returns a new token for this one."""
    user = db.get(m.User, p.user_id)
    assert user is not None
    if not verify_password(body.current_password, user.hashed_password):
        raise Unauthorized("current password is incorrect", code="invalid_credentials")
    user.hashed_password = hash_password(body.new_password)
    user.password_changed_at = datetime.now(UTC)
    db.commit()
    audit("auth.password_changed", p, target_type="user", target_id=user.id)
    token, exp = create_access_token(user.id, user.role)
    return TokenOut(access_token=token, expires_in=exp, user=UserOut.model_validate(user))


@router.post("/forgot-password", status_code=202, dependencies=[Depends(limit("reset"))])
def forgot_password(body: ForgotPasswordIn, request: Request, tasks: BackgroundTasks) -> dict[str, str]:
    """Always the same answer, so it cannot be used to find out which addresses have accounts."""
    if not mailer.enabled():
        raise ResetUnavailable("password reset by email is not set up on this server; ask an administrator")
    tasks.add_task(password_reset.request_reset, str(body.email), _ip(request))
    return {"detail": RESET_ACCEPTED.format(minutes=get_settings().password_reset_minutes)}


@router.post("/reset-password", status_code=204, dependencies=[Depends(limit("reset"))])
def reset_password(body: ResetPasswordIn, request: Request, db: Session = Depends(get_db)) -> None:
    password_reset.reset_password(db, body.token, body.new_password, _ip(request))
