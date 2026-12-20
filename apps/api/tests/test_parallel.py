"""Parallel branches: one output wired to several steps runs them concurrently, each branch ends on its own,
and paused human tasks in different branches resume independently."""
from langgraph.types import Command

from app.runtime.run_job import _resume_map
from app.engine.validate import validate_strict

from .fakes import FakeDeps
from .test_traversal import CTX, TT, USER, compile_, start


def task(nid, title):
    return {"id": nid, "type": "task", "config": {"task_type_id": TT, "title": title,
                                                   "assignee": {"mode": "static", "user_id": USER}}}


def hook(nid, path):
    return {"id": nid, "type": "webhook", "config": {"url": f"https://example.com/{path}"}}


def fan_out(with_tasks=False):
    nodes = [{"id": "trigger", "type": "trigger"}, hook("crm", "crm"), hook("slack", "slack"), hook("billing", "billing")]
    edges = [{"id": "1", "source": "trigger", "target": "crm"}, {"id": "2", "source": "trigger", "target": "slack"},
             {"id": "3", "source": "trigger", "target": "billing"}]
    if with_tasks:
        nodes += [task("legal", "Legal review"), task("finance", "Finance review"),
                  hook("legal_ok", "legal-ok"), hook("legal_no", "legal-no"), hook("fin_ok", "fin-ok"), hook("fin_no", "fin-no")]
        edges += [{"id": "4", "source": "crm", "target": "legal"}, {"id": "5", "source": "slack", "target": "finance"},
                  {"id": "6", "source": "legal", "target": "legal_ok", "source_handle": "completed"},
                  {"id": "7", "source": "legal", "target": "legal_no", "source_handle": "rejected"},
                  {"id": "8", "source": "finance", "target": "fin_ok", "source_handle": "completed"},
                  {"id": "9", "source": "finance", "target": "fin_no", "source_handle": "rejected"}]
    return {"schema_version": 1, "nodes": nodes, "edges": edges}


async def test_one_output_runs_every_branch():
    d = FakeDeps()
    _, out = await start(compile_(fan_out()), d, {})
    assert sorted(r["url"] for r in d.requests) == ["https://example.com/billing", "https://example.com/crm",
                                                     "https://example.com/slack"]
    assert set(out["nodes"]) == {"trigger", "crm", "slack", "billing"}  # every branch's output merged into one state


async def test_parallel_tasks_resume_independently():
    g, d = compile_(fan_out(with_tasks=True)), FakeDeps()
    cfg, _ = await start(g, d, {})
    assert "https://example.com/billing" in [r["url"] for r in d.requests]  # a branch with no task finished already
    state = await g.aget_state(cfg)
    assert {i.value["task_id"] for i in state.interrupts} == {d.tasks["legal"]["id"], d.tasks["finance"]["id"]}

    # Only legal is decided: legal's branch continues, finance stays paused.
    resume = _resume_map(state.interrupts, {d.tasks["legal"]["id"]: {"outcome": "completed", "form": {}}})
    assert len(resume) == 1
    await g.ainvoke(Command(resume=resume), cfg)
    state = await g.aget_state(cfg)
    assert [i.value["task_id"] for i in state.interrupts] == [d.tasks["finance"]["id"]]
    assert "https://example.com/legal-ok" in [r["url"] for r in d.requests]

    # Finance is rejected later: its branch takes the rejected path and the run ends.
    resume = _resume_map(state.interrupts, {d.tasks["finance"]["id"]: {"outcome": "rejected", "form": {}}})
    out = await g.ainvoke(Command(resume=resume), cfg)
    state = await g.aget_state(cfg)
    assert not state.interrupts and not state.next
    assert out["nodes"]["legal"]["outcome"] == "completed" and out["nodes"]["finance"]["outcome"] == "rejected"
    assert "https://example.com/fin-no" in [r["url"] for r in d.requests]
    assert len(d.tasks) == 2  # re-running a paused step never makes a second task


def test_parallel_branches_must_not_reconverge():
    raw = fan_out()
    raw["nodes"].append(hook("merge", "merge"))
    raw["edges"] += [{"id": "a", "source": "crm", "target": "merge"}, {"id": "b", "source": "slack", "target": "merge"}]
    wf, issues = validate_strict(raw, CTX)
    assert wf is None and any("parallel branches" in i.message and i.node_id == "trigger" for i in issues)


def test_exclusive_branches_may_still_converge():
    raw = {"schema_version": 1, "nodes": [
        {"id": "trigger", "type": "trigger"},
        {"id": "check", "type": "condition", "config": {"rules": [{"left": "{{trigger.payload.x}}", "op": "==", "right": 1}]}},
        hook("a", "a"), hook("b", "b"), hook("done", "done")],
        "edges": [{"id": "1", "source": "trigger", "target": "check"},
                  {"id": "2", "source": "check", "target": "a", "source_handle": "true"},
                  {"id": "3", "source": "check", "target": "b", "source_handle": "false"},
                  {"id": "4", "source": "a", "target": "done"}, {"id": "5", "source": "b", "target": "done"}]}
    wf, issues = validate_strict(raw, CTX)
    assert wf is not None, issues


def test_reference_across_parallel_branches_is_rejected():
    raw = fan_out()
    raw["nodes"][2]["config"]["body"] = {"crm": "{{nodes.crm.output.status_code}}"}  # slack reads crm's output
    wf, issues = validate_strict(raw, CTX)
    assert wf is None and any(i.node_id == "slack" and "every path" in i.message for i in issues)
