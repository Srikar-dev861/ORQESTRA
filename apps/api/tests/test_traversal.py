"""Node traversal logic (PDF minimum test 2): compile definitions and run them through every branch."""
import pytest
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command

from app.engine.compiler import NodeFailed, build_graph
from app.engine.definition import WorkflowDefinition
from app.engine.validate import ValidationContext, validate_strict

from .fakes import FakeDeps

TT, USER = "11111111-1111-1111-1111-111111111111", "22222222-2222-2222-2222-222222222222"


def definition(on_failure="branch", attempts=2):
    return {
        "schema_version": 1,
        "nodes": [
            {"id": "trigger", "type": "trigger"},
            {"id": "check", "type": "condition", "config": {"logic": "and", "rules": [
                {"left": "{{trigger.payload.priority}}", "op": "==", "right": "high"}]}},
            {"id": "call", "type": "webhook", "config": {"url": "https://example.com/t/{{trigger.payload.id}}",
                                                         "body": {"id": "{{trigger.payload.id}}"}, "on_failure": on_failure,
                                                         "retry": {"attempts": attempts, "backoff_seconds": 1}}},
            {"id": "approve", "type": "task", "config": {"task_type_id": TT, "title": "Approve {{trigger.payload.id}}",
                                                          "assignee": {"mode": "dynamic", "template": "{{trigger.payload.owner}}"}}},
            {"id": "low", "type": "webhook", "config": {"url": "https://example.com/low"}},
            {"id": "failed", "type": "webhook", "config": {"url": "https://example.com/failed"}},
            {"id": "done", "type": "webhook", "config": {"url": "https://example.com/done",
                                                         "body": {"status": "{{nodes.call.output.status_code}}"}}},
            {"id": "rejected", "type": "webhook", "config": {"url": "https://example.com/rejected"}},
        ],
        "edges": [
            {"id": "1", "source": "trigger", "target": "check"},
            {"id": "2", "source": "check", "target": "call", "source_handle": "true"},
            {"id": "3", "source": "check", "target": "low", "source_handle": "false"},
            {"id": "4", "source": "call", "target": "approve", "source_handle": "next"},
            {"id": "5", "source": "call", "target": "failed", "source_handle": "failure"},
            {"id": "6", "source": "approve", "target": "done", "source_handle": "completed"},
            {"id": "7", "source": "approve", "target": "rejected", "source_handle": "rejected"},
        ],
    }


CTX = ValidationContext(task_type_ids={TT}, active_user_ids={USER})


def compile_(raw):
    wf, issues = validate_strict(raw, CTX)
    assert not issues, issues
    return build_graph(wf).compile(checkpointer=InMemorySaver())


async def start(graph, deps, payload, thread="t1"):
    cfg = {"configurable": {"thread_id": thread, "deps": deps}}
    out = await graph.ainvoke({"trigger": {"payload": payload}, "nodes": {}}, cfg)
    return cfg, out


async def test_false_branch_ends_without_task():
    g, d = compile_(definition()), FakeDeps()
    _, out = await start(g, d, {"priority": "low", "id": 7})
    assert d.visited() == ["trigger", "check", "low"]
    assert "__interrupt__" not in out
    assert d.requests[0]["url"] == "https://example.com/low"


async def test_true_branch_pauses_at_task_then_completed_path():
    g, d = compile_(definition()), FakeDeps()
    cfg, out = await start(g, d, {"priority": "high", "id": 7, "owner": USER})
    assert d.visited() == ["trigger", "check", "call"]
    assert "__interrupt__" in out
    task = d.tasks["approve"]
    assert task["title"] == "Approve 7" and task["assignee"] == USER
    assert d.requests[0]["url"] == "https://example.com/t/7" and d.requests[0]["body"] == {"id": 7}
    assert d.requests[0]["headers"]["Idempotency-Key"] == f"{d.run_id}:call"
    out = await g.ainvoke(Command(resume={"outcome": "completed", "form": {"ok": True}}), cfg)
    assert d.visited()[-2:] == ["approve", "done"]
    assert d.requests[-1]["body"] == {"status": 200}  # whole-value template keeps its type
    assert out["nodes"]["approve"]["outcome"] == "completed"
    assert len(d.tasks) == 1  # re-running the task node on resume did not create a second task


async def test_rejected_path():
    g, d = compile_(definition()), FakeDeps()
    cfg, _ = await start(g, d, {"priority": "high", "id": 1})
    await g.ainvoke(Command(resume={"outcome": "rejected", "comment": "no"}), cfg)
    assert d.visited()[-1] == "rejected"


async def test_webhook_retries_then_failure_branch():
    g = compile_(definition(on_failure="branch", attempts=3))
    d = FakeDeps(http=lambda m, u, h, b: {"status_code": 503, "body": "down"} if "/t/" in u else {"status_code": 200, "body": {}})
    await start(g, d, {"priority": "high", "id": 1})
    attempts = [e for e in d.events if e[0] == "finish" and e[1] == "call"]
    assert [a[2] for a in attempts] == [1, 2, 3] and all(a[3] == "failed" for a in attempts)
    assert [e[1] for e in d.events if e[0] == "sleep"] == [1, 2]  # exponential backoff
    assert d.visited()[-1] == "failed"


async def test_webhook_failure_halts_run():
    g = compile_(definition(on_failure="halt", attempts=1))
    raw = definition(on_failure="halt", attempts=1)
    d = FakeDeps(http=lambda m, u, h, b: TimeoutError("timed out"))
    with pytest.raises(NodeFailed):
        await start(g, d, {"priority": "high", "id": 1})
    assert "approve" not in d.tasks
    assert raw  # definition stays valid without a failure edge


async def test_fence_checked_before_every_node():
    g, d = compile_(definition()), FakeDeps()
    await start(g, d, {"priority": "low"})
    assert d.fence_calls == ["trigger", "check", "low"]


def test_validator_rejects_bad_graphs():
    raw = definition()
    raw["edges"] = [e for e in raw["edges"] if e["id"] != "3"]  # condition false branch missing
    _, issues = validate_strict(raw, CTX)
    assert any(i.node_id == "check" and "false" in i.message for i in issues)

    raw = definition()
    raw["nodes"].append({"id": "trigger2", "type": "trigger"})
    _, issues = validate_strict(raw, CTX)
    assert any("exactly one Trigger" in i.message for i in issues)

    raw = definition()
    raw["edges"].append({"id": "loop", "source": "done", "target": "check", "source_handle": "next"})
    _, issues = validate_strict(raw, CTX)
    assert any("loop" in i.message for i in issues)

    raw = definition()  # 'done' may reference call (dominates it) but not 'low' (other branch)
    raw["nodes"][6]["config"]["body"] = {"x": "{{nodes.low.output.status_code}}"}
    _, issues = validate_strict(raw, CTX)
    assert any(i.node_id == "done" and "every path" in i.message for i in issues)

    raw = definition()
    raw["nodes"][2]["config"]["url"] = "https://{{trigger.payload.host}}/x"
    _, issues = validate_strict(raw, CTX)
    assert any(i.field == "url" for i in issues)

    raw = definition()
    raw["nodes"][2]["config"]["headers"] = {"Authorization": "Bearer abc"}
    _, issues = validate_strict(raw, CTX)
    assert any("sensitive" in i.message for i in issues)

    raw = definition()
    raw["nodes"][3]["config"]["task_type_id"] = "33333333-3333-3333-3333-333333333333"
    _, issues = validate_strict(raw, CTX)
    assert any(i.field == "task_type_id" for i in issues)
