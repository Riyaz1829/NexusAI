"""Download and prepare the public datasets used by NexusAI (docs/ml-evaluation.md).

  1. UCI Bank Marketing (bank-additional-full.csv) - classification - CC BY 4.0
     Moro, S., Rita, P., & Cortez, P. (2014). https://doi.org/10.24432/C5K306
     The 'duration' column is dropped: UCI notes it is only known after the call (target leakage).
  2. California Housing (StatLib, via scikit-learn) - regression - public domain
     Pace & Barry (1997). Fetched with sklearn.datasets.fetch_california_housing.
  3. UCI Online Retail II - clustering on customer RFM features - CC BY 4.0
     Chen, D. (2012). https://doi.org/10.24432/C5CG6D

Usage:  python ml/data/download_datasets.py   (writes to samples/datasets/)
"""

from __future__ import annotations

import io
import sys
import urllib.request
import zipfile
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "samples" / "datasets"
RAW = ROOT / "ml" / "data" / "raw"
UA = {"User-Agent": "nexusai-dataset-fetch"}


def fetch(url: str, dest: Path) -> Path:
    if dest.exists() and dest.stat().st_size > 0:
        return dest
    dest.parent.mkdir(parents=True, exist_ok=True)
    print(f"downloading {url}")
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=300) as r:  # noqa: S310
        dest.write_bytes(r.read())
    return dest


def bank() -> None:
    z = zipfile.ZipFile(fetch("https://archive.ics.uci.edu/static/public/222/bank+marketing.zip", RAW / "bank.zip"))
    inner = zipfile.ZipFile(io.BytesIO(z.read("bank-additional.zip")))
    name = next(n for n in inner.namelist() if n.endswith("bank-additional-full.csv"))
    df = pd.read_csv(io.BytesIO(inner.read(name)), sep=";")
    df = df.drop(columns=["duration"])
    df.to_csv(OUT / "bank_marketing.csv", index=False)
    print("bank_marketing.csv", df.shape, df["y"].value_counts().to_dict())


def housing() -> None:
    from sklearn.datasets import fetch_california_housing

    data = fetch_california_housing(as_frame=True, data_home=str(RAW / "sklearn"))
    df = data.frame.rename(columns={"MedHouseVal": "median_house_value_100k"})
    df.to_csv(OUT / "california_housing.csv", index=False)
    print("california_housing.csv", df.shape)


def retail_rfm() -> None:
    z = zipfile.ZipFile(fetch("https://archive.ics.uci.edu/static/public/502/online+retail+ii.zip", RAW / "retail.zip"))
    xlsx = next(n for n in z.namelist() if n.endswith(".xlsx"))
    print("reading Online Retail II workbook (slow, ~1 minute)")
    frames = pd.read_excel(io.BytesIO(z.read(xlsx)), sheet_name=None, engine="openpyxl")
    tx = pd.concat(frames.values(), ignore_index=True)
    tx = tx.dropna(subset=["Customer ID"])
    tx = tx[(tx["Quantity"] > 0) & (tx["Price"] > 0) & (~tx["Invoice"].astype(str).str.startswith("C"))]
    tx["revenue"] = tx["Quantity"] * tx["Price"]
    snapshot = tx["InvoiceDate"].max() + pd.Timedelta(days=1)
    rfm = tx.groupby("Customer ID").agg(
        recency_days=("InvoiceDate", lambda s: (snapshot - s.max()).days),
        frequency_orders=("Invoice", "nunique"),
        monetary_gbp=("revenue", "sum"),
        avg_order_value_gbp=("revenue", lambda s: s.sum()),
        country=("Country", lambda s: s.mode().iloc[0]),
    ).reset_index()
    rfm["avg_order_value_gbp"] = (rfm["monetary_gbp"] / rfm["frequency_orders"]).round(2)
    rfm["monetary_gbp"] = rfm["monetary_gbp"].round(2)
    rfm = rfm.rename(columns={"Customer ID": "customer_id"})
    rfm["customer_id"] = rfm["customer_id"].astype(int)
    rfm.to_csv(OUT / "retail_customers_rfm.csv", index=False)
    print("retail_customers_rfm.csv", rfm.shape)


if __name__ == "__main__":
    OUT.mkdir(parents=True, exist_ok=True)
    which = set(sys.argv[1:]) or {"bank", "housing", "retail"}
    if "bank" in which:
        bank()
    if "housing" in which:
        housing()
    if "retail" in which:
        retail_rfm()
