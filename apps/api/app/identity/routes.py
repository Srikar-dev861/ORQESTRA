import datetime as dt
import uuid
from typing import Literal

from fastapi import APIRouter
from typing import Annotated

from pydantic import BaseModel, Field, StringConstraints
from sqlalchemy import func, select, text

from ..core.audit import audit
from ..core.db import AppSession, platform_session
from ..core.deps import Admin_, Platform_, Tenant_, set_tenant
from ..core.errors import AppError, conflict, not_found
from ..core.models import PlatformAdmin, Tenant, TenantSettings, User
from ..core.security import hash_password, issue_token, verify_password

router = APIRouter(tags=["auth & users"])
# Plain pattern check; reserved domains like .test and .local are allowed for demo data.
EmailStr = Annotated[str, StringConstraints(pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$", max_length=254, strip_whitespace=True)]


class LoginIn(BaseModel):
    org_slug: str = Field(min_length=3, max_length=40)
    email: EmailStr
    password: str = Field(min_length=1, max_length=200)


class PlatformLoginIn(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=200)


class TokenOut(BaseModel):
    access_token: str
    token_type: str = "bearer"


class UserOut(BaseModel):
    id: uuid.UUID
    email: str
    display_name: str
    role: str
    is_active: bool
    created_at: dt.datetime


class MeOut(BaseModel):
    user: UserOut
    tenant_id: uuid.UUID
    tenant_name: str
    tenant_slug: str
    timezone: str


class UserCreateIn(BaseModel):
    email: EmailStr
    display_name: str = Field(min_length=1, max_length=80)
    password: str = Field(min_length=8, max_length=200)
    role: Literal["org_admin", "org_user"] = "org_user"


class DirectoryEntry(BaseModel):
    id: uuid.UUID
    display_name: str
    role: str


def user_out(u: User) -> UserOut:
    return UserOut(id=u.id, email=u.email, display_name=u.display_name, role=u.role, is_active=u.is_active,
                   created_at=u.created_at)


BAD_LOGIN = AppError(401, "invalid_credentials", "invalid organisation, email or password")


@router.post("/auth/login", response_model=TokenOut)
async def login(body: LoginIn):
    async with AppSession() as s:
        row = (await s.execute(text("select * from app.lookup_login(:slug, :email)"),
                               {"slug": body.org_slug, "email": body.email})).mappings().first()
    ok = verify_password(body.password, row["password_hash"] if row else None)
    if not row or not ok or not row["is_active"]:
        raise BAD_LOGIN
    if row["tenant_status"] != "active":
        raise AppError(403, "tenant_inactive", f"organisation is {row['tenant_status']}")
    return TokenOut(access_token=issue_token(sub=row["user_id"], aud="tenant", tenant_id=row["tenant_id"], role=row["role"]))


@router.post("/platform/auth/login", response_model=TokenOut)
async def platform_login(body: PlatformLoginIn):
    async with platform_session() as s:
        a = (await s.execute(select(PlatformAdmin).where(func.lower(PlatformAdmin.email) == body.email.lower()))).scalar_one_or_none()
    if not verify_password(body.password, a.password_hash if a else None) or not a or not a.is_active:
        raise AppError(401, "invalid_credentials", "invalid email or password")
    return TokenOut(access_token=issue_token(sub=a.id, aud="platform"))


@router.get("/me", response_model=MeOut)
async def me(ctx: Tenant_):
    t = (await ctx.s.execute(select(Tenant).where(Tenant.id == ctx.tenant_id))).scalar_one()
    st = (await ctx.s.execute(select(TenantSettings))).scalar_one()
    return MeOut(user=user_out(ctx.user), tenant_id=t.id, tenant_name=t.name, tenant_slug=t.slug, timezone=st.timezone)


@router.get("/users", response_model=list[UserOut])
async def list_users(ctx: Admin_):
    rows = (await ctx.s.execute(select(User).order_by(User.created_at))).scalars().all()
    return [user_out(u) for u in rows]


@router.get("/users/directory", response_model=list[DirectoryEntry])
async def user_directory(ctx: Tenant_):
    """Active users of the caller's tenant, for user pickers."""
    rows = (await ctx.s.execute(select(User).where(User.is_active).order_by(User.display_name))).scalars().all()
    return [DirectoryEntry(id=u.id, display_name=u.display_name, role=u.role) for u in rows]


async def create_user_in_tenant(s, tenant_id: uuid.UUID, body: UserCreateIn, *, actor_type: str, actor_id: uuid.UUID) -> User:
    exists = (await s.execute(select(User.id).where(func.lower(User.email) == body.email.lower()))).first()
    if exists:
        raise conflict("email_taken", "a user with this email already exists in this organisation")
    u = User(tenant_id=tenant_id, email=body.email.lower(), display_name=body.display_name,
             password_hash=hash_password(body.password), role=body.role,
             created_by_type="platform" if actor_type == "platform" else "user", created_by=actor_id)
    s.add(u)
    await s.flush()
    audit(s, tenant_id=tenant_id, actor_type=actor_type, actor_id=actor_id, action="user.created",
          entity_type="user", entity_id=u.id, changes={"email": u.email, "role": u.role})
    return u


@router.post("/users", response_model=UserOut, status_code=201)
async def create_user(body: UserCreateIn, ctx: Admin_):
    u = await create_user_in_tenant(ctx.s, ctx.tenant_id, body, actor_type="user", actor_id=ctx.user.id)
    await ctx.s.commit()
    return user_out(u)


@router.post("/users/{user_id}/deactivate", response_model=UserOut)
async def deactivate_user(user_id: uuid.UUID, ctx: Admin_):
    u = (await ctx.s.execute(select(User).where(User.id == user_id).with_for_update())).scalar_one_or_none()
    if u is None:
        raise not_found("user")
    if not u.is_active:
        return user_out(u)
    if u.role == "org_admin":
        # Lock all active admins so two concurrent deactivations cannot remove the last one.
        admins = (await ctx.s.execute(select(User.id).where(User.role == "org_admin", User.is_active).with_for_update())).all()
        if len(admins) <= 1:
            raise conflict("last_admin", "cannot deactivate the last active organisation admin")
    u.is_active = False
    u.deactivated_at = dt.datetime.now(dt.UTC)
    u.deactivated_by = ctx.user.id
    audit(ctx.s, tenant_id=ctx.tenant_id, actor_type="user", actor_id=ctx.user.id, action="user.deactivated",
          entity_type="user", entity_id=u.id)
    await ctx.s.commit()
    return user_out(u)
