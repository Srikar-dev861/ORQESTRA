"""AI workflow assistant: chat that proposes a draft; a person accepts it into a normal draft (Area 8)."""
import datetime as dt
import logging
import uuid
from typing import Annotated, Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import select

from ..core.audit import audit
from ..core.config import get_settings
from ..core.deps import Admin_
from ..core.errors import AppError, conflict, not_found
from ..core.models import AiSession, Workflow
from ..core.redis import fixed_window
from ..core.security import new_token
from .model import ModelClient, get_model
from ..engine.validate import validate_loose
from .service import run_turn, tenant_context

router = APIRouter(prefix="/ai", tags=["ai"])
log = logging.getLogger("mint.ai")


class MessageOut(BaseModel):
    role: str
    text: str
    kind: str | None = None
    questions: list[str] = []
    issues: list[dict] = []
    at: str


class SessionOut(BaseModel):
    id: uuid.UUID
    status: str
    messages: list[MessageOut]
    draft_definition: dict[str, Any] | None
    created_at: dt.datetime


class SayIn(BaseModel):
    text: str = Field(min_length=1, max_length=4000)
    current_definition: dict[str, Any] | None = Field(
        default=None, description="The builder canvas as it is now. The assistant edits it instead of starting over.")


class AcceptIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)


class AcceptOut(BaseModel):
    workflow_id: uuid.UUID


def _out(a: AiSession) -> SessionOut:
    return SessionOut(id=a.id, status=a.status, messages=a.messages, draft_definition=a.draft_definition, created_at=a.created_at)


async def _mine(ctx, session_id: uuid.UUID, lock: bool = False, uid: uuid.UUID | None = None) -> AiSession:
    q = select(AiSession).where(AiSession.id == session_id, AiSession.user_id == (uid or ctx.user.id))
    a = (await ctx.s.execute(q.with_for_update() if lock else q)).scalar_one_or_none()
    if a is None:
        raise not_found("ai session")
    return a


def _now() -> str:
    return dt.datetime.now(dt.UTC).isoformat()


@router.post("/sessions", response_model=SessionOut, status_code=201)
async def start(ctx: Admin_):
    a = AiSession(tenant_id=ctx.tenant_id, user_id=ctx.user.id, messages=[])
    ctx.s.add(a)
    await ctx.s.commit()
    await ctx.s.refresh(a)
    return _out(a)


@router.get("/sessions/{session_id}", response_model=SessionOut)
async def get(session_id: uuid.UUID, ctx: Admin_):
    return _out(await _mine(ctx, session_id))


@router.post("/sessions/{session_id}/messages", response_model=SessionOut)
async def say(session_id: uuid.UUID, body: SayIn, ctx: Admin_, model: Annotated[ModelClient, Depends(get_model)]):
    uid = ctx.user.id
    allowed, retry = await fixed_window(f"ai:{uid}", get_settings().ai_turns_per_min)
    if not allowed:
        raise AppError(429, "rate_limited", f"too many AI requests; try again in {retry} s", {"retry_after": retry})
    a = await _mine(ctx, session_id)
    if a.status != "open":
        raise conflict("session_closed", "this conversation was already accepted or discarded")
    history = [*a.messages, {"role": "user", "text": body.text, "at": _now()}]
    draft = a.draft_definition
    if body.current_definition is not None and not validate_loose(body.current_definition):
        has_steps = any(n.get("type") != "trigger" for n in body.current_definition.get("nodes", []) if isinstance(n, dict))
        if has_steps:
            draft = body.current_definition  # the canvas wins: the person may have edited it since the last proposal
    ctx_text, vctx = await tenant_context(ctx.s)
    await ctx.s.rollback()  # do not hold a transaction open across the model call

    result = await run_turn(model, ctx_text, vctx, history, draft)
    log.info("ai turn session=%s kind=%s repairs=%d", session_id, result["kind"], result["repairs"])

    a = await _mine(ctx, session_id, lock=True, uid=uid)
    if a.status != "open":
        raise conflict("session_closed", "this conversation was already accepted or discarded")
    reply = {"role": "assistant", "text": result["message"], "kind": result["kind"], "questions": result["questions"],
             "issues": result["issues"], "at": _now()}
    a.messages = [*history, reply]
    if result["definition"] is not None:
        a.draft_definition = result["definition"]
    a.updated_at = dt.datetime.now(dt.UTC)
    await ctx.s.commit()
    await ctx.s.refresh(a)
    return _out(a)


@router.post("/sessions/{session_id}/accept", response_model=AcceptOut)
async def accept(session_id: uuid.UUID, body: AcceptIn, ctx: Admin_):
    """Saves the proposal as an unpublished draft. Publishing still goes through strict validation."""
    a = await _mine(ctx, session_id, lock=True)
    if a.status != "open" or not a.draft_definition:
        raise conflict("nothing_to_accept", "there is no valid workflow proposal to accept")
    if (await ctx.s.execute(select(Workflow.id).where(Workflow.name == body.name, Workflow.deleted_at.is_(None)))).first():
        raise conflict("name_taken", "a workflow with this name already exists")
    w = Workflow(tenant_id=ctx.tenant_id, name=body.name, draft_definition=a.draft_definition,
                 draft_updated_at=dt.datetime.now(dt.UTC), trigger_token=new_token(24), created_by=ctx.user.id)
    ctx.s.add(w)
    await ctx.s.flush()
    a.status = "accepted"
    audit(ctx.s, tenant_id=ctx.tenant_id, actor_type="user", actor_id=ctx.user.id, action="ai.draft_accepted",
          entity_type="workflow", entity_id=w.id, changes={"name": w.name, "ai_session_id": str(a.id)})
    await ctx.s.commit()
    return AcceptOut(workflow_id=w.id)


@router.post("/sessions/{session_id}/discard", response_model=SessionOut)
async def discard(session_id: uuid.UUID, ctx: Admin_):
    a = await _mine(ctx, session_id, lock=True)
    if a.status == "open":
        a.status = "discarded"
        await ctx.s.commit()
        await ctx.s.refresh(a)
    return _out(a)
