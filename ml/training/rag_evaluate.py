"""Retrieval evaluation and distance-threshold calibration for the RAG module.

Uses the application's own extraction, chunking and embedding code on samples/documents and the labelled
questions in ml/data/rag_eval_set.json, then measures:

* hit@1/3/5 and MRR: rank of the first *gold* chunk (right document, right page for PDFs, and containing
  every answer term) among all chunks, by cosine distance (the metric the Chroma collection uses);
* a threshold sweep: an answerable question is "kept" when a gold chunk is within top_k AND within the
  threshold; an unanswerable question is "rejected" when its nearest chunk is beyond the threshold.

The threshold follows Phase 1 decision 6: answerable recall of at least 90%, then the most correct refusals
(ties: higher recall, then smaller threshold); with --write it
is stored in backend/app/rag/calibration.json for the active embedding model and chunk settings, and the
backend then labels its threshold "calibrated". Results go to ml/results/rag_evaluation.json.

    cd backend && ../.venv/Scripts/python ../ml/training/rag_evaluate.py [--write]
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))

from app.core.config import get_settings
from app.rag import calibration
from app.rag.chunking import chunk_pages
from app.rag.embeddings import active_model_name, get_embedder
from app.rag.extract import extract

DOCS = ROOT / "samples" / "documents"
EVAL = ROOT / "ml" / "data" / "rag_eval_set.json"
OUT = ROOT / "ml" / "results" / "rag_evaluation.json"
RECALL_TARGET = 0.90


def corpus(size: int, overlap: int) -> list[dict[str, Any]]:
    rows = []
    for path in sorted(DOCS.iterdir()):
        kind = path.suffix.lower().lstrip(".")
        if kind not in {"pdf", "docx", "md", "txt"}:
            continue
        for c in chunk_pages(extract(path, kind), size, overlap):
            rows.append({"doc": path.name, "page": c.page_number, "text": c.text})
    return rows


def unit(v: Any) -> np.ndarray:
    a = np.asarray(v, dtype=np.float64)
    return a / np.linalg.norm(a, axis=-1, keepdims=True)


def is_gold(chunk: dict[str, Any], item: dict[str, Any]) -> bool:
    if chunk["doc"] != item["doc"]:
        return False
    if item.get("page") is not None and chunk["page"] != item["page"]:
        return False
    text = chunk["text"].lower()
    return all(t.lower() in text for t in item["answer_terms"])


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--write", action="store_true", help="store the chosen threshold in calibration.json")
    args = ap.parse_args()
    s = get_settings()
    k = s.rag_top_k
    data = json.loads(EVAL.read_text(encoding="utf-8"))
    chunks = corpus(s.chunk_size, s.chunk_overlap)
    emb = get_embedder()
    C = unit(emb.embed([c["text"] for c in chunks]))

    answerable, label_errors = [], []
    for item in data["answerable"]:
        d = 1.0 - C @ unit(emb.embed([item["q"]])[0])
        order = np.argsort(d)
        gold = [i for i in order if is_gold(chunks[i], item)]
        if not gold:
            label_errors.append(item["q"])
            continue
        rank = int(np.where(order == gold[0])[0][0]) + 1
        answerable.append({"q": item["q"], "rank": rank, "gold_distance": float(d[gold[0]]),
                           "top1_distance": float(d[order[0]])})
    unanswerable = []
    for q in data["unanswerable"]:
        d = 1.0 - C @ unit(emb.embed([q])[0])
        unanswerable.append({"q": q, "top1_distance": float(d.min())})

    n = len(answerable)
    hit = {f"hit@{h}": sum(a["rank"] <= h for a in answerable) / n for h in (1, 3, 5)}
    mrr = sum(1 / a["rank"] for a in answerable) / n

    sweep = []
    for t in np.round(np.arange(0.20, 0.90, 0.01), 2):
        kept = sum(a["rank"] <= k and a["gold_distance"] <= t for a in answerable) / n
        rejected = sum(u["top1_distance"] > t for u in unanswerable) / len(unanswerable)
        sweep.append({"threshold": float(t), "answerable_kept": kept, "unanswerable_rejected": rejected,
                      "balanced_accuracy": (kept + rejected) / 2})
    # Selection rule (Phase 1 decision 6): answerable recall >= RECALL_TARGET, then maximise correct refusals;
    # ties go to higher recall, then to the smaller threshold. Falls back to the highest-recall threshold.
    eligible = [r for r in sweep if r["answerable_kept"] >= RECALL_TARGET] or \
        [max(sweep, key=lambda r: (r["answerable_kept"], -r["threshold"]))]
    best_reject = max(r["unanswerable_rejected"] for r in eligible)
    best_range = [r["threshold"] for r in eligible if r["unanswerable_rejected"] == best_reject]
    at = max((r for r in eligible if r["unanswerable_rejected"] == best_reject),
             key=lambda r: (r["answerable_kept"], -r["threshold"]))
    chosen = at["threshold"]
    current = next((r for r in sweep if r["threshold"] == round(s.rag_default_distance_threshold, 2)), None)

    result = {
        "evaluated_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "embedding_model": active_model_name(), "chunk_size": s.chunk_size, "chunk_overlap": s.chunk_overlap,
        "top_k": k, "chunks": len(chunks), "answerable": n, "unanswerable": len(unanswerable),
        "label_errors": label_errors, "retrieval": {**hit, "mrr": mrr},
        "selection_rule": f"answerable_kept >= {RECALL_TARGET}, then max unanswerable_rejected, then max recall",
        "chosen_threshold": chosen, "best_range": [best_range[0], best_range[-1]], "at_chosen": at,
        "at_previous_default": current, "per_question": {"answerable": answerable, "unanswerable": unanswerable},
        "sweep": sweep,
        "caveat": f"Calibrated on {n + len(unanswerable)} labelled questions over a 5-document synthetic corpus; "
                  "re-run on your own documents before relying on it.",
    }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({x: result[x] for x in ("embedding_model", "chunks", "answerable", "unanswerable", "label_errors",
                                              "retrieval", "chosen_threshold", "best_range", "at_chosen",
                                              "at_previous_default")}, indent=2))
    if args.write:
        calibration.save_entry({"embedding_model": result["embedding_model"], "chunk_size": s.chunk_size,
                                "chunk_overlap": s.chunk_overlap, "distance_threshold": chosen,
                                "calibrated_at": result["evaluated_at"], "eval_set": "ml/data/rag_eval_set.json",
                                "answerable_kept": at["answerable_kept"], "unanswerable_rejected": at["unanswerable_rejected"],
                                "questions": n + len(unanswerable)})
        print(f"wrote {calibration.CALIBRATION_FILE}")


if __name__ == "__main__":
    main()
