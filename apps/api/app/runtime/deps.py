"""Real side effects for the engine (the `Deps` protocol), bound to one claimed run.

Every write runs in its own short tenant-scoped transaction that first locks the run row and
checks the claim epoch, so a worker that lost its claim cannot change anything (A2-16)."""
import asyncio
import datetime as dt
import logging
import uuid
from contextlib import asynccontextmanager
from typing import Any

from sqlalchemy import select, text
from sqlalchemy.dialects.postgresql import insert

from ..core.config import get_settings
from ..core.crypto import decrypt
from ..core.db import tenant_session
from ..core.models import HumanTask, NodeRun, Notification, TaskType, Tenant, TenantSecret, User, WorkflowRun
from ..core.mailer import send_email
from . import http

log = logging.getLogger("mint.runtime")


class Fenced(Exception):
    """This worker no longer owns the run (another worker claimed it, or it was cancelled)."""


class Suspended(Exception):
    """The tenant was suspended: stop at this node boundary (A4-8, A4-10)."""


def _now() -> dt.datetime:
    return dt.datetime.now(dt.UTC)


class RunDeps:
    def __init__(self, tenant_id: uuid.UUID, run_id: uuid.UUID, epoch: int):
        self.tenant_id, self.run_uuid, self.epoch = tenant_id, run_id, epoch
        self.run_id = str(run_id)

    @asynccontextmanager
    async def _owned(self):
        async with tenant_session(self.tenant_id) as s:
            row = (await s.execute(select(WorkflowRun.status, WorkflowRun.claim_epoch)
                                   .where(WorkflowRun.id == self.run_uuid).with_for_update())).one_or_none()
            if row is None or row.claim_epoch != self.epoch or row.status != "running":
                raise Fenced(f"run {self.run_id} is no longer owned by this worker")
            yield s

    async def check_fence(self, node_id: str) -> None:
        async with self._owned() as s:
            status = (await s.execute(select(Tenant.status).where(Tenant.id == self.tenant_id))).scalar_one_or_none()
            if status != "active":
                raise Suspended(f"tenant is {status}")
            await s.execute(text("UPDATE app.workflow_runs SET heartbeat_at = now(), updated_at = now() WHERE id = :id"),
                            {"id": self.run_uuid})

    async def node_started(self, node_id: str, node_type: str, attempt: int, input: Any) -> None:
        async with self._owned() as s:
            stmt = insert(NodeRun).values(tenant_id=self.tenant_id, run_id=self.run_uuid, node_id=node_id, node_type=node_type,
                                          attempt=attempt, status="running", input=input, started_at=_now())
            await s.execute(stmt.on_conflict_do_update(
                index_elements=["run_id", "node_id", "attempt"],
                set_={"status": "running", "input": input, "started_at": _now(), "finished_at": None, "error": None}))

    async def node_finished(self, node_id: str, attempt: int, status: str, output: Any = None, error: Any = None) -> None:
        async with self._owned() as s:
            await s.execute(text("UPDATE app.node_runs SET status = :st, output = CAST(:out AS jsonb), "
                                 "error = CAST(:err AS jsonb), finished_at = now() "
                                 "WHERE run_id = :r AND node_id = :n AND attempt = :a"),
                            {"st": status, "out": _json(output), "err": _json(error), "r": self.run_uuid, "n": node_id, "a": attempt})

    async def http_send(self, method: str, url: str, headers: dict, body: Any, timeout: float) -> dict:
        return await http.send(method, url, headers, body, timeout)

    async def get_secret(self, name: str) -> str:
        async with tenant_session(self.tenant_id) as s:
            sec = (await s.execute(select(TenantSecret).where(TenantSecret.name == name,
                                                              TenantSecret.purpose == "credential"))).scalar_one_or_none()
        if sec is None or sec.value_enc is None:
            raise LookupError(f"credential '{name}' is missing or revoked")
        return decrypt(sec.value_enc)

    async def ensure_task(self, node_id: str, spec: dict) -> dict:
        """One task per (run, node). Creates it, its waiting node row and the assignee's notification once,
        then emails the assignee after the transaction commits."""
        mail = None
        async with self._owned() as s:
            existing = (await s.execute(select(HumanTask).where(HumanTask.run_id == self.run_uuid,
                                                                HumanTask.node_id == node_id))).scalar_one_or_none()
            if existing:
                return {"id": str(existing.id)}
            tt = (await s.execute(select(TaskType).where(TaskType.id == uuid.UUID(spec["task_type_id"])))).scalar_one()
            assignee = None
            try:
                cand = uuid.UUID(str(spec["assignee"])) if spec.get("assignee") else None
            except ValueError:
                cand = None
            if cand:
                u = (await s.execute(select(User).where(User.id == cand, User.is_active))).scalar_one_or_none()
                assignee = u.id if u else None  # unknown or inactive: unassigned, admin reassigns (A2-11)
            task = HumanTask(tenant_id=self.tenant_id, run_id=self.run_uuid, node_id=node_id, task_type_id=tt.id,
                             assignee_user_id=assignee, title=spec["title"] or tt.name, field_schema_snapshot=tt.field_schema,
                             lg_interrupt_id=f"{self.run_id}:{node_id}", status="open")
            s.add(task)
            await s.flush()
            stmt = insert(NodeRun).values(tenant_id=self.tenant_id, run_id=self.run_uuid, node_id=node_id, node_type="task",
                                          attempt=1, status="waiting",
                                          input={**spec, "task_id": str(task.id), "resolved_assignee": str(assignee) if assignee else None})
            await s.execute(stmt.on_conflict_do_update(index_elements=["run_id", "node_id", "attempt"],
                                                       set_={"status": "waiting"}))
            if assignee:
                mail = await notify_task(s, self.tenant_id, task, assignee)
            result = {"id": str(task.id)}
        if mail:
            await send_email(**mail)
        return result

    async def sleep(self, seconds: float) -> None:
        await asyncio.sleep(seconds)


async def notify_task(s, tenant_id: uuid.UUID, task: HumanTask, user_id: uuid.UUID) -> dict | None:
    """Saves the in-app notification once per (task, user). Returns the email to send after commit,
    or None when this assignment was already notified."""
    link = f"{get_settings().app_base_url}/tasks/{task.id}"
    stmt = insert(Notification).values(tenant_id=tenant_id, user_id=user_id, kind="task_assigned",
                                       dedupe_key=f"task_assigned:{task.id}:{user_id}",
                                       payload={"task_id": str(task.id), "title": task.title, "link": f"/tasks/{task.id}"})
    created = (await s.execute(stmt.on_conflict_do_nothing(index_elements=["tenant_id", "dedupe_key"])
                               .returning(Notification.id))).first()
    if created is None:
        return None
    user = (await s.execute(select(User).where(User.id == user_id))).scalar_one()
    return {"to": user.email, "subject": f"Task assigned: {task.title}",
            "text": f"Hi {user.display_name},\n\nA task is waiting for you in ORQESTRA:\n\n  {task.title}\n\n"
                    f"Open it here: {link}\n"}


def _json(v: Any) -> str | None:
    import json
    return None if v is None else json.dumps(v, default=str)
