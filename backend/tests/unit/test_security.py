import time

import pytest

from app.core import security
from app.core.redaction import REDACTED, redact, truncate_json


def test_password_hash_roundtrip_and_reject():
    h = security.hash_password("a-long-password-1")
    assert h != "a-long-password-1"
    assert security.verify_password("a-long-password-1", h)
    assert not security.verify_password("wrong", h)


def test_password_over_72_bytes_rejected():
    with pytest.raises(ValueError):
        security.hash_password("x" * 73)
    assert not security.verify_password("x" * 73, security.hash_password("x" * 72))


def test_jwt_roundtrip_and_tamper():
    token, exp = security.create_access_token(7, "analyst")
    claims = security.decode_access_token(token)
    assert claims["sub"] == "7" and claims["role"] == "analyst" and exp > 0
    with pytest.raises(security.TokenError):
        security.decode_access_token(token[:-2] + ("A" if token[-1] != "A" else "B") + token[-1])


def test_jwt_expired(monkeypatch):
    import jwt

    from app.core.config import get_settings

    s = get_settings()
    t = jwt.encode({"sub": "1", "typ": "access", "exp": int(time.time()) - 5}, s.secret_key.get_secret_value(), "HS256")
    with pytest.raises(security.TokenError):
        security.decode_access_token(t)


def test_api_key_format_entropy_and_hash():
    k1, p1 = security.generate_api_key()
    k2, _ = security.generate_api_key()
    assert k1 != k2 and k1.startswith(f"nxs_{p1}_")
    assert len(k1.split("_", 2)[2]) >= 43  # 32 bytes urlsafe
    assert security.parse_api_key(k1) == p1
    assert security.parse_api_key("nxs_short_x") is None
    h = security.hash_api_key(k1)
    assert len(h) == 64 and k1 not in h
    assert security.api_key_matches(k1, h) and not security.api_key_matches(k2, h)


def test_redaction_nested_and_patterns():
    key, _ = security.generate_api_key()
    token, _ = security.create_access_token(1, "admin")
    payload = {"password": "p", "nested": [{"api_key": "x", "note": f"use {key} please"}, {"Authorization": "Bearer abc"}],
               "msg": f"token {token}", "ok": 3}
    out = redact(payload)
    assert out["password"] == REDACTED
    assert out["nested"][0]["api_key"] == REDACTED
    assert key not in str(out) and token not in str(out)
    assert out["nested"][1]["Authorization"] == REDACTED
    assert out["ok"] == 3


def test_redaction_malformed_and_truncation():
    class Weird:
        def __str__(self):
            return "secret nxs_abcdefabcdef_" + "A" * 43

    assert "nxs_" not in str(redact({"x": Weird()}))
    deep = {"a": {"b": {"c": {"d": {"e": {"f": {"g": {"h": {"i": {"j": 1}}}}}}}}}}
    assert "TRUNCATED" in str(redact(deep))
    big = truncate_json({"data": "x" * 10000})
    assert big["_truncated"] is True
