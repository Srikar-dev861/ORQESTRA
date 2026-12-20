"""Run job (A4-2): lock, claim, check tenant, load the pinned version, compile with a per-run
checkpointer, invoke with durable checkpoints, interpret the result, publish status.

Fencing (A2-16): one dedicated connection per run holds pg_try_advisory_lock(hashtext(thread))
for the whole execution and is the only connection the checkpointer writes through, so no
second worker can write checkpoints for the same thread. claim_epoch fences app-table writes."""
import datetime as dt
import logging
import uuid
from functools import lru_cache
from typing import Any

import psycopg
from arq import Retry
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from langgraph.types import Command
from psycopg.rows import dict_row
from sqlalchemy import select, text

from ..core.config import get_settings
from ..core.db import tenant_session
from ..core.models import HumanTask, Tenant, WorkflowRun, WorkflowVersion
from ..core.redis import get_redis
from ..engine.compiler import NodeFailed, build_graph
from ..engine.definition import WorkflowDefinition
from .deps import Fenced, RunDeps, Suspended

log = logging.getLogger("mint.runtime")
TERMINAL = {"succeeded", "failed", "cancelled"}


@lru_cache(maxsize=128)
def _builder(version_id: str, definition_json: str):
    import json
    return build_graph(WorkflowDefinition.model_validate(json.loads(definition_json)))


async def lg_connect() -> psycopg.AsyncConnection:
    return await psycopg.AsyncConnection.connect(get_settings().database_url_lg, autocommit=True, prepare_threshold=0,
                                                 row_factory=dict_row, options="-c search_path=lg")


async def setup_checkpointer() -> None:
    async with await lg_connect() as conn:
        await AsyncPostgresSaver(conn).setup()


async def publish_status(run_id: uuid.UUID, status: str) -> None:
    """Wake any sync-mode trigger request waiting on this run (Redis is only a wake-up)."""
    r = get_redis()
    key = f"run:wake:{run_id}"
    await r.rpush(key, status)
    await r.expire(key, 60)


async def _finish(tenant_id, run_id, epoch: int, status: str, output: Any = None, error: Any = None) -> None:
    import json
    async with tenant_session(tenant_id) as s:
        res = await s.execute(text(
            "UPDATE app.workflow_runs SET status = :st, output = CAST(:o AS jsonb), error = CAST(:e AS jsonb), "
            "finished_at = CASE WHEN :st IN ('succeeded','failed','cancelled') THEN now() ELSE finished_at END, "
            "updated_at = now() WHERE id = :id AND claim_epoch = :ep AND status = 'running'"),
            {"st": status, "o": json.dumps(output, default=str) if output is not None else None,
             "e": json.dumps(error, default=str) if error is not None else None, "id": run_id, "ep": epoch})
    if res.rowcount:
        await publish_status(run_id, status)


def _decision_of(t: HumanTask) -> dict:
    return {"outcome": t.status, "form": t.form_data or {}, "comment": t.comment,
            "completed_by": str(t.completed_by) if t.completed_by else None}


async def _decided_tasks(tenant_id, run_id) -> dict[str, dict]:
    """Decided tasks whose step has not resumed yet, keyed by task id. Resume values are always built
    from task rows, never from the job payload (A6-5). Parallel branches can hold several at once."""
    async with tenant_session(tenant_id) as s:
        rows = (await s.execute(text(
            "SELECT t.id FROM app.human_tasks t JOIN app.node_runs n "
            "ON n.run_id = t.run_id AND n.node_id = t.node_id AND n.attempt = 1 "
            "WHERE t.run_id = :r AND t.status IN ('completed','rejected') AND n.status = 'waiting'"),
            {"r": run_id})).scalars().all()
        tasks = (await s.execute(select(HumanTask).where(HumanTask.id.in_(rows)))).scalars().all() if rows else []
    return {str(t.id): _decision_of(t) for t in tasks}


def _resume_map(interrupts, decided: dict[str, dict]) -> dict:
    """Interrupt id -> decision, for each paused task step whose task has been decided."""
    return {i.id: decided[i.value["task_id"]] for i in interrupts
            if isinstance(i.value, dict) and i.value.get("task_id") in decided}


async def execute(tenant_id: uuid.UUID, run_id: uuid.UUID, *, is_resume: bool = False, job_try: int = 1) -> str:
    async with tenant_session(tenant_id) as s:
        run = (await s.execute(select(WorkflowRun).where(WorkflowRun.id == run_id))).scalar_one_or_none()
    if run is None or run.status in TERMINAL:
        return "nothing to do"

    conn = await lg_connect()
    try:
        locked = (await (await conn.execute("SELECT pg_try_advisory_lock(hashtext(%s)) AS l", (run.lg_thread_id,))).fetchone())["l"]
        if not locked:
            if is_resume and job_try < 6:
                raise Retry(defer=2)  # the run is still finishing its previous step (A6-6)
            return "another worker holds this run"

        # ---- claim ----
        async with tenant_session(tenant_id) as s:
            run = (await s.execute(select(WorkflowRun).where(WorkflowRun.id == run_id).with_for_update())).scalar_one()
            tstatus = (await s.execute(select(Tenant.status).where(Tenant.id == tenant_id))).scalar_one_or_none()
            if run.status in TERMINAL or tstatus in (None, "deleting", "deleted"):
                return "terminal or tenant gone"
            if tstatus == "suspended":
                if run.status == "queued":
                    run.status, run.error, run.finished_at = "cancelled", {"code": "tenant_suspended"}, dt.datetime.now(dt.UTC)
                    await s.flush()
                    await publish_status(run_id, "cancelled")
                return "tenant suspended"
            if run.status == "paused" and not await _decided_tasks(tenant_id, run_id):
                return "still waiting for the task"
            # Per-tenant worker quota: one tenant's burst cannot take every worker slot. The transaction-scoped
            # advisory lock serialises claims within a tenant so the count cannot race.
            await s.execute(text("SELECT pg_advisory_xact_lock(hashtext('run-quota:' || :t))"), {"t": str(tenant_id)})
            limit = (await s.execute(select(Tenant.max_concurrent_runs).where(Tenant.id == tenant_id))).scalar_one()
            busy = (await s.execute(text("SELECT count(*) FROM app.workflow_runs WHERE status = 'running' AND id <> :id"),
                                    {"id": run_id})).scalar_one()
            if busy >= limit:
                if job_try < 6:
                    raise Retry(defer=min(30, 2 * job_try))  # try again shortly; the run stays queued or paused
                return "tenant at its run quota; the sweeper will retry"
            run.status, run.claim_epoch = "running", run.claim_epoch + 1
            run.heartbeat_at = dt.datetime.now(dt.UTC)
            run.started_at = run.started_at or run.heartbeat_at
            epoch, thread, payload, version_id = run.claim_epoch, run.lg_thread_id, run.trigger_payload, run.workflow_version_id
            version = (await s.execute(select(WorkflowVersion).where(WorkflowVersion.id == version_id))).scalar_one()

        import json
        graph = _builder(str(version.id), json.dumps(version.definition, sort_keys=True)).compile(checkpointer=AsyncPostgresSaver(conn))
        deps = RunDeps(tenant_id, run_id, epoch)
        cfg = {"configurable": {"thread_id": thread, "deps": deps}}
        state = await graph.aget_state(cfg)

        if not state.values:
            inp: Any = {"trigger": {"payload": payload}, "nodes": {}}
        elif state.interrupts:
            resume = _resume_map(state.interrupts, await _decided_tasks(tenant_id, run_id))
            if not resume:
                await _finish(tenant_id, run_id, epoch, "paused")
                return "paused"
            inp = Command(resume=resume)  # only the decided steps resume; any other paused step stays paused
        elif state.next:
            inp = None  # continue from the last checkpoint (crash recovery or after suspension)
        else:
            await _finish(tenant_id, run_id, epoch, "succeeded", output=_outputs(state.values))
            return "succeeded"

        try:
            await graph.ainvoke(inp, cfg, durability="sync")
        except Suspended:
            await _finish(tenant_id, run_id, epoch, "suspended")
            return "suspended"
        except Fenced:
            return "fenced"
        except NodeFailed as e:
            await _finish(tenant_id, run_id, epoch, "failed", error={"node_id": e.node_id, **e.error})
            return "failed"
        except Retry:
            raise
        except Exception as e:  # the engine cannot continue
            log.exception("run %s failed", run_id)
            await _finish(tenant_id, run_id, epoch, "failed", error={"code": "engine_error", "message": str(e)[:500]})
            return "failed"

        state = await graph.aget_state(cfg)
        if state.interrupts:
            await _finish(tenant_id, run_id, epoch, "paused")
            return "paused"
        await _finish(tenant_id, run_id, epoch, "succeeded", output=_outputs(state.values))
        return "succeeded"
    finally:
        await conn.close()  # closing the session releases the advisory lock


def _outputs(values: dict) -> dict:
    return {k: v.get("output") for k, v in (values.get("nodes") or {}).items()}
