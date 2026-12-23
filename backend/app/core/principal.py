"""The authenticated actor of a request and the scope model."""

from __future__ import annotations

from dataclasses import dataclass, field

READ_SCOPES = frozenset({"datasets:read", "documents:read", "ml:read", "agents:read", "reports:read"})
WRITE_SCOPES = frozenset(
    {"datasets:write", "documents:write", "rag:query", "ml:train", "ml:predict", "agents:run", "reports:write"}
)
ALL_SCOPES = READ_SCOPES | WRITE_SCOPES

ROLE_SCOPES: dict[str, frozenset[str]] = {
    "admin": ALL_SCOPES,
    "analyst": ALL_SCOPES,
    "viewer": READ_SCOPES,
}


@dataclass(frozen=True)
class Principal:
    user_id: int
    role: str
    owner_id: int  # whose workspace this principal reads and writes (viewer -> attached analyst)
    email: str
    scopes: frozenset[str] = field(default_factory=frozenset)
    api_key_id: int | None = None
    source: str = "ui"  # ui | api | mcp | a2a | agent

    @property
    def is_admin(self) -> bool:
        return self.role == "admin"

    @property
    def actor_type(self) -> str:
        return "api_key" if self.api_key_id else "user"

    @property
    def label(self) -> str:
        return f"user:{self.user_id}" + (f"/key:{self.api_key_id}" if self.api_key_id else "")

    def has(self, scope: str) -> bool:
        return scope in self.scopes

    def with_source(self, source: str) -> Principal:
        return Principal(self.user_id, self.role, self.owner_id, self.email, self.scopes, self.api_key_id, source)
