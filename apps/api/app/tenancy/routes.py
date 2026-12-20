import datetime as dt
import uuid
from typing import Literal
from zoneinfo import ZoneInfo, available_timezones

from fastapi import APIRouter, Query
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select

from ..core.audit import audit
from ..core.crypto import encrypt
from ..core.deps import Admin_, Platform_, set_tenant
from ..core.errors import AppError, conflict, not_found
from ..core.models import AuditLog, Tenant, TenantSecret, TenantSettings
from ..core.security import new_token
from ..identity.routes import UserCreateIn, UserOut, create_user_in_tenant, user_out
from ..runtime.queue import enqueue

router = APIRouter(tags=["tenancy"])
SIGNING_SECRET_OVERLAP = dt.timedelta(hours=24)


class TenantOut(BaseModel):
    id: uuid.UUID
    name: str
    slug: str
    status: str
    rate_limit_per_min: int
    max_concurrent_runs: int
    created_at: dt.datetime


class TenantCreateIn(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    slug: str = Field(pattern=r"^[a-z0-9-]{3,40}$")
    timezone: str = "UTC"
    rate_limit_per_min: int = Field(default=60, ge=1, le=100000)
    max_concurrent_runs: int = Field(default=10, ge=1, le=1000)
    admin: UserCreateIn

    @field_validator("timezone")
    @classmethod
    def _tz(cls, v: str) -> str:
        if v not in available_timezones():
            raise ValueError("unknown timezone")
        return v


class TenantPatchIn(BaseModel):
    rate_limit_per_min: int | None = Field(default=None, ge=1, le=100000)
    max_concurrent_runs: int | None = Field(default=None, ge=1, le=1000)


def tenant_out(t: Tenant) -> TenantOut:
    return TenantOut(id=t.id, name=t.name, slug=t.slug, status=t.status, rate_limit_per_min=t.rate_limit_per_min,
                     max_concurrent_runs=t.max_concurrent_runs, created_at=t.created_at)


async def _get_tenant(s, tenant_id: uuid.UUID, lock: bool = False) -> Tenant:
    q = select(Tenant).where(Tenant.id == tenant_id)
    if lock:
        q = q.with_for_update()
    t = (await s.execute(q)).scalar_one_or_none()
    if t is None or t.status == "deleted":
        raise not_found("tenant")
    return t


# ----------------------------- platform (super admin) -----------------------------

@router.get("/platform/tenants", response_model=list[TenantOut])
async def list_tenants(ctx: Platform_):
    rows = (await ctx.s.execute(select(Tenant).where(Tenant.status != "deleted").order_by(Tenant.created_at))).scalars()
    return [tenant_out(t) for t in rows]


@router.post("/platform/tenants", response_model=TenantOut, status_code=201)
async def create_tenant(body: TenantCreateIn, ctx: Platform_):
    if (await ctx.s.execute(select(Tenant.id).where(Tenant.slug == body.slug))).first():
        raise conflict("slug_taken", "slug already in use")
    t = Tenant(name=body.name, slug=body.slug, rate_limit_per_min=body.rate_limit_per_min,
               max_concurrent_runs=body.max_concurrent_runs)
    ctx.s.add(t)
    await ctx.s.flush()
    await set_tenant(ctx.s, t.id)
    ctx.s.add(TenantSettings(tenant_id=t.id, timezone=body.timezone))
    ctx.s.add(TenantSecret(tenant_id=t.id, purpose="inbound_signing", name="webhook_signing", value_enc=encrypt(new_token(32))))
    audit(ctx.s, tenant_id=t.id, actor_type="platform", actor_id=ctx.admin.id, action="tenant.created",
          entity_type="tenant", entity_id=t.id, changes={"name": t.name, "slug": t.slug})
    await create_user_in_tenant(ctx.s, t.id, body.admin.model_copy(update={"role": "org_admin"}),
                                actor_type="platform", actor_id=ctx.admin.id)
    await ctx.s.commit()
    return tenant_out(t)


async def _transition(ctx, tenant_id: uuid.UUID, frm: set[str], to: str, action: str) -> Tenant:
    t = await _get_tenant(ctx.s, tenant_id, lock=True)
    if t.status not in frm:
        raise conflict("invalid_transition", f"cannot change tenant from {t.status} to {to}")
    t.status, t.status_changed_at, t.status_changed_by = to, dt.datetime.now(dt.UTC), ctx.admin.id
    await set_tenant(ctx.s, t.id)
    audit(ctx.s, tenant_id=t.id, actor_type="platform", actor_id=ctx.admin.id, action=action, entity_type="tenant", entity_id=t.id)
    await ctx.s.commit()
    return t


@router.post("/platform/tenants/{tenant_id}/suspend", response_model=TenantOut)
async def suspend_tenant(tenant_id: uuid.UUID, ctx: Platform_):
    return tenant_out(await _transition(ctx, tenant_id, {"active"}, "suspended", "tenant.suspended"))


@router.post("/platform/tenants/{tenant_id}/reactivate", response_model=TenantOut)
async def reactivate_tenant(tenant_id: uuid.UUID, ctx: Platform_):
    t = await _transition(ctx, tenant_id, {"suspended"}, "active", "tenant.reactivated")
    await enqueue("sweep")  # pick up suspended runs promptly
    return tenant_out(t)


@router.delete("/platform/tenants/{tenant_id}", response_model=TenantOut, status_code=202)
async def delete_tenant(tenant_id: uuid.UUID, ctx: Platform_):
    t = await _transition(ctx, tenant_id, {"active", "suspended"}, "deleting",
                          "tenant.delete_requested")
    await enqueue("purge_tenant", str(t.id), _job_id=f"purge:{t.id}")
    return tenant_out(t)


@router.patch("/platform/tenants/{tenant_id}", response_model=TenantOut)
async def patch_tenant(tenant_id: uuid.UUID, body: TenantPatchIn, ctx: Platform_):
    t = await _get_tenant(ctx.s, tenant_id, lock=True)
    await set_tenant(ctx.s, t.id)
    if body.rate_limit_per_min is not None and body.rate_limit_per_min != t.rate_limit_per_min:
        old, t.rate_limit_per_min = t.rate_limit_per_min, body.rate_limit_per_min
        audit(ctx.s, tenant_id=t.id, actor_type="platform", actor_id=ctx.admin.id, action="tenant.rate_limit_changed",
              entity_type="tenant", entity_id=t.id, changes={"from": old, "to": body.rate_limit_per_min})
    if body.max_concurrent_runs is not None and body.max_concurrent_runs != t.max_concurrent_runs:
        old, t.max_concurrent_runs = t.max_concurrent_runs, body.max_concurrent_runs
        audit(ctx.s, tenant_id=t.id, actor_type="platform", actor_id=ctx.admin.id, action="tenant.run_quota_changed",
              entity_type="tenant", entity_id=t.id, changes={"from": old, "to": body.max_concurrent_runs})
    await ctx.s.commit()
    return tenant_out(t)


@router.post("/platform/tenants/{tenant_id}/users", response_model=UserOut, status_code=201)
async def platform_create_user(tenant_id: uuid.UUID, body: UserCreateIn, ctx: Platform_):
    t = await _get_tenant(ctx.s, tenant_id)
    if t.status == "deleting":
        raise conflict("tenant_deleting", "tenant is being deleted")
    await set_tenant(ctx.s, t.id)
    u = await create_user_in_tenant(ctx.s, t.id, body, actor_type="platform", actor_id=ctx.admin.id)
    await ctx.s.commit()
    return user_out(u)


# ----------------------------- tenant settings (org admin) -----------------------------

class SettingsOut(BaseModel):
    timezone: str
    rate_limit_per_min: int
    trigger_base_url: str


class SettingsPatchIn(BaseModel):
    timezone: str

    @field_validator("timezone")
    @classmethod
    def _tz(cls, v: str) -> str:
        if v not in available_timezones():
            raise ValueError("unknown timezone")
        return v


class SecretOut(BaseModel):
    name: str
    purpose: str
    created_at: dt.datetime
    rotated_at: dt.datetime | None
    revoked_at: dt.datetime | None
    previous_valid_until: dt.datetime | None


class SecretRevealOut(BaseModel):
    name: str
    value: str
    note: str = "Shown once. Store it now; it cannot be retrieved again."


class CredentialIn(BaseModel):
    value: str = Field(min_length=1, max_length=4000)


@router.get("/settings", response_model=SettingsOut)
async def get_settings_(ctx: Admin_):
    from ..core.config import get_settings
    st = (await ctx.s.execute(select(TenantSettings))).scalar_one()
    t = (await ctx.s.execute(select(Tenant).where(Tenant.id == ctx.tenant_id))).scalar_one()
    return SettingsOut(timezone=st.timezone, rate_limit_per_min=t.rate_limit_per_min,
                       trigger_base_url=f"{get_settings().public_base_url}/api/hooks/")


@router.patch("/settings", response_model=SettingsOut)
async def patch_settings(body: SettingsPatchIn, ctx: Admin_):
    st = (await ctx.s.execute(select(TenantSettings).with_for_update())).scalar_one()
    old = st.timezone
    st.timezone, st.updated_at, st.updated_by = body.timezone, dt.datetime.now(dt.UTC), ctx.user.id
    audit(ctx.s, tenant_id=ctx.tenant_id, actor_type="user", actor_id=ctx.user.id, action="settings.updated",
          entity_type="tenant_settings", changes={"timezone": {"from": old, "to": body.timezone}})
    await ctx.s.commit()
    return await get_settings_(ctx)


@router.get("/settings/secrets", response_model=list[SecretOut])
async def list_secrets(ctx: Admin_):
    rows = (await ctx.s.execute(select(TenantSecret).order_by(TenantSecret.purpose, TenantSecret.name))).scalars()
    return [SecretOut(name=r.name, purpose=r.purpose, created_at=r.created_at, rotated_at=r.rotated_at,
                      revoked_at=r.revoked_at, previous_valid_until=r.previous_valid_until) for r in rows]


@router.post("/settings/secrets/webhook_signing/rotate", response_model=SecretRevealOut)
async def rotate_signing_secret(ctx: Admin_):
    sec = (await ctx.s.execute(select(TenantSecret).where(TenantSecret.purpose == "inbound_signing").with_for_update())).scalar_one()
    value = new_token(32)
    now = dt.datetime.now(dt.UTC)
    sec.previous_value_enc, sec.previous_valid_until = sec.value_enc, now + SIGNING_SECRET_OVERLAP
    sec.value_enc, sec.rotated_at, sec.rotated_by = encrypt(value), now, ctx.user.id
    audit(ctx.s, tenant_id=ctx.tenant_id, actor_type="user", actor_id=ctx.user.id, action="secret.rotated",
          entity_type="tenant_secret", entity_id=sec.id, changes={"name": sec.name})
    await ctx.s.commit()
    return SecretRevealOut(name=sec.name, value=value)


@router.put("/settings/credentials/{name}", response_model=SecretOut)
async def set_credential(name: str, body: CredentialIn, ctx: Admin_):
    import re
    if not re.fullmatch(r"[a-z][a-z0-9_]{1,40}", name) or name == "webhook_signing":
        raise AppError(422, "validation_error", "credential name must be lower_snake_case")
    sec = (await ctx.s.execute(select(TenantSecret).where(TenantSecret.name == name).with_for_update())).scalar_one_or_none()
    now = dt.datetime.now(dt.UTC)
    if sec is None:
        sec = TenantSecret(tenant_id=ctx.tenant_id, purpose="credential", name=name)
        ctx.s.add(sec)
    elif sec.purpose != "credential":
        raise conflict("name_taken", "name is used by a signing secret")
    sec.value_enc, sec.rotated_at, sec.revoked_at, sec.rotated_by = encrypt(body.value), now, None, ctx.user.id
    await ctx.s.flush()
    audit(ctx.s, tenant_id=ctx.tenant_id, actor_type="user", actor_id=ctx.user.id, action="credential.set",
          entity_type="tenant_secret", entity_id=sec.id, changes={"name": name})
    await ctx.s.commit()
    await ctx.s.refresh(sec)
    return SecretOut(name=sec.name, purpose=sec.purpose, created_at=sec.created_at, rotated_at=sec.rotated_at,
                     revoked_at=sec.revoked_at, previous_valid_until=None)


@router.post("/settings/credentials/{name}/revoke", status_code=204)
async def revoke_credential(name: str, ctx: Admin_):
    sec = (await ctx.s.execute(select(TenantSecret).where(TenantSecret.name == name, TenantSecret.purpose == "credential")
                               .with_for_update())).scalar_one_or_none()
    if sec is None:
        raise not_found("credential")
    sec.value_enc, sec.revoked_at = None, dt.datetime.now(dt.UTC)
    audit(ctx.s, tenant_id=ctx.tenant_id, actor_type="user", actor_id=ctx.user.id, action="credential.revoked",
          entity_type="tenant_secret", entity_id=sec.id, changes={"name": name})
    await ctx.s.commit()


# ----------------------------- audit log -----------------------------

class AuditOut(BaseModel):
    id: int
    actor_type: str
    actor_id: uuid.UUID | None
    action: str
    entity_type: str
    entity_id: uuid.UUID | None
    changes: dict
    created_at: dt.datetime


class AuditPage(BaseModel):
    items: list[AuditOut]
    next_before_id: int | None


@router.get("/audit", response_model=AuditPage)
async def list_audit(ctx: Admin_, action: str | None = None, entity_type: str | None = None,
                     actor_id: uuid.UUID | None = None, since: dt.datetime | None = None, until: dt.datetime | None = None,
                     before_id: int | None = None, limit: int = Query(50, ge=1, le=200)):
    q = select(AuditLog).order_by(AuditLog.id.desc()).limit(limit + 1)
    if action:
        q = q.where(AuditLog.action == action)
    if entity_type:
        q = q.where(AuditLog.entity_type == entity_type)
    if actor_id:
        q = q.where(AuditLog.actor_id == actor_id)
    if since:
        q = q.where(AuditLog.created_at >= since)
    if until:
        q = q.where(AuditLog.created_at < until)
    if before_id:
        q = q.where(AuditLog.id < before_id)
    rows = (await ctx.s.execute(q)).scalars().all()
    items = [AuditOut(id=r.id, actor_type=r.actor_type, actor_id=r.actor_id, action=r.action, entity_type=r.entity_type,
                      entity_id=r.entity_id, changes=r.changes, created_at=r.created_at) for r in rows[:limit]]
    return AuditPage(items=items, next_before_id=items[-1].id if len(rows) > limit else None)
