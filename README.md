# ORQESTRA: multi-tenant workflow engine

Organisations build workflows on a canvas with three kinds of steps: conditions, outbound webhooks and human tasks. One output can feed several steps, which then run as parallel branches. External systems start a workflow with a signed HTTP trigger. Runs are durable. A run can pause for days waiting on a person, it survives worker crashes, and it records every step's input and output. Tenants are isolated in PostgreSQL with row-level security, so tenant separation doesn't depend on application code remembering a `WHERE` clause.

**Stack:** FastAPI, Pydantic, SQLAlchemy 2 (async) on PostgreSQL 16 with RLS, LangGraph with a Postgres checkpointer, Redis and ARQ for jobs, and React with Mantine and React Flow. The frontend uses API types generated from OpenAPI. Gemini powers the AI assistant.

## Live demo

**https://web-production-58f5a7a8.up.railway.app**

It runs the same five services as Docker Compose on [Railway](https://railway.com), loaded with the seeded demo data below. Sign in with org `acme` and `admin@acme.test`, `asha@acme.test` or `ravi@acme.test` (or org `globex`), using the seed password in [Seeded demo data](#seeded-demo-data). The super-admin login for the live site is not published; ask the owner. To send your own signed triggers there, copy a workflow's trigger URL from the builder and rotate the org's signing secret in **Settings** (it is shown once). The live site runs on Railway trial credit and may lag behind this source; the local stack below is the reference for the demo.

## Run it locally (Windows, Docker Desktop)

You need [Docker Desktop](https://www.docker.com/products/docker-desktop/) running and Git. Nothing else is needed: Python, Node, PostgreSQL and Redis all run in containers. Run every command below in PowerShell.

**1. Get the code**

```powershell
git clone https://github.com/Srikar-dev861/ORQESTRA.git orqestra
cd orqestra
```

**2. Create `.env`**

```powershell
Copy-Item .env.example .env
```

Open `.env` in an editor and set these three values:

| Variable | What to put | How to get one |
|---|---|---|
| `JWT_SECRET` | Any random string of 32+ characters | Run the first command below |
| `SECRETS_KEYS` | A Fernet key | Run the second command below |
| `GEMINI_API_KEY` | Your Gemini key | [Google AI Studio](https://aistudio.google.com/apikey). Only the AI assistant needs it; everything else works without it |

```powershell
-join ((48..57) + (65..90) + (97..122) | Get-Random -Count 48 | ForEach-Object { [char]$_ })
```

```powershell
$b = New-Object byte[] 32; [Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($b); [Convert]::ToBase64String($b).Replace('+','-').Replace('/','_')
```

Port 8000 or 5173 already used by another program? Add `API_PORT=8001` (or `WEB_PORT=...`) to `.env`. See [Troubleshooting](#troubleshooting).

**3. Build and start everything**

```powershell
docker compose up --build -d
```

The first build downloads images and packages and takes a few minutes. The API container runs the database migrations itself on start. Check that all six services are up:

```powershell
docker compose ps
```

You should see `postgres` (healthy), `redis`, `mailpit`, `api`, `worker` and `web`, all `Up`. Mailpit catches the task-assignment emails; read them at http://localhost:8025.

**4. Load the demo data**

```powershell
docker compose exec api python -m app.seed --with-runs
docker compose cp api:/app/demo-secrets.json apps/api/demo-secrets.json
```

The seed creates two tenants, their users and workflows, and sends real signed triggers so the run history isn't empty. It also writes the trigger URLs and each tenant's signing secret to `demo-secrets.json`, which the second line copies out of the container (the file is git-ignored). Each seed run rotates the signing secrets, so copy the file again after every seed.

**5. Open the app**

Go to http://localhost:5173 and sign in with any account below.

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

`scripts/trigger.ps1` builds the signature for you. Load the demo URLs and secrets once per PowerShell window, from the repo folder:

```powershell
$port = 8000   # your API_PORT from .env, if you changed it
$d = Get-Content apps/api/demo-secrets.json | ConvertFrom-Json
function Url($u) { $u -replace 'localhost:8000', "localhost:$port" }
```

Then send one:

```powershell
.\scripts\trigger.ps1 -Url (Url $d.acme.ticket_escalation) -Secret $d.acme.secret -Key T-2001 -Sync -Body ('{"ticket_id":"T-2001","priority":"high","tier":"pro","customer":"Initech","owner_id":"' + $d.acme.asha_id + '"}')
```

`scripts/trigger.py` does the same from Python.

### With Postman

`postman/ORQESTRA.postman_collection.json` holds every demo call, signed by a pre-request script: sync and async triggers, an idempotent replay (checked to return the same run id), a 409 conflict, a wrong secret, a missing signature, the false branch, the parallel deal, a signed status poll, the outbound receiver log and the SSRF block. Build its environment from the current secrets, then import both files and pick **ORQESTRA local**:

```powershell
.\scripts\postman-env.ps1          # -Port 8001 if you changed API_PORT; -N 5002 for fresh ticket ids
```

The environment file holds the signing secrets, so it is git-ignored. Run the script again after every seed. Outbound calls land in `http://localhost:8000/demo/received` (the last 50 requests the built-in receiver got).

### Demo kit: one setup command, three ways to trigger

```powershell
.\scripts\demo-setup.ps1 -Fresh     # wipe, start, seed, copy secrets, write the Postman environment
```

Then trigger the same 11 calls whichever way suits the audience:

| Tool | Command | What it is |
|---|---|---|
| Browser | `.\scripts\demo-client.ps1` | Opens `http://localhost:5173/signed-client.html`, a Postman-like page that signs each call in the browser and shows headers, body and response side by side |
| PowerShell | `.\scripts\demo-triggers.ps1` | Runs the calls one by one in the terminal, pausing before each (`-Step 5` for one call, `-NoPause` to run straight through) |
| Postman | import the collection and environment | 12 requests with 16 assertions; Collection Runner runs them all |

The browser page also has **My workflow: paste its URL**: paste the Webhook URL of a workflow you just built and published, pick which company's secret signs it, edit the JSON body and press Send. It strips the host from the URL, so the builder's `localhost:8000` works whatever port the API is published on.

Both scripts pick random ticket numbers by default, so each demo starts fresh (`-N 7001` to choose). The secrets travel to the browser page in the URL fragment, which is never sent to a server.

## Demo walkthrough (about 15 minutes)

Do steps 1 to 5 of [Run it locally](#run-it-locally-windows-docker-desktop) first. Keep two windows side by side: the browser on http://localhost:5173, and PowerShell in the repo folder with the three setup lines from [Sending a trigger](#sending-a-trigger) already run. Ticket numbers below must be new for each run-through, because the `-Key` makes a repeat return the earlier run.

### 1. Super admin creates a tenant live (1 min)

1. Open http://localhost:5173/platform/login and sign in as `admin@platform.local` / `Admin123!`.
2. The **Tenants** page lists Acme Support and Globex Finance. Click **New tenant**, fill in **Organisation name**, a **Slug** such as `initech`, and the first admin's **Name**, **Email** and **Initial password**, then click **Create tenant**.
3. The new tenant appears in the list. Its admin can sign in at http://localhost:5173/login straight away, with organisation `initech`.

**Point to make:** the super admin has a separate login and only manages organisations (create, suspend, delete). Tenant data is reached through the organisation login.

### 2. Org admin builds and publishes a workflow (3 min)

1. Log out, open http://localhost:5173/login, and sign in to organisation `acme` as `admin@acme.test` / `Passw0rd!`.
2. **Workflows → New workflow**, give it a name, and click **Create**. The canvas starts with the **API trigger** node, and the right panel shows its **Trigger URL**.
3. Click a step, then a toolbar button: the new step is placed after the selected one and connected to its first free output. You can also drag a toolbar button onto the canvas to drop a step where you let go. Click a step to configure it in the right panel. You can also connect steps by dragging from a coloured output dot to another step's input dot:
   - **Condition**: set **Rule 1: value** to `{{trigger.payload.priority}}`, **Operator** `==`, **Compare with** `high`. Connect the trigger to it.
   - **Webhook** on the condition's **true** output: method `POST`, URL `http://api:8000/demo/receiver/hello`. This is the built-in demo receiver, the one private address allowed past the SSRF block.
   - A second **Webhook** on the **false** output, URL `http://api:8000/demo/receiver/low`.
   - **Task** after the first webhook: **Task type** Escalation approval, a **Title**, and **Assignee** Asha Rao (Specific user). Connect its **completed** and **rejected** outputs to two more webhooks, or the validator will ask you to.
   - **Parallel branch (optional):** drag the condition's **true** dot to one more webhook. Both webhooks then run at the same time when the condition is true.
4. Click **Validate**, fix anything it lists, then **Publish**. The status changes from DRAFT to ACTIVE with a live version.

To show a finished workflow instead, open **Ticket escalation**. It uses every node type, and **Versions** shows v1 and v2.

**Point to make:** the validator rejects unconnected branches, unknown ids, loops, and parallel branches that run back into the same step, so a broken workflow can't be published.

### 3. AI-assisted generation (2 min)

Needs `GEMINI_API_KEY` in `.env`. After adding it, run `docker compose up -d` so the API picks it up.

1. Still as the Acme admin, open **AI assistant**.
2. Click one of the example prompts, or type your own, and press Enter. The assistant may ask a question first; answer it.
3. The proposal appears under **Proposal preview** once it passes the same validator as the builder. Click **Accept as draft**.
4. Open **Workflows**: the new workflow is there as a **draft**, not published.
5. In any workflow's builder, **Ask AI** opens the same assistant beside the canvas. It sees the steps already there, so "also notify the CRM at the same time" edits this workflow instead of starting over. **Apply to canvas** loads the result as unsaved changes.

**Point to make:** the model only sees task type names, user names and credential names, never secret values, and it can't publish or run anything.

### 4. Signed triggers, sync and async (2 min)

In PowerShell:

```powershell
# Sync: waits for the result. High priority + paid tier, so the run pauses at the approval task.
.\scripts\trigger.ps1 -Url (Url $d.acme.ticket_escalation) -Secret $d.acme.secret -Key T-3001 -Sync -Body ('{"ticket_id":"T-3001","priority":"high","tier":"pro","customer":"Initech","owner_id":"' + $d.acme.asha_id + '"}')
```

Expect `HTTP 200` and `"status":"paused"`.

```powershell
# Async: returns at once with a run id.
.\scripts\trigger.ps1 -Url (Url $d.acme.ticket_escalation) -Secret $d.acme.secret -Key T-3002 -Body ('{"ticket_id":"T-3002","priority":"high","tier":"pro","customer":"Initech","owner_id":"' + $d.acme.asha_id + '"}')
```

Expect `HTTP 202` and `"status":"queued"`. Run the same command again: you get the **same** `run_id`, because the `Idempotency-Key` makes retries safe.

```powershell
# Same key, different body: refused.
.\scripts\trigger.ps1 -Url (Url $d.acme.ticket_escalation) -Secret $d.acme.secret -Key T-3002 -Body '{"ticket_id":"T-9999"}'
```

Expect `HTTP 409` `idempotency_conflict`.

```powershell
# Wrong secret (Globex's secret on Acme's workflow): refused.
.\scripts\trigger.ps1 -Url (Url $d.acme.ticket_escalation) -Secret $d.globex.secret -Body '{"ticket_id":"T-3003"}' -Sync
```

Expect `HTTP 401` `invalid_signature`.

### 5. The condition picks a branch (1 min)

```powershell
.\scripts\trigger.ps1 -Url (Url $d.acme.ticket_escalation) -Secret $d.acme.secret -Key T-3004 -Sync -Body '{"ticket_id":"T-3004","priority":"low","tier":"free","customer":"Hooli"}'
```

Expect `"status":"succeeded"` straight away. The output shows `"check_priority":{"result":false}` and an `auto_ack` webhook response. Compare with T-3001 above, which took the **true** branch and paused for approval.

### 6. A real webhook call, and the SSRF block (1 min)

In the T-3004 output, `auto_ack` holds the real HTTP response from the demo receiver: `status_code` 200 and a `ticket_ref` such as `EXT-0011`. Now try a workflow that calls the cloud metadata address:

```powershell
.\scripts\trigger.ps1 -Url (Url $d.globex.blocked_destination) -Secret $d.globex.secret -Key SSRF-1 -Sync -Body '{"note":"try metadata"}'
```

Expect `"status":"failed"` with `"code":"ssrf_blocked"` and `destination 169.254.169.254 is not a public address`.

### 7. Human task: complete and reject (2 min)

1. Log out and sign in to `acme` as `asha@acme.test` / `Passw0rd!`. **My tasks** lists "Approve escalation for T-3001" and "...T-3002".
2. Open **T-3001**, fill in **Reason**, and click **Complete**. The toast says the workflow continues.
3. Open **T-3002**, click **Reject**, and give a comment.
4. Try opening a task that's already decided: the buttons are gone. Deciding twice returns `409`.
5. Open http://localhost:8025 (Mailpit): each assignment also sent Asha an email with a link to the task.

### 7b. Parallel branches (1 min)

Send a deal to **Deal kickoff (parallel)**. Its trigger output feeds three steps at once: a CRM update, a legal review (Asha) and a finance review (Ravi).

```powershell
.\scripts\trigger.ps1 -Url (Url $d.acme.deal_kickoff) -Secret $d.acme.secret -Key D-3001 -Sync -Body '{"deal_id":"D-3001","customer":"Initech","value":250000}'
```

Expect `"status":"paused"`, with the CRM update already done and two open tasks. As Asha, complete **Legal review for D-3001**: the legal branch sends the contract straight away while finance is still waiting. As Ravi, reject **Finance review for D-3001**: that branch runs the credit check and the run succeeds. Run history shows all three branches on the graph.

**Point to make:** each branch runs in its own LangGraph subgraph, so a branch waiting on a person never holds the others back, and each task resumes only its own branch.

### 8. Run history with per-step detail (2 min)

1. Sign back in as `admin@acme.test`. Open **Run history**.
2. Filter by workflow or status at the top. The **Mode** column shows sync or async.
3. Click the run id of **T-3001**. The page shows who triggered it (source IP, idempotency key, which secret signed it), the task and who decided it, the workflow graph with the path the run took, the final output, and a **Step-by-step** list with each step's status, attempts and time. It ran **Escalate**, the completed branch.
4. Open **T-3002**: it ran **Notify declined**, the rejected branch, and shows Asha's comment. **T-3004** ran **Auto-acknowledge** and never created a task.
5. **Audit log** lists every write in the organisation, newest first: workflows created and published, secrets rotated, tasks completed and rejected, each with who did it.

### 9. Tenant isolation (1 min)

1. Log out and sign in to `globex` as `admin@globex.test` / `Passw0rd!`.
2. **Workflows** and **Run history** show only Globex's payment review and SSRF demo. None of Acme's workflows, runs or tasks appear. Pasting an Acme run's URL shows "Run not found".
3. Step 4 already showed that one tenant's secret can't trigger another tenant's workflow.

**Point to make:** isolation is enforced by PostgreSQL row-level security on every table, not by `WHERE` clauses in the code. See [Security notes](#security-notes).

## Stopping, restarting and resetting

```powershell
docker compose stop        # stop; data is kept
docker compose up -d       # start again
docker compose logs -f api worker   # follow the API and worker logs
```

For a clean slate before a demo (this deletes all data):

```powershell
docker compose down -v
docker compose up -d
docker compose exec api python -m app.seed --with-runs
docker compose cp api:/app/demo-secrets.json apps/api/demo-secrets.json
```

## Deploying to Railway

The live demo is deployed with the Railway CLI, which uploads from this folder (no GitHub link needed). One Railway project holds five services:

| Service | Source | Notes |
| --- | --- | --- |
| `postgres` | `infra/postgres` (Dockerfile) | Postgres 16 plus `init-roles.sh`; volume at `/var/lib/postgresql/data` |
| `Redis` | Railway Redis template | `REDIS_URL` is referenced as `${{Redis.REDIS_URL}}` |
| `api` | `apps/api` | `start.sh` runs migrations, then uvicorn on `::` (private network) |
| `worker` | `apps/api` | Same image with `ROLE=worker` |
| `web` | `apps/web` with `RAILWAY_DOCKERFILE_PATH=Dockerfile.railway` | Built bundle served by `vite preview`, proxying `/api` to `http://api.railway.internal:8000` |

The API and worker take the same variables as `.env.example`, with database URLs pointing at `postgres.railway.internal:5432` and `PUBLIC_BASE_URL`, `APP_BASE_URL` and `CORS_ORIGINS` set to the web domain. Generate fresh passwords, `JWT_SECRET` and `SECRETS_KEYS`; never reuse the dev values. Deploy each service with `railway up <folder> --path-as-root --service <name>`. To load the demo data once, set `SEED_ON_BOOT=1` on `api`, deploy, then delete the variable and deploy again. Add `GEMINI_API_KEY` to `api` and `worker` in the Railway dashboard to enable the AI assistant.

## Troubleshooting

| Problem | Fix |
|---|---|
| `Bind for 0.0.0.0:8000 failed: port is already allocated` | Another program uses the port. Add `API_PORT=8001` to `.env` (or `WEB_PORT`, `POSTGRES_PORT`, `REDIS_PORT`), run `docker compose up -d`, and set `$port = 8001` before sending triggers. The URLs in `demo-secrets.json` keep saying 8000 because that is the API's port inside its container; the `Url` helper swaps it. |
| `failed to copy: httpReadSeeker ... EOF` while pulling images | A flaky connection to Docker Hub. Run `docker compose up --build -d` again; finished layers are kept, so each retry gets further. Pulling one image at a time (`docker pull postgres:16`) also helps. |
| Port 8025 already used | Add `MAIL_UI_PORT=8026` to `.env` and open Mailpit on that port instead. |
| `docker compose exec ...` says the service isn't running | Check `docker compose ps` and `docker compose logs api`. Start Docker Desktop first if `docker` itself fails. |
| `HTTP 401 invalid_signature` on your own triggers | The seed rotated the secrets. Copy `demo-secrets.json` out again and rerun the `$d = ...` line. |
| The AI assistant says no key is configured | Set `GEMINI_API_KEY` in `.env`, then `docker compose up -d`. |

## Seeded demo data

| Tenant | Workflow | Shows |
|---|---|---|
| Acme | Ticket escalation (v1 and v2) | All three step types, the true/false and completed/rejected branches, a webhook failure branch, a dynamic assignee, and rollback |
| Acme | Customer onboarding | A GET webhook, a condition on its status code, and a task assigned to a fixed user |
| Acme | Deal kickoff (parallel) | One output feeding three parallel branches: a CRM webhook and two tasks for different people that resume independently |
| Globex | Large payment review | A second tenant with its own task type and users |
| Globex | Blocked destination (SSRF demo) | A webhook to `169.254.169.254` that is blocked, so the run fails with `ssrf_blocked` |

The Acme task type "Escalation approval" uses all 7 field types. `--with-runs` creates succeeded, paused, rejected and failed runs, and a deal paused on two parallel tasks, through real signed triggers. A third tenant can be created live from the super admin screen during the demo.

## Tests

The 57 unit tests need no database, Redis or `.env`, so they run on a fresh clone. The 28 integration and AI tests skip themselves until the API, worker and seed are up, then run against real PostgreSQL and Redis.

```powershell
# Unit tests only (fresh clone, nothing running)
cd apps/api
uv run pytest -q tests/test_conditions.py tests/test_traversal.py tests/test_idempotency.py tests/test_parallel.py tests/test_mailer.py

# Everything, inside the running stack (after step 4 of the local setup)
docker compose exec api pytest -q
```

Unit tests on a fresh clone:

```
.........................................................                [100%]
57 passed in 1.13s
```

Full suite inside the Docker Compose stack, after the seed:

```
........................................................................ [ 84%]
.............                                                            [100%]
85 passed in 14.55s
```

| File | Covers |
|---|---|
| `test_conditions.py` (30, unit) | **Condition expression evaluation:** every operator, type coercion, and/or logic, missing values |
| `test_traversal.py` (7, unit) | **Node traversal:** branching, pause and resume, retries with backoff, halt, the fence check before every step, validator rejections |
| `test_idempotency.py` (12, unit) | **Idempotency key deduplication:** same body replays the earlier run (200 or 202), a different body under the same key is 409, key length rules, the partial unique index that makes one run per key, one `Idempotency-Key` header across every webhook retry, one task across resumes |
| `test_parallel.py` (5, unit) | One output runs every branch; two paused tasks in parallel branches resume independently; branches may not reconverge; exclusive branches may; no references across parallel branches |
| `test_mailer.py` (3, unit) | Task email sent over SMTP with the right sender; an SMTP failure never fails the run; without `SMTP_HOST` it is only logged |
| `test_integration.py` (20) | RLS with no tenant set, cross-tenant reads, writes and API calls, no DELETE for the app role, signature check, concurrent same-key triggers create one run, a different body under the same key returns 409, sync trigger, SSRF block, complete vs reject race (one 200, one 409), assignee-only decisions, form validation, spoofed file type (415) and the 5 MB limit (413), a stale worker refused by fencing, the advisory lock blocking a second executor, the paused-before-decided race, duplicate resume jobs running a branch once, suspension mid-run resuming from its checkpoint only after reactivation, tenant rate limit 429, parallel branches end to end through the real worker, the per-tenant run quota, checkpoint retention keeping paused runs and step history |
| `test_ai_builder.py` (8) | Questions then a workflow then accept as a draft (never published), repair then refuse after 2 attempts, invented ids and raw credentials rejected, sessions private to one user and one tenant, per-user rate limit, a clear error without a key, schema in sync with the engine, editing the canvas it is given |

The AI tests use a scripted fake model, so they need no key and no network.

## Security notes

- **Tenant isolation.** The API and worker connect as `app_rw`/`platform_rw`, which are `NOBYPASSRLS` and don't own any tables. Every table has `FORCE ROW LEVEL SECURITY`. The tenant id is set per transaction from the signed login token, never from request data. The app checks its roles at startup and refuses to run as a superuser or table owner. Only a narrow `SECURITY DEFINER` purge function can delete.
- **Secrets.** Credentials are encrypted with Fernet keys kept outside the database (`SECRETS_KEYS`; newest key first, older keys still decrypt). Rotation: put the new key first, restart, then run `python -m app.cli reencrypt-secrets` and remove the old key. Workflows hold only `{{secrets.name}}` references, which are resolved in the worker at send time. Secret values are never returned by the API, written to step history or logs, or shown to the AI. Inbound signing secrets and outbound credentials are kept separate.
- **SSRF.** Webhook hosts are resolved and refused if any address isn't public (private, loopback, link-local, CGNAT, metadata, IPv6 ULA and mapped addresses). The connection then goes to the vetted IP, so DNS rebinding can't swap the address. Redirects aren't followed. The only exception is the exact `DEMO_RECEIVER_URL`.
- **Fair use between tenants.** Each tenant has a trigger rate limit (429 over it) and a cap on runs executing at once (`max_concurrent_runs`, default 10, set by the super admin). A run over the cap stays queued and is retried, so one busy tenant can't take every worker.
- **Retention.** An hourly job deletes the LangGraph checkpoints of runs that finished more than `CHECKPOINT_RETENTION_DAYS` (default 7) ago. Paused runs keep theirs, and every run keeps its step history in `node_runs`.
- **Email.** Task assignments send an email over SMTP after the database commit, so a rolled-back step never emails anyone. A send failure is logged and never fails the run. Compose ships Mailpit; set `SMTP_*` for a real server.
- **AI.** The key stays on the server. The model sees only task type names and fields, user names and credential names. Its output goes through the same strict validator as the builder, with at most 2 repair attempts. Accepting saves an unpublished draft. The AI never publishes or runs anything.

## Deliverables

- Architecture document: `docs/architecture.pdf`
- Step-by-step demo guide with screenshots: `docs/demo-guide.pdf`
- Command-by-command interview runbook (Postman, PowerShell, outbound checks): `docs/demo-runbook.pdf`
- Plain-language explainer of the whole system: `docs/explained-simply.pdf`
- Postman collection: `postman/ORQESTRA.postman_collection.json`
- Source archive: `git archive --format=zip -o orqestra.zip HEAD`
