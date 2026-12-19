import hashlib
import json
import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..core.models import TaskType, TenantSecret, User
from ..engine.validate import ValidationContext


def definition_hash(defn: dict) -> str:
    return hashlib.sha256(json.dumps(defn, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


async def validation_context(s: AsyncSession) -> ValidationContext:
    """Tenant-scoped facts the strict validator needs (RLS limits every query to the current tenant)."""
    tts = (await s.execute(select(TaskType.id).where(TaskType.archived_at.is_(None)))).scalars().all()
    users = (await s.execute(select(User.id).where(User.is_active))).scalars().all()
    creds = (await s.execute(select(TenantSecret.name).where(TenantSecret.purpose == "credential",
                                                             TenantSecret.revoked_at.is_(None)))).scalars().all()
    return ValidationContext(task_type_ids={str(i) for i in tts}, active_user_ids={str(i) for i in users},
                             credential_names=set(creds))


def is_uuid(v: str) -> bool:
    try:
        uuid.UUID(v)
        return True
    except (ValueError, TypeError):
        return False
