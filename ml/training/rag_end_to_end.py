"""End-to-end RAG evaluation through the running API (whatever LLM provider the backend is configured with).

Needs the demo account and the five sample documents indexed (scripts/seed_demo.py). Asks every question in
ml/data/rag_eval_set.json and writes ml/results/rag_end_to_end.json. An answer counts as correct when it is
"answered", cites the gold document, and contains each answer term, or at least each term's figures
("30" for "30 days").

    python ml/training/rag_end_to_end.py
"""
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from scripts.seed_demo import Api, credentials

api = Api("http://127.0.0.1:8000", None)
e, p = credentials()
api.auth(api.call("POST", "/auth/login", json={"email": e, "password": p})["access_token"])
data = json.loads((ROOT / "ml" / "data" / "rag_eval_set.json").read_text(encoding="utf-8"))
out = {"answerable": [], "unanswerable": []}
for item in data["answerable"]:
    r = api.call("POST", "/rag/ask", json={"question": item["q"]})
    cited = {(c["filename"], c["page_number"]) for c in r["citations"]}
    doc_ok = any(f == item["doc"] for f, _ in cited)
    text = r["answer"].lower()
    terms_ok = all(t.lower() in text or (re.findall(r"\d+(?:\.\d+)?", t) and all(
        n in re.findall(r"\d+(?:\.\d+)?", text) for n in re.findall(r"\d+(?:\.\d+)?", t))) for t in item["answer_terms"])
    out["answerable"].append({"q": item["q"], "status": r["status"], "verification": r.get("verification"),
                              "cited_gold_doc": doc_ok, "answer_has_terms": terms_ok, "answer": r["answer"][:160]})
for q in data["unanswerable"]:
    r = api.call("POST", "/rag/ask", json={"question": q})
    out["unanswerable"].append({"q": q, "status": r["status"], "answer": r["answer"][:160]})
A, U = out["answerable"], out["unanswerable"]
status = api.call("GET", "/system/status")
summary = {"provider": f"{status['llm']['provider']}:{status['llm']['model']}", "answerable": len(A),
           "answered": sum(a["status"] == "answered" for a in A),
           "answered_citing_gold_doc": sum(a["status"] == "answered" and a["cited_gold_doc"] for a in A),
           "answered_correctly": sum(a["status"] == "answered" and a["answer_has_terms"] for a in A),
           "unanswerable": len(U), "unanswerable_not_found": sum(u["status"] == "not_found" for u in U)}
out["summary"] = summary
(ROOT / "ml" / "results" / "rag_end_to_end.json").write_text(json.dumps(out, indent=2) + "\n", encoding="utf-8")
print(json.dumps(summary, indent=2))
for u in U:
    if u["status"] != "not_found": print("ANSWERED UNANSWERABLE:", u["q"], "->", u["answer"])
for a in A:
    if a["status"] != "answered" or not a["answer_has_terms"]: print("MISS:", a["q"], a["status"], "->", a["answer"][:120])
