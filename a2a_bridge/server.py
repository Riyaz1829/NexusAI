"""NexusAI A2A server: exposes the NexusAI multi-agent supervisor over the formal A2A protocol (a2a-sdk, spec 1.0).

This is a separate process from the backend. It is a protocol adapter, not a second agent runtime:

* Agent Card   GET  /.well-known/agent-card.json        (public, describes skills and the API-key scheme)
* JSON-RPC     POST /a2a/jsonrpc                         (SendMessage, GetTask, CancelTask, ...)
* REST         /a2a/rest/...                             (HTTP+JSON binding of the same operations)

Every A2A task maps to one backend AgentRun created with the *caller's own* NexusAI API key, which the
bridge forwards (X-API-Key, X-Nexus-Source: a2a). The backend therefore enforces the key's scopes, expiry,
revocation, rate limit and resource ownership; the bridge never holds a key of its own.

Lifecycle mapping (AgentRun.status -> TaskState):
  planning/running/cancel_requested -> WORKING
  awaiting_approval                 -> INPUT_REQUIRED   (a human approves in the NexusAI UI; the client
                                                         sends a follow-up message on the same task to resume)
  completed / completed_with_errors -> COMPLETED with artifacts (answer text + structured result data)
  failed                            -> FAILED
  cancelled                         -> CANCELED
Tasks are persisted to the backend (PUT /api/v1/a2a/tasks/{id}) so they appear in NexusAI's audit trail.

Run:  python -m a2a_bridge.server --port 8790 --backend http://127.0.0.1:8000
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import os
import time
import uuid
from typing import Any

import httpx
from a2a.auth.user import User
from a2a.helpers.proto_helpers import new_data_part, new_text_part
from a2a.server.agent_execution import AgentExecutor, RequestContext
from a2a.server.context import ServerCallContext
from a2a.server.events.event_queue_v2 import EventQueue
from a2a.server.request_handlers import DefaultRequestHandlerV2
from a2a.server.routes import (
    create_agent_card_routes,
    create_jsonrpc_routes,
    create_rest_routes,
)
from a2a.server.routes.common import DefaultServerCallContextBuilder
from a2a.server.tasks import InMemoryTaskStore, TaskUpdater
from a2a.types import (
    AgentCapabilities,
    AgentCard,
    AgentInterface,
    AgentProvider,
    AgentSkill,
    APIKeySecurityScheme,
    SecurityRequirement,
    SecurityScheme,
    StringList,
    Task,
    TaskState,
    TaskStatus,
)
from a2a.utils.constants import (
    AGENT_CARD_WELL_KNOWN_PATH,
    PROTOCOL_VERSION_1_0,
    TransportProtocol,
)
from google.protobuf.json_format import MessageToDict
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

log = logging.getLogger("nexus.a2a")
VERSION = "1.0.0"
AGENT_NAME = "nexusai-supervisor"
JSONRPC_PATH = "/a2a/jsonrpc"
REST_PREFIX = "/a2a/rest"
POLL_SECONDS = 0.5
RUN_DEADLINE_SECONDS = float(os.environ.get("NEXUS_A2A_RUN_DEADLINE", "900"))
WORKING = {"planning", "running", "cancel_requested"}
DONE = {"completed", "completed_with_errors"}


# --------------------------------------------------------------------------------------------- backend client
class Backend:
    """Async client for the NexusAI REST API. Every call carries the caller's key."""

    def __init__(self, base_url: str, transport: httpx.AsyncBaseTransport | None = None, timeout: float = 60.0):
        self.http = httpx.AsyncClient(base_url=base_url.rstrip("/"), timeout=timeout, transport=transport,
                                      headers={"X-Nexus-Source": "a2a", "User-Agent": f"nexusai-a2a/{VERSION}"})

    @staticmethod
    def _h(key: str) -> dict[str, str]:
        return {"X-API-Key": key, "X-Request-ID": str(uuid.uuid4())}

    async def permissions(self, key: str) -> dict[str, Any] | None:
        r = await self.http.get("/api/v1/auth/me/permissions", headers=self._h(key))
        return r.json() if r.status_code == 200 else None

    async def create_run(self, key: str, request: str, context: dict[str, Any]) -> dict[str, Any]:
        r = await self.http.post("/api/v1/agents/runs", json={"request": request, "context": context},
                                 headers=self._h(key))
        _raise(r)
        return r.json()

    async def get_run(self, key: str, run_id: int) -> dict[str, Any]:
        r = await self.http.get(f"/api/v1/agents/runs/{run_id}", headers=self._h(key))
        _raise(r)
        return r.json()

    async def cancel_run(self, key: str, run_id: int) -> None:
        r = await self.http.post(f"/api/v1/agents/runs/{run_id}/cancel", headers=self._h(key))
        if r.status_code not in (200, 409):  # 409: already terminal
            _raise(r)

    async def record(self, key: str, task_id: str, **body: Any) -> None:
        """Persist the task in NexusAI; failures are logged, never fatal to the protocol task."""
        try:
            r = await self.http.put(f"/api/v1/a2a/tasks/{task_id}", json={"agent_name": AGENT_NAME, **body},
                                    headers=self._h(key))
            if r.status_code >= 400:
                log.warning("task record failed: %s %s", r.status_code, r.text[:200])
        except httpx.HTTPError as exc:
            log.warning("task record failed: %s", exc)

    async def run_for_task(self, key: str, task_id: str) -> int | None:
        r = await self.http.get("/api/v1/a2a/tasks", headers=self._h(key))
        if r.status_code != 200:
            return None
        return next((t["run_id"] for t in r.json() if t["id"] == task_id), None)


class BackendError(Exception):
    def __init__(self, status: int, detail: str):
        super().__init__(f"NexusAI backend returned {status}: {detail}")
        self.status, self.detail = status, detail


def _raise(r: httpx.Response) -> None:
    if r.status_code >= 400:
        try:
            body = r.json()
            detail = body.get("detail") or body.get("error") or str(body)
        except ValueError:
            detail = r.text[:300]
        raise BackendError(r.status_code, str(detail)[:300])


# --------------------------------------------------------------------------------------------- authentication
class NexusUser(User):
    def __init__(self, owner_id: int, scopes: list[str]):
        self.owner_id, self.scopes = owner_id, scopes

    @property
    def is_authenticated(self) -> bool:
        return True

    @property
    def user_name(self) -> str:  # also the task-store owner scope: tasks are isolated per NexusAI workspace
        return f"nexus-owner:{self.owner_id}"


def _api_key(headers: Any) -> str | None:
    key = headers.get("x-api-key")
    if not key:
        auth = headers.get("authorization", "")
        if auth.lower().startswith("bearer "):
            key = auth[7:].strip()
    return key if key and key.startswith("nxs_") else None


class ApiKeyAuth:
    """ASGI middleware: everything except the public Agent Card needs a valid NexusAI API key with agents:run."""

    def __init__(self, app: ASGIApp, backend: Backend):
        self.app, self.backend = app, backend

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope["path"] in (AGENT_CARD_WELL_KNOWN_PATH, "/health"):
            await self.app(scope, receive, send)
            return
        request = Request(scope)
        key = _api_key(request.headers)
        perms = await self.backend.permissions(key) if key else None
        if perms is None:
            await JSONResponse({"error": "unauthorized", "detail": "a valid NexusAI API key is required (X-API-Key)"},
                               status_code=401, headers={"WWW-Authenticate": 'ApiKey header="X-API-Key"'})(
                scope, receive, send)
            return
        if "agents:run" not in perms["scopes"]:
            await JSONResponse({"error": "forbidden", "detail": "the API key lacks the agents:run scope"},
                               status_code=403)(scope, receive, send)
            return
        scope.setdefault("state", {})["nexus"] = {"key": key, "owner_id": perms["owner_id"], "scopes": perms["scopes"]}
        await self.app(scope, receive, send)


class NexusContextBuilder(DefaultServerCallContextBuilder):
    def build(self, request: Request) -> ServerCallContext:
        ctx = super().build(request)
        nexus = request.scope.get("state", {}).get("nexus")
        if nexus:
            ctx.state["nexus_key"] = nexus["key"]
        headers = ctx.state.get("headers") or {}
        for h in ("x-api-key", "authorization", "cookie"):  # the key lives only in nexus_key; drop raw copies
            headers.pop(h, None)
        return ctx

    def build_user(self, request: Request) -> User:
        nexus = request.scope.get("state", {}).get("nexus")
        return NexusUser(nexus["owner_id"], nexus["scopes"]) if nexus else super().build_user(request)


# --------------------------------------------------------------------------------------------- executor
def _message_dict(context: RequestContext) -> dict[str, Any]:
    return MessageToDict(context.message, preserving_proto_field_name=True) if context.message else {}


def _request_context(context: RequestContext) -> dict[str, Any]:
    """Structured hints from the A2A message: metadata.nexus_context or a data part {"nexus_context": {...}}."""
    out: dict[str, Any] = {}
    meta = context.metadata or {}
    if isinstance(meta.get("nexus_context"), dict):
        out.update(meta["nexus_context"])
    if context.message:
        for part in context.message.parts:
            if part.HasField("data"):
                data = MessageToDict(part.data)
                if isinstance(data, dict) and isinstance(data.get("nexus_context"), dict):
                    out.update(data["nexus_context"])
    allowed = {"dataset_id", "document_ids", "model_id", "task", "target", "report"}
    clean = {k: v for k, v in out.items() if k in allowed}
    for k in ("dataset_id", "model_id"):  # protobuf Value carries numbers as doubles
        if isinstance(clean.get(k), float) and clean[k].is_integer():
            clean[k] = int(clean[k])
    if isinstance(clean.get("document_ids"), list):
        clean["document_ids"] = [int(x) if isinstance(x, float) and x.is_integer() else x for x in clean["document_ids"]]
    return clean  # the backend validates every value again


class NexusSupervisorExecutor(AgentExecutor):
    def __init__(self, backend: Backend):
        self.backend = backend
        self.runs: dict[str, int] = {}  # task_id -> backend run id (also persisted in the backend A2ATask row)

    async def execute(self, context: RequestContext, event_queue: EventQueue) -> None:
        key = context.call_context.state.get("nexus_key")
        task_id, context_id = context.task_id or "", context.context_id or ""
        updater = TaskUpdater(event_queue, task_id, context_id)
        if not key:  # defence in depth; the middleware already rejects unauthenticated calls
            await updater.update_status(TaskState.TASK_STATE_AUTH_REQUIRED,
                                        _agent_msg(updater, "A NexusAI API key is required."))
            return
        if context.current_task is None and context.message is not None:
            # the first event of a new task must be the Task itself
            await event_queue.enqueue_event(Task(id=task_id, context_id=context_id, history=[context.message],
                                                 status=TaskStatus(state=TaskState.TASK_STATE_SUBMITTED)))
        run_id = self.runs.get(task_id) or await self.backend.run_for_task(key, task_id)
        if run_id is None:
            text = context.get_user_input().strip()
            if len(text) < 3:
                await updater.reject(_agent_msg(updater, "Send a business question of at least 3 characters."))
                return
            try:
                run = await self.backend.create_run(key, text, _request_context(context))
            except BackendError as exc:
                await self.backend.record(key, task_id, context_id=context_id, state="rejected",
                                          request_message=_message_dict(context), error=exc.detail)
                await updater.reject(_agent_msg(updater, f"NexusAI refused the request: {exc.detail}"))
                return
            run_id = run["id"]
            self.runs[task_id] = run_id
            steps = ", ".join(s["agent"] for s in (run.get("plan") or {}).get("steps", []))
            await updater.start_work(_agent_msg(updater, f"NexusAI run {run_id} planned ({run.get('planner')}): {steps}"))
            await self.backend.record(key, task_id, context_id=context_id, state="working", run_id=run_id,
                                      request_message=_message_dict(context))
        else:
            await updater.start_work(_agent_msg(updater, f"Resuming NexusAI run {run_id}."))
        await self._follow(key, run_id, task_id, context_id, updater)

    async def _follow(self, key: str, run_id: int, task_id: str, context_id: str, updater: TaskUpdater) -> None:
        deadline = time.monotonic() + RUN_DEADLINE_SECONDS
        reported = 0
        while True:
            run = await self.backend.get_run(key, run_id)
            steps = run.get("steps", [])
            for s in steps[reported:]:
                if s["status"] in ("completed", "failed", "rejected"):
                    await updater.update_status(TaskState.TASK_STATE_WORKING, _agent_msg(
                        updater, f"step {s['position']} {s['agent']}: {s['status']}"))
                    reported += 1
                else:
                    break
            status = run["status"]
            if status in DONE:
                artifacts = _artifacts(run)
                for a in artifacts:
                    await updater.add_artifact(a["parts"], name=a["name"], metadata={"run_id": run_id})
                await self.backend.record(key, task_id, context_id=context_id, state="completed", run_id=run_id,
                                          artifacts=[{"name": a["name"], "summary": a["summary"]} for a in artifacts])
                await updater.complete()
                return
            if status == "failed":
                await self.backend.record(key, task_id, context_id=context_id, state="failed", run_id=run_id,
                                          error=run.get("error"))
                await updater.failed(_agent_msg(updater, f"NexusAI run {run_id} failed: {run.get('error')}"))
                return
            if status == "cancelled":
                await self.backend.record(key, task_id, context_id=context_id, state="canceled", run_id=run_id)
                await updater.cancel(_agent_msg(updater, f"NexusAI run {run_id} was cancelled."))
                return
            if status == "awaiting_approval":
                pending = [a for a in run.get("approvals", []) if a["status"] == "pending"]
                desc = "; ".join(f"approval #{a['id']}: {a['action']}" for a in pending) or "an action"
                await self.backend.record(key, task_id, context_id=context_id, state="input-required", run_id=run_id)
                await updater.requires_input(_agent_msg(
                    updater, f"Run {run_id} is waiting for human approval of {desc}. A NexusAI user must approve or "
                             "reject it in the NexusAI UI (approvals cannot be granted over A2A); then send any "
                             "message on this task to resume."))
                return
            if time.monotonic() > deadline:
                await self.backend.cancel_run(key, run_id)
                await self.backend.record(key, task_id, context_id=context_id, state="failed", run_id=run_id,
                                          error="bridge deadline exceeded")
                await updater.failed(_agent_msg(updater, "Run exceeded the bridge deadline and was cancelled."))
                return
            await asyncio.sleep(POLL_SECONDS)

    async def cancel(self, context: RequestContext, event_queue: EventQueue) -> None:
        key = context.call_context.state.get("nexus_key")
        task_id, context_id = context.task_id or "", context.context_id or ""
        updater = TaskUpdater(event_queue, task_id, context_id)
        run_id = self.runs.get(task_id) or (await self.backend.run_for_task(key, task_id) if key else None)
        if key and run_id is not None:
            await self.backend.cancel_run(key, run_id)
            await self.backend.record(key, task_id, context_id=context_id, state="canceled", run_id=run_id)
        await updater.cancel(_agent_msg(updater, "Cancelled at the client's request."))


def _agent_msg(updater: TaskUpdater, text: str) -> Any:
    return updater.new_agent_message([new_text_part(text)])


def _artifacts(run: dict[str, Any]) -> list[dict[str, Any]]:
    final = run.get("final_output") or {}
    answer = final.get("answer") or ""
    results = final.get("results", [])
    citations = [c for r in results for c in (r.get("sources") or [])]
    data = {"run_id": run["id"], "status": run["status"], "synthesized_by": final.get("synthesized_by"),
            "failed_steps": final.get("failed_steps", []), "warnings": final.get("warnings", []),
            "citations": citations,
            "results": [{"agent": r.get("agent"), "title": r.get("title"), "summary": r.get("summary"),
                         "facts": r.get("facts"), "warnings": r.get("warnings", [])}
                        for r in results],
            "report": final.get("report")}
    return [
        {"name": "answer", "summary": answer[:200], "parts": [new_text_part(answer, media_type="text/markdown")]},
        {"name": "result", "summary": f"{len(results)} step results, {len(citations)} citations",
         "parts": [new_data_part(_jsonable(data))]},
    ]


def _jsonable(v: Any) -> Any:
    """Protobuf Struct accepts only JSON types; ints become floats there, which is acceptable for transport."""
    if isinstance(v, dict):
        return {str(k): _jsonable(x) for k, x in v.items()}
    if isinstance(v, list | tuple):
        return [_jsonable(x) for x in v]
    if v is None or isinstance(v, str | bool | int | float):
        return v
    return str(v)


# --------------------------------------------------------------------------------------------- card + app
def agent_card(public_url: str) -> AgentCard:
    base = public_url.rstrip("/")
    return AgentCard(
        name="NexusAI Supervisor",
        description="Business-intelligence agent team: dataset analysis, document research with verified "
                    "citations, ML prediction and report generation, run by the NexusAI supervisor over "
                    "the caller's own NexusAI workspace.",
        version=VERSION,
        provider=AgentProvider(organization="NexusAI (self-hosted)", url=base),
        supported_interfaces=[
            AgentInterface(url=base + JSONRPC_PATH, protocol_binding=TransportProtocol.JSONRPC.value,
                           protocol_version=PROTOCOL_VERSION_1_0),
            AgentInterface(url=base + REST_PREFIX, protocol_binding=TransportProtocol.HTTP_JSON.value,
                           protocol_version=PROTOCOL_VERSION_1_0),
        ],
        capabilities=AgentCapabilities(streaming=True, push_notifications=False),
        security_schemes={"nexusApiKey": SecurityScheme(api_key_security_scheme=APIKeySecurityScheme(
            name="X-API-Key", location="header",
            description="A NexusAI API key with the agents:run scope (Profile > API keys)."))},
        security_requirements=[SecurityRequirement(schemes={"nexusApiKey": StringList(list=[])})],
        default_input_modes=["text/plain", "application/json"],
        default_output_modes=["text/markdown", "application/json"],
        skills=[
            AgentSkill(id="business-analysis", name="Business data analysis",
                       description="Profiles and analyses a dataset in the caller's workspace; numbers come from "
                                   "computed statistics, not the language model. Pass nexus_context.dataset_id.",
                       tags=["data", "statistics", "analysis"],
                       examples=["Analyse dataset 3 and summarise revenue drivers"]),
            AgentSkill(id="document-research", name="Document research",
                       description="Answers questions from the caller's indexed documents with backend-verified "
                                   "document and page citations, or says the answer was not found.",
                       tags=["rag", "documents", "citations"],
                       examples=["What is the hotel nightly limit in the travel policy?"]),
            AgentSkill(id="ml-prediction", name="ML prediction",
                       description="Explains or runs predictions with a registered model. Training requires a "
                                   "human approval in NexusAI and pauses the task as input-required.",
                       tags=["ml", "prediction"], examples=["Predict with model 2 for these rows"]),
            AgentSkill(id="report", name="Report generation",
                       description="Generates a Markdown/PDF report from the run's results.",
                       tags=["report"], examples=["Analyse dataset 3 and produce a report"]),
        ],
    )


def build_app(backend_url: str, public_url: str, transport: httpx.AsyncBaseTransport | None = None) -> Starlette:
    backend = Backend(backend_url, transport=transport)
    card = agent_card(public_url)
    handler = DefaultRequestHandlerV2(agent_executor=NexusSupervisorExecutor(backend),
                                      task_store=InMemoryTaskStore(), agent_card=card)
    ctx = NexusContextBuilder()
    routes = [*create_agent_card_routes(card),
              *create_jsonrpc_routes(handler, JSONRPC_PATH, context_builder=ctx),
              *create_rest_routes(handler, context_builder=ctx, path_prefix=REST_PREFIX)]

    async def health(_: Request) -> JSONResponse:
        return JSONResponse({"status": "ok", "agent": card.name, "version": VERSION})

    from starlette.routing import Route
    app = Starlette(routes=[*routes, Route("/health", health)])
    app.add_middleware(ApiKeyAuth, backend=backend)
    return app


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    ap = argparse.ArgumentParser(description="NexusAI A2A server")
    ap.add_argument("--host", default=os.environ.get("NEXUS_A2A_HOST", "127.0.0.1"))
    ap.add_argument("--port", type=int, default=int(os.environ.get("NEXUS_A2A_PORT", "8790")))
    ap.add_argument("--backend", default=os.environ.get("NEXUS_BACKEND_URL", "http://127.0.0.1:8000"))
    ap.add_argument("--public-url", default=os.environ.get("NEXUS_A2A_PUBLIC_URL"))
    args = ap.parse_args()
    import uvicorn
    public = args.public_url or f"http://{args.host}:{args.port}"
    uvicorn.run(build_app(args.backend, public), host=args.host, port=args.port, log_level="info")


if __name__ == "__main__":
    main()
