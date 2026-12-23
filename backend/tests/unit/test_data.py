import numpy as np
import pandas as pd
import pytest

from app.core.errors import ValidationFailed
from app.data import cleaning, io, profiling
from app.llm.grounding import unverified_numbers


def frame():
    return pd.DataFrame({"a": [1, 2, 2, np.nan, 100], "b": ["x", "y", "y", None, "z"],
                         "c": [1.0, 2.0, 2.0, 4.0, 200.0]})


def test_profile_detects_types_missing_duplicates_correlation():
    df = pd.concat([frame(), frame().iloc[[1]]], ignore_index=True)
    p = profiling.profile_dataframe(df)
    cols = {c["name"]: c for c in p["columns"]}
    assert cols["a"]["kind"] == "numeric" and cols["b"]["kind"] == "categorical"
    assert cols["a"]["missing"] == 1
    assert p["duplicate_count"] == 2
    assert p["correlations"]["columns"] == ["a", "c"]
    r = p["correlations"]["matrix"][0][1]
    assert r == pytest.approx(df["a"].corr(df["c"]), abs=1e-5)
    assert any(i["type"] == "correlation" for i in p["insights"])
    assert "a" in p["distributions"]


def test_cleaning_ops():
    df = pd.concat([frame(), frame().iloc[[1]]], ignore_index=True)
    out, eff = cleaning.apply(df, cleaning.DropDuplicates())
    assert len(out) == 4 and eff["removed_rows"] == 2
    out, eff = cleaning.apply(df, cleaning.Impute(columns=["a"], strategy="median"))
    assert out["a"].isna().sum() == 0 and eff["filled"]["a"]["filled"] == 1
    out, _ = cleaning.apply(df, cleaning.Impute(columns=["b"], strategy="constant", value="unknown"))
    assert (out["b"] == "unknown").sum() == 1
    out, _ = cleaning.apply(df, cleaning.DropColumns(columns=["c"]))
    assert "c" not in out
    out, eff = cleaning.apply(pd.DataFrame({"n": ["1", "2", "x"]}), cleaning.ConvertType(column="n", to="integer"))
    assert out["n"].isna().sum() == 1 and eff["coerced_to_missing"] == 1
    with pytest.raises(ValidationFailed):
        cleaning.apply(df, cleaning.Impute(columns=["b"], strategy="mean"))
    with pytest.raises(ValidationFailed):
        cleaning.apply(df, cleaning.DropColumns(columns=["missing"]))
    with pytest.raises(ValidationFailed):
        cleaning.apply(df, cleaning.DropColumns(columns=["a", "b", "c"]))


def test_detect_type_rejects_spoofed_files():
    with pytest.raises(ValidationFailed):
        io.detect_type("data.xlsx", b"col1,col2\n1,2")
    with pytest.raises(ValidationFailed):
        io.detect_type("data.csv", b"PK\x03\x04binary")
    with pytest.raises(ValidationFailed):
        io.detect_type("data.exe", b"MZ")
    assert io.detect_type("d.csv", b"a,b\n1,2") == "csv"


def test_grounding_flags_invented_numbers():
    facts = {"rows": 41188, "missing_pct": 2.5, "r": 0.9721}
    assert unverified_numbers("There are 41,188 rows and 2.5% missing; r = 0.97.", facts) == []
    assert unverified_numbers("Revenue grew 37.4% to 812 units.", facts) == ["37.4", "812"]
