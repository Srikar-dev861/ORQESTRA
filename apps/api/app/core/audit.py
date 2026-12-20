import uuid
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from .models import AuditLog

# Fixed list of audited actions (A2-5, narrowed by A5-8). Values of secrets never appear in `changes`.
ACTIONS = {
    "tenant.created", "tenant.suspended", "tenant.reactivated", "tenant.delete_requested", "tenant.rate_limit_changed", "tenant.run_quota_changed",
    "user.created", "user.deactivated", "settings.updated", "secret.rotated", "credential.set", "credential.revoked",
    "workflow.created", "workflow.renamed", "workflow.duplicated", "workflow.archived", "workflow.unarchived",
    "workflow.deleted", "workflow.draft_saved", "workflow.published", "workflow.rolled_back",
    "task_type.created", "task_type.updated", "task_type.archived",
    "task.completed", "task.rejected", "task.reassigned", "ai.draft_accepted",
}


def audit(s: AsyncSession, *, tenant_id: uuid.UUID, actor_type: str, actor_id: uuid.UUID | None, action: str,
          entity_type: str, entity_id: uuid.UUID | None = None, changes: dict[str, Any] | None = None) -> None:
    assert action in ACTIONS, action
    s.add(AuditLog(tenant_id=tenant_id, actor_type=actor_type, actor_id=actor_id, action=action,
                   entity_type=entity_type, entity_id=entity_id, changes=changes or {}))
