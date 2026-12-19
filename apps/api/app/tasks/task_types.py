import datetime as dt
import uuid

from fastapi import APIRouter
from pydantic import BaseModel, Field
from sqlalchemy import func, select

from ..core.audit import audit
from ..core.deps import Admin_, Tenant_
from ..core.errors import conflict, not_found
from ..core.models import TaskType
from .fields import FieldDef

router = APIRouter(prefix="/task-types", tags=["task types"])


class TaskTypeIn(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    fields: list[FieldDef] = Field(max_length=30)


class TaskTypeOut(BaseModel):
    id: uuid.UUID
    name: str
    fields: list[FieldDef]
    archived: bool
    created_at: dt.datetime


def _out(t: TaskType) -> TaskTypeOut:
    return TaskTypeOut(id=t.id, name=t.name, fields=t.field_schema, archived=t.archived_at is not None, created_at=t.created_at)


def _check_unique_keys(fields: list[FieldDef]) -> None:
    keys = [f.key for f in fields]
    if len(set(keys)) != len(keys):
        raise conflict("duplicate_keys", "field keys must be unique")


@router.get("", response_model=list[TaskTypeOut])
async def list_task_types(ctx: Tenant_, include_archived: bool = False):
    q = select(TaskType).order_by(TaskType.name)
    if not include_archived:
        q = q.where(TaskType.archived_at.is_(None))
    return [_out(t) for t in (await ctx.s.execute(q)).scalars()]


@router.post("", response_model=TaskTypeOut, status_code=201)
async def create_task_type(body: TaskTypeIn, ctx: Admin_):
    _check_unique_keys(body.fields)
    if (await ctx.s.execute(select(TaskType.id).where(func.lower(TaskType.name) == body.name.lower()))).first():
        raise conflict("name_taken", "a task type with this name exists")
    t = TaskType(tenant_id=ctx.tenant_id, name=body.name, field_schema=[f.model_dump() for f in body.fields])
    ctx.s.add(t)
    await ctx.s.flush()
    audit(ctx.s, tenant_id=ctx.tenant_id, actor_type="user", actor_id=ctx.user.id, action="task_type.created",
          entity_type="task_type", entity_id=t.id, changes={"name": t.name})
    await ctx.s.commit()
    await ctx.s.refresh(t)
    return _out(t)


@router.put("/{task_type_id}", response_model=TaskTypeOut)
async def update_task_type(task_type_id: uuid.UUID, body: TaskTypeIn, ctx: Admin_):
    """Edits affect only tasks created afterwards; open tasks keep their snapshot (A6-2)."""
    _check_unique_keys(body.fields)
    t = (await ctx.s.execute(select(TaskType).where(TaskType.id == task_type_id).with_for_update())).scalar_one_or_none()
    if t is None:
        raise not_found("task type")
    if (await ctx.s.execute(select(TaskType.id).where(func.lower(TaskType.name) == body.name.lower(),
                                                      TaskType.id != t.id))).first():
        raise conflict("name_taken", "a task type with this name exists")
    t.name, t.field_schema = body.name, [f.model_dump() for f in body.fields]
    audit(ctx.s, tenant_id=ctx.tenant_id, actor_type="user", actor_id=ctx.user.id, action="task_type.updated",
          entity_type="task_type", entity_id=t.id, changes={"name": t.name})
    await ctx.s.commit()
    return _out(t)


@router.post("/{task_type_id}/archive", response_model=TaskTypeOut)
async def archive_task_type(task_type_id: uuid.UUID, ctx: Admin_):
    t = (await ctx.s.execute(select(TaskType).where(TaskType.id == task_type_id).with_for_update())).scalar_one_or_none()
    if t is None:
        raise not_found("task type")
    t.archived_at = t.archived_at or dt.datetime.now(dt.UTC)
    audit(ctx.s, tenant_id=ctx.tenant_id, actor_type="user", actor_id=ctx.user.id, action="task_type.archived",
          entity_type="task_type", entity_id=t.id)
    await ctx.s.commit()
    return _out(t)
