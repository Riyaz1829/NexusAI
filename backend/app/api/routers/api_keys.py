from __future__ import annotations

from fastapi import APIRouter, Depends, Response
from sqlalchemy.orm import Session

from app.api.deps import require_human
from app.core.principal import ROLE_SCOPES, Principal
from app.db.session import get_db
from app.schemas.common import ApiKeyCreated, ApiKeyIn, ApiKeyOut
from app.services import accounts

router = APIRouter(prefix="/api-keys", tags=["api-keys"])


@router.get("/scopes")
def scopes(p: Principal = Depends(require_human)) -> dict[str, list[str]]:
    return {"available": sorted(ROLE_SCOPES[p.role])}


@router.get("", response_model=list[ApiKeyOut])
def list_keys(p: Principal = Depends(require_human), db: Session = Depends(get_db)):  # type: ignore[no-untyped-def]
    return accounts.list_keys(db, p)


@router.post("", response_model=ApiKeyCreated, status_code=201)
def create_key(body: ApiKeyIn, response: Response, p: Principal = Depends(require_human),
               db: Session = Depends(get_db)) -> ApiKeyCreated:
    full, key = accounts.create_api_key(db, p, body.name, body.scopes, body.expires_in_days, body.rate_limit_per_minute)
    response.headers["Cache-Control"] = "no-store"
    return ApiKeyCreated(key=full, api_key=ApiKeyOut.model_validate(key))


@router.post("/{key_id}/rotate", response_model=ApiKeyCreated)
def rotate_key(key_id: int, response: Response, p: Principal = Depends(require_human),
               db: Session = Depends(get_db)) -> ApiKeyCreated:
    full, key = accounts.rotate_api_key(db, p, key_id)
    response.headers["Cache-Control"] = "no-store"
    return ApiKeyCreated(key=full, api_key=ApiKeyOut.model_validate(key))


@router.post("/{key_id}/revoke", response_model=ApiKeyOut)
def revoke_key(key_id: int, p: Principal = Depends(require_human), db: Session = Depends(get_db)):  # type: ignore[no-untyped-def]
    return accounts.revoke_api_key(db, p, key_id)
