# Security

What is implemented, and the test that checks it. Tests are in `backend/tests`. This is a local-first application
with defence in depth, but it has **not** had an external security review or penetration test.

## Identity and access

| Control | Implementation | Tests |
|---|---|---|
| Passwords | bcrypt; at least 10 characters; longer than 72 bytes rejected (not silently truncated) | `test_password_hash_roundtrip_and_reject`, `test_password_over_72_bytes_rejected`, `test_duplicate_registration_and_weak_password` |
| Sessions | HS256 JWT, 60 minutes; signature, expiry and `sub` checked; inactive users refused; tokens issued before the last password change or reset are refused | `test_jwt_roundtrip_and_tamper`, `test_jwt_expired`, `test_change_password_and_inactive_user`, `test_unauthenticated_and_bad_token` |
| Roles to scopes | admin: everything; analyst: all workspace scopes; viewer: read scopes on the workspace of the analyst it is attached to (`viewer_of_id`) | `test_viewer_read_only_attached_workspace`, `test_admin_exceptions` |
| Workspace isolation | every query goes through `owned_select` / `get_owned`; another user's resource returns **404**, not 403, so its existence is not revealed | `test_cross_user_isolation_all_resources`, `test_tasks_are_isolated_between_workspaces` |
| Admin limits | admins see metadata only (never contents), cannot create keys for other users, and cannot remove the last admin | `test_admin_cannot_mint_keys_for_others_and_last_admin_protected` |
| Human-only actions | creating or rotating API keys and approving agent steps need a user session, not a key | `test_approval_maps_to_input_required_then_resumes` (A2A key gets 403 on approve) |

| Password reset | single-use link, 30 minutes, sent by email; only an HMAC of the token is stored; a new request replaces older links; the answer is identical whether or not the address has an account, and the work runs after the response; 3 emails per address per 15 minutes plus a per-IP limit; the token travels in the URL fragment (never sent to servers or in `Referer`) and is removed from the address bar | `test_reset_flow_end_to_end`, `test_unknown_address_gets_the_same_answer_and_no_email`, `test_expired_and_replaced_links_are_refused`, `test_reset_emails_are_limited_per_address`, `test_inactive_account_gets_no_email` |
| Password change | ends every other session; the current one gets a new token | `test_change_password_and_inactive_user` |

## API keys

* **Format.** `nxs_<12-hex prefix>_<43-char secret>`. The secret is 256 bits from the OS CSPRNG.
* **Storage.** Stored as HMAC-SHA256 with a server-side pepper and compared in constant time. The full key is
  shown once.
* **Lifetime and limits.** Each key has scopes, an expiry (90 days by default, at most 365) and a per-key rate
  limit. Rotation keeps the old key valid for a 24-hour grace period. Revocation takes effect immediately.
* **Tests.** `test_api_key_format_entropy_and_hash`, `test_key_shown_once_and_hash_only`,
  `test_key_auth_and_scope_enforcement`, `test_forged_key_rejected`, `test_revocation_and_expiry`,
  `test_rotation_grace_period`, `test_per_key_rate_limit`, `test_invalid_scopes_and_lifetime`, and
  `test_mcp_revoked_key_fails`.

## Input handling

| Threat | Control | Tests |
|---|---|---|
| Spoofed or malicious uploads | type detected from magic bytes, not the extension; size limit (413); empty files rejected | `test_detect_type_magic_bytes`, `test_detect_type_rejects_spoofed_files`, `test_rejects_bad_uploads`, `test_unsupported_document_type` |
| Path traversal | stored names are random UUIDs; display names are reduced to a basename; paths read back from the DB must resolve inside the data root (`resolve_inside`) | `test_rejects_bad_uploads` (uploads `../../etc/passwd.csv`) |
| SQL injection | SQLAlchemy with bound parameters everywhere; agents have no SQL tool | covered by the absence of raw SQL (code review) |
| Prompt injection in documents | retrieved text is passed as numbered, untrusted data blocks; the system prompt says to ignore instructions inside them; agents can only call registered, typed tools; consequential tools need human approval | `test_prompt_injection_text_is_treated_as_data` |
| Hallucinated citations or numbers | citations must point at retrieved blocks; uncited answers need attribution; narrative numbers are checked against computed facts | `test_llm_invalid_citations_rejected`, `test_verify_citations_rejects_unknown_blocks`, `test_uncited_answer_is_attributed_only_when_supported`, `test_grounding_flags_invented_numbers` |
| Tampered vectors or artifacts | vector hits are re-checked against chunk text hashes and index versions; model artifacts are verified by SHA-256 before loading; PyTorch weights load with `weights_only` | `test_stale_and_tampered_vectors_are_dropped`, `test_tampered_artifact_refused`, `test_checksum_detects_tampering`, `test_torch_mlp_early_stopping_and_weights_only_roundtrip` |
| Tool misuse over MCP | only MCP-exposed tools are reachable with `source=mcp`; arguments are re-validated server-side | `test_mcp_source_cannot_reach_unexposed_tools`, `test_mcp_lists_only_permitted_tools` |

## Abuse limits

Rate limits apply per principal or per IP: login 10/min, upload 30/min, LLM calls 30/min, everything else
300/min, plus the per-key limit (`test_login_rate_limited`). The limiter is **in memory and per process**, so
several API workers would each keep their own counters (Phase 1 decision 8).

## Audit and logging

* **What is recorded.** Every consequential action and every denied request is written to `audit_logs` with
  actor, source (ui, api, mcp, a2a, agent), request ID, IP and outcome. Tool calls are recorded in
  `tool_invocations`.
* **Redaction.** Passwords, tokens, API keys, cookies and JWT-shaped strings are redacted before anything is
  logged or stored.
* **Retention.** Audit 90 days, payloads 30 days, IPs 30 days. Purged at startup and on demand.
* **Tests.** `test_audit_has_request_id_and_no_secrets`, `test_denied_requests_audited`,
  `test_invalid_credentials_and_audit`, `test_request_id_propagation`, `test_redaction_nested_and_patterns`,
  `test_redaction_malformed_and_truncation`, `test_retention_purge`.

## Secrets

`.env` is git-ignored, and `.env.example` holds placeholders only. With `NEXUS_ENV=production`, the API refuses to
start on the default secret or pepper. Docker Compose refuses to start without `NEXUS_POSTGRES_PASSWORD`. The repo
was scanned for keys, tokens and personal data before each commit.

## Frontend

* The JWT is held in `sessionStorage` and sent as a header, never in URLs. File downloads go through
  authenticated `fetch` to blob URLs.
* Report Markdown is rendered with react-markdown and no raw HTML. Image URLs are limited to `data:image/png`.
* In Docker, nginx sends `Content-Security-Policy`, `X-Frame-Options: DENY`, `X-Content-Type-Options` and a
  strict `Referrer-Policy`.

## Known gaps

* No external review or penetration test.
* No multi-factor authentication or account lockout; only the login rate limit.
* The `file` mail backend keeps reset links on the server's disk. It is meant for development; use `smtp` or `disabled` in production.
* No TLS termination in the compose file. Put a TLS proxy in front of it before exposing it beyond localhost.
* The rate limiter and job execution are single-process. Background jobs are not durable across restarts; they
  are marked failed.
* The backend image includes the dev tools from the lock file.
