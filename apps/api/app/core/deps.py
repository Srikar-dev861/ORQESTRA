"""Request authentication. The tenant comes only from the verified token, never from the client."""
import uuid
from dataclasses import dataclass
from typing import Annotated, AsyncIterator

import jwt
from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from .db import AppSession, PlatformSession
from .errors import AppError
from .models import PlatformAdmin, Tenant, User
from .security import decode_token

_bearer = HTTPBearer(auto_error=False)


def _unauth(msg: str = "authentication required") -> AppError:
    return AppError(401, "unauthorized", msg)


@dataclass
class TenantCtx:
    s: AsyncSession
    user: User
    tenant_id: uuid.UUID

    @property
    def is_admin(self) -> bool:
        return self.user.role == "org_admin"


@dataclass
class PlatformCtx:
    s: AsyncSession
    admin: PlatformAdmin


def _claims(cred: HTTPAuthorizationCredentials | None, aud: str) -> dict:
    if cred is None:
        raise _unauth()
    try:
        return decode_token(cred.credentials, aud)
    except jwt.PyJWTError:
        raise _unauth("invalid or expired token")


async def tenant_ctx(cred: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)]) -> AsyncIterator[TenantCtx]:
    c = _claims(cred, "tenant")
    tid, uid = uuid.UUID(c["tid"]), uuid.UUID(c["sub"])
    async with AppSession() as s:
        s.info["tenant_id"] = tid
        user = (await s.execute(select(User).where(User.id == uid))).scalar_one_or_none()
        tenant = (await s.execute(select(Tenant).where(Tenant.id == tid))).scalar_one_or_none()
        if user is None or tenant is None or not user.is_active:
            raise _unauth("account is not active")
        if tenant.status != "active":
            raise AppError(403, "tenant_inactive", f"organisation is {tenant.status}")
        yield TenantCtx(s=s, user=user, tenant_id=tid)


async def admin_ctx(ctx: Annotated[TenantCtx, Depends(tenant_ctx)]) -> TenantCtx:
    if not ctx.is_admin:
        raise AppError(403, "forbidden", "organisation admin only")
    return ctx


async def platform_ctx(cred: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)]) -> AsyncIterator[PlatformCtx]:
    c = _claims(cred, "platform")
    async with PlatformSession() as s:
        s.info["tenant_id"] = None
        admin = (await s.execute(select(PlatformAdmin).where(PlatformAdmin.id == uuid.UUID(c["sub"])))).scalar_one_or_none()
        if admin is None or not admin.is_active:
            raise _unauth("account is not active")
        yield PlatformCtx(s=s, admin=admin)


async def set_tenant(s: AsyncSession, tenant_id: uuid.UUID) -> None:
    """Switch the current transaction to a tenant (platform code acting inside one tenant)."""
    await s.execute(text("select set_config('app.tenant_id', :t, true)"), {"t": str(tenant_id)})


def client_ip(request: Request, trusted: list[str]) -> str:
    peer = request.client.host if request.client else "0.0.0.0"
    if peer in trusted:
        fwd = request.headers.get("x-forwarded-for", "")
        if fwd:
            return fwd.split(",")[-1].strip() or peer
    return peer


Tenant_ = Annotated[TenantCtx, Depends(tenant_ctx)]
Admin_ = Annotated[TenantCtx, Depends(admin_ctx)]
Platform_ = Annotated[PlatformCtx, Depends(platform_ctx)]
