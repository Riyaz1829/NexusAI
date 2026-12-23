"""Specialist agents. Each acts only through registered tools and returns a structured AgentResult."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from app.agents.tools import ToolContext, invoke
from app.core.errors import ValidationFailed
from app.llm.gateway import LLMUnavailable, get_llm
from app.llm.grounding import unverified_numbers


class AgentResult(BaseModel):
    agent: str
    title: str
    summary: str
    facts: dict[str, Any] = Field(default_factory=dict)
    table: dict[str, Any] | None = None
    sources: list[dict[str, Any]] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    narrated_by: str = "rules"


class Params(BaseModel):
    model_config = ConfigDict(extra="ignore")


class DataParams(Params):
    dataset_id: int | None = Field(None, description="dataset id; omit to use the most recent dataset")
    focus_columns: list[str] | None = None


class DocParams(Params):
    question: str = Field(description="the question to answer from documents")
    document_ids: list[int] | None = None


class MLParams(Params):
    action: Literal["predict", "explain", "train"] = "predict"
    model_id: int | None = Field(None, description="model id; omit to pick the best ready model")
    dataset_id: int | None = None
    rows: list[dict[str, Any]] | None = None
    sample_rows: int = Field(5, ge=1, le=50, description="if no rows are given, predict on this many dataset rows")
    task: Literal["classification", "regression", "clustering"] | None = None
    target: str | None = None
    algorithms: list[str] | None = None


class ReportParams(Params):
    title: str = "Agent findings"


NARRATE = ("Rewrite these computed findings as 2-4 clear sentences for a business reader. Use ONLY the facts. "
           "Every number must appear in the facts. Do not add causes or recommendations that the facts do not support.")


def narrate(facts: dict[str, Any], fallback: str, warnings: list[str]) -> tuple[str, str]:
    llm = get_llm()
    if not llm.enabled:
        return fallback, "rules"
    try:
        text = llm.text(NARRATE, str(facts)[:6000])
    except LLMUnavailable as exc:
        warnings.append(f"LLM unavailable; deterministic text used ({str(exc)[:100]})")
        return fallback, "rules"
    bad = unverified_numbers(text, facts)
    if bad:
        warnings.append(f"LLM narrative contained unverified numbers {bad[:5]}; deterministic text used instead")
        return fallback, "rules"
    return text, llm.label


def data_analyst(ctx: ToolContext, p: DataParams) -> AgentResult:
    ds_id = p.dataset_id
    if ds_id is None:
        ds = invoke(ctx, "list_datasets", {})["datasets"]
        if not ds:
            raise ValidationFailed("no datasets uploaded yet")
        ds_id = ds[0]["id"]
    warnings: list[str] = []
    try:
        res = invoke(ctx, "analyse_dataset", {"dataset_id": ds_id, "focus_columns": p.focus_columns})
    except ValidationFailed as exc:
        if getattr(exc, "code", "") != "unknown_column" or not p.focus_columns:
            raise
        # A planner (especially a small LLM) may guess column names; analyse the whole dataset instead.
        warnings.append(f"ignored focus columns that are not in the dataset: {p.focus_columns}")
        res = invoke(ctx, "analyse_dataset", {"dataset_id": ds_id, "focus_columns": None})
    ov, ins = res["overview"], res["insights"]
    lines = [f"{res['dataset']['name']} v{res['dataset']['version']}: {ov['rows']:,} rows, {ov['columns']} columns, "
             f"{ov['missing_cells_pct']}% missing cells, {ov['duplicate_rows']:,} duplicate rows."]
    crit = [i for i in ins if i["severity"] in ("critical", "warning")]
    if crit:
        lines.append("Data-quality issues: " + " ".join(i["message"] for i in crit[:4]))
    corr = res["strongest_correlations"][:3]
    if corr:
        lines.append("Strongest correlations: " + "; ".join(f"{c['a']} ~ {c['b']} (r = {c['r']:.3f})" for c in corr) + ".")
    facts = {"overview": ov, "issues": [i["message"] for i in crit[:6]], "correlations": corr}
    text, by = narrate(facts, " ".join(lines), warnings)
    return AgentResult(agent="data_analyst", title=f"Analysis of {res['dataset']['name']}", summary=text,
                       facts={"dataset": res["dataset"], "overview": ov, "insights": ins[:15], "correlations": corr},
                       table={"columns": ["Finding", "Severity"], "rows": [[i["message"], i["severity"]] for i in ins[:15]]},
                       sources=[{"type": "dataset", **res["dataset"]}], warnings=warnings, narrated_by=by)


def document_research(ctx: ToolContext, p: DocParams) -> AgentResult:
    res = invoke(ctx, "answer_from_documents", {"question": p.question, "document_ids": p.document_ids})
    cites = res.get("citations", [])
    warnings = list(res.get("warnings", []))
    if res["status"] != "answered":
        warnings.append(res.get("reason", "no supporting evidence"))
    return AgentResult(agent="document_research", title=p.question[:120], summary=res["answer"],
                       facts={"status": res["status"], "mode": res.get("mode"), "verification": res.get("verification"),
                              "citations": cites},
                       table={"columns": ["#", "Document", "Page", "Quote"],
                              "rows": [[c["block"], c["filename"], c["page_number"] or "-", c["quote"][:140]] for c in cites]}
                       if cites else None,
                       sources=[{"type": "document", "id": c["document_id"], "filename": c["filename"],
                                 "page": c["page_number"], "chunk_id": c["chunk_id"]} for c in cites],
                       warnings=warnings, narrated_by=res.get("provider") or "rules")


def _pick_model(ctx: ToolContext, p: MLParams) -> dict[str, Any]:
    models = invoke(ctx, "list_models", {"task_type": p.task} if p.task else {})["models"]
    if p.model_id is not None:
        match = [x for x in models if x["id"] == p.model_id]
        if not match:
            raise ValidationFailed(f"model {p.model_id} is not a ready model you own")
        return match[0]
    if p.dataset_id is not None:
        models = [x for x in models if x["dataset_id"] == p.dataset_id] or models
    if not models:
        raise ValidationFailed("no trained models are available; train one in ML Studio first")
    return max(models, key=lambda x: (x["metrics"] or {}).get("value") or -1e9)


def ml_prediction(ctx: ToolContext, p: MLParams) -> AgentResult:
    if p.action == "train":
        if not (p.dataset_id and p.task):
            raise ValidationFailed("training needs dataset_id and task")
        res = invoke(ctx, "train_model", {"dataset_id": p.dataset_id, "task": p.task, "target": p.target,
                                          "algorithms": p.algorithms or (["kmeans"] if p.task == "clustering" else
                                                                         ["logistic_regression" if p.task == "classification"
                                                                          else "linear_regression", "random_forest"])})
        return AgentResult(agent="ml_prediction", title="Training started",
                           summary=f"Training started for models {res['model_ids']}. Results appear in ML Studio.",
                           facts=res)
    model = _pick_model(ctx, p)
    explain = invoke(ctx, "explain_model", {"model_id": model["id"]})
    if p.action == "explain":
        m_ = explain["metrics"]
        summary = (f"{model['name']} v{model['version']} ({model['algorithm']}) test metrics: " +
                   ", ".join(f"{k}={v:.4f}" for k, v in m_.items() if isinstance(v, float)) + ".")
        return AgentResult(agent="ml_prediction", title=f"Model {model['name']}", summary=summary, facts=explain,
                           warnings=explain["limitations"], sources=[{"type": "model", "id": model["id"]}])
    rows = p.rows
    if not rows:
        from app.services import datasets as dsvc

        ds = dsvc.get(ctx.db, ctx.principal, model["dataset_id"])
        df = dsvc.dataframe(ds)
        from app.services import ml as mlsvc

        schema = mlsvc.get(ctx.db, ctx.principal, model["id"]).feature_schema
        feats = schema["order"]
        sample = df[feats].head(p.sample_rows)
        rows = sample.astype(object).where(sample.notna(), None).to_dict(orient="records")
    res = invoke(ctx, "predict_with_model", {"model_id": model["id"], "rows": rows})
    preds = res["results"]
    key = "cluster" if model["task_type"] == "clustering" else "prediction"
    counts: dict[str, int] = {}
    for r in preds:
        counts[str(r[key])] = counts.get(str(r[key]), 0) + 1
    headline = model["metrics"] or {}
    summary = (f"Used {model['name']} v{model['version']} ({model['algorithm']}, test "
               f"{headline.get('headline_metric')}={headline.get('value')}). Predictions for {len(preds)} row(s): " +
               ", ".join(f"{k}: {v}" for k, v in counts.items()) + ".")
    table_rows = []
    for i, r in enumerate(preds[:20]):
        prob = max(r["probabilities"].values()) if r.get("probabilities") else None
        table_rows.append([i, r[key], round(prob, 4) if prob is not None else "-"])
    return AgentResult(agent="ml_prediction", title=f"Predictions with {model['name']}", summary=summary,
                       facts={"model": model, "predictions": preds[:50], "distribution": counts},
                       table={"columns": ["Row", "Prediction", "Confidence"], "rows": table_rows},
                       sources=[{"type": "model", "id": model["id"], "version": model["version"]}],
                       warnings=(res.get("warnings") or [])[:5] + explain["limitations"][:1])


def report_agent(ctx: ToolContext, p: ReportParams, prior: list[AgentResult], request: str) -> AgentResult:
    from app.services import reports as rsvc

    if not prior:
        raise ValidationFailed("nothing to report: no verified results in this run")
    doc = rsvc.agent_report(p.title, request, [r.model_dump() for r in prior], ctx.run_id)
    rep = rsvc.save(ctx.db, ctx.principal, doc, run_id=ctx.run_id)
    from app.core.context import current_request_id
    from app.core.redaction import truncate_json
    from app.db import models as m

    ctx.db.add(m.ToolInvocation(run_id=ctx.run_id, step_id=ctx.step_id, actor_user_id=ctx.principal.user_id,
                                api_key_id=ctx.principal.api_key_id, request_id=current_request_id(), source=ctx.source,
                                tool_name="generate_report", arguments=truncate_json({"kind": "agent", "title": p.title}),
                                result={"report_id": rep.id}, success=True, error=None, duration_ms=0))
    ctx.db.commit()
    return AgentResult(agent="report", title=rep.title, summary=f"Report #{rep.id} generated from {len(prior)} result(s).",
                       facts={"report_id": rep.id,
                              "download": {"markdown": f"/api/v1/reports/{rep.id}/download?format=md",
                                           "pdf": f"/api/v1/reports/{rep.id}/download?format=pdf"}},
                       sources=[{"type": "report", "id": rep.id}])


AGENTS: dict[str, dict[str, Any]] = {
    "data_analyst": {"label": "Data Analyst", "params": DataParams, "tools": ["list_datasets", "analyse_dataset"],
                     "description": "Analyse a dataset: quality issues, anomalies, distributions and correlations."},
    "document_research": {"label": "Document Research", "params": DocParams, "tools": ["answer_from_documents"],
                          "description": "Answer a question from the user's documents with verified citations."},
    "ml_prediction": {"label": "ML Prediction", "params": MLParams,
                      "tools": ["list_models", "explain_model", "predict_with_model", "train_model"],
                      "description": "Pick a trained model, run predictions or explain it. Training needs approval."},
    "report": {"label": "Report Generation", "params": ReportParams, "tools": ["generate_report"],
               "description": "Combine the verified results of earlier steps into a downloadable report. Use last."},
}
