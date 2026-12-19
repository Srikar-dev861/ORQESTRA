"""In-memory Deps for engine tests (no database, no network)."""
import uuid
from typing import Any


class FakeDeps:
    def __init__(self, http=None, secrets=None):
        self.run_id = str(uuid.uuid4())
        self.events: list[tuple] = []
        self.tasks: dict[str, dict] = {}
        self.http = http or (lambda m, u, h, b: {"status_code": 200, "body": {"ok": True}})
        self.secrets = secrets or {}
        self.requests: list[dict] = []
        self.fence_calls: list[str] = []

    async def check_fence(self, node_id: str) -> None:
        self.fence_calls.append(node_id)

    async def node_started(self, node_id, node_type, attempt, input):
        self.events.append(("start", node_id, attempt))

    async def node_finished(self, node_id, attempt, status, output=None, error=None):
        self.events.append(("finish", node_id, attempt, status))

    async def http_send(self, method, url, headers, body, timeout) -> dict:
        self.requests.append({"method": method, "url": url, "headers": headers, "body": body})
        r = self.http(method, url, headers, body)
        if isinstance(r, Exception):
            raise r
        return r

    async def get_secret(self, name: str) -> str:
        return self.secrets[name]

    async def ensure_task(self, node_id: str, spec: dict) -> dict:
        if node_id not in self.tasks:
            self.tasks[node_id] = {"id": str(uuid.uuid4()), **spec}
        return self.tasks[node_id]

    async def sleep(self, seconds: float) -> None:
        self.events.append(("sleep", seconds))

    def visited(self) -> list[str]:
        out = []
        for e in self.events:
            if e[0] == "finish" and e[1] not in out:
                out.append(e[1])
        return out
