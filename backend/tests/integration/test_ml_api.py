from pathlib import Path

from app.db import models as m
from app.db.session import SessionLocal
from tests.conftest import classification_csv, regression_csv, upload_dataset, wait_for


def _train(client, h, body):
    r = client.post("/api/v1/ml/train", headers=h, json=body)
    assert r.status_code == 202, r.text
    ids = [x["id"] for x in r.json()]
    for i in ids:
        wait_for(lambda i=i: client.get(f"/api/v1/ml/models/{i}", headers=h).json()["status"] in ("ready", "failed"), 180)
    return [client.get(f"/api/v1/ml/models/{i}", headers=h).json() for i in ids]


def test_classification_comparison_registry_and_predict(client, analyst):
    h = analyst["headers"]
    ds = upload_dataset(client, h, classification_csv(), "churn.csv")
    models = _train(client, h, {"dataset_id": ds["id"], "task": "classification", "target": "churned", "seed": 5,
                                "algorithms": ["logistic_regression", "random_forest", "gradient_boosting", "torch_mlp"],
                                "hyperparameters": {"random_forest": {"n_estimators": 50},
                                                    "torch_mlp": {"max_epochs": 30}}})
    assert all(x["status"] == "ready" for x in models), [x["error"] for x in models]
    for x in models:
        assert x["dataset_version"] == 1 and x["dataset_sha256"] == ds["content_sha256"]
        assert x["random_seed"] == 5 and x["artifact_sha256"] and x["dependency_versions"]["scikit-learn"]
        assert x["feature_schema"]["order"] == ["age", "income", "visits", "segment"]
        assert x["hyperparameters"]
    torch_model = next(x for x in models if x["algorithm"] == "torch_mlp")
    assert torch_model["framework"] == "pytorch"
    ev = client.get(f"/api/v1/ml/models/{torch_model['id']}/evaluation", headers=h).json()
    assert {"accuracy", "precision", "recall", "f1"} <= set(ev["metrics"]) and ev["confusion_matrix"]["labels"]
    assert ev["details"]["training_history"] and ev["details"]["best_epoch"] >= 1
    lr = next(x for x in models if x["algorithm"] == "logistic_regression")
    p = client.post(f"/api/v1/ml/models/{lr['id']}/predict", headers=h,
                    json={"rows": [{"age": 25, "income": 40000, "segment": "c", "visits": 9}]}).json()
    assert p["results"][0]["prediction"] in ("yes", "no")
    assert abs(sum(p["results"][0]["probabilities"].values()) - 1) < 1e-3
    bad = client.post(f"/api/v1/ml/models/{lr['id']}/predict", headers=h, json={"rows": [{"age": 25}]})
    assert bad.status_code == 422 and bad.json()["error"]["code"] == "missing_features"
    with SessionLocal() as db:
        assert db.query(m.Prediction).filter(m.Prediction.model_id == lr["id"]).count() == 1


def test_regression_and_versioning(client, analyst):
    h = analyst["headers"]
    ds = upload_dataset(client, h, regression_csv(), "houses.csv")
    body = {"dataset_id": ds["id"], "task": "regression", "target": "price", "algorithms": ["linear_regression"],
            "name": "houses"}
    first = _train(client, h, body)[0]
    second = _train(client, h, body)[0]
    assert first["name"] == second["name"] and second["version"] == first["version"] + 1
    ev = client.get(f"/api/v1/ml/models/{first['id']}/evaluation", headers=h).json()
    assert ev["metrics"]["r2"] > 0.9 and {"mae", "rmse"} <= set(ev["metrics"])
    assert ev["details"]["actual_vs_predicted"]


def test_clustering(client, analyst):
    h = analyst["headers"]
    ds = upload_dataset(client, h, regression_csv(), "houses.csv")
    mo = _train(client, h, {"dataset_id": ds["id"], "task": "clustering", "features": ["sqft", "rooms"],
                            "algorithms": ["kmeans"], "hyperparameters": {"kmeans": {"k_min": 2, "k_max": 4}}})[0]
    assert mo["status"] == "ready"
    ev = client.get(f"/api/v1/ml/models/{mo['id']}/evaluation", headers=h).json()
    assert "silhouette" in ev["metrics"] and ev["details"]["cluster_profiles"] and ev["details"]["k_search"]
    p = client.post(f"/api/v1/ml/models/{mo['id']}/predict", headers=h, json={"rows": [{"sqft": 900, "rooms": 2}]}).json()
    assert "cluster" in p["results"][0]


def test_bad_training_requests(client, analyst):
    h = analyst["headers"]
    ds = upload_dataset(client, h, regression_csv(), "houses.csv")
    r = client.post("/api/v1/ml/train", headers=h, json={"dataset_id": ds["id"], "task": "classification",
                                                         "target": "nope", "algorithms": ["random_forest"]})
    assert r.status_code == 422
    r = client.post("/api/v1/ml/train", headers=h, json={"dataset_id": ds["id"], "task": "regression", "target": "price",
                                                         "algorithms": ["svm_magic"]})
    assert r.status_code == 422
    failed = _train(client, h, {"dataset_id": ds["id"], "task": "regression", "target": "area",
                                "algorithms": ["linear_regression"]})[0]
    assert failed["status"] == "failed" and "numeric target" in failed["error"]


def test_tampered_artifact_refused(client, analyst):
    h = analyst["headers"]
    ds = upload_dataset(client, h, regression_csv(), "houses.csv")
    mo = _train(client, h, {"dataset_id": ds["id"], "task": "regression", "target": "price",
                            "algorithms": ["linear_regression"]})[0]
    with SessionLocal() as db:
        path = Path(db.get(m.MLModel, mo["id"]).artifact_path) / "pipeline.joblib"
    path.write_bytes(path.read_bytes() + b"tamper")
    r = client.post(f"/api/v1/ml/models/{mo['id']}/predict", headers=h,
                    json={"rows": [{"sqft": 900, "rooms": 2, "area": "city"}]})
    assert r.status_code == 409 and r.json()["error"]["code"] == "artifact_corrupted"
    assert client.get(f"/api/v1/ml/models/{mo['id']}", headers=h).json()["status"] == "corrupted"
