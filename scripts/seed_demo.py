"""Seed a running NexusAI instance with the public sample data, through the public REST API only.

Creates (or logs in) a demo analyst, then exercises workflows A-E against real data:
  A  upload the Online Retail RFM dataset, profile it, AI summary, clean, new version
  B  upload the five Larkspur sample documents, wait for indexing, ask a question with citations
  C  train classifiers on Bank Marketing (LogReg, Random Forest, PyTorch MLP) and predict
  D  run a multi-agent request (data analysis + document research + report)
  E  generate a dataset report (Markdown + PDF)

  python scripts/seed_demo.py --base http://127.0.0.1:8000 [--dump var/demo_dump]

Credentials: NEXUS_DEMO_EMAIL / NEXUS_DEMO_PASSWORD, else a password is generated once and written to
var/demo_credentials.txt (git-ignored). Nothing here fabricates results: every number printed comes from the API.
"""

from __future__ import annotations

import argparse
import json
import os
import secrets
import sys
import time
from pathlib import Path
from typing import Any

import httpx

REPO = Path(__file__).resolve().parents[1]
SAMPLES = REPO / "samples"


class Api:
    def __init__(self, base: str, dump: Path | None):
        self.c = httpx.Client(base_url=base.rstrip("/") + "/api/v1", timeout=600)
        self.dump = dump
        if dump:
            dump.mkdir(parents=True, exist_ok=True)

    def auth(self, token: str) -> None:
        self.c.headers["Authorization"] = f"Bearer {token}"

    def call(self, method: str, path: str, save: str | None = None, ok: tuple[int, ...] = (200, 201, 202, 204),
             **kw: Any) -> Any:
        r = self.c.request(method, path, **kw)
        if r.status_code not in ok:
            raise SystemExit(f"{method} {path} -> {r.status_code}: {r.text[:500]}")
        body = r.json() if r.content and r.headers.get("content-type", "").startswith("application/json") else None
        if save and self.dump and body is not None:
            (self.dump / f"{save}.json").write_text(json.dumps(body, indent=2, default=str), encoding="utf-8")
        return body

    def wait(self, path: str, done: Any, timeout: float = 900, every: float = 1.0) -> Any:
        end = time.time() + timeout
        while time.time() < end:
            body = self.call("GET", path)
            if done(body):
                return body
            time.sleep(every)
        raise SystemExit(f"timed out waiting on {path}")


def credentials() -> tuple[str, str]:
    email = os.environ.get("NEXUS_DEMO_EMAIL", "demo.analyst@nexus.example")
    pw = os.environ.get("NEXUS_DEMO_PASSWORD")
    store = REPO / "var" / "demo_credentials.txt"
    if not pw and store.exists():
        pw = store.read_text(encoding="utf-8").split("\n")[1].split("=", 1)[1]
    if not pw:
        pw = "Demo-" + secrets.token_urlsafe(10)
        store.parent.mkdir(parents=True, exist_ok=True)
        store.write_text(f"email={email}\npassword={pw}\n", encoding="utf-8")
    return email, pw


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="http://127.0.0.1:8000")
    ap.add_argument("--dump", default=None)
    ap.add_argument("--skip", default="", help="comma list of workflows to skip, e.g. C,D")
    args = ap.parse_args()
    skip = set(args.skip.upper().split(",")) - {""}
    api = Api(args.base, Path(args.dump) if args.dump else None)
    email, pw = credentials()
    r = api.c.post("/auth/login", json={"email": email, "password": pw})
    if r.status_code != 200:
        r = api.c.post("/auth/register", json={"email": email, "password": pw, "full_name": "Demo Analyst"})
        if r.status_code != 201:
            raise SystemExit(f"cannot log in or register {email}: {r.status_code} {r.text[:300]}")
    api.auth(r.json()["access_token"])
    print(f"signed in as {email}")

    if "A" not in skip:
        with open(SAMPLES / "datasets" / "retail_customers_rfm.csv", "rb") as f:
            ds = api.call("POST", "/datasets", "dataset", files={"file": ("retail_customers_rfm.csv", f, "text/csv")})
        print(f"A dataset {ds['id']}: {ds['row_count']} rows x {ds['column_count']} cols")
        api.call("GET", f"/datasets/{ds['id']}/preview", "dataset_preview")
        prof = api.call("GET", f"/datasets/{ds['id']}/profile", "dataset_profile")
        print(f"A profile: {len(prof.get('columns', []))} columns profiled")
        summ = api.call("POST", f"/datasets/{ds['id']}/summary", "dataset_summary")
        print(f"A summary by {summ.get('meta', {}).get('provider', summ.get('provider'))}")
        cleaned = api.call("POST", f"/datasets/{ds['id']}/clean", "dataset_clean",
                           json={"operation": "drop_duplicates"})
        print(f"A cleaned -> dataset {cleaned.get('dataset', cleaned).get('id')}")
        api.call("GET", f"/datasets/{ds['id']}/versions", "dataset_versions")

    doc_ids: list[int] = []
    if "B" not in skip:
        mimes = {".pdf": "application/pdf", ".txt": "text/plain", ".md": "text/markdown",
                 ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document"}
        for p in sorted((SAMPLES / "documents").iterdir()):
            with open(p, "rb") as f:
                d = api.call("POST", "/documents", files={"file": (p.name, f, mimes[p.suffix])})
            doc_ids.append(d["id"])
        for i in doc_ids:
            d = api.wait(f"/documents/{i}", lambda b: b["status"] in ("indexed", "failed"))
            print(f"B document {i} {d['filename']}: {d['status']}, {d['chunk_count']} chunks")
        api.call("GET", f"/documents/{doc_ids[0]}/pages", "document_pages")
        ans = api.call("POST", "/rag/ask", "rag_answer",
                       json={"question": "What is the maximum nightly hotel rate in London?"})
        print(f"B answer status={ans.get('status')} citations={len(ans.get('citations', []))}")
        api.call("POST", "/rag/ask", "rag_not_found",
                 json={"question": "What was the CEO's favourite colour?"})
        api.call("GET", "/chat/sessions", "chat_sessions")

    if "C" not in skip:
        with open(SAMPLES / "datasets" / "bank_marketing.csv", "rb") as f:
            bank = api.call("POST", "/datasets", files={"file": ("bank_marketing.csv", f, "text/csv")})
        models = api.call("POST", "/ml/train", "ml_train", json={
            "dataset_id": bank["id"], "task": "classification", "target": "y", "positive_label": "yes",
            "algorithms": ["logistic_regression", "random_forest", "torch_mlp"], "name": "bank-term-deposit"})
        for mdl in models:
            done = api.wait(f"/ml/models/{mdl['id']}", lambda b: b["status"] in ("ready", "failed"), every=3)
            print(f"C model {done['id']} {done['algorithm']}: {done['status']} {done['metrics_summary']}")
        best = models[0]["id"]
        api.call("GET", f"/ml/models/{best}", "ml_model")
        api.call("GET", f"/ml/models/{best}/evaluation", "ml_evaluation")
        api.call("GET", "/ml/algorithms", "ml_algorithms")
        with open(SAMPLES / "datasets" / "california_housing.csv", "rb") as f:
            house = api.call("POST", "/datasets", files={"file": ("california_housing.csv", f, "text/csv")})
        reg = api.call("POST", "/ml/train", json={"dataset_id": house["id"], "task": "regression",
                                                  "target": "median_house_value_100k",
                                                  "algorithms": ["linear_regression", "random_forest"],
                                                  "name": "california-housing"})
        for mdl in reg:
            done = api.wait(f"/ml/models/{mdl['id']}", lambda b: b["status"] in ("ready", "failed"), every=3)
            print(f"C model {done['id']} {done['algorithm']}: {done['status']} {done['metrics_summary']}")

        if "A" not in skip:
            km = api.call("POST", "/ml/train", json={"dataset_id": ds["id"], "task": "clustering",
                                                     "algorithms": ["kmeans"], "name": "retail-segments",
                                                     "features": ["recency_days", "frequency_orders", "monetary_gbp", "avg_order_value_gbp"]})
            done = api.wait(f"/ml/models/{km[0]['id']}", lambda b: b["status"] in ("ready", "failed"), every=3)
            api.call("GET", f"/ml/models/{km[0]['id']}/evaluation", "ml_kmeans_evaluation")
            print(f"C model {done['id']} kmeans: {done['status']} {done['metrics_summary']}")

    if "D" not in skip and "A" not in skip:
        run = api.call("POST", "/agents/runs", json={
            "request": f"Analyse dataset {ds['id']}, check the returns policy for the refund window, and produce a report"})
        run = api.wait(f"/agents/runs/{run['id']}",
                       lambda b: b["status"] in ("completed", "completed_with_errors", "failed", "awaiting_approval"),
                       every=2)
        if api.dump:
            (api.dump / "agent_run.json").write_text(json.dumps(run, indent=2, default=str), encoding="utf-8")
        print(f"D run {run['id']}: {run['status']} planner={run['planner']} steps={len(run['steps'])}")

    if "E" not in skip and "A" not in skip:
        rep = api.call("POST", "/reports", "report", json={"kind": "dataset", "dataset_id": ds["id"]})
        print(f"E report {rep.get('id')}: {rep.get('title')}")
    for name, path in (("overview", "/overview"), ("notifications", "/notifications"), ("status", "/system/status"),
                       ("agents", "/agents"), ("scopes", "/api-keys/scopes"), ("me", "/auth/me")):
        api.call("GET", path, name)
    print("done")


if __name__ == "__main__":
    sys.exit(main())
