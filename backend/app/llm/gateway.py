"""Provider-agnostic LLM access through LangChain chat models.

Providers:
  ollama    - local model through langchain-ollama (free)
  anthropic - hosted Claude model through langchain-anthropic (needs ANTHROPIC_API_KEY)
  rules     - no LLM. Callers use their deterministic fallback and label the output.

If a configured provider fails at runtime, callers fall back to deterministic logic and
record `llm.fallback_reason`, so an answer is never silently attributed to an LLM.
"""

from __future__ import annotations

import os
import time
from dataclasses import dataclass, field
from typing import Any, TypeVar

from pydantic import BaseModel

from app.core.config import get_settings
from app.core.logging import get_logger

log = get_logger("nexus.llm")
S = TypeVar("S", bound=BaseModel)


class LLMUnavailable(Exception):
    pass


@dataclass
class LLMCall:
    provider: str
    model: str | None
    ok: bool
    duration_ms: int
    error: str | None = None


@dataclass
class LLM:
    provider: str
    model: str | None
    calls: list[LLMCall] = field(default_factory=list)

    @property
    def enabled(self) -> bool:
        return self.provider != "rules"

    @property
    def label(self) -> str:
        return f"{self.provider}:{self.model}" if self.model else self.provider

    def chat_model(self) -> Any:
        s = get_settings()
        if self.provider == "ollama":
            from langchain_ollama import ChatOllama

            return ChatOllama(model=s.ollama_model, base_url=s.ollama_base_url, temperature=0,
                              num_ctx=8192, client_kwargs={"timeout": s.llm_timeout_seconds})
        if self.provider == "anthropic":
            if not os.environ.get("ANTHROPIC_API_KEY"):
                raise LLMUnavailable("ANTHROPIC_API_KEY is not set")
            from langchain_anthropic import ChatAnthropic

            # No temperature: current Claude models reject non-default sampling values (a 400).
            return ChatAnthropic(  # type: ignore[call-arg]
                model=s.anthropic_model, max_tokens=s.anthropic_max_tokens, timeout=s.llm_timeout_seconds,
                max_retries=1)
        raise LLMUnavailable("no LLM provider configured (rules mode)")

    def _record(self, start: float, ok: bool, err: str | None = None) -> None:
        self.calls.append(LLMCall(self.provider, self.model, ok, int((time.perf_counter() - start) * 1000), err))

    def structured(self, system: str, user: str, schema: type[S]) -> S:
        """Return a validated instance of `schema` or raise LLMUnavailable."""
        start = time.perf_counter()
        try:
            # Anthropic: JSON-schema structured output instead of a forced tool call (forced tool_choice is
            # refused by several current models and conflicts with thinking).
            chat = self.chat_model()
            if self.provider == "anthropic":
                model = chat.with_structured_output(schema, method="json_schema")
            else:  # Ollama keeps its library default
                model = chat.with_structured_output(schema)
            out = model.invoke([("system", system), ("human", user)])
            if isinstance(out, dict):
                out = schema.model_validate(out)
            if not isinstance(out, schema):
                raise LLMUnavailable("model returned no structured output")
            self._record(start, True)
            return out
        except LLMUnavailable as exc:
            self._record(start, False, str(exc))
            raise
        except Exception as exc:  # network, validation, provider errors
            self._record(start, False, f"{exc.__class__.__name__}: {str(exc)[:200]}")
            log.warning("llm structured call failed", extra={"data": {"provider": self.label, "error": str(exc)[:300]}})
            raise LLMUnavailable(f"{exc.__class__.__name__}: {str(exc)[:200]}") from exc

    def text(self, system: str, user: str) -> str:
        start = time.perf_counter()
        try:
            msg = self.chat_model().invoke([("system", system), ("human", user)])
            content = msg.content if isinstance(msg.content, str) else " ".join(
                p.get("text", "") for p in msg.content if isinstance(p, dict))
            self._record(start, True)
            return content.strip()
        except LLMUnavailable as exc:
            self._record(start, False, str(exc))
            raise
        except Exception as exc:
            self._record(start, False, f"{exc.__class__.__name__}: {str(exc)[:200]}")
            log.warning("llm text call failed", extra={"data": {"provider": self.label, "error": str(exc)[:300]}})
            raise LLMUnavailable(f"{exc.__class__.__name__}: {str(exc)[:200]}") from exc

    def tool_calls(self, system: str, user: str, tools: list[Any]) -> list[dict[str, Any]]:
        """Native function calling. Returns [{'name':..., 'args':{...}}]."""
        start = time.perf_counter()
        try:
            msg = self.chat_model().bind_tools(tools).invoke([("system", system), ("human", user)])
            self._record(start, True)
            return [{"name": c["name"], "args": c.get("args", {})} for c in (msg.tool_calls or [])]
        except LLMUnavailable as exc:
            self._record(start, False, str(exc))
            raise
        except Exception as exc:
            self._record(start, False, f"{exc.__class__.__name__}: {str(exc)[:200]}")
            raise LLMUnavailable(f"{exc.__class__.__name__}: {str(exc)[:200]}") from exc


_override: LLM | None = None


def set_override(llm: LLM | None) -> None:
    """Tests only: substitute a scripted LLM. Never used by the running app."""
    global _override
    _override = llm


def get_llm() -> LLM:
    if _override is not None:
        return _override
    s = get_settings()
    if s.llm_provider == "ollama":
        return LLM("ollama", s.ollama_model)
    if s.llm_provider == "anthropic":
        return LLM("anthropic", s.anthropic_model)
    return LLM("rules", None)


def llm_status() -> dict[str, Any]:
    """Cheap reachability probe for the system status panel."""
    s = get_settings()
    info: dict[str, Any] = {"provider": s.llm_provider, "model": get_llm().model, "reachable": None}
    if s.llm_provider == "ollama":
        import httpx

        try:
            r = httpx.get(f"{s.ollama_base_url}/api/tags", timeout=2)
            names = [m.get("name", "") for m in r.json().get("models", [])]
            info["reachable"] = r.status_code == 200
            info["model_present"] = any(n.split(":")[0] == s.ollama_model.split(":")[0] for n in names)
        except Exception as exc:
            info["reachable"] = False
            info["error"] = exc.__class__.__name__
    elif s.llm_provider == "anthropic":
        info["reachable"] = bool(os.environ.get("ANTHROPIC_API_KEY"))
    return info
