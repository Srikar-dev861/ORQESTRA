"""Compile a WorkflowDefinition into a LangGraph StateGraph (A3-10).

Pure engine code: no database, no HTTP. Every side effect goes through `deps`
(passed per run in config["configurable"]["deps"]), so this module is unit-testable
with fakes and the runtime supplies the real implementations."""
import asyncio
from typing import Annotated, Any, Protocol, TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt

from .conditions import evaluate
from .definition import WorkflowDefinition
from .templates import render
from .validate import next_node

MAX_STATE_BODY = 64 * 1024


def merge(a: dict | None, b: dict | None) -> dict:
    return {**(a or {}), **(b or {})}


class RunState(TypedDict):
    trigger: dict
    nodes: Annotated[dict, merge]


class NodeFailed(Exception):
    """The run cannot continue (e.g. webhook failed with on_failure=halt)."""

    def __init__(self, node_id: str, error: dict):
        super().__init__(f"{node_id}: {error.get('message')}")
        self.node_id, self.error = node_id, error


class Deps(Protocol):
    run_id: str
    async def check_fence(self, node_id: str) -> None: ...
    async def node_started(self, node_id: str, node_type: str, attempt: int, input: Any) -> None: ...
    async def node_finished(self, node_id: str, attempt: int, status: str, output: Any = None, error: Any = None) -> None: ...
    async def http_send(self, method: str, url: str, headers: dict, body: Any, timeout: float) -> dict: ...
    async def get_secret(self, name: str) -> str: ...
    async def ensure_task(self, node_id: str, spec: dict) -> dict: ...
    async def sleep(self, seconds: float) -> None: ...


def template_ctx(state: RunState) -> dict:
    return {"trigger": {"payload": state["trigger"].get("payload", {})},
            "nodes": {k: {"output": v.get("output")} for k, v in (state.get("nodes") or {}).items()}}


def _trim(body: Any) -> Any:
    import json
    try:
        size = len(json.dumps(body))
    except (TypeError, ValueError):
        return str(body)[:MAX_STATE_BODY]
    if size > MAX_STATE_BODY:
        return {"truncated": True, "preview": json.dumps(body)[:2000]}
    return body


def _deps(config) -> Deps:
    return config["configurable"]["deps"]


def _make_trigger(node):
    async def fn(state: RunState, config):
        d = _deps(config)
        await d.check_fence(node.id)
        await d.node_started(node.id, "trigger", 1, None)
        out = {"payload": state["trigger"].get("payload", {})}
        await d.node_finished(node.id, 1, "succeeded", output=out)
        return {"nodes": {node.id: {"outcome": "next", "output": None}}}
    return fn


def _make_condition(node):
    cfg = node.config.model_dump()

    async def fn(state: RunState, config):
        d = _deps(config)
        await d.check_fence(node.id)
        await d.node_started(node.id, "condition", 1, cfg)
        result, trace = evaluate(cfg, template_ctx(state))
        await d.node_finished(node.id, 1, "succeeded", output={"result": result, "rules": trace})
        return {"nodes": {node.id: {"outcome": "true" if result else "false", "output": {"result": result}}}}
    return fn


SENSITIVE = ("authorization", "cookie", "x-api-key", "token", "secret", "key")


def _make_webhook(node):
    cfg = node.config

    async def fn(state: RunState, config):
        d = _deps(config)
        await d.check_fence(node.id)
        ctx = template_ctx(state)
        url = render(cfg.url, ctx)
        body = render(cfg.body, ctx)
        secrets_cache: dict[str, str] = {}

        async def resolve_headers() -> dict:
            out = {}
            for k, v in cfg.headers.items():
                import re
                names = re.findall(r"\{\{\s*secrets\.([a-z][a-z0-9_]*)\s*\}\}", v)
                for n in names:
                    if n not in secrets_cache:
                        secrets_cache[n] = await d.get_secret(n)
                out[k] = render(v, ctx, secret=lambda n: secrets_cache[n])
            return out

        headers = await resolve_headers()
        headers.setdefault("Idempotency-Key", f"{d.run_id}:{node.id}")  # stable across retries and re-runs (A4-9)
        redacted = {k: ("[redacted]" if any(s in k.lower() for s in SENSITIVE) or "{{secrets." in cfg.headers.get(k, "") else v)
                    for k, v in headers.items()}
        request_record = {"method": cfg.method, "url": url, "headers": redacted, "body": body}
        last_error: dict = {}
        for attempt in range(1, cfg.retry.attempts + 1):
            if attempt > 1:
                await d.check_fence(node.id)
            await d.node_started(node.id, "webhook", attempt, request_record)
            try:
                resp = await d.http_send(cfg.method, url, headers, body, cfg.timeout_seconds)
                if 200 <= resp["status_code"] < 300:
                    out = {"status_code": resp["status_code"], "body": _trim(resp["body"]), "ok": True}
                    await d.node_finished(node.id, attempt, "succeeded", output=out)
                    return {"nodes": {node.id: {"outcome": "next", "output": out}}}
                last_error = {"code": "http_status", "message": f"HTTP {resp['status_code']}",
                              "status_code": resp["status_code"], "body": _trim(resp["body"])}
            except asyncio.CancelledError:
                raise
            except Exception as e:  # network, timeout, SSRF block
                last_error = {"code": getattr(e, "code", "request_failed"), "message": str(e)[:500]}
            await d.node_finished(node.id, attempt, "failed", error=last_error)
            if last_error.get("code") == "ssrf_blocked":
                break  # retrying a blocked destination cannot help
            if attempt < cfg.retry.attempts:
                await d.sleep(cfg.retry.backoff_seconds * (2 ** (attempt - 1)))
        if cfg.on_failure == "branch":
            out = {"ok": False, "status_code": last_error.get("status_code"), "error": last_error}
            return {"nodes": {node.id: {"outcome": "failure", "output": out}}}
        raise NodeFailed(node.id, last_error)
    return fn


def _make_task(node):
    cfg = node.config

    async def fn(state: RunState, config):
        d = _deps(config)
        await d.check_fence(node.id)
        ctx = template_ctx(state)
        assignee = cfg.assignee.user_id if cfg.assignee.mode == "static" else render(cfg.assignee.template, ctx)
        spec = {"task_type_id": cfg.task_type_id, "title": str(render(cfg.title, ctx))[:200],
                "instructions": str(render(cfg.instructions, ctx))[:2000],
                "assignee": None if assignee in (None, "") else str(assignee)}
        task = await d.ensure_task(node.id, spec)  # idempotent: one task per (run, node), notify only on creation
        decision = interrupt({"task_id": task["id"]})  # pauses here; resumes with the decision read from the DB
        out = {"outcome": decision["outcome"], "form": decision.get("form", {}), "comment": decision.get("comment"),
               "completed_by": decision.get("completed_by"), "task_id": task["id"]}
        await d.node_finished(node.id, 1, "succeeded", output=out)
        return {"nodes": {node.id: {"outcome": decision["outcome"], "output": out}}}
    return fn


_FACTORY = {"trigger": _make_trigger, "condition": _make_condition, "webhook": _make_webhook, "task": _make_task}
OUTCOMES = {"trigger": ["next"], "condition": ["true", "false"], "webhook": ["next", "failure"], "task": ["completed", "rejected"]}


def build_graph(wf: WorkflowDefinition) -> StateGraph:
    """Uncompiled builder; cache per version and compile per run with that run's checkpointer."""
    g = StateGraph(RunState)
    entry = next(n.id for n in wf.nodes if n.type == "trigger")
    for n in wf.nodes:
        g.add_node(n.id, _FACTORY[n.type](n))
    g.add_edge(START, entry)
    for n in wf.nodes:
        mapping = {o: (next_node(wf, n.id, o) or END) for o in OUTCOMES[n.type]}

        def route(state: RunState, _id=n.id) -> str:
            return state["nodes"][_id]["outcome"]
        g.add_conditional_edges(n.id, route, mapping)
    return g
