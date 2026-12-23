"""API smoke test against a running NexusAI backend (any database, any LLM provider).

Registers a throwaway analyst, then exercises every module once through the REST API:
dataset upload/profile/clean -> model training -> document indexing + cited answer -> agent run -> report
-> API key -> cross-user isolation. Exits non-zero on the first failure. Used in CI against PostgreSQL and
against the docker-compose stack.

    python scripts/smoke_api.py --base http://127.0.0.1:8000
"""

from __future__ import annotations

import argparse
import io
import secrets
import sys
import time
from pathlib import Path
from typing import Any

import httpx

DOCS = Path(__file__).resolve().parents[1] / "samples" / "documents"


def check(cond: bool, msg: str) -> None:
    if not cond:
        raise SystemExit(f"FAIL: {msg}")
    print(f"ok   {msg}")


class Client:
    def __init__(self, base: str) -> None:
        self.c = httpx.Client(base_url=base.rstrip("/") + "/api/v1", timeout=300)

    def req(self, method: str, path: str, expect: tuple[int, ...] = (200, 201, 202, 204), **kw: Any) -> Any:
        r = self.c.request(method, path, **kw)
        if r.status_code not in expect:
            raise SystemExit(f"FAIL: {method} {path} -> {r.status_code} {r.text[:400]}")
        return r.json() if r.content and r.headers.get("content-type", "").startswith("application/json") else None

    def wait(self, path: str, done: Any, timeout: float = 600) -> Any:
        end = time.time() + timeout
        while time.time() < end:
            body = self.req("GET", path)
            if done(body):
                return body
            time.sleep(1)
        raise SystemExit(f"FAIL: timed out waiting on {path}")

    def register(self) -> str:
        email = f"smoke-{secrets.token_hex(4)}@nexus.example"
        tok = self.req("POST", "/auth/register", json={"email": email, "password": secrets.token_urlsafe(16),
                                                        "full_name": "Smoke Test"})
        self.c.headers["Authorization"] = f"Bearer {tok['access_token']}"
        return email


def csv_bytes(n: int = 300) -> bytes:
    rng = __import__("random").Random(7)
    rows = ["customer_id,age,plan,monthly_spend,tenure_months,churned"]
    for i in range(n):
        age, tenure = rng.randint(18, 75), rng.randint(1, 72)
        plan = rng.choice(["basic", "plus", "pro"])
        spend = round(rng.uniform(10, 120) + (30 if plan == "pro" else 0), 2)
        churn = "yes" if (tenure < 12 and spend > 60) or rng.random() < 0.1 else "no"
        rows.append(f"{i},{age},{plan},{spend},{tenure},{churn}")
    rows.append(rows[1].replace("0,", "0,", 1))  # one duplicate row for the cleaning step
    return ("\n".join(rows) + "\n").encode()


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="http://127.0.0.1:8000")
    args = ap.parse_args()
    a = Client(args.base)
    health = a.req("GET", "/health")
    check(health.get("status") == "ok", f"health: {health}")
    a.register()

    ds = a.req("POST", "/datasets", files={"file": ("smoke.csv", io.BytesIO(csv_bytes()), "text/csv")})
    check(ds["row_count"] == 301, "dataset uploaded and parsed")
    prof = a.req("GET", f"/datasets/{ds['id']}/profile")
    check(prof["stats"]["duplicate_rows"] == 1, "profile counts the duplicate row")
    cleaned = a.req("POST", f"/datasets/{ds['id']}/clean", json={"operation": "drop_duplicates"})
    new = cleaned.get("dataset", cleaned)
    check(new["row_count"] == 300 and new["version"] == 2, "cleaning creates version 2")

    models = a.req("POST", "/ml/train", json={"dataset_id": new["id"], "task": "classification", "target": "churned",
                                              "algorithms": ["logistic_regression"], "positive_label": "yes"})
    m = a.wait(f"/ml/models/{models[0]['id']}", lambda b: b["status"] in ("ready", "failed"))
    check(m["status"] == "ready", f"model trained: {m['metrics_summary']}")
    pred = a.req("POST", f"/ml/models/{m['id']}/predict", json={"rows": [
        {"customer_id": 1, "age": 30, "plan": "pro", "monthly_spend": 110.0, "tenure_months": 3}]})
    check(len(pred["results"]) == 1, f"prediction served: {pred['results'][0]}")

    path = DOCS / "Larkspur_Returns_and_Warranty.md"
    doc = a.req("POST", "/documents", files={"file": (path.name, path.read_bytes(), "text/markdown")})
    doc = a.wait(f"/documents/{doc['id']}", lambda b: b["status"] in ("indexed", "failed"))
    check(doc["status"] == "indexed", "document indexed")
    ans = a.req("POST", "/rag/ask", json={"question": "Within how many days can items be returned?"})
    check(ans["status"] in ("answered", "not_found"), f"RAG answered with status {ans['status']}")
    if ans["status"] == "answered":
        check(all(c["document_id"] == doc["id"] for c in ans["citations"]), "citations point at the indexed document")

    run = a.req("POST", "/agents/runs", json={"request": f"Analyse dataset {new['id']} and summarise data quality"})
    run = a.wait(f"/agents/runs/{run['id']}", lambda b: b["status"] not in ("pending", "running", "planning"))
    check(run["status"] in ("completed", "completed_with_errors"), f"agent run finished: {run['status']}")

    rep = a.req("POST", "/reports", json={"kind": "dataset", "dataset_id": new["id"]})
    check(bool(rep.get("report_id")), f"report generated: {rep.get('title')}")
    pdf = a.c.get(rep["download"]["pdf"].removeprefix("/api/v1"))
    check(pdf.status_code == 200 and pdf.content[:4] == b"%PDF", "report PDF downloads")

    key = a.req("POST", "/api-keys", json={"name": "smoke", "scopes": ["datasets:read"], "expires_in_days": 1})
    secret = key.get("key") or key.get("secret")
    r = httpx.get(f"{args.base.rstrip('/')}/api/v1/datasets", headers={"X-API-Key": secret}, timeout=30)
    check(r.status_code == 200, "scoped API key reads datasets")
    r = httpx.post(f"{args.base.rstrip('/')}/api/v1/reports", headers={"X-API-Key": secret}, timeout=30,
                   json={"kind": "dataset", "dataset_id": new["id"]})
    check(r.status_code == 403, "scoped API key cannot write reports")

    other = Client(args.base)
    other.register()
    other.req("GET", f"/datasets/{new['id']}", expect=(404,))
    check(True, "another user cannot see the dataset (404)")
    print("SMOKE TEST PASSED")


if __name__ == "__main__":
    try:
        main()
    except httpx.HTTPError as exc:
        sys.exit(f"FAIL: {exc}")
