import datetime as dt
import uuid
from typing import Any

from fastapi import APIRouter
from pydantic import BaseModel, Field
from sqlalchemy import func, select

from ..core.audit import audit
from ..core.config import get_settings
from ..core.deps import Admin_
from ..core.errors import AppError, conflict, not_found
from ..core.models import Workflow, WorkflowVersion
from ..core.security import new_token
from ..engine.definition import empty_definition
from ..engine.validate import validate_loose, validate_strict
from .service import definition_hash, validation_context

router = APIRouter(prefix="/workflows", tags=["workflows"])


class WorkflowOut(BaseModel):
    id: uuid.UUID
    name: str
    status: str
    live_version_id: uuid.UUID | None
    live_version_number: int | None
    trigger_url: str
    has_unpublished_changes: bool
    created_at: dt.datetime
    updated_at: dt.datetime


class WorkflowDetail(WorkflowOut):
    draft_definition: dict[str, Any]


class VersionOut(BaseModel):
    id: uuid.UUID
    version_number: int
    definition_hash: str
    published_by: uuid.UUID
    published_at: dt.datetime
    is_live: bool


class VersionDetail(VersionOut):
    definition: dict[str, Any]


class Issue(BaseModel):
    node_id: str | None
    field: str | None
    message: str


class ValidateOut(BaseModel):
    valid: bool
    issues: list[Issue]


class CreateIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    definition: dict[str, Any] | None = None


class RenameIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)


class DraftIn(BaseModel):
    definition: dict[str, Any]


class RollbackIn(BaseModel):
    version_id: uuid.UUID


def _url(w: Workflow) -> str:
    return f"{get_settings().public_base_url}/api/hooks/{w.trigger_token}"


async def _out(s, w: Workflow, detail: bool = False):
    live = None
    if w.live_version_id:
        live = (await s.execute(select(WorkflowVersion).where(WorkflowVersion.id == w.live_version_id))).scalar_one_or_none()
    data = dict(id=w.id, name=w.name, status=w.status, live_version_id=w.live_version_id,
                live_version_number=live.version_number if live else None, trigger_url=_url(w),
                has_unpublished_changes=(live is None) or (definition_hash(w.draft_definition) != live.definition_hash),
                created_at=w.created_at, updated_at=w.updated_at)
    return WorkflowDetail(**data, draft_definition=w.draft_definition) if detail else WorkflowOut(**data)


async def _get(s, workflow_id: uuid.UUID, lock: bool = False) -> Workflow:
    q = select(Workflow).where(Workflow.id == workflow_id, Workflow.deleted_at.is_(None))
    if lock:
        q = q.with_for_update()
    w = (await s.execute(q)).scalar_one_or_none()
    if w is None:
        raise not_found("workflow")
    return w


async def _name_free(s, name: str, exclude: uuid.UUID | None = None) -> None:
    q = select(Workflow.id).where(func.lower(Workflow.name) == name.lower(), Workflow.deleted_at.is_(None))
    if exclude:
        q = q.where(Workflow.id != exclude)
    if (await s.execute(q)).first():
        raise conflict("name_taken", "a workflow with this name already exists")


def _loose_or_422(defn: dict) -> None:
    issues = validate_loose(defn)
    if issues:
        raise AppError(422, "invalid_definition", issues[0].message, [i.as_dict() for i in issues])


def _now() -> dt.datetime:
    return dt.datetime.now(dt.UTC)


@router.get("", response_model=list[WorkflowOut])
async def list_workflows(ctx: Admin_, include_archived: bool = True):
    q = select(Workflow).where(Workflow.deleted_at.is_(None)).order_by(Workflow.updated_at.desc())
    if not include_archived:
        q = q.where(Workflow.status != "archived")
    return [await _out(ctx.s, w) for w in (await ctx.s.execute(q)).scalars().all()]


@router.post("", response_model=WorkflowDetail, status_code=201)
async def create_workflow(body: CreateIn, ctx: Admin_):
    await _name_free(ctx.s, body.name)
    defn = body.definition or empty_definition()
    _loose_or_422(defn)
    w = Workflow(tenant_id=ctx.tenant_id, name=body.name, draft_definition=defn, draft_updated_at=_now(),
                 trigger_token=new_token(24), created_by=ctx.user.id)
    ctx.s.add(w)
    await ctx.s.flush()
    audit(ctx.s, tenant_id=ctx.tenant_id, actor_type="user", actor_id=ctx.user.id, action="workflow.created",
          entity_type="workflow", entity_id=w.id, changes={"name": w.name})
    await ctx.s.commit()
    await ctx.s.refresh(w)
    return await _out(ctx.s, w, detail=True)


@router.get("/{workflow_id}", response_model=WorkflowDetail)
async def get_workflow(workflow_id: uuid.UUID, ctx: Admin_):
    return await _out(ctx.s, await _get(ctx.s, workflow_id), detail=True)


@router.patch("/{workflow_id}", response_model=WorkflowOut)
async def rename_workflow(workflow_id: uuid.UUID, body: RenameIn, ctx: Admin_):
    w = await _get(ctx.s, workflow_id, lock=True)
    await _name_free(ctx.s, body.name, exclude=w.id)
    old, w.name, w.updated_at = w.name, body.name, _now()
    audit(ctx.s, tenant_id=ctx.tenant_id, actor_type="user", actor_id=ctx.user.id, action="workflow.renamed",
          entity_type="workflow", entity_id=w.id, changes={"from": old, "to": body.name})
    await ctx.s.commit()
    return await _out(ctx.s, w)


@router.post("/{workflow_id}/duplicate", response_model=WorkflowDetail, status_code=201)
async def duplicate_workflow(workflow_id: uuid.UUID, ctx: Admin_):
    src = await _get(ctx.s, workflow_id)
    name = f"{src.name} (copy)"
    n = 2
    while (await ctx.s.execute(select(Workflow.id).where(func.lower(Workflow.name) == name.lower(),
                                                         Workflow.deleted_at.is_(None)))).first():
        name, n = f"{src.name} (copy {n})", n + 1
    w = Workflow(tenant_id=ctx.tenant_id, name=name[:120], draft_definition=src.draft_definition, draft_updated_at=_now(),
                 trigger_token=new_token(24), created_by=ctx.user.id)
    ctx.s.add(w)
    await ctx.s.flush()
    audit(ctx.s, tenant_id=ctx.tenant_id, actor_type="user", actor_id=ctx.user.id, action="workflow.duplicated",
          entity_type="workflow", entity_id=w.id, changes={"source_id": str(src.id)})
    await ctx.s.commit()
    await ctx.s.refresh(w)
    return await _out(ctx.s, w, detail=True)


@router.post("/{workflow_id}/archive", response_model=WorkflowOut)
async def archive_workflow(workflow_id: uuid.UUID, ctx: Admin_):
    w = await _get(ctx.s, workflow_id, lock=True)
    w.status, w.updated_at = "archived", _now()
    audit(ctx.s, tenant_id=ctx.tenant_id, actor_type="user", actor_id=ctx.user.id, action="workflow.archived",
          entity_type="workflow", entity_id=w.id)
    await ctx.s.commit()
    return await _out(ctx.s, w)


@router.post("/{workflow_id}/unarchive", response_model=WorkflowOut)
async def unarchive_workflow(workflow_id: uuid.UUID, ctx: Admin_):
    w = await _get(ctx.s, workflow_id, lock=True)
    w.status, w.updated_at = ("active" if w.live_version_id else "draft"), _now()
    audit(ctx.s, tenant_id=ctx.tenant_id, actor_type="user", actor_id=ctx.user.id, action="workflow.unarchived",
          entity_type="workflow", entity_id=w.id)
    await ctx.s.commit()
    return await _out(ctx.s, w)


@router.delete("/{workflow_id}", status_code=204)
async def delete_workflow(workflow_id: uuid.UUID, ctx: Admin_):
    """Soft delete (A2-7): run history keeps its versions; triggers stop; paused runs still finish."""
    w = await _get(ctx.s, workflow_id, lock=True)
    w.deleted_at, w.updated_at = _now(), _now()
    audit(ctx.s, tenant_id=ctx.tenant_id, actor_type="user", actor_id=ctx.user.id, action="workflow.deleted",
          entity_type="workflow", entity_id=w.id, changes={"name": w.name})
    await ctx.s.commit()


@router.put("/{workflow_id}/draft", response_model=WorkflowDetail)
async def save_draft(workflow_id: uuid.UUID, body: DraftIn, ctx: Admin_):
    w = await _get(ctx.s, workflow_id, lock=True)
    _loose_or_422(body.definition)
    w.draft_definition, w.draft_updated_at, w.updated_at = body.definition, _now(), _now()
    audit(ctx.s, tenant_id=ctx.tenant_id, actor_type="user", actor_id=ctx.user.id, action="workflow.draft_saved",
          entity_type="workflow", entity_id=w.id)
    await ctx.s.commit()
    return await _out(ctx.s, w, detail=True)


@router.post("/validate", response_model=ValidateOut)
async def validate_definition(body: DraftIn, ctx: Admin_):
    _, issues = validate_strict(body.definition, await validation_context(ctx.s))
    return ValidateOut(valid=not issues, issues=[Issue(**i.as_dict()) for i in issues])


@router.post("/{workflow_id}/publish", response_model=WorkflowOut)
async def publish(workflow_id: uuid.UUID, ctx: Admin_):
    """Lock, validate strictly, hash, create version N+1 (or reuse an identical one), repoint live (A3-9)."""
    w = await _get(ctx.s, workflow_id, lock=True)
    if w.status == "archived":
        raise conflict("archived", "unarchive the workflow before publishing")
    wf, issues = validate_strict(w.draft_definition, await validation_context(ctx.s))
    if issues:
        raise AppError(422, "invalid_definition", "the workflow is not valid yet", [i.as_dict() for i in issues])
    normalized = wf.model_dump(mode="json")
    h = definition_hash(normalized)
    existing = (await ctx.s.execute(select(WorkflowVersion).where(WorkflowVersion.workflow_id == w.id,
                                                                  WorkflowVersion.definition_hash == h)
                                    .order_by(WorkflowVersion.version_number.desc()))).scalars().first()
    if existing:
        version = existing
    else:
        last = (await ctx.s.execute(select(func.max(WorkflowVersion.version_number))
                                    .where(WorkflowVersion.workflow_id == w.id))).scalar() or 0
        version = WorkflowVersion(tenant_id=ctx.tenant_id, workflow_id=w.id, version_number=last + 1, definition=normalized,
                                  definition_hash=h, schema_version=normalized["schema_version"], published_by=ctx.user.id)
        ctx.s.add(version)
        await ctx.s.flush()
    w.draft_definition = normalized
    w.live_version_id, w.status, w.updated_at = version.id, "active", _now()
    audit(ctx.s, tenant_id=ctx.tenant_id, actor_type="user", actor_id=ctx.user.id, action="workflow.published",
          entity_type="workflow", entity_id=w.id, changes={"version": version.version_number})
    await ctx.s.commit()
    return await _out(ctx.s, w)


@router.get("/{workflow_id}/versions", response_model=list[VersionOut])
async def list_versions(workflow_id: uuid.UUID, ctx: Admin_):
    w = await _get(ctx.s, workflow_id)
    rows = (await ctx.s.execute(select(WorkflowVersion).where(WorkflowVersion.workflow_id == w.id)
                                .order_by(WorkflowVersion.version_number.desc()))).scalars().all()
    return [VersionOut(id=v.id, version_number=v.version_number, definition_hash=v.definition_hash,
                       published_by=v.published_by, published_at=v.published_at, is_live=v.id == w.live_version_id) for v in rows]


@router.get("/{workflow_id}/versions/{version_id}", response_model=VersionDetail)
async def get_version(workflow_id: uuid.UUID, version_id: uuid.UUID, ctx: Admin_):
    w = await _get(ctx.s, workflow_id)
    v = (await ctx.s.execute(select(WorkflowVersion).where(WorkflowVersion.id == version_id,
                                                           WorkflowVersion.workflow_id == w.id))).scalar_one_or_none()
    if v is None:
        raise not_found("version")
    return VersionDetail(id=v.id, version_number=v.version_number, definition_hash=v.definition_hash, published_by=v.published_by,
                         published_at=v.published_at, is_live=v.id == w.live_version_id, definition=v.definition)


@router.post("/{workflow_id}/rollback", response_model=WorkflowOut)
async def rollback(workflow_id: uuid.UUID, body: RollbackIn, ctx: Admin_):
    """Repoint the live version to an earlier published one. New runs use it; running ones keep their pin."""
    w = await _get(ctx.s, workflow_id, lock=True)
    v = (await ctx.s.execute(select(WorkflowVersion).where(WorkflowVersion.id == body.version_id,
                                                           WorkflowVersion.workflow_id == w.id))).scalar_one_or_none()
    if v is None:
        raise not_found("version")
    w.live_version_id, w.draft_definition, w.updated_at = v.id, v.definition, _now()
    if w.status == "draft":
        w.status = "active"
    audit(ctx.s, tenant_id=ctx.tenant_id, actor_type="user", actor_id=ctx.user.id, action="workflow.rolled_back",
          entity_type="workflow", entity_id=w.id, changes={"to_version": v.version_number})
    await ctx.s.commit()
    return await _out(ctx.s, w)
