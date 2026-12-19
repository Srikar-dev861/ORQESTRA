"""Condition expression evaluation (PDF minimum test 1)."""
import pytest

from app.engine.conditions import compare, evaluate

CTX = {"trigger": {"payload": {"priority": "high", "amount": "1500", "count": 3, "tags": ["vip", "eu"],
                               "email": "ana@acme.test", "note": "", "missing_obj": {}, "flag": True}},
       "nodes": {"call": {"output": {"status_code": 200, "body": {"ok": True}}}}}


@pytest.mark.parametrize("left,op,right,expected", [
    ("high", "==", "high", True), ("high", "==", "low", False), ("high", "!=", "low", True),
    (5, "==", "5", True), (5, "==", 5.0, True), ("1500", ">", 1000, True), ("1500", ">=", "1500", True),
    (3, "<", 4, True), (3, "<=", 2, False), ("abc", ">", 1, False), (None, ">", 1, False),
    ("ana@acme.test", "contains", "@acme", True), (["vip", "eu"], "contains", "vip", True),
    (["vip"], "contains", "us", False), ({"a": 1}, "contains", "a", True), (None, "contains", "x", False),
    ("ana@acme.test", "starts_with", "ana", True), (123, "starts_with", "1", False),
    ("", "is_empty", None, True), ("  ", "is_empty", None, True), (None, "is_empty", None, True),
    ([], "is_empty", None, True), ({}, "is_empty", None, True), ("x", "is_empty", None, False), (0, "is_empty", None, False),
    (True, "==", "true", True), (False, "==", "true", False),
])
def test_compare(left, op, right, expected):
    assert compare(left, op, right) is expected


def test_and_or_with_templates():
    and_cfg = {"logic": "and", "rules": [
        {"left": "{{trigger.payload.priority}}", "op": "==", "right": "high"},
        {"left": "{{trigger.payload.amount}}", "op": ">", "right": "1000"}]}
    assert evaluate(and_cfg, CTX)[0] is True
    and_cfg["rules"][1]["right"] = "5000"
    assert evaluate(and_cfg, CTX)[0] is False
    or_cfg = {**and_cfg, "logic": "or"}
    assert evaluate(or_cfg, CTX)[0] is True


def test_prior_node_output_and_missing_paths():
    cfg = {"logic": "and", "rules": [{"left": "{{nodes.call.output.status_code}}", "op": "==", "right": 200},
                                     {"left": "{{trigger.payload.nope.deeper}}", "op": "is_empty"}]}
    result, trace = evaluate(cfg, CTX)
    assert result is True
    assert trace[0]["left"] == 200 and trace[1]["left"] is None


def test_embedded_template_is_stringified():
    cfg = {"rules": [{"left": "P-{{trigger.payload.count}}", "op": "==", "right": "P-3"}]}
    assert evaluate(cfg, CTX)[0] is True
