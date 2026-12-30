"""Production configuration: hosted Postgres URLs, secret guards, mail in production, Anthropic request shape.

The Anthropic tests build the request payload offline (no network, no real key); they check the request
NexusAI would send, not a live response.
"""

from __future__ import annotations

import pytest
from pydantic import BaseModel, SecretStr

from app.core.config import Settings, get_settings
from app.llm.gateway import LLM
from app.services import mailer


@pytest.mark.parametrize("raw", [
    "postgres://u:p@dpg-abc.oregon-postgres.render.com/db",
    "postgresql://u:p@dpg-abc/db",
    "postgresql+psycopg://u:p@dpg-abc/db",
])
def test_hosted_postgres_urls_use_psycopg3(raw):
    url = Settings(database_url=raw).database_url
    assert url.startswith("postgresql+psycopg://") and url.endswith("/db")


def test_sqlite_url_unchanged():
    assert Settings(database_url="sqlite:///./var/x.sqlite3").database_url == "sqlite:///./var/x.sqlite3"


def test_default_pepper_counts_as_insecure():
    s = Settings(_env_file=None, secret_key=SecretStr("a-real-secret-" + "x" * 40))  # type: ignore[call-arg]
    assert s.is_insecure_default  # pepper still default
    s = Settings(_env_file=None, secret_key=SecretStr("a-real-secret-" + "x" * 40), api_key_pepper=SecretStr("a-real-pepper-" + "y" * 40))
    assert not s.is_insecure_default


def test_file_mail_backend_is_off_in_production(monkeypatch):
    s = get_settings()
    monkeypatch.setattr(s, "mail_backend", "file")
    monkeypatch.setattr(s, "env", "production")
    assert not mailer.enabled()
    monkeypatch.setattr(s, "env", "development")
    assert mailer.enabled()
    monkeypatch.setattr(s, "env", "production")
    monkeypatch.setattr(s, "mail_backend", "smtp")
    monkeypatch.setattr(s, "smtp_host", "smtp.example.com")
    assert mailer.enabled()


class Plan(BaseModel):
    steps: list[str]


def test_anthropic_request_has_no_sampling_params_and_bounded_max_tokens(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test-not-a-real-key")
    chat = LLM("anthropic", "claude-haiku-5-5").chat_model()
    payload = chat._get_request_payload([("human", "hi")])
    assert payload["model"] == get_settings().anthropic_model
    assert payload["max_tokens"] == get_settings().anthropic_max_tokens
    flat = {**payload, **payload.get("extra_body", {})}
    assert not {"temperature", "top_p", "top_k"} & set(flat)


def test_anthropic_structured_output_uses_json_schema_not_forced_tool(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test-not-a-real-key")
    chat = LLM("anthropic", "claude-haiku-5-5").chat_model()
    runnable = chat.with_structured_output(Plan, method="json_schema")
    bound = runnable.first if hasattr(runnable, "first") else runnable
    payload = bound.bound._get_request_payload([("human", "plan")], **bound.kwargs)
    assert payload["output_config"]["format"]["type"] == "json_schema"
    assert "tool_choice" not in payload
