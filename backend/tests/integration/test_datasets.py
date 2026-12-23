import io

import openpyxl

from tests.conftest import SALES_CSV, upload_dataset


def test_upload_profile_preview(client, analyst):
    ds = upload_dataset(client, analyst["headers"])
    assert ds["row_count"] == 122 and ds["column_count"] == 6 and ds["version"] == 1
    prof = client.get(f"/api/v1/datasets/{ds['id']}/profile", headers=analyst["headers"]).json()
    cols = {c["name"]: c for c in prof["columns"]}
    assert cols["price"]["missing"] > 0 and cols["region"]["kind"] == "categorical"
    assert prof["duplicate_count"] >= 1
    assert "units" in prof["distributions"] and prof["correlations"]["columns"]
    pv = client.get(f"/api/v1/datasets/{ds['id']}/preview", headers=analyst["headers"], params={"limit": 5}).json()
    assert len(pv["rows"]) == 5 and pv["total"] == 122


def test_xlsx_upload(client, analyst):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["a", "b"])
    for i in range(10):
        ws.append([i, f"x{i}"])
    buf = io.BytesIO()
    wb.save(buf)
    r = client.post("/api/v1/datasets", headers=analyst["headers"],
                    files={"file": ("t.xlsx", buf.getvalue(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")})
    assert r.status_code == 201 and r.json()["file_type"] == "xlsx" and r.json()["row_count"] == 10


def test_rejects_bad_uploads(client, analyst):
    h = analyst["headers"]
    r = client.post("/api/v1/datasets", headers=h, files={"file": ("evil.exe", b"MZ\x90\x00", "application/octet-stream")})
    assert r.status_code == 422 and r.json()["error"]["code"] == "unsupported_type"
    r = client.post("/api/v1/datasets", headers=h, files={"file": ("fake.xlsx", b"a,b\n1,2", "text/csv")})
    assert r.status_code == 422 and r.json()["error"]["code"] == "invalid_file"
    big = b"a,b\n" + b"1,2\n" * 700_000  # ~2.8 MB > 2 MB test limit
    r = client.post("/api/v1/datasets", headers=h, files={"file": ("big.csv", big, "text/csv")})
    assert r.status_code == 413 and r.json()["error"]["code"] == "file_too_large"
    r = client.post("/api/v1/datasets", headers=h, files={"file": ("empty.csv", b"", "text/csv")})
    assert r.status_code == 422
    r = client.post("/api/v1/datasets", headers=h, files={"file": ("../../etc/passwd.csv", b"a,b\n1,2\n", "text/csv")})
    assert r.status_code == 201 and "/" not in r.json()["original_filename"]


def test_cleaning_creates_versions_and_keeps_original(client, analyst):
    h = analyst["headers"]
    ds = upload_dataset(client, h)
    r = client.post(f"/api/v1/datasets/{ds['id']}/clean", headers=h, json={"operation": "drop_duplicates"})
    assert r.status_code == 201, r.text
    v2 = r.json()["dataset"]
    assert v2["version"] == 2 and v2["row_count"] < ds["row_count"] and v2["parent_dataset_id"] == ds["id"]
    r = client.post(f"/api/v1/datasets/{v2['id']}/clean", headers=h,
                    json={"operation": "impute", "columns": ["price"], "strategy": "median"})
    v3 = r.json()["dataset"]
    prof = client.get(f"/api/v1/datasets/{v3['id']}/profile", headers=h).json()
    assert next(c for c in prof["columns"] if c["name"] == "price")["missing"] == 0
    original = client.get(f"/api/v1/datasets/{ds['id']}", headers=h).json()
    assert original["row_count"] == ds["row_count"] and original["content_sha256"] == ds["content_sha256"]
    versions = client.get(f"/api/v1/datasets/{v3['id']}/versions", headers=h).json()
    assert [v["version"] for v in versions] == [1, 2, 3]
    assert versions[1]["operation"]["name"] == "drop_duplicates"
    r = client.post(f"/api/v1/datasets/{ds['id']}/clean", headers=h, json={"operation": "drop_columns", "columns": ["nope"]})
    assert r.status_code == 422
    r = client.post(f"/api/v1/datasets/{ds['id']}/clean", headers=h, json={"operation": "rm -rf"})
    assert r.status_code == 422


def test_download_and_summary(client, analyst):
    h = analyst["headers"]
    ds = upload_dataset(client, h)
    r = client.get(f"/api/v1/datasets/{ds['id']}/download", headers=h, params={"format": "csv"})
    assert r.status_code == 200 and r.text.startswith("region,channel") and "attachment" in r.headers["content-disposition"]
    r = client.get(f"/api/v1/datasets/{ds['id']}/download", headers=h, params={"format": "xlsx"})
    assert r.status_code == 200 and r.content[:2] == b"PK"
    s = client.post(f"/api/v1/datasets/{ds['id']}/summary", headers=h).json()
    assert "122 rows" in s["summary"] and s["meta"]["mode"] == "deterministic" and s["meta"]["grounded"] is True


def test_summary_with_llm_flags_unverified_numbers(client, analyst):
    from app.llm import gateway
    from app.services.datasets import SummaryOut

    class Lying(gateway.LLM):
        def structured(self, system, user, schema):
            return SummaryOut(summary="The data has 122 rows and revenue grew 37.5% last year.", key_points=[])

    gateway.set_override(Lying("fake", "liar"))
    h = analyst["headers"]
    ds = upload_dataset(client, h, SALES_CSV)
    s = client.post(f"/api/v1/datasets/{ds['id']}/summary", headers=h).json()
    assert s["meta"]["grounded"] is False and "37.5" in s["meta"]["unverified_numbers"]
