"""Reading and writing tabular files safely."""

from __future__ import annotations

import io
from pathlib import Path

import pandas as pd

from app.core.errors import ValidationFailed

ALLOWED = {"csv": {"text/csv", "application/vnd.ms-excel", "text/plain", "application/octet-stream"},
           "xlsx": {"application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", "application/octet-stream"}}
XLSX_MAGIC = b"PK\x03\x04"
MAX_COLUMNS = 500


def detect_type(filename: str, head: bytes) -> str:
    ext = Path(filename).suffix.lower().lstrip(".")
    if ext == "xlsx":
        if not head.startswith(XLSX_MAGIC):
            raise ValidationFailed("file is not a valid .xlsx workbook", code="invalid_file")
        return "xlsx"
    if ext == "csv":
        if head.startswith(XLSX_MAGIC) or b"\x00" in head[:4096]:
            raise ValidationFailed("file is not a text CSV", code="invalid_file")
        return "csv"
    raise ValidationFailed("only .csv and .xlsx files are supported", code="unsupported_type")


def read_table(path: Path, file_type: str) -> pd.DataFrame:
    try:
        if file_type == "xlsx":
            df = pd.read_excel(path, engine="openpyxl")
        else:
            raw = path.read_bytes()
            df = None
            for enc in ("utf-8", "utf-8-sig", "latin-1"):
                try:
                    df = pd.read_csv(io.BytesIO(raw), sep=None, engine="python", encoding=enc)
                    break
                except UnicodeDecodeError:
                    continue
            if df is None:
                raise ValidationFailed("could not decode CSV")
    except ValidationFailed:
        raise
    except Exception as exc:
        raise ValidationFailed(f"could not parse file: {exc.__class__.__name__}", code="parse_error") from exc
    assert df is not None
    if df.shape[1] == 0 or df.shape[0] == 0:
        raise ValidationFailed("the table is empty", code="empty_table")
    if df.shape[1] > MAX_COLUMNS:
        raise ValidationFailed(f"too many columns (max {MAX_COLUMNS})")
    df.columns = [str(c).strip() or f"column_{i}" for i, c in enumerate(df.columns)]
    if len(set(df.columns)) != len(df.columns):
        raise ValidationFailed("column names must be unique", code="duplicate_columns")
    return df


def write_csv(df: pd.DataFrame, path: Path) -> None:
    df.to_csv(path, index=False)


def to_bytes(df: pd.DataFrame, fmt: str) -> bytes:
    buf = io.BytesIO()
    if fmt == "xlsx":
        df.to_excel(buf, index=False, engine="openpyxl")
    else:
        df.to_csv(buf, index=False)
    return buf.getvalue()
