"""Supervisor agent: plan -> execute specialists with limits -> approvals -> final answer.

This is NexusAI's *internal* orchestration (in-process Python calls). It is not the A2A
protocol; the formal A2A server lives in a2a_bridge/ and delegates to this supervisor.
"""

from __future__ import annotations

import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeout
from datetime import UTC, datetime
from typing import Any, Literal

from pydantic import BaseModel, Field, ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agents import specialists as sp
from app.agents.tools import ApprovalRequired, ToolContext
from app.core.config import get_settings
from app.core.context import request_id_var
from app.core.errors import AppError, Conflict
from app.core.logging import get_logger
from app.core.principal import Principal
from app.data.jsonsafe import js
from app.db import models as m
from app.db.ownership import NotFound, get_owned
from app.db.session import SessionLocal
from app.llm.gateway import LLMUnavailable, get_llm
from app.llm.grounding import unverified_numbers
from app.services import datasets as dsvc
from app.services import documents as docsvc
from app.services import ml as mlsvc

log = get_logger("nexus.supervisor")
AgentName = Literal["data_analyst", "document_research", "ml_prediction", "report"]


class PlanStep(BaseModel):
    agent: AgentName
    goal: str = Field(max_length=300)
    params: dict[str, Any] = Field(default_factory=dict)


class Plan(BaseModel):
    steps: list[PlanStep] = Field(min_length=1, max_length=8)
    rationale: str = ""
    planner: str = "rules"


# ---- planning -------------------------------------------------------------------
def _workspace(db: Session, p: Principal) -> dict[str, Any]:
    return {
        "datasets": [{"id": d.id, "name": d.name, "version": d.version} for d in dsvc.list_for(db, p, latest_only=True)[:15]],
        "documents": [{"id": d.id, "name": d.filename} for d in docsvc.list_for(db, p) if d.status == "indexed"][:20],
        "models": [{"id": x.id, "name": x.name, "task": x.task_type, "dataset_id": x.dataset_id}
                   for x in mlsvc.list_for(db, p, status="ready")[:15]],
    }


KW = {
    "data_analyst": r"\b(dataset|data quality|column|missing|duplicate|anomal|outlier|correlat|statistic|distribution|trend|analy[sz])",
    "document_research": r"\b(polic|document|contract|manual|guideline|handbook|according|says?|state[sd]?|rule|allowed|terms|warranty|annual report|pdf)",
    "ml_prediction": r"\b(predict|forecast|likel|probab|score|which customers|model|classif|segment|cluster|train)",
    "report": r"\b(report|write[- ]?up|export|pdf|brief|memo)\b",
}


def _ids(text: str, word: str) -> int | None:
    mt = re.search(rf"{word}\s*(?:#|id\s*)?(\d+)", text, re.I)
    return int(mt.group(1)) if mt else None


def _clauses(request: str) -> list[str]:
    parts = re.split(r"[;,]|\band then\b|\bthen\b|\band\b(?=\s+(?:check|find|tell|what|write|predict|analy[sz]e|train|explain))",
                     request, flags=re.I)
    return [p.strip(" .") for p in parts if p and len(p.strip()) > 3]


def _doc_question(request: str) -> str:
    """The clause that asks about documents, so retrieval is not diluted by other sub-tasks."""
    hits = [c for c in _clauses(request) if re.search(KW["document_research"], c.lower())]
    return " ".join(hits) if hits else request


def rule_plan(request: str, ws: dict[str, Any], context: dict[str, Any], *, fallback: bool = True) -> Plan:
    t = request.lower()
    steps: list[PlanStep] = []
    ds_id = context.get("dataset_id") or _ids(t, "dataset")
    model_id = context.get("model_id") or _ids(t, "model")
    if re.search(KW["data_analyst"], t) or ds_id:
        steps.append(PlanStep(agent="data_analyst", goal="Analyse the dataset", params={"dataset_id": ds_id}))
    if re.search(KW["document_research"], t) and ws["documents"]:
        steps.append(PlanStep(agent="document_research", goal="Find documentary evidence",
                              params={"question": _doc_question(request), "document_ids": context.get("document_ids")}))
    if re.search(KW["ml_prediction"], t):
        action = "train" if re.search(r"\btrain", t) else ("explain" if re.search(r"explain|how (good|accurate)|metric", t)
                                                          else "predict")
        steps.append(PlanStep(agent="ml_prediction", goal=f"{action.title()} with a model",
                              params={"action": action, "model_id": model_id, "dataset_id": ds_id,
                                      **({"task": context.get("task"), "target": context.get("target")}
                                         if action == "train" else {})}))
    if not steps and fallback:
        steps.append(PlanStep(agent="document_research", goal="Answer from documents", params={"question": request})
                     if ws["documents"] else PlanStep(agent="data_analyst", goal="Analyse the latest dataset", params={}))
    if re.search(KW["report"], t) or context.get("report"):
        steps.append(PlanStep(agent="report", goal="Compile a report", params={"title": request[:120]}))
    return Plan(steps=steps[:get_settings().agent_max_steps], rationale="keyword rules", planner="rules")


PLANNER_SYSTEM = (
    "You are the NexusAI supervisor. Decide which specialist agents to call, in order, to answer the request. "
    "Call each needed agent tool once. Use only ids that appear in the workspace listing. Omit ids you do not know. "
    "Call 'report' last and only if the user asks for a report. Never invent data."
)


def llm_plan(request: str, ws: dict[str, Any], context: dict[str, Any]) -> Plan:
    from langchain_core.tools import StructuredTool

    tools = [StructuredTool.from_function(func=lambda **kw: kw, name=name, description=spec["description"],
                                          args_schema=spec["params"]) for name, spec in sp.AGENTS.items()]
    llm = get_llm()
    calls = llm.tool_calls(PLANNER_SYSTEM, f"Workspace: {ws}\nUI context: {context}\nRequest: {request}", tools)
    steps = []
    for c in calls[: get_settings().agent_max_steps]:
        if c["name"] not in sp.AGENTS:
            continue
        try:
            params = sp.AGENTS[c["name"]]["params"].model_validate(c["args"]).model_dump(exclude_none=True)
        except ValidationError:
            continue
        steps.append(PlanStep(agent=c["name"], goal=sp.AGENTS[c["name"]]["description"][:120], params=params))
    if not steps:
        raise LLMUnavailable("planner returned no valid tool calls")
    # report must be last, at most once
    rep = [s for s in steps if s.agent == "report"][:1]
    steps = [s for s in steps if s.agent != "report"] + rep
    return Plan(steps=steps, rationale="LLM function calling", planner=llm.label)


def reconcile(plan: Plan, named: Plan, notes: list[str]) -> Plan:
    """Check an LLM plan against what the request explicitly names (keyword rules, no fallback step).

    * A plan with only a report step has nothing to report on: rejected, so the keyword planner is used.
    * Specialists the request names but the LLM omitted are added before the report, and the run notes say so.
    """
    if all(st.agent == "report" for st in plan.steps):
        raise LLMUnavailable("planner proposed only a report, with no step to produce results")
    have = {st.agent for st in plan.steps}
    missing = [st for st in named.steps if st.agent != "report" and st.agent not in have]
    report = [st for st in plan.steps if st.agent == "report"] or [st for st in named.steps if st.agent == "report"]
    if missing:
        notes.append("added step(s) the request names but the LLM planner omitted: "
                     + ", ".join(st.agent for st in missing))
    if missing or (report and "report" not in have):
        body = [st for st in plan.steps if st.agent != "report"] + missing
        plan = plan.model_copy(update={"steps": (body + report[:1])[: get_settings().agent_max_steps]})
    return plan


def make_plan(db: Session, p: Principal, request: str, context: dict[str, Any]) -> tuple[Plan, list[str]]:
    ws = _workspace(db, p)
    notes: list[str] = []
    if get_llm().enabled:
        try:
            return reconcile(llm_plan(request, ws, context), rule_plan(request, ws, context, fallback=False), notes), notes
        except LLMUnavailable as exc:
            notes.append(f"LLM planner unavailable or invalid ({str(exc)[:120]}); keyword planner used")
    return rule_plan(request, ws, context), notes


# ---- runs ---------------------------------------------------------------------------
TERMINAL = {"completed", "failed", "cancelled", "completed_with_errors"}


def create_run(db: Session, p: Principal, request: str, context: dict[str, Any] | None = None,
               session_id: int | None = None, *, run_inline: bool = False) -> m.AgentRun:
    context = context or {}
    run = m.AgentRun(owner_id=p.owner_id, session_id=session_id, api_key_id=p.api_key_id, source=p.source,
                     request_id=request_id_var.get() if request_id_var.get() != "-" else None, request=request,
                     context=js(context), status="planning")
    db.add(run)
    db.commit()
    plan, notes = make_plan(db, p, request, context)
    run.plan = {**plan.model_dump(), "notes": notes, "cursor": 0,
                "step_state": ["pending"] * len(plan.steps), "results": []}
    run.status = "running"
    db.commit()
    _launch(run.id, p, run_inline)
    return run


def _launch(run_id: int, p: Principal, inline: bool) -> None:
    rid = request_id_var.get()
    if inline:
        execute(run_id, p, rid)
    else:
        threading.Thread(target=execute, args=(run_id, p, rid), daemon=True, name=f"agent-run-{run_id}").start()


_pool = ThreadPoolExecutor(max_workers=8, thread_name_prefix="agent-step")


def _run_step(run_id: int, p: Principal, step: PlanStep, prior: list[sp.AgentResult], request: str, approved: bool,
              step_id: int, rid: str) -> sp.AgentResult:
    request_id_var.set(rid)
    with SessionLocal() as db:
        ctx = ToolContext(db=db, principal=p.with_source("agent") if p.source == "ui" else p, source="agent"
                          if p.source == "ui" else p.source, run_id=run_id, step_id=step_id, approved=approved)
        spec = sp.AGENTS[step.agent]
        params = spec["params"].model_validate(step.params)
        if step.agent == "data_analyst":
            return sp.data_analyst(ctx, params)
        if step.agent == "document_research":
            if not getattr(params, "question", None):
                params = sp.DocParams(question=request)
            return sp.document_research(ctx, params)
        if step.agent == "ml_prediction":
            return sp.ml_prediction(ctx, params)
        return sp.report_agent(ctx, params, prior, request)


def execute(run_id: int, p: Principal, rid: str = "-") -> None:
    request_id_var.set(rid)
    s = get_settings()
    with SessionLocal() as db:
        run = db.get(m.AgentRun, run_id)
        if run is None or run.status in TERMINAL:
            return
        plan = Plan.model_validate({k: run.plan[k] for k in ("steps", "rationale", "planner")})
        state = dict(run.plan)
        results = [sp.AgentResult.model_validate(r) for r in state.get("results", [])]
        approved_positions = set(state.get("approved", []))
        rejected_positions = set(state.get("rejected", []))
        for pos in range(state["cursor"], len(plan.steps)):
            db.refresh(run)
            if run.status == "cancel_requested":
                run.status, run.finished_at = "cancelled", datetime.now(UTC)
                db.commit()
                return
            if run.step_count >= s.agent_max_steps:
                state["notes"] = state.get("notes", []) + ["step limit reached"]
                break
            step = plan.steps[pos]
            if pos in rejected_positions:
                state["step_state"][pos] = "rejected"
                state["cursor"] = pos + 1
                continue
            row = m.AgentStep(run_id=run.id, position=pos, agent_name=step.agent, input=js(step.params),
                              status="running", started_at=datetime.now(UTC))
            db.add(row)
            db.commit()
            t0 = time.perf_counter()
            fut = _pool.submit(_run_step, run.id, p, step, list(results), run.request, pos in approved_positions,
                               row.id, rid)
            try:
                res = fut.result(timeout=s.agent_step_timeout_seconds)
                row.status, row.output = "completed", js(res.model_dump())
                results.append(res)
                state["step_state"][pos] = "completed"
            except ApprovalRequired as ar:
                row.status, row.output = "awaiting_approval", {"tool": ar.tool, "args": js(ar.tool_args)}
                db.add(m.ApprovalRequest(run_id=run.id, step_position=pos, action=ar.tool,
                                         details={"tool": ar.tool, "args": js(ar.tool_args), "agent": step.agent,
                                                  "goal": step.goal}))
                state["step_state"][pos] = "awaiting_approval"
                state["cursor"] = pos
                run.plan = js(state)
                run.status = "awaiting_approval"
                row.duration_ms = int((time.perf_counter() - t0) * 1000)
                db.commit()
                return
            except FutureTimeout:
                row.status, row.error = "timed_out", f"step exceeded {s.agent_step_timeout_seconds}s"
                state["step_state"][pos] = "timed_out"
            except (AppError, NotFound, ValidationError) as exc:
                row.status, row.error = "failed", getattr(exc, "message", None) or str(exc)[:500]
                state["step_state"][pos] = "failed"
            except Exception as exc:
                log.exception("agent step crashed")
                row.status, row.error = "failed", f"{exc.__class__.__name__}: {str(exc)[:300]}"
                state["step_state"][pos] = "failed"
            if row.status in ("failed", "timed_out"):
                state.setdefault("step_errors", {})[str(pos)] = row.error
            row.duration_ms = int((time.perf_counter() - t0) * 1000)
            run.step_count += 1
            state["cursor"] = pos + 1
            state["results"] = [r.model_dump() for r in results]
            run.plan = js(state)
            db.commit()
        failed = [i for i, st in enumerate(state["step_state"]) if st in ("failed", "timed_out")]
        run.final_output = js(_final(run.request, results, failed, state))
        run.status = "completed_with_errors" if failed else "completed"
        if not results:
            run.status = "failed"
            run.error = "no step produced a result"
        run.finished_at = datetime.now(UTC)
        run.plan = js(state)
        db.commit()


SYNTH = ("Combine the specialist results into a short answer (max 6 sentences) for the user's request. Use ONLY "
         "the results. Keep every number exactly as written. Report each step's finding in its own words; when a "
         "result has status not_found, say that the documents did not contain the answer. If a step failed, say "
         "which part could not be completed. Do not describe IDs, links or file formats.")


def _final(request: str, results: list[sp.AgentResult], failed: list[int], state: dict[str, Any]) -> dict[str, Any]:
    steps = state.get("steps") or []
    errors = state.get("step_errors") or {}
    failed_notes = [f"Step {i + 1} ({steps[i]['agent'] if i < len(steps) else 'step'}) failed: "
                    f"{errors.get(str(i)) or 'see the run timeline'}" for i in failed]
    deterministic = "\n\n".join([f"{r.title}: {r.summary}" for r in results] + failed_notes) or "No results were produced."
    answer, by, warnings = deterministic, "rules", []
    llm = get_llm()
    if llm.enabled and len(results) > 1:
        facts = [{"agent": r.agent, "summary": r.summary,
                  "facts": {k: v for k, v in r.facts.items() if k not in ("download", "report_id")}} for r in results]
        facts += [{"agent": "failed step", "summary": n} for n in failed_notes]
        try:
            text = llm.text(SYNTH, f"Request: {request}\nResults: {str(facts)[:8000]}")
            bad = unverified_numbers(text, facts)
            if bad:
                warnings.append(f"synthesis had unverified numbers {bad[:5]}; deterministic answer shown")
            else:
                answer, by = text, llm.label
        except LLMUnavailable as exc:
            warnings.append(f"LLM synthesis unavailable ({str(exc)[:100]})")
    report = next((r.facts for r in results if r.agent == "report"), None)
    return {"answer": answer, "synthesized_by": by, "results": [r.model_dump() for r in results],
            "failed_steps": failed, "warnings": warnings, "report": report}


def decide(db: Session, p: Principal, approval_id: int, approve: bool, *, run_inline: bool = False) -> m.ApprovalRequest:
    ap = db.get(m.ApprovalRequest, approval_id)
    if ap is None:
        raise NotFound("ApprovalRequest")
    run = get_owned(db, m.AgentRun, ap.run_id, p)  # inherited ownership; admins get no override here
    if ap.status != "pending":
        raise Conflict(f"approval already {ap.status}")
    ap.status = "approved" if approve else "rejected"
    ap.decided_by, ap.decided_at = p.user_id, datetime.now(UTC)
    state = dict(run.plan)
    key = "approved" if approve else "rejected"
    state[key] = sorted(set(state.get(key, [])) | {ap.step_position})
    run.plan = js(state)
    run.status = "running"
    step = db.execute(select(m.AgentStep).where(m.AgentStep.run_id == run.id,
                                                m.AgentStep.position == ap.step_position,
                                                m.AgentStep.status == "awaiting_approval")).scalars().first()
    if step:
        step.status = "approved" if approve else "rejected"
    db.commit()
    owner = db.get(m.User, run.owner_id)
    assert owner is not None
    exec_p = p if run.source == "ui" else Principal(owner.id, owner.role, run.owner_id, owner.email, p.scopes,
                                                     run.api_key_id, run.source)
    _launch(run.id, exec_p, run_inline)
    return ap


def cancel(db: Session, p: Principal, run_id: int) -> m.AgentRun:
    run = get_owned(db, m.AgentRun, run_id, p)
    if run.status in TERMINAL:
        raise Conflict(f"run already {run.status}")
    if run.status == "awaiting_approval":
        for ap in db.execute(select(m.ApprovalRequest).where(m.ApprovalRequest.run_id == run.id,
                                                             m.ApprovalRequest.status == "pending")).scalars():
            ap.status = "expired"
        run.status, run.finished_at = "cancelled", datetime.now(UTC)
    else:
        run.status = "cancel_requested"
    db.commit()
    return run
