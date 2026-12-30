# Deploying NexusAI: Render (API and PostgreSQL) and Vercel (frontend)

This guide covers the split deployment:

```
browser ──► Vercel (static React build)          https://<your-app>.vercel.app
   │
   └──────► Render web service (Docker, FastAPI)  https://<your-api>.onrender.com/api/v1
                 ├── Render PostgreSQL            (records, audit log, model registry)
                 └── Render persistent disk /data (uploads, Chroma vectors, model files, reports)
```

The browser calls the API directly, across origins. Authentication is a Bearer token kept in `sessionStorage`, with
no cookies, so CORS needs no credentials. The backend must list the Vercel URL in `NEXUS_CORS_ORIGINS`.

What was verified locally (2026-12-30), and what was not, is listed under [Verification](#verification).
Nothing has been deployed to Render or Vercel yet.

## Before you start: costs and limits

The API cannot run correctly on Render's free plan:

| Need | Why | Free plan |
|---|---|---|
| About 600 MB RAM | measured: 605 MiB resident after embeddings, model training and an agent run | 512 MB: likely out-of-memory |
| Persistent disk at `/data` | uploaded files, the Chroma vector index, trained models and reports live on disk; the database only points at them | no disks; files vanish on every restart or redeploy, leaving records that point at missing files |
| Outbound SMTP (587/465) for password reset | | blocked |

Suggested minimum: web service plan `1c-2g` with a 5 GB disk, and PostgreSQL `0.1c-256mb` (a free database
expires after 30 days and has no backups). Check current prices on Render before you create anything. A service with
a disk cannot scale to more instances and has a few seconds of downtime per deploy. The app is single-process by
design (in-memory rate limits, background jobs in threads), so that matches.

## 1. Render: API and database

### Option A: Blueprint (recommended)

The repository contains [`render.yaml`](../render.yaml).

1. In Render: **New → Blueprint**, connect `Riyaz1829/NexusAI`, branch `main`.
2. Render reads `render.yaml` and proposes a PostgreSQL database `nexusai-db` and a web service `nexusai-api`.
   Review the plans before you confirm.
3. Fill in the values it prompts for (the `sync: false` variables). See [Environment variables](#environment-variables).
   If the Vercel URL is not known yet, enter a placeholder, then update both URL variables after step 2 of the Vercel
   section.
4. Create. The first build takes several minutes: the image is about 3.4 GB, including CPU PyTorch and the baked-in
   embedding model.

### Option B: dashboard, by hand

**PostgreSQL:** New → Postgres. Name `nexusai-db`, database `nexus`, user `nexus`, PostgreSQL 17, same region as the
API.

**Web service:** New → Web Service → the GitHub repository.

| Setting | Value |
|---|---|
| Language / runtime | Docker |
| Branch | `main` |
| Root directory | *(empty: the repository root)* |
| Dockerfile path | `./docker/backend.Dockerfile` |
| Docker build context | `.` |
| Docker command | *(empty: the image's CMD binds `0.0.0.0:$PORT`)* |
| Instance type | 2 GB RAM or more (`1c-2g`) |
| Health check path | `/api/v1/health` |
| Disk | mount path `/data`, 5 GB |
| Pre-deploy command | *(empty: migrations run at startup; see below)* |
| Auto-deploy | on commit |

Under Environment, add the variables from the table below. For `NEXUS_DATABASE_URL`, paste the database's
**Internal Database URL**. The `postgresql://` form works as is; the app switches it to the psycopg 3 driver.

### Migrations

On every start, the API runs `alembic upgrade head` (migrations `0001` and `0002`) before it accepts traffic, then
closes out jobs a restart interrupted. This is safe here because there is exactly one instance, and PostgreSQL runs
each migration in a transaction. A Render pre-deploy command would not work for this app anyway: it runs on separate
compute without the disk.

To run migrations by hand, from a machine that can reach the database's **External** URL:

```bash
cd backend
NEXUS_DATABASE_URL='<external database URL>' ../.venv/Scripts/python -m alembic upgrade head   # .venv/bin on Linux/macOS
NEXUS_DATABASE_URL='<external database URL>' ../.venv/Scripts/python -m alembic current
```

### Health check

`GET /api/v1/health` returns `{"status":"ok"}` with no authentication. It answers once startup (migrations,
recovery) has finished. `GET /api/v1/system/status` (signed in) reports the database dialect, the LLM provider and
whether it is reachable, the embedding model, and whether default secrets are in use.

### First admin

Set `NEXUS_BOOTSTRAP_ADMIN_EMAIL` and `NEXUS_BOOTSTRAP_ADMIN_PASSWORD` for the first deploy. The admin is created
on startup only if no admin exists. Afterwards you can delete both variables; the account stays. Anyone can register
as an analyst from the sign-in page.

## 2. Vercel: frontend

1. In Vercel: **Add New → Project**, import `Riyaz1829/NexusAI`.
2. Settings:

| Setting | Value |
|---|---|
| Framework preset | Vite |
| Root directory | `frontend` |
| Install command | `npm ci` (also set in `frontend/vercel.json`) |
| Build command | `npm run build` |
| Output directory | `dist` |
| Node.js version | 22.x (from `engines` in `frontend/package.json`) |
| Environment variable | `VITE_API_URL` = your Render URL, e.g. `https://nexusai-api.onrender.com` (no path; `/api/v1` is added) |

3. Deploy, then copy the production URL (for example `https://nexusai.vercel.app`) into the Render service's
   `NEXUS_CORS_ORIGINS` and `NEXUS_PUBLIC_APP_URL`. Saving the environment redeploys the API.

`VITE_API_URL` is read **at build time**. After changing it, redeploy on Vercel.

[`frontend/vercel.json`](../frontend/vercel.json) does three things:

- **SPA routing:** it rewrites every non-file path to `index.html`, so `/data/3`, `/reset-password#token=…` and
  page reloads work.
- **Caching:** hashed `/assets/*` files are cached for a year.
- **Security headers:** it sets them, with a Content-Security-Policy whose `connect-src` allows `'self'` and
  `https://*.onrender.com`.

If you give the API a custom domain, add it to `connect-src` in `vercel.json`. Otherwise the browser blocks the
API calls.

**Preview deployments** get their own `*.vercel.app` URLs, which are not in `NEXUS_CORS_ORIGINS`, so their API
calls fail by design. To test previews, add each preview URL to the list. `NEXUS_CORS_ORIGINS` takes a JSON list or
a comma-separated list of exact origins; there are no wildcards.

## 3. AI providers in production

| Piece | Local default | On Render |
|---|---|---|
| Chat model (narration, RAG answers, agent planning) | Ollama `llama3.2` on `localhost:11434` | **Not available.** Your laptop's Ollama is not reachable from Render, and should not be exposed to the internet |
| Embeddings | sentence-transformers `all-MiniLM-L6-v2`, on CPU | **Works unchanged.** The model is baked into the image and runs inside the container (`HF_HUB_OFFLINE=1`) |

Choose one of these for the chat model:

1. **`NEXUS_LLM_PROVIDER=anthropic`** with `ANTHROPIC_API_KEY` (recommended).
   - **Model:** `NEXUS_ANTHROPIC_MODEL` defaults to `claude-haiku-5-5`, the low-cost current Haiku. For better answers
     at higher cost, set `claude-opus-5-6`; check your organization's data-retention settings first.
   - **Requests:** they send no sampling parameters and cap `max_tokens` at `NEXUS_ANTHROPIC_MAX_TOKENS` (16000).
     Structured output uses JSON-schema output rather than a forced tool call. Unit tests check the request shape
     offline.
   - **Status:** **not yet verified against the live API.** No key was used. After deploying, run one RAG question and
     one agent run, and check `/api/v1/system/status`.
2. **`NEXUS_LLM_PROVIDER=rules`**: no LLM and no cost. Every feature still works:
   - narration uses computed facts;
   - RAG answers quote the best matching passages with citations;
   - agent plans come from keyword rules.

   The UI labels this mode.
3. **Ollama on a server you run** (`NEXUS_LLM_PROVIDER=ollama`, `NEXUS_OLLAMA_BASE_URL=https://…`): only on a GPU or
   large-CPU host you secure yourself, not from a laptop through a tunnel.

If the Anthropic call fails at run time, the app degrades to the rules behaviour for that request and records why.
It does not show invented output.

## 4. Password reset in production

On Render the `file` mail backend is treated as **off** when `NEXUS_ENV=production`, because nobody can read the
server's outbox folder. "Forgot password?" then shows "password reset by email is not set up on this server".
To turn reset on:

```
NEXUS_MAIL_BACKEND=smtp
NEXUS_SMTP_HOST=<your provider's SMTP host>
NEXUS_SMTP_PORT=587
NEXUS_SMTP_USERNAME=<username>
NEXUS_SMTP_PASSWORD=<password>
NEXUS_MAIL_FROM=NexusAI <no-reply@your-domain>
NEXUS_PUBLIC_APP_URL=https://<your-app>.vercel.app
```

SMTP on ports 587 and 465 is blocked on Render's free instances, and port 25 on all instances. Reset links point at
`NEXUS_PUBLIC_APP_URL` with the token in the URL fragment, which Vercel serves through the SPA rewrite.

## Environment variables

Names only. Never commit values. All backend settings use the `NEXUS_` prefix (see `backend/app/core/config.py`
and `.env.example`).

### Render (API)

| Variable | Required | Value / purpose |
|---|---|---|
| `NEXUS_ENV` | yes | `production`. The API refuses to start if the secret key or pepper is still the development default |
| `NEXUS_SECRET_KEY` | yes | long random string (Blueprint: generated). Signs session tokens; changing it signs everyone out |
| `NEXUS_API_KEY_PEPPER` | yes | long random string (Blueprint: generated). **Never change it** once API keys exist |
| `NEXUS_DATABASE_URL` | yes | Render internal database URL |
| `NEXUS_CORS_ORIGINS` | yes | the Vercel production origin, e.g. `https://nexusai.vercel.app` (JSON list or comma-separated) |
| `NEXUS_PUBLIC_APP_URL` | yes | the same Vercel URL (password reset links) |
| `FORWARDED_ALLOW_IPS` | yes | `*`: trust Render's proxy, so rate limits and audit logs see real client IPs (read by uvicorn) |
| `NEXUS_LLM_PROVIDER` | yes | `anthropic` or `rules` (see section 3) |
| `ANTHROPIC_API_KEY` | with `anthropic` | from the Claude Console |
| `NEXUS_ANTHROPIC_MODEL` | no | default `claude-haiku-5-5` |
| `NEXUS_ANTHROPIC_MAX_TOKENS` | no | default 16000 |
| `NEXUS_MAIL_BACKEND` | yes | `disabled` or `smtp` (`file` counts as off in production) |
| `NEXUS_SMTP_HOST`, `NEXUS_SMTP_PORT`, `NEXUS_SMTP_USERNAME`, `NEXUS_SMTP_PASSWORD`, `NEXUS_SMTP_STARTTLS`, `NEXUS_MAIL_FROM` | with `smtp` | your mail provider |
| `NEXUS_BOOTSTRAP_ADMIN_EMAIL`, `NEXUS_BOOTSTRAP_ADMIN_PASSWORD` | first deploy | first admin account |
| `NEXUS_DATA_DIR` | no | `/data`, set in the image; must match the disk mount path |
| `PORT` | no | set by Render (10000); the image binds to it |
| `NEXUS_MAX_UPLOAD_MB`, `NEXUS_RATE_*`, `NEXUS_RETENTION_*`, `NEXUS_ACCESS_TOKEN_MINUTES`, `NEXUS_API_KEY_*` | no | defaults in [setup.md](setup.md#environment-reference) |

Do not set `NEXUS_EMBEDDING_PROVIDER=hashing` in production. It exists for tests and gives poor retrieval.

### Vercel (frontend)

| Variable | Required | Value |
|---|---|---|
| `VITE_API_URL` | yes | the Render service URL, e.g. `https://nexusai-api.onrender.com`. Build-time only; it ends up in the public bundle, so it must never contain a secret |

## Troubleshooting

| Symptom | Likely cause and fix |
|---|---|
| Deploy fails: "refusing to start in production with default secrets" | set `NEXUS_SECRET_KEY` and `NEXUS_API_KEY_PEPPER` |
| Deploy fails: "NEXUS_DATA_DIR (/data) is not writable" | the disk is missing or mounted elsewhere. Mount it at `/data`. If it is mounted there and still read-only, the disk is owned by root, but the container runs as uid 10001. This case could not be tested before deploying. If it happens, report it; the fix is a small entrypoint change, which needs a decision |
| Health check never passes, logs show `ModuleNotFoundError: psycopg2` | the database URL reached the app in an unexpected form. Use the Render internal URL as given; `postgres://` and `postgresql://` are both accepted |
| Browser console: "blocked by CORS policy" | `NEXUS_CORS_ORIGINS` does not contain the exact origin (scheme and host, no trailing slash) you are browsing from |
| Browser console: "violates the Content Security Policy … connect-src" | the API is not on `*.onrender.com`. Add its origin to `connect-src` in `frontend/vercel.json` |
| UI says "Cannot reach the NexusAI server" | `VITE_API_URL` is unset or wrong in Vercel (rebuild after changing it), or the API is starting or asleep |
| Page reload on `/data/3` gives 404 | the Vercel root directory is not `frontend`, so `vercel.json` was not applied |
| Every login hits "rate limit exceeded" | `FORWARDED_ALLOW_IPS` is not `*`, so all users share the proxy's IP |
| Uploaded files or vectors missing after a deploy | no persistent disk at `/data` (or a free instance) |
| Narration labelled "rules", or LLM status unreachable | `ANTHROPIC_API_KEY` is missing or invalid, or `NEXUS_LLM_PROVIDER` is still `ollama` |
| Forgot password says "not set up" | expected until `NEXUS_MAIL_BACKEND=smtp` and the SMTP variables are set |
| Out-of-memory restarts | instance smaller than about 1 GB; use `1c-2g` |

## Verification

Run on the development machine (Windows 11, Docker 29), 2026-12-30:

- **Production-like container:**
  - **Setup:** the backend image ran with `PORT=10000`, `NEXUS_ENV=production`, freshly generated secrets, a plain
    `postgresql://` URL to a PostgreSQL 17 container, and `FORWARDED_ALLOW_IPS=*`.
  - **Startup:** it bound `0.0.0.0:10000` and migrated the empty database. The health check passed after 11 s.
  - **Smoke test:** all 15 checks of `scripts/smoke_api.py` passed (with `NEXUS_LLM_PROVIDER=rules`): upload, clean,
    train, predict, index, RAG with citations, agent run, report and PDF, scoped API key, cross-user 404.
  - **CORS:** a preflight from the allowed origin got 200 with the expected headers; another origin got 400.
  - **Rate limits:** 10 failed logins from one forwarded client IP, then 429; a different IP was unaffected.
  - **Password reset:** `forgot-password` returned 503 "not set up" (file backend in production).
  - **Memory:** 605 MiB after the smoke test.
  - **Unwritable disk:** with a root-owned `/data`, startup failed with the "not writable" message.
- **Cross-origin browser test:** a production frontend build with `VITE_API_URL` pointing at that container, served
  from another origin, was driven in Edge:
  - registration, sign-in and authenticated API calls worked;
  - reloading a deep link stayed signed in;
  - the reset page showed the "not set up" message;
  - there were no console errors.
- **Checks:** Docker images for the backend and frontend both build. Test results are in [testing.md](testing.md).

**Not verified:**
- the deployment on Render and Vercel themselves, including `render.yaml` being accepted, disk ownership on Render,
  and Vercel's rewrites and headers;
- live Anthropic calls;
- SMTP delivery.
