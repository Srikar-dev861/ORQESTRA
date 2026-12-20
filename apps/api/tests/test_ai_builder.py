"""AI assistant tests with a scripted fake model (no network, no key). Uses the real DB under RLS."""
import json
import uuid

import httpx
import pytest
from sqlalchemy import select

from app.ai_builder.model import get_model
from app.ai_builder.service import REPLY_SCHEMA, handles_ok
from app.core.db import tenant_session
from app.core.models import AuditLog, Workflow
from app.main import app

from .test_integration import API, DEMO, _api_up, login, tenant_id

pytestmark = pytest.mark.skipif(not _api_up(), reason="needs Postgres, Redis and the seed")


class FakeModel:
    def __init__(self, replies):
        self.replies, self.calls = list(replies), []

    async def generate(self, system, turns, schema):
        self.calls.append({"system": system, "turns": turns})
        return json.dumps(self.replies.pop(0))


def wf_reply(task_type_id, user_id, *, bad_edge=False, header=None):
    nodes = [
        {"id": "trigger", "type": "trigger", "config_json": json.dumps({"sample_payload": {"amount": 100}})},
        {"id": "big", "type": "condition", "label": "Amount over 5000?",
         "config_json": json.dumps({"logic": "and", "rules": [{"left": "{{trigger.payload.amount}}", "op": ">", "right": 5000}]})},
        {"id": "approve", "type": "task", "config_json": json.dumps({"task_type_id": task_type_id, "title": "Approve",
                                                                    "assignee": {"mode": "static", "user_id": user_id}})},
        {"id": "notify", "type": "webhook", "config_json": json.dumps({"method": "POST", "url": "https://example.com/hook",
                                                                       "headers": header or {}})},
    ]
    edges = [{"source": "trigger", "target": "big", "handle": "next"}, {"source": "big", "target": "approve", "handle": "true"},
             {"source": "approve", "target": "notify", "handle": "completed"},
             {"source": "approve", "target": "notify", "handle": "rejected"}]
    if not bad_edge:
        edges.append({"source": "big", "target": "notify", "handle": "false"})
    return {"kind": "workflow", "message": "Large amounts need approval.", "nodes": nodes, "edges": edges}


@pytest.fixture
async def setup():
    async with httpx.AsyncClient(timeout=30) as live:
        A = await login(live, "acme", "admin@acme.test")
        tts = (await live.get(f"{API}/task-types", headers=A)).json()
        users = (await live.get(f"{API}/users", headers=A)).json()
    return A, tts[0]["id"], next(u["id"] for u in users if u["email"] == "asha@acme.test")


async def client():
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t", timeout=30)


def use(fake):
    app.dependency_overrides[get_model] = lambda: fake


@pytest.fixture(autouse=True)
def _clear(monkeypatch):
    from app.core import config
    monkeypatch.setattr(config.get_settings(), "ai_turns_per_min", 1000)  # the limit has its own test
    yield
    app.dependency_overrides.clear()


async def test_questions_then_workflow_then_accept_as_draft(setup):
    A, tt, asha = setup
    fake = FakeModel([{"kind": "questions", "message": "A couple of questions.", "questions": ["Who approves?"]},
                      wf_reply(tt, asha)])
    use(fake)
    async with await client() as c:
        sid = (await c.post("/api/ai/sessions", headers=A)).json()["id"]
        r = (await c.post(f"/api/ai/sessions/{sid}/messages", headers=A, json={"text": "approve big payments"})).json()
        assert r["messages"][-1]["kind"] == "questions" and r["draft_definition"] is None
        r = (await c.post(f"/api/ai/sessions/{sid}/messages", headers=A, json={"text": "Asha approves over 5000"})).json()
        assert r["messages"][-1]["kind"] == "workflow"
        assert {n["id"] for n in r["draft_definition"]["nodes"]} == {"trigger", "big", "approve", "notify"}
        name = f"AI {uuid.uuid4().hex[:6]}"
        acc = await c.post(f"/api/ai/sessions/{sid}/accept", headers=A, json={"name": name})
        assert acc.status_code == 200, acc.text
        wid = acc.json()["workflow_id"]
        assert (await c.post(f"/api/ai/sessions/{sid}/messages", headers=A, json={"text": "more"})).status_code == 409
    tid = await tenant_id("acme")
    async with tenant_session(tid) as s:
        w = (await s.execute(select(Workflow).where(Workflow.id == uuid.UUID(wid)))).scalar_one()
        assert w.live_version_id is None  # a draft only; never published by the AI
        assert (await s.execute(select(AuditLog).where(AuditLog.action == "ai.draft_accepted", AuditLog.entity_id == w.id))).first()
    # Server-built context: real ids and credential names only, plus the second turn saw the history.
    system = fake.calls[1]["system"]
    assert tt in system and asha in system and "secret_value" not in system
    assert len(fake.calls[1]["turns"]) == 3


async def test_invalid_output_is_repaired_then_refused(setup):
    A, tt, asha = setup
    bad = wf_reply(tt, asha, bad_edge=True)
    use(FakeModel([bad, wf_reply(tt, asha)]))
    async with await client() as c:
        sid = (await c.post("/api/ai/sessions", headers=A)).json()["id"]
        r = (await c.post(f"/api/ai/sessions/{sid}/messages", headers=A, json={"text": "x"})).json()
        assert r["messages"][-1]["kind"] == "workflow"  # repaired on the second call

    fake = FakeModel([bad, bad, bad])
    use(fake)
    async with await client() as c:
        sid = (await c.post("/api/ai/sessions", headers=A)).json()["id"]
        r = (await c.post(f"/api/ai/sessions/{sid}/messages", headers=A, json={"text": "x"})).json()
        assert r["messages"][-1]["kind"] == "invalid" and r["draft_definition"] is None
        assert "false branch" in json.dumps(r["messages"][-1]["issues"])
        assert len(fake.calls) == 3  # one call plus two repairs, never more
        assert (await c.post(f"/api/ai/sessions/{sid}/accept", headers=A, json={"name": "nope"})).status_code == 409


async def test_hallucinated_ids_and_raw_credentials_are_rejected(setup):
    A, tt, asha = setup
    evil = [wf_reply(str(uuid.uuid4()), asha), wf_reply(tt, str(uuid.uuid4())),
            wf_reply(tt, asha, header={"Authorization": "Bearer sk-live-123"})]
    for reply in evil:
        use(FakeModel([reply] * 3))
        async with await client() as c:
            sid = (await c.post("/api/ai/sessions", headers=A)).json()["id"]
            r = (await c.post(f"/api/ai/sessions/{sid}/messages", headers=A, json={"text": "x"})).json()
            assert r["messages"][-1]["kind"] == "invalid", reply


async def test_sessions_are_private_to_user_and_tenant(setup):
    A, tt, asha = setup
    use(FakeModel([]))
    async with await client() as c:
        sid = (await c.post("/api/ai/sessions", headers=A)).json()["id"]
        G = await login(c, "globex", "admin@globex.test")
        assert (await c.get(f"/api/ai/sessions/{sid}", headers=G)).status_code == 404
        asha_h = await login(c, "acme", "asha@acme.test")
        assert (await c.post("/api/ai/sessions", headers=asha_h)).status_code == 403  # builder is admin-only


async def test_missing_key_is_a_clear_error(setup, monkeypatch):
    A, *_ = setup
    from app.core import config
    monkeypatch.setattr(config.get_settings(), "gemini_api_key", "")
    async with await client() as c:
        sid = (await c.post("/api/ai/sessions", headers=A)).json()["id"]
        r = await c.post(f"/api/ai/sessions/{sid}/messages", headers=A, json={"text": "x"})
        assert r.status_code == 503 and r.json()["error"]["code"] == "ai_not_configured"


async def test_turns_are_rate_limited_per_user(setup, monkeypatch):
    A, tt, asha = setup
    from app.core import config
    from app.core.redis import get_redis
    monkeypatch.setattr(config.get_settings(), "ai_turns_per_min", 2)
    async with await client() as c:
        me = (await c.get("/api/me", headers=A)).json()
        for k in await get_redis().keys(f"rl:ai:{me['user']['id']}:*"):
            await get_redis().delete(k)
        use(FakeModel([{"kind": "questions", "message": "?", "questions": ["?"]}] * 3))
        sid = (await c.post("/api/ai/sessions", headers=A)).json()["id"]
        codes = [(await c.post(f"/api/ai/sessions/{sid}/messages", headers=A, json={"text": "x"})).status_code for _ in range(3)]
        assert codes == [200, 200, 429], codes


def test_schema_handles_match_engine():
    assert set(REPLY_SCHEMA["properties"]["edges"]["items"]["properties"]["handle"]["enum"]) == handles_ok()


async def test_assistant_edits_the_canvas_it_is_given(setup):
    """The builder dock sends the canvas; the model sees it and its edit (a parallel branch) validates."""
    A, tt, asha = setup
    canvas = {"schema_version": 1, "nodes": [
        {"id": "trigger", "type": "trigger", "config": {"sample_payload": {"amount": 1}}},
        {"id": "existing_call", "type": "webhook", "config": {"url": "https://example.com/existing"}}],
        "edges": [{"id": "e1", "source": "trigger", "target": "existing_call", "source_handle": "next"}]}
    reply = {"kind": "workflow", "message": "Added a parallel CRM update.", "nodes": [
        {"id": "trigger", "type": "trigger", "config_json": json.dumps({"sample_payload": {"amount": 1}})},
        {"id": "existing_call", "type": "webhook", "config_json": json.dumps({"url": "https://example.com/existing"})},
        {"id": "crm", "type": "webhook", "config_json": json.dumps({"url": "https://example.com/crm"})}],
        "edges": [{"source": "trigger", "target": "existing_call", "handle": "next"},
                  {"source": "trigger", "target": "crm", "handle": "next"}]}
    fake = FakeModel([reply])
    use(fake)
    async with await client() as c:
        sid = (await c.post("/api/ai/sessions", headers=A)).json()["id"]
        r = (await c.post(f"/api/ai/sessions/{sid}/messages", headers=A,
                          json={"text": "also update the CRM at the same time", "current_definition": canvas})).json()
    assert "existing_call" in fake.calls[0]["turns"][-1]["text"]  # the model was shown the canvas
    assert r["messages"][-1]["kind"] == "workflow"
    ids = {e["id"] for e in r["draft_definition"]["edges"]}
    assert len(ids) == 2  # two edges from one output keep distinct ids
