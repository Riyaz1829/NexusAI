"""Distance-threshold calibration records (docs §8.2, rule 4).

calibration.json is written by ml/training/rag_evaluate.py and committed. Each entry is
valid only for the embedding model + chunk configuration it was measured with.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from app.core.config import get_settings
from app.rag.embeddings import active_model_name

CALIBRATION_FILE = Path(__file__).with_name("calibration.json")


def load() -> list[dict[str, Any]]:
    if not CALIBRATION_FILE.exists():
        return []
    return list(json.loads(CALIBRATION_FILE.read_text(encoding="utf-8")).get("entries", []))


def active_threshold() -> dict[str, Any]:
    s = get_settings()
    model = active_model_name()
    for e in load():
        if e["embedding_model"] == model and e["chunk_size"] == s.chunk_size and e["chunk_overlap"] == s.chunk_overlap:
            return {"value": float(e["distance_threshold"]), "calibrated": True, "calibrated_at": e.get("calibrated_at"),
                    "embedding_model": model}
    return {"value": s.rag_default_distance_threshold, "calibrated": False, "embedding_model": model}


def save_entry(entry: dict[str, Any]) -> None:
    entries = [e for e in load() if not (e["embedding_model"] == entry["embedding_model"]
                                         and e["chunk_size"] == entry["chunk_size"]
                                         and e["chunk_overlap"] == entry["chunk_overlap"])]
    entries.append(entry)
    CALIBRATION_FILE.write_text(json.dumps({"entries": entries}, indent=2) + "\n", encoding="utf-8")
