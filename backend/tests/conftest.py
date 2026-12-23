"""Test configuration: isolated SQLite DB, temp data dir, rules LLM, hashing embeddings."""

from __future__ import annotations

import io
import os
import shutil
import tempfile
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest

_TMP = Path(tempfile.mkdtemp(prefix="nexus-test-"))
os.environ.update({
    "NEXUS_ENV": "test",
    "NEXUS_DATABASE_URL": f"sqlite:///{(_TMP / 'test.sqlite3').as_posix()}",
    "NEXUS_DATA_DIR": str(_TMP / "data"),
    "NEXUS_LLM_PROVIDER": "rules",
    "NEXUS_EMBEDDING_PROVIDER": "hashing",
    "NEXUS_RAG_DEFAULT_DISTANCE_THRESHOLD": "0.95",
    "NEXUS_MAX_UPLOAD_MB": "2",
    "NEXUS_RATE_DEFAULT": "10000/minute",
    "NEXUS_RATE_UPLOAD": "1000/minute",
    "NEXUS_RATE_LLM": "1000/minute",
    "NEXUS_BOOTSTRAP_ADMIN_EMAIL": "",
})

from fastapi.testclient import TestClient  # noqa: E402

from app.core import ratelimit  # noqa: E402
from app.core.config import get_settings  # noqa: E402
from app.db.base import Base  # noqa: E402
from app.db.session import get_engine  # noqa: E402
from app.llm import gateway  # noqa: E402
from app.main import create_app  # noqa: E402

Base.metadata.create_all(get_engine())


def pytest_sessionfinish(session: Any, exitstatus: int) -> None:
    shutil.rmtree(_TMP, ignore_errors=True)


@pytest.fixture(scope="session")
def app() -> Any:
    return create_app()


@pytest.fixture()
def client(app: Any) -> Iterator[TestClient]:
    ratelimit.reset()
    gateway.set_override(None)
    with TestClient(app) as c:
        yield c
    gateway.set_override(None)


_counter = {"n": 0}


def _unique(prefix: str) -> str:
    _counter["n"] += 1
    return f"{prefix}{_counter['n']}-{int(time.time() * 1000) % 100000}@example.com"


PASSWORD = "correct-horse-battery"


@pytest.fixture()
def make_user(client: TestClient) -> Callable[..., dict[str, Any]]:
    """Create a user and return {'id','email','headers','token'}. Role != analyst is set directly in the DB."""

    def _make(role: str = "analyst", viewer_of: int | None = None) -> dict[str, Any]:
        email = _unique(role)
        r = client.post("/api/v1/auth/register", json={"email": email, "password": PASSWORD, "full_name": role.title()})
        assert r.status_code == 201, r.text
        uid = r.json()["user"]["id"]
        if role != "analyst":
            from app.db import models as m
            from app.db.session import SessionLocal

            with SessionLocal() as db:
                u = db.get(m.User, uid)
                assert u is not None
                u.role = role
                u.viewer_of_id = viewer_of
                db.commit()
        r = client.post("/api/v1/auth/login", json={"email": email, "password": PASSWORD})
        token = r.json()["access_token"]
        return {"id": uid, "email": email, "token": token, "headers": {"Authorization": f"Bearer {token}"}}

    return _make


@pytest.fixture()
def analyst(make_user: Callable[..., dict[str, Any]]) -> dict[str, Any]:
    return make_user()


SALES_CSV = (
    "region,channel,units,price,revenue,returned\n"
    + "\n".join(
        f"{['North','South','East','West'][i % 4]},{['online','store'][i % 2]},{10 + i % 7},"
        f"{(5 + (i % 5)) if i % 9 else ''},{(10 + i % 7) * (5 + i % 5)},{'yes' if i % 6 == 0 else 'no'}"
        for i in range(120)
    )
    + "\nNorth,online,10,5,50,yes\nNorth,online,10,5,50,yes\n"
)


def classification_csv(n: int = 300) -> str:
    import numpy as np

    rng = np.random.default_rng(0)
    rows = ["age,income,segment,visits,churned"]
    for _ in range(n):
        age = int(rng.integers(18, 80))
        income = round(float(rng.normal(50000, 15000)), 2)
        seg = ["a", "b", "c"][int(rng.integers(0, 3))]
        visits = int(rng.poisson(5))
        p = 1 / (1 + np.exp(-(0.08 * (40 - age) + 0.4 * (visits - 5) + (0.8 if seg == "c" else 0))))
        rows.append(f"{age},{income},{seg},{visits},{'yes' if rng.random() < p else 'no'}")
    return "\n".join(rows) + "\n"


def regression_csv(n: int = 300) -> str:
    import numpy as np

    rng = np.random.default_rng(1)
    rows = ["sqft,rooms,area,price"]
    for _ in range(n):
        sqft = float(rng.uniform(400, 3000))
        rooms = int(rng.integers(1, 6))
        area = ["city", "suburb", "rural"][int(rng.integers(0, 3))]
        price = 50 * sqft + 8000 * rooms + {"city": 60000, "suburb": 30000, "rural": 0}[area] + rng.normal(0, 8000)
        rows.append(f"{sqft:.1f},{rooms},{area},{price:.2f}")
    return "\n".join(rows) + "\n"


def upload_dataset(client: TestClient, headers: dict[str, str], content: str = SALES_CSV,
                   name: str = "sales.csv") -> dict[str, Any]:
    r = client.post("/api/v1/datasets", headers=headers, files={"file": (name, io.BytesIO(content.encode()), "text/csv")})
    assert r.status_code == 201, r.text
    return r.json()


POLICY_TXT = (
    "Larkspur travel policy (synthetic test document).\n\n"
    "Hotel accommodation is reimbursed up to 140 pounds per night in London and 110 pounds elsewhere.\n\n"
    "Expense claims must be submitted within 30 days with an itemised receipt for anything above 10 pounds.\n\n"
    "Telephone marketing calls are allowed only between 09:00 and 19:00 from Monday to Saturday.\n"
)


def upload_document(client: TestClient, headers: dict[str, str], content: bytes | str = POLICY_TXT,
                    name: str = "policy.txt", mime: str = "text/plain") -> dict[str, Any]:
    data = content.encode() if isinstance(content, str) else content
    r = client.post("/api/v1/documents", headers=headers, files={"file": (name, io.BytesIO(data), mime)})
    assert r.status_code == 202, r.text
    # TestClient runs background tasks before returning; fetch the final state
    doc = client.get(f"/api/v1/documents/{r.json()['id']}", headers=headers).json()
    return doc


def wait_for(fn: Callable[[], Any], timeout: float = 60, interval: float = 0.2) -> Any:
    end = time.time() + timeout
    while time.time() < end:
        v = fn()
        if v:
            return v
        time.sleep(interval)
    raise AssertionError("condition not met within timeout")


@pytest.fixture()
def settings() -> Any:
    return get_settings()
