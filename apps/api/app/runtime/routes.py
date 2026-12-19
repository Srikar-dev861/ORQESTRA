"""Run history for the UI (JWT): list with filters, detail with per-node results."""
import datetime as dt
import uuid
from typing import Any

from fastapi import APIRouter, Query
from pydantic import BaseModel
from sqlalchemy import select

from ..core.deps import Admin_
from ..core.errors import not_found
from ..core.models import HumanTask, NodeRun, User, Workflow, WorkflowRun, WorkflowVersion

router = APIRouter(prefix="/runs", tags=["runs"])


class RunOut(BaseModel):
    id: uuid.UUID
    workflow_id: uuid.UUID
    workflow_name: str
    version_number: int
    status: str
    mode: str
    idempotency_key: str | None
    created_at: dt.datetime
    started_at: dt.datetime | None
    finished_at: dt.datetime | None


class NodeRunOut(BaseModel):
    node_id: str
    node_type: str
    attempt: int
    status: str
    input: Any
    output: Any
    error: Any
    started_at: dt.datetime
    finished_at: dt.datetime | None


class RunTaskOut(BaseModel):
    id: uuid.UUID
    node_id: str
    title: str
    status: str
    assignee_name: str | None
    comment: str | None


class RunDetail(RunOut):
    trigger_payload: dict
    output: Any
    error: Any
    source_ip: str
    user_agent: str | None
    signed_with: str
    request_hash: str | None
    definition: dict
    nodes: list[NodeRunOut]
    tasks: list[RunTaskOut]


class RunPage(BaseModel):
    items: list[RunOut]
    next_before: dt.datetime | None


async def _names(s, runs) -> tuple[dict, dict]:
    wf = {w.id: w.name for w in (await s.execute(select(Workflow).where(Workflow.id.in_({r.workflow_id for r in runs})))).scalars()}
    ver = {v.id: v.version_number for v in (await s.execute(
        select(WorkflowVersion).where(WorkflowVersion.id.in_({r.workflow_version_id for r in runs})))).scalars()}
    return wf, ver


def _out(r: WorkflowRun, wf: dict, ver: dict) -> dict:
    return dict(id=r.id, workflow_id=r.workflow_id, workflow_name=wf.get(r.workflow_id, "?"), version_number=ver.get(r.workflow_version_id, 0),
                status=r.status, mode=r.mode, idempotency_key=r.idempotency_key, created_at=r.created_at,
                started_at=r.started_at, finished_at=r.finished_at)


@router.get("", response_model=RunPage)
async def list_runs(ctx: Admin_, workflow_id: uuid.UUID | None = None, status: str | None = None,
                    before: dt.datetime | None = None, limit: int = Query(50, ge=1, le=200)):
    q = select(WorkflowRun).order_by(WorkflowRun.created_at.desc()).limit(limit + 1)
    if workflow_id:
        q = q.where(WorkflowRun.workflow_id == workflow_id)
    if status:
        q = q.where(WorkflowRun.status == status)
    if before:
        q = q.where(WorkflowRun.created_at < before)
    rows = (await ctx.s.execute(q)).scalars().all()
    wf, ver = await _names(ctx.s, rows)
    items = [RunOut(**_out(r, wf, ver)) for r in rows[:limit]]
    return RunPage(items=items, next_before=items[-1].created_at if len(rows) > limit else None)


@router.get("/{run_id}", response_model=RunDetail)
async def get_run(run_id: uuid.UUID, ctx: Admin_):
    r = (await ctx.s.execute(select(WorkflowRun).where(WorkflowRun.id == run_id))).scalar_one_or_none()
    if r is None:
        raise not_found("run")
    wf, ver = await _names(ctx.s, [r])
    version = (await ctx.s.execute(select(WorkflowVersion).where(WorkflowVersion.id == r.workflow_version_id))).scalar_one()
    nodes = (await ctx.s.execute(select(NodeRun).where(NodeRun.run_id == r.id).order_by(NodeRun.started_at, NodeRun.attempt))).scalars().all()
    tasks = (await ctx.s.execute(select(HumanTask).where(HumanTask.run_id == r.id))).scalars().all()
    users = {u.id: u.display_name for u in (await ctx.s.execute(select(User))).scalars()}
    return RunDetail(**_out(r, wf, ver), trigger_payload=r.trigger_payload, output=r.output, error=r.error, source_ip=str(r.source_ip),
                     user_agent=r.user_agent, signed_with=r.signed_with, request_hash=r.request_hash, definition=version.definition,
                     nodes=[NodeRunOut(node_id=n.node_id, node_type=n.node_type, attempt=n.attempt, status=n.status, input=n.input,
                                       output=n.output, error=n.error, started_at=n.started_at, finished_at=n.finished_at) for n in nodes],
                     tasks=[RunTaskOut(id=t.id, node_id=t.node_id, title=t.title, status=t.status,
                                       assignee_name=users.get(t.assignee_user_id), comment=t.comment) for t in tasks])
