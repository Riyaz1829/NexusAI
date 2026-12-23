"""The single tool registry used by agents, the MCP server and the A2A bridge.

Each tool has a Pydantic input model (validation + JSON schema), an output model
(JSON schema for MCP), a required scope and a `consequential` flag. Tools call the
service layer only. No tool executes code, SQL, shell commands or arbitrary file access.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy.orm import Session

from app.core.context import current_request_id
from app.core.errors import AppError, Forbidden, ValidationFailed
from app.core.principal import Principal
from app.core.redaction import truncate_json
from app.data.cleaning import CleaningOp
from app.data.jsonsafe import js
from app.db import models as m
from app.db.ownership import NotFound
from app.rag import answer as rag
from app.services import datasets as dsvc
from app.services import ml as mlsvc
from app.services import reports as rsvc


class ApprovalRequired(Exception):
    def __init__(self, tool: str, args: dict[str, Any]) -> None:
        super().__init__(f"{tool} requires human approval")
        self.tool, self.tool_args = tool, args


@dataclass
class ToolContext:
    db: Session
    principal: Principal
    source: str  # agent | mcp | a2a | api
    run_id: int | None = None
    step_id: int | None = None
    approved: bool = False


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


# ---- input models -------------------------------------------------------------
class NoArgs(Strict):
    pass


class DatasetRef(Strict):
    dataset_id: int = Field(description="id of a dataset owned by the caller")


class AnalyseArgs(DatasetRef):
    focus_columns: list[str] | None = Field(None, max_length=20, description="optional columns to report in detail")


class SearchArgs(Strict):
    query: str = Field(min_length=3, max_length=500)
    document_ids: list[int] | None = Field(None, max_length=50)
    top_k: int = Field(5, ge=1, le=10)


class AskArgs(Strict):
    question: str = Field(min_length=3, max_length=500)
    document_ids: list[int] | None = Field(None, max_length=50)


class ListModelsArgs(Strict):
    task_type: Literal["classification", "regression", "clustering"] | None = None


class PredictArgs(Strict):
    model_id: int
    rows: list[dict[str, Any]] = Field(min_length=1, max_length=100, description="feature name -> value")


class ModelRef(Strict):
    model_id: int


class ReportArgs(Strict):
    kind: Literal["dataset", "model", "rag"]
    dataset_id: int | None = None
    model_id: int | None = None
    question: str | None = Field(None, max_length=500)


class CleanArgs(Strict):
    dataset_id: int
    operation: CleaningOp


class TrainArgs(Strict):
    dataset_id: int
    task: Literal["classification", "regression", "clustering"]
    target: str | None = None
    algorithms: list[str] = Field(min_length=1, max_length=4)
    name: str | None = None


# ---- output models (published as MCP output schemas) ----------------------------
class Out(BaseModel):
    model_config = ConfigDict(extra="allow")


class DatasetListOut(Out):
    datasets: list[dict[str, Any]]


class DatasetSummaryOut(Out):
    dataset: dict[str, Any]
    overview: dict[str, Any]
    columns: list[dict[str, Any]]
    summary: str | None = None
    summary_meta: dict[str, Any] | None = None


class AnalysisOut(Out):
    dataset: dict[str, Any]
    overview: dict[str, Any]
    insights: list[dict[str, Any]]
    strongest_correlations: list[dict[str, Any]]
    focus: list[dict[str, Any]]


class SearchOut(Out):
    evidence: list[dict[str, Any]]
    threshold: dict[str, Any]
    within_threshold: int


class AnswerOutModel(Out):
    status: str
    answer: str
    citations: list[dict[str, Any]]


class ModelListOut(Out):
    models: list[dict[str, Any]]


class PredictionOut(Out):
    model_id: int
    results: list[dict[str, Any]]
    warnings: list[str]


class ExplainOut(Out):
    model: dict[str, Any]
    metrics: dict[str, Any]
    feature_importance: list[dict[str, Any]]
    limitations: list[str]


class ReportOut(Out):
    report_id: int
    title: str
    summary: str
    download: dict[str, str]


class CleanOut(Out):
    new_dataset_id: int
    version: int
    rows_before: int
    rows_after: int


class TrainOut(Out):
    model_ids: list[int]
    status: str


# ---- handlers -----------------------------------------------------------------
def _ds_ref(ds: m.Dataset) -> dict[str, Any]:
    return {"id": ds.id, "name": ds.name, "version": ds.version, "rows": ds.row_count, "columns": ds.column_count}


def h_list_datasets(ctx: ToolContext, a: NoArgs) -> dict[str, Any]:
    return {"datasets": [_ds_ref(d) for d in dsvc.list_for(ctx.db, ctx.principal, latest_only=True)]}


def h_summary(ctx: ToolContext, a: DatasetRef) -> dict[str, Any]:
    ds = dsvc.get(ctx.db, ctx.principal, a.dataset_id)
    prof = dsvc.latest_profile(ctx.db, ds)
    return {"dataset": _ds_ref(ds), "overview": prof.stats,
            "columns": [{k: c[k] for k in ("name", "kind", "missing_pct", "unique")} for c in prof.columns],
            "summary": prof.llm_summary, "summary_meta": prof.llm_summary_meta}


def h_analyse(ctx: ToolContext, a: AnalyseArgs) -> dict[str, Any]:
    ds = dsvc.get(ctx.db, ctx.principal, a.dataset_id)
    prof = dsvc.latest_profile(ctx.db, ds)
    names, mat = prof.correlations.get("columns", []), prof.correlations.get("matrix", [])
    pairs = [{"a": names[i], "b": names[j], "r": mat[i][j]} for i in range(len(names)) for j in range(i + 1, len(names))
             if mat[i][j] is not None]
    pairs.sort(key=lambda x: -abs(x["r"]))
    cols = {c["name"]: c for c in prof.columns}
    if a.focus_columns:
        bad = [c for c in a.focus_columns if c not in cols]
        if bad:
            raise ValidationFailed(f"unknown columns: {bad}", code="unknown_column")
    focus = [cols[c] for c in (a.focus_columns or [])]
    return {"dataset": _ds_ref(ds), "overview": prof.stats, "insights": prof.insights,
            "strongest_correlations": pairs[:8], "focus": focus}


def h_search(ctx: ToolContext, a: SearchArgs) -> dict[str, Any]:
    from app.rag.calibration import active_threshold

    r = rag.retrieve(ctx.db, ctx.principal, a.query, k=a.top_k, document_ids=a.document_ids)
    th = active_threshold()
    return {"evidence": [e.public() for e in r.evidence], "threshold": th,
            "within_threshold": sum(1 for e in r.evidence if e.distance <= th["value"]), "dropped_hits": r.dropped}


def h_answer(ctx: ToolContext, a: AskArgs) -> dict[str, Any]:
    return rag.answer(ctx.db, ctx.principal, a.question, document_ids=a.document_ids)


def _model_ref(mo: m.MLModel) -> dict[str, Any]:
    return {"id": mo.id, "name": mo.name, "version": mo.version, "task_type": mo.task_type, "algorithm": mo.algorithm,
            "framework": mo.framework, "status": mo.status, "dataset_id": mo.dataset_id, "target": mo.target_column,
            "metrics": mo.metrics_summary}


def h_list_models(ctx: ToolContext, a: ListModelsArgs) -> dict[str, Any]:
    rows = mlsvc.list_for(ctx.db, ctx.principal, status="ready")
    return {"models": [_model_ref(x) for x in rows if not a.task_type or x.task_type == a.task_type]}


def h_predict(ctx: ToolContext, a: PredictArgs) -> dict[str, Any]:
    model = mlsvc.get(ctx.db, ctx.principal, a.model_id)
    return mlsvc.predict(ctx.db, ctx.principal, model, a.rows)


LIMITATIONS = [
    "Predictions reflect patterns in the training data and do not establish causation.",
    "Metrics come from one held-out test split; performance on new data can differ.",
    "Inputs outside the training range or unseen categories are flagged and are less reliable.",
]


def h_explain(ctx: ToolContext, a: ModelRef) -> dict[str, Any]:
    model = mlsvc.get(ctx.db, ctx.principal, a.model_id)
    ev = mlsvc.evaluation(ctx.db, model)
    return {"model": _model_ref(model), "metrics": ev.metrics if ev else {},
            "feature_importance": (ev.details.get("feature_importance") or [])[:10] if ev else [],
            "limitations": LIMITATIONS}


def h_report(ctx: ToolContext, a: ReportArgs) -> dict[str, Any]:
    if a.kind == "dataset":
        if a.dataset_id is None:
            raise ValidationFailed("dataset_id is required")
        doc = rsvc.dataset_report(ctx.db, ctx.principal, a.dataset_id)
    elif a.kind == "model":
        if a.model_id is None:
            raise ValidationFailed("model_id is required")
        doc = rsvc.model_report(ctx.db, ctx.principal, a.model_id)
    else:
        if not a.question:
            raise ValidationFailed("question is required")
        doc = rsvc.rag_report(a.question, rag.answer(ctx.db, ctx.principal, a.question))
    rep = rsvc.save(ctx.db, ctx.principal, doc, run_id=ctx.run_id)
    return {"report_id": rep.id, "title": rep.title, "summary": rep.summary,
            "download": {"markdown": f"/api/v1/reports/{rep.id}/download?format=md",
                         "pdf": f"/api/v1/reports/{rep.id}/download?format=pdf"}}


def h_clean(ctx: ToolContext, a: CleanArgs) -> dict[str, Any]:
    ds = dsvc.get(ctx.db, ctx.principal, a.dataset_id)
    new, rec = dsvc.apply_cleaning(ctx.db, ctx.principal, ds, a.operation)
    return {"new_dataset_id": new.id, "version": new.version, "rows_before": rec.rows_before, "rows_after": rec.rows_after}


def h_train(ctx: ToolContext, a: TrainArgs) -> dict[str, Any]:
    req = mlsvc.TrainRequest(dataset_id=a.dataset_id, task=a.task, target=a.target, algorithms=a.algorithms, name=a.name)
    rows = mlsvc.start_training(ctx.db, ctx.principal, req)
    return {"model_ids": [r.id for r in rows], "status": "training started"}


@dataclass
class Tool:
    name: str
    description: str
    input_model: type[BaseModel]
    output_model: type[BaseModel]
    scope: str
    handler: Callable[[ToolContext, Any], dict[str, Any]]
    consequential: bool = False
    mcp: bool = False

    def schema(self) -> dict[str, Any]:
        return {"name": self.name, "description": self.description, "scope": self.scope,
                "consequential": self.consequential, "input_schema": self.input_model.model_json_schema(),
                "output_schema": self.output_model.model_json_schema()}


TOOLS: dict[str, Tool] = {t.name: t for t in [
    Tool("list_datasets", "List the caller's datasets (latest version of each).", NoArgs, DatasetListOut,
         "datasets:read", h_list_datasets, mcp=True),
    Tool("retrieve_dataset_summary", "Stored profile overview, column list and grounded summary of one dataset.",
         DatasetRef, DatasetSummaryOut, "datasets:read", h_summary, mcp=True),
    Tool("analyse_dataset", "Computed data-quality findings, anomalies and strongest correlations for a dataset.",
         AnalyseArgs, AnalysisOut, "datasets:read", h_analyse, mcp=True),
    Tool("search_documents", "Semantic search over the caller's indexed documents. Returns verified evidence "
         "chunks with document and page.", SearchArgs, SearchOut, "rag:query", h_search, mcp=True),
    Tool("answer_from_documents", "Grounded answer with backend-verified citations, or an honest not-found.",
         AskArgs, AnswerOutModel, "rag:query", h_answer),
    Tool("list_models", "List the caller's trained, ready models with headline metrics.", ListModelsArgs, ModelListOut,
         "ml:read", h_list_models, mcp=True),
    Tool("predict_with_model", "Run a registered model on input rows validated against its feature schema.",
         PredictArgs, PredictionOut, "ml:predict", h_predict, mcp=True),
    Tool("explain_model", "Test metrics, feature importance and limitations of a model.", ModelRef, ExplainOut,
         "ml:read", h_explain),
    Tool("generate_report", "Generate a Markdown + PDF report from stored dataset, model or document results.",
         ReportArgs, ReportOut, "reports:write", h_report, mcp=True),
    Tool("clean_dataset", "Apply a cleaning operation, creating a new dataset version.", CleanArgs, CleanOut,
         "datasets:write", h_clean, consequential=True),
    Tool("train_model", "Train and register new models on a dataset.", TrainArgs, TrainOut, "ml:train", h_train,
         consequential=True),
]}


def invoke(ctx: ToolContext, name: str, args: dict[str, Any]) -> dict[str, Any]:
    tool = TOOLS.get(name)
    start = time.perf_counter()
    success, err, result = False, None, None
    try:
        if tool is None:
            raise ValidationFailed(f"unknown tool '{name}'", code="unknown_tool")
        if not ctx.principal.has(tool.scope):
            raise Forbidden(f"missing scope: {tool.scope}", code="insufficient_scope")
        try:
            parsed = tool.input_model.model_validate(args or {})
        except ValidationError as exc:
            raise ValidationFailed(f"invalid arguments: {exc.errors(include_url=False)[:3]}",
                                   code="invalid_arguments") from None
        if tool.consequential and not ctx.approved:
            raise ApprovalRequired(name, parsed.model_dump())
        result = js(tool.handler(ctx, parsed))
        success = True
        return result
    except ApprovalRequired:
        err = "approval required"
        raise
    except NotFound as exc:
        err = str(exc)
        raise
    except AppError as exc:
        err = exc.message
        raise
    except Exception as exc:
        err = f"{exc.__class__.__name__}: {str(exc)[:300]}"
        raise
    finally:
        try:
            ctx.db.rollback() if not success else None
            ctx.db.add(m.ToolInvocation(run_id=ctx.run_id, step_id=ctx.step_id, actor_user_id=ctx.principal.user_id,
                                        api_key_id=ctx.principal.api_key_id, request_id=current_request_id(),
                                        source=ctx.source, tool_name=name, arguments=truncate_json(args),
                                        result=truncate_json(result) if result is not None else None,
                                        success=success, error=err,
                                        duration_ms=int((time.perf_counter() - start) * 1000)))
            ctx.db.commit()
        except Exception:
            ctx.db.rollback()
