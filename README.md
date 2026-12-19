# ORQESTRA: multi-tenant workflow engine

Organisations build workflows on a canvas with three kinds of steps: conditions, outbound webhooks and human tasks. External systems start a workflow with a signed HTTP trigger. Runs are durable. A run can pause for days waiting on a person, it survives worker crashes, and it records every step's input and output. Tenants are isolated in PostgreSQL with row-level security, so tenant separation doesn't depend on application code remembering a `WHERE` clause.

**Stack:** FastAPI, Pydantic, SQLAlchemy 2 (async) on PostgreSQL 16 with RLS, LangGraph with a Postgres checkpointer, Redis and ARQ for jobs, and React with Mantine and React Flow. The frontend uses API types generated from OpenAPI. Gemini powers the AI assistant.

## Quick start (Windows, Docker Desktop)

```powershell
git clone https://github.com/Srikar-dev861/orqestra.git
cd orqestra
Copy-Item .env.example .env
# Edit .env and set:
#   JWT_SECRET      any long random string
#   SECRETS_KEYS    python -c "from cryptography.fernet import Fernet;print(Fernet.generate_key().decode())"
#   GEMINI_API_KEY  only needed for the AI assistant
docker compose up --build -d
docker compose exec api python -m app.seed --with-runs
docker compose exec api cat demo-secrets.json   # trigger URLs and signing secrets for the demo
docker compose cp api:/app/demo-secrets.json apps/api/demo-secrets.json   # copy it out for the trigger example below
```

Then open http://localhost:5173.

If Compose says a port is already allocated, set `API_PORT`, `WEB_PORT`, `POSTGRES_PORT` or `REDIS_PORT` in `.env` (for example `API_PORT=8001`) and run `docker compose up -d` again. With a different `API_PORT`, use that port in the trigger URLs from `demo-secrets.json` when you send triggers from Windows.

| Who | Where | Login |
|---|---|---|
| Super admin | http://localhost:5173/platform/login | `admin@platform.local` / `Admin123!` (from `SEED_PLATFORM_*` in `.env`) |
| Acme admin | http://localhost:5173/login, organisation `acme` | `admin@acme.test` / `Passw0rd!` |
| Acme users | organisation `acme` | `asha@acme.test`, `ravi@acme.test` / `Passw0rd!` |
| Globex admin and user | organisation `globex` | `admin@globex.test`, `meera@globex.test` / `Passw0rd!` |

## Running without Docker

You need Python 3.13 with [uv](https://docs.astral.sh/uv/), Node 22, PostgreSQL 16 and Redis 7. Create the database roles once with `infra/postgres/init-roles.sh`, or run the same SQL in psql. Then run these in four terminals:

```powershell
# 1. API
cd apps/api; uv sync; uv run alembic upgrade head; uv run uvicorn app.main:app --port 8000
# 2. Worker
cd apps/api; uv run arq app.runtime.worker.WorkerSettings
# 3. Web
cd apps/web; npm ci; npm run dev
# 4. Seed (once the API and worker are up)
cd apps/api; uv run python -m app.seed --with-runs
```

`npm run gen:api` regenerates `src/api/schema.d.ts` from the running API.

## Sending a trigger

Each trigger is signed with the tenant's signing secret: `X-Signature: t=<unix time>,v1=<hex HMAC-SHA256 of "<t>." + body>`. The server allows 5 minutes of clock skew. An `Idempotency-Key` header makes retries safe. `X-Mode: sync` waits up to 25 seconds for the result. Without it you get `202` and a run id.

```powershell
$d = Get-Content apps/api/demo-secrets.json | ConvertFrom-Json
.\scripts\trigger.ps1 -Url $d.acme.ticket_escalation -Secret $d.acme.secret `
  -Body ('{"ticket_id":"T-2001","priority":"high","tier":"pro","customer":"Initech","owner_id":"' + $d.acme.asha_id + '"}') -Key T-2001
```

`scripts/trigger.py` does the same from Python.

## Seeded demo data

| Tenant | Workflow | Shows |
|---|---|---|
| Acme | Ticket escalation (v1 and v2) | All three step types, the true/false and completed/rejected branches, a webhook failure branch, a dynamic assignee, and rollback |
| Acme | Customer onboarding | A GET webhook, a condition on its status code, and a task assigned to a fixed user |
| Globex | Large payment review | A second tenant with its own task type and users |
| Globex | Blocked destination (SSRF demo) | A webhook to `169.254.169.254` that is blocked, so the run fails with `ssrf_blocked` |

The Acme task type "Escalation approval" uses all 7 field types. `--with-runs` creates succeeded, paused, rejected and failed runs through real signed triggers. A third tenant can be created live from the super admin screen during the demo.

## Tests

```powershell
cd apps/api
uv run pytest -q          # unit tests always run; integration tests need the API, worker and seed
```

```
............................................................             [100%]
61 passed in 9.79s
```

| File | Covers |
|---|---|
| `test_conditions.py` (30) | Every operator, type coercion, and/or logic, missing values |
| `test_traversal.py` (7) | Branching, pause and resume, retries with backoff, halt, the fence check before every step, validator rejections |
| `test_integration.py` (17) | RLS with no tenant set, cross-tenant reads, writes and API calls, no DELETE for the app role, signature check, concurrent same-key triggers create one run, a different body under the same key returns 409, sync trigger, SSRF block, complete vs reject race (one 200, one 409), assignee-only decisions, form validation, spoofed file type (415) and the 5 MB limit (413), a stale worker refused by fencing, the advisory lock blocking a second executor, the paused-before-decided race, duplicate resume jobs running a branch once, suspension mid-run resuming from its checkpoint only after reactivation, tenant rate limit 429 |
| `test_ai_builder.py` (7) | Questions then a workflow then accept as a draft (never published), repair then refuse after 2 attempts, invented ids and raw credentials rejected, sessions private to one user and one tenant, per-user rate limit, a clear error without a key, schema in sync with the engine |

The AI tests use a scripted fake model, so they need no key and no network.

## Security notes

- **Tenant isolation.** The API and worker connect as `app_rw`/`platform_rw`, which are `NOBYPASSRLS` and don't own any tables. Every table has `FORCE ROW LEVEL SECURITY`. The tenant id is set per transaction from the signed login token, never from request data. The app checks its roles at startup and refuses to run as a superuser or table owner. Only a narrow `SECURITY DEFINER` purge function can delete.
- **Secrets.** Credentials are encrypted with Fernet keys kept outside the database (`SECRETS_KEYS`; newest key first, older keys still decrypt). Rotation: put the new key first, restart, then run `python -m app.cli reencrypt-secrets` and remove the old key. Workflows hold only `{{secrets.name}}` references, which are resolved in the worker at send time. Secret values are never returned by the API, written to step history or logs, or shown to the AI. Inbound signing secrets and outbound credentials are kept separate.
- **SSRF.** Webhook hosts are resolved and refused if any address isn't public (private, loopback, link-local, CGNAT, metadata, IPv6 ULA and mapped addresses). The connection then goes to the vetted IP, so DNS rebinding can't swap the address. Redirects aren't followed. The only exception is the exact `DEMO_RECEIVER_URL`.
- **AI.** The key stays on the server. The model sees only task type names and fields, user names and credential names. Its output goes through the same strict validator as the builder, with at most 2 repair attempts. Accepting saves an unpublished draft. The AI never publishes or runs anything.

## Deliverables

- Architecture document: `docs/architecture.pdf`
- Source archive: `git archive --format=zip -o orqestra.zip HEAD`
