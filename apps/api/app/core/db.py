"""Database engines and tenant context.

Every transaction on a tenant session runs `set_config('app.tenant_id', <id>, true)` first
(transaction-local). RLS policies read it through app.current_tenant(); with no tenant set,
policies match nothing, so a query that forgets the tenant returns zero rows instead of
another tenant's data.
"""
import uuid
from contextlib import asynccontextmanager
from contextvars import ContextVar
from typing import AsyncIterator

from sqlalchemy import event, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import Session

from .config import get_settings

_current_tenant: ContextVar[uuid.UUID | None] = ContextVar("current_tenant", default=None)


class TenantSession(Session):
    """Sync session class behind AsyncSession; applies the tenant at each transaction start."""


@event.listens_for(TenantSession, "after_begin")
def _apply_tenant(session: Session, _transaction, connection) -> None:
    tid = session.info.get("tenant_id") or _current_tenant.get()
    connection.execute(text("select set_config('app.tenant_id', :t, true)"), {"t": str(tid) if tid else ""})


_s = get_settings()
app_engine = create_async_engine(_s.database_url_app, pool_pre_ping=True, pool_size=10, max_overflow=10)
platform_engine = create_async_engine(_s.database_url_platform, pool_pre_ping=True, pool_size=5, max_overflow=5)

AppSession = async_sessionmaker(app_engine, expire_on_commit=False, sync_session_class=TenantSession)
PlatformSession = async_sessionmaker(platform_engine, expire_on_commit=False, sync_session_class=TenantSession)


@asynccontextmanager
async def tenant_session(tenant_id: uuid.UUID | None, *, platform: bool = False) -> AsyncIterator[AsyncSession]:
    """One transaction scoped to `tenant_id`. Commits on success, rolls back on error."""
    maker = PlatformSession if platform else AppSession
    async with maker() as s:
        s.info["tenant_id"] = tenant_id
        async with s.begin():
            yield s


@asynccontextmanager
async def platform_session() -> AsyncIterator[AsyncSession]:
    """Platform-level transaction with no tenant: sees platform tables and the tenants table only."""
    async with PlatformSession() as s:
        async with s.begin():
            yield s


@asynccontextmanager
async def tenant_scope(tenant_id: uuid.UUID):
    token = _current_tenant.set(tenant_id)
    try:
        yield
    finally:
        _current_tenant.reset(token)


async def check_runtime_roles() -> None:
    """Refuse to start if a runtime role could bypass RLS (owner of tables, superuser or BYPASSRLS)."""
    for eng in (app_engine, platform_engine):
        async with eng.connect() as c:
            row = (await c.execute(text(
                "select r.rolsuper, r.rolbypassrls, "
                "exists(select 1 from pg_tables where tableowner = current_user and schemaname='app') "
                "from pg_roles r where r.rolname = current_user"))).one()
            if any(row):
                raise RuntimeError(f"unsafe database role for runtime: {eng.url.username}")
