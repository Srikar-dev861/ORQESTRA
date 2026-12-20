import datetime as dt
import uuid
from typing import Any

from fastapi import APIRouter, Query, Request
from fastapi.responses import Response
from pydantic import BaseModel, Field, ValidationError
from sqlalchemy import or_, select, text

from ..core.audit import audit
from ..core.deps import Admin_, Tenant_
from ..core.errors import AppError, conflict, forbidden, not_found
from ..core.models import HumanTask, Notification, TaskFile, User, Workflow, WorkflowRun
from ..core.mailer import send_email
from ..runtime.deps import notify_task
from ..runtime.queue import enqueue
from .fields import form_model
from .files import MAX_FILE, FileRejected, detect
from .task_types import router as task_types_router

router = APIRouter()
router.include_router(task_types_router)
tasks = APIRouter(prefix="/tasks", tags=["tasks"])


class TaskOut(BaseModel):
    id: uuid.UUID
    run_id: uuid.UUID
    node_id: str
    title: str
    status: str
    assignee_user_id: uuid.UUID | None
    assignee_name: str | None
    assignee_active: bool | None
    workflow_name: str | None
    created_at: dt.datetime
    completed_at: dt.datetime | None


class FileOut(BaseModel):
    id: uuid.UUID
    filename: str
    content_type: str
    size_bytes: int


class TaskDetail(TaskOut):
    fields: list[dict]
    instructions: str | None
    form_data: dict | None
    comment: str | None
    run_status: str
    trigger_payload: dict
    files: list[FileOut]


class CompleteIn(BaseModel):
    form_data: dict[str, Any] = Field(default_factory=dict)


class RejectIn(BaseModel):
    comment: str | None = Field(default=None, max_length=2000)


class ReassignIn(BaseModel):
    user_id: uuid.UUID


async def _summaries(s, rows: list[HumanTask]) -> list[TaskOut]:
    users = {u.id: u for u in (await s.execute(select(User))).scalars()}
    runs = {r.id: r.workflow_id for r in (await s.execute(select(WorkflowRun).where(WorkflowRun.id.in_([t.run_id for t in rows])))).scalars()}
    wfs = {w.id: w.name for w in (await s.execute(select(Workflow).where(Workflow.id.in_(set(runs.values()))))).scalars()}
    out = []
    for t in rows:
        u = users.get(t.assignee_user_id) if t.assignee_user_id else None
        out.append(TaskOut(id=t.id, run_id=t.run_id, node_id=t.node_id, title=t.title, status=t.status,
                           assignee_user_id=t.assignee_user_id, assignee_name=u.display_name if u else None,
                           assignee_active=u.is_active if u else None, workflow_name=wfs.get(runs.get(t.run_id)),
                           created_at=t.created_at, completed_at=t.completed_at))
    return out


async def _task(ctx, task_id: uuid.UUID, lock: bool = False) -> HumanTask:
    q = select(HumanTask).where(HumanTask.id == task_id)
    if lock:
        q = q.with_for_update()
    t = (await ctx.s.execute(q)).scalar_one_or_none()
    if t is None or (t.assignee_user_id != ctx.user.id and not ctx.is_admin):
        raise not_found("task")
    return t


@tasks.get("/mine", response_model=list[TaskOut])
async def my_tasks(ctx: Tenant_, include_done: bool = False):
    q = select(HumanTask).where(HumanTask.assignee_user_id == ctx.user.id).order_by(HumanTask.created_at.desc()).limit(100)
    if not include_done:
        q = q.where(HumanTask.status == "open")
    return await _summaries(ctx.s, (await ctx.s.execute(q)).scalars().all())


@tasks.get("/needs-reassignment", response_model=list[TaskOut])
async def needs_reassignment(ctx: Admin_):
    inactive = select(User.id).where(User.is_active.is_(False))
    q = select(HumanTask).where(HumanTask.status == "open",
                                or_(HumanTask.assignee_user_id.is_(None), HumanTask.assignee_user_id.in_(inactive)))
    return await _summaries(ctx.s, (await ctx.s.execute(q.order_by(HumanTask.created_at))).scalars().all())


@tasks.get("", response_model=list[TaskOut])
async def all_tasks(ctx: Admin_, status: str | None = None, limit: int = Query(100, le=200)):
    q = select(HumanTask).order_by(HumanTask.created_at.desc()).limit(limit)
    if status:
        q = q.where(HumanTask.status == status)
    return await _summaries(ctx.s, (await ctx.s.execute(q)).scalars().all())


@tasks.get("/{task_id}", response_model=TaskDetail)
async def get_task(task_id: uuid.UUID, ctx: Tenant_):
    t = await _task(ctx, task_id)
    run = (await ctx.s.execute(select(WorkflowRun).where(WorkflowRun.id == t.run_id))).scalar_one()
    files = (await ctx.s.execute(select(TaskFile.id, TaskFile.filename, TaskFile.content_type, TaskFile.size_bytes)
                                 .where(TaskFile.task_id == t.id))).all()
    instr = (await ctx.s.execute(text("SELECT input->>'instructions' FROM app.node_runs WHERE run_id = :r AND node_id = :n "
                                      "ORDER BY attempt LIMIT 1"), {"r": t.run_id, "n": t.node_id})).scalar()
    base = (await _summaries(ctx.s, [t]))[0]
    return TaskDetail(**base.model_dump(), fields=t.field_schema_snapshot, instructions=instr, form_data=t.form_data,
                      comment=t.comment, run_status=run.status, trigger_payload=run.trigger_payload,
                      files=[FileOut(id=f.id, filename=f.filename, content_type=f.content_type, size_bytes=f.size_bytes) for f in files])


@tasks.post("/{task_id}/files", response_model=FileOut, status_code=201,
            openapi_extra={"requestBody": {"content": {"application/octet-stream": {"schema": {"type": "string", "format": "binary"}}}}})
async def upload_file(task_id: uuid.UUID, request: Request, ctx: Tenant_, filename: str = Query(min_length=1, max_length=200)):
    """Raw file bytes in the body. Reading stops at 5 MB + 1 byte, so an oversized upload is never read whole."""
    t = await _task(ctx, task_id)
    if t.assignee_user_id != ctx.user.id or t.status != "open":
        raise forbidden("only the assignee can attach files to an open task")
    declared = request.headers.get("content-length")
    if declared and declared.isdigit() and int(declared) > MAX_FILE:
        raise AppError(413, "file_too_large", "file is larger than 5 MB")
    buf = bytearray()
    async for chunk in request.stream():
        buf += chunk
        if len(buf) > MAX_FILE:
            raise AppError(413, "file_too_large", "file is larger than 5 MB")
    if not buf:
        raise AppError(422, "empty_file", "file is empty")
    try:
        ctype = detect(bytes(buf), filename)
    except FileRejected as e:
        raise AppError(e.status, "file_type_rejected", e.message)
    f = TaskFile(tenant_id=ctx.tenant_id, task_id=t.id, filename=filename.replace("/", "_")[:200], content_type=ctype,
                 size_bytes=len(buf), content=bytes(buf), uploaded_by=ctx.user.id)
    ctx.s.add(f)
    await ctx.s.commit()
    return FileOut(id=f.id, filename=f.filename, content_type=f.content_type, size_bytes=f.size_bytes)


@tasks.get("/{task_id}/files/{file_id}")
async def download_file(task_id: uuid.UUID, file_id: uuid.UUID, ctx: Tenant_):
    t = await _task(ctx, task_id)
    f = (await ctx.s.execute(select(TaskFile).where(TaskFile.id == file_id, TaskFile.task_id == t.id))).scalar_one_or_none()
    if f is None:
        raise not_found("file")
    return Response(content=f.content, media_type=f.content_type,
                    headers={"Content-Disposition": f'attachment; filename="{f.filename}"', "X-Content-Type-Options": "nosniff"})


async def _decide(ctx, task_id: uuid.UUID, outcome: str, form_values: dict | None, comment: str | None) -> HumanTask:
    """One conditional UPDATE decides the task (A6-9): concurrent submits produce one winner and a 409."""
    res = await ctx.s.execute(text(
        "UPDATE app.human_tasks SET status = :st, form_data = CAST(:fd AS jsonb), comment = :c, completed_by = :u, "
        "completed_at = now(), updated_at = now() WHERE id = :id AND status = 'open' AND assignee_user_id = :u RETURNING id"),
        {"st": outcome, "fd": __import__("json").dumps(form_values) if form_values is not None else None, "c": comment,
         "u": ctx.user.id, "id": task_id})
    if res.first() is None:
        await ctx.s.rollback()
        raise conflict("task_not_open", "this task was already decided or is not assigned to you")
    t = (await ctx.s.execute(select(HumanTask).where(HumanTask.id == task_id))).scalar_one()
    audit(ctx.s, tenant_id=ctx.tenant_id, actor_type="user", actor_id=ctx.user.id, action=f"task.{outcome}",
          entity_type="task", entity_id=t.id, changes={"run_id": str(t.run_id), "node_id": t.node_id})  # no form values
    await ctx.s.commit()
    await enqueue("resume_run", str(ctx.tenant_id), str(t.run_id), _job_id=f"resume:{t.id}")
    return t


@tasks.post("/{task_id}/complete", response_model=TaskOut)
async def complete_task(task_id: uuid.UUID, body: CompleteIn, ctx: Tenant_):
    t = await _task(ctx, task_id)
    if t.assignee_user_id != ctx.user.id:
        raise forbidden("only the assignee can complete this task")
    if t.status != "open":
        raise conflict("task_not_open", "this task was already decided")
    try:
        result = form_model(t.field_schema_snapshot)(body.form_data)
    except ValidationError as e:
        raise AppError(422, "invalid_form", "form is invalid",
                       [{"field": ".".join(str(x) for x in err["loc"]), "message": err["msg"]} for err in e.errors()])
    errors = result["errors"]
    values = result["values"]
    for key in result["file_fields"]:
        if key in values:
            ok = (await ctx.s.execute(select(TaskFile.id).where(TaskFile.task_id == t.id, TaskFile.id == _uuid(values[key])))).first()
            if not ok:
                errors.append({"field": key, "message": "upload the file to this task first"})
    for key in result["user_fields"]:
        if key in values:
            ok = (await ctx.s.execute(select(User.id).where(User.id == _uuid(values[key]), User.is_active))).first()
            if not ok:
                errors.append({"field": key, "message": "choose an active user in this organisation"})
    if errors:
        raise AppError(422, "invalid_form", "form is invalid", errors)
    t = await _decide(ctx, task_id, "completed", values, None)
    return (await _summaries(ctx.s, [t]))[0]


@tasks.post("/{task_id}/reject", response_model=TaskOut)
async def reject_task(task_id: uuid.UUID, body: RejectIn, ctx: Tenant_):
    t = await _task(ctx, task_id)
    if t.assignee_user_id != ctx.user.id:
        raise forbidden("only the assignee can reject this task")
    t = await _decide(ctx, task_id, "rejected", None, (body.comment or "").strip() or None)
    return (await _summaries(ctx.s, [t]))[0]


@tasks.post("/{task_id}/reassign", response_model=TaskOut)
async def reassign_task(task_id: uuid.UUID, body: ReassignIn, ctx: Admin_):
    t = await _task(ctx, task_id, lock=True)
    if t.status != "open":
        raise conflict("task_not_open", "only open tasks can be reassigned")
    target = (await ctx.s.execute(select(User).where(User.id == body.user_id, User.is_active))).scalar_one_or_none()
    if target is None:
        raise AppError(422, "invalid_assignee", "choose an active user in this organisation")
    old = t.assignee_user_id
    t.assignee_user_id, t.updated_at = target.id, dt.datetime.now(dt.UTC)
    mail = await notify_task(ctx.s, ctx.tenant_id, t, target.id)
    audit(ctx.s, tenant_id=ctx.tenant_id, actor_type="user", actor_id=ctx.user.id, action="task.reassigned",
          entity_type="task", entity_id=t.id, changes={"from": str(old) if old else None, "to": str(target.id)})
    await ctx.s.commit()
    if mail:
        await send_email(**mail)
    return (await _summaries(ctx.s, [t]))[0]


def _uuid(v) -> uuid.UUID | None:
    try:
        return uuid.UUID(str(v))
    except ValueError:
        return None


# ----------------------------- notifications -----------------------------
notes = APIRouter(prefix="/notifications", tags=["notifications"])


class NotificationOut(BaseModel):
    id: uuid.UUID
    kind: str
    payload: dict
    read: bool
    created_at: dt.datetime


class NotificationList(BaseModel):
    unread: int
    items: list[NotificationOut]


@notes.get("", response_model=NotificationList)
async def list_notifications(ctx: Tenant_):
    rows = (await ctx.s.execute(select(Notification).where(Notification.user_id == ctx.user.id)
                                .order_by(Notification.created_at.desc()).limit(30))).scalars().all()
    unread = (await ctx.s.execute(text("SELECT count(*) FROM app.notifications WHERE user_id = :u AND read_at IS NULL"),
                                  {"u": ctx.user.id})).scalar()
    return NotificationList(unread=unread, items=[NotificationOut(id=n.id, kind=n.kind, payload=n.payload, read=n.read_at is not None,
                                                                  created_at=n.created_at) for n in rows])


@notes.post("/{notification_id}/read", status_code=204)
async def mark_read(notification_id: uuid.UUID, ctx: Tenant_):
    await ctx.s.execute(text("UPDATE app.notifications SET read_at = coalesce(read_at, now()) WHERE id = :id AND user_id = :u"),
                        {"id": notification_id, "u": ctx.user.id})
    await ctx.s.commit()


@notes.post("/read-all", status_code=204)
async def mark_all_read(ctx: Tenant_):
    await ctx.s.execute(text("UPDATE app.notifications SET read_at = now() WHERE user_id = :u AND read_at IS NULL"), {"u": ctx.user.id})
    await ctx.s.commit()


router.include_router(tasks)
router.include_router(notes)
