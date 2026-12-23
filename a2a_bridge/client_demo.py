"""A2A client demo: a separate process that talks to NexusAI only through the A2A protocol.

  NEXUS_API_KEY=nxs_... python -m a2a_bridge.client_demo --url http://127.0.0.1:8790 \
      "What is the hotel nightly limit in the travel policy?"

Optional: --context '{"dataset_id": 3}' to target a dataset; --cancel to cancel the task after submission.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
import uuid
from typing import Any

import httpx
from a2a.client import ClientConfig, ClientFactory
from a2a.helpers.proto_helpers import get_artifact_text, new_data_part, new_text_part
from a2a.types import (
    CancelTaskRequest,
    GetTaskRequest,
    Message,
    Role,
    SendMessageConfiguration,
    SendMessageRequest,
    Task,
    TaskState,
)
from google.protobuf.json_format import MessageToDict

TERMINAL = {TaskState.TASK_STATE_COMPLETED, TaskState.TASK_STATE_FAILED, TaskState.TASK_STATE_CANCELED,
            TaskState.TASK_STATE_REJECTED}
INTERRUPTED = {TaskState.TASK_STATE_INPUT_REQUIRED, TaskState.TASK_STATE_AUTH_REQUIRED}


def user_message(text: str, context: dict[str, Any] | None = None, task_id: str | None = None,
                 context_id: str | None = None) -> Message:
    parts = [new_text_part(text)]
    if context:
        parts.append(new_data_part({"nexus_context": context}))
    msg = Message(message_id=str(uuid.uuid4()), role=Role.ROLE_USER, parts=parts)
    if task_id:
        msg.task_id = task_id
    if context_id:
        msg.context_id = context_id
    return msg


class NexusA2AClient:
    def __init__(self, url: str, api_key: str, timeout: float = 120.0):
        self.url, self.http = url, httpx.AsyncClient(headers={"X-API-Key": api_key}, timeout=timeout)
        self.client: Any = None

    async def __aenter__(self) -> NexusA2AClient:
        factory = ClientFactory(ClientConfig(httpx_client=self.http, streaming=False))
        self.client = await factory.create_from_url(self.url)
        return self

    async def __aexit__(self, *exc: Any) -> None:
        await self.client.close()
        await self.http.aclose()

    async def send(self, msg: Message, wait: bool = True) -> Task:
        req = SendMessageRequest(message=msg, configuration=SendMessageConfiguration(return_immediately=not wait))
        task: Task | None = None
        async for resp in self.client.send_message(req):
            if resp.HasField("task"):
                task = resp.task
        assert task is not None, "agent answered without a task"
        return task

    async def get(self, task_id: str) -> Task:
        return await self.client.get_task(GetTaskRequest(id=task_id))

    async def cancel(self, task_id: str) -> Task:
        return await self.client.cancel_task(CancelTaskRequest(id=task_id))

    async def wait(self, task_id: str, timeout: float = 120.0) -> Task:
        end = asyncio.get_running_loop().time() + timeout
        while True:
            t = await self.get(task_id)
            if t.status.state in TERMINAL | INTERRUPTED:
                return t
            if asyncio.get_running_loop().time() > end:
                raise TimeoutError(f"task {task_id} still {TaskState.Name(t.status.state)}")
            await asyncio.sleep(0.5)


def describe(task: Task) -> dict[str, Any]:
    out: dict[str, Any] = {"id": task.id, "context_id": task.context_id, "state": TaskState.Name(task.status.state)}
    if task.status.HasField("message"):
        out["status_message"] = " ".join(p.text for p in task.status.message.parts if p.text)
    out["artifacts"] = []
    for a in task.artifacts:
        data = [MessageToDict(p.data) for p in a.parts if p.HasField("data")]
        out["artifacts"].append({"name": a.name, "text": get_artifact_text(a)[:2000], "data": data or None})
    return out


async def _main() -> int:
    ap = argparse.ArgumentParser(description="NexusAI A2A client demo")
    ap.add_argument("question")
    ap.add_argument("--url", default=os.environ.get("NEXUS_A2A_URL", "http://127.0.0.1:8790"))
    ap.add_argument("--context", default=None, help='JSON, e.g. {"dataset_id": 3}')
    ap.add_argument("--cancel", action="store_true")
    args = ap.parse_args()
    key = os.environ.get("NEXUS_API_KEY")
    if not key:
        print("NEXUS_API_KEY is not set", file=sys.stderr)
        return 2
    async with NexusA2AClient(args.url, key) as c:
        card = c.client._card if hasattr(c.client, "_card") else None
        if card is not None:
            print(f"agent: {card.name} v{card.version}; skills: {[s.id for s in card.skills]}")
        ctx = json.loads(args.context) if args.context else None
        task = await c.send(user_message(args.question, ctx), wait=not args.cancel)
        if args.cancel:
            task = await c.cancel(task.id)
        elif task.status.state not in TERMINAL | INTERRUPTED:
            task = await c.wait(task.id)
        print(json.dumps(describe(task), indent=2, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(_main()))
