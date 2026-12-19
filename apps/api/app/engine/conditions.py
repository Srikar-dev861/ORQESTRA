"""Condition evaluation (A3-4): one level of AND/OR over the nine PDF operators.
Numbers compare numerically when both sides are numbers (numeric strings count); otherwise
ordering operators are false."""
import re
from typing import Any

from .templates import render

_NUM = re.compile(r"^\s*-?\d+(\.\d+)?\s*$")


def _num(v: Any) -> float | None:
    if isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return float(v)
    if isinstance(v, str) and _NUM.match(v):
        return float(v)
    return None


def is_empty(v: Any) -> bool:
    return v is None or (isinstance(v, str) and v.strip() == "") or (isinstance(v, (list, dict)) and len(v) == 0)


def compare(left: Any, op: str, right: Any) -> bool:
    if op == "is_empty":
        return is_empty(left)
    ln, rn = _num(left), _num(right)
    if op in ("==", "!="):
        if ln is not None and rn is not None:
            eq = ln == rn
        elif isinstance(left, bool) or isinstance(right, bool):
            eq = str(left).lower() == str(right).lower()
        else:
            eq = left == right
        return eq if op == "==" else not eq
    if op in (">", ">=", "<", "<="):
        if ln is None or rn is None:
            return False
        return {">": ln > rn, ">=": ln >= rn, "<": ln < rn, "<=": ln <= rn}[op]
    if op == "contains":
        if isinstance(left, str):
            return right is not None and str(right) in left
        if isinstance(left, list):
            return right in left or (rn is not None and any(_num(x) == rn for x in left))
        if isinstance(left, dict):
            return str(right) in left
        return False
    if op == "starts_with":
        return isinstance(left, str) and right is not None and left.startswith(str(right))
    raise ValueError(f"unknown operator {op}")


def evaluate(config: dict, ctx: dict) -> tuple[bool, list[dict]]:
    """Returns (result, per-rule trace). config = ConditionConfig as dict."""
    trace = []
    for rule in config["rules"]:
        left = render(rule["left"], ctx)
        right = render(rule.get("right"), ctx)
        ok = compare(left, rule["op"], right)
        trace.append({"left": left, "op": rule["op"], "right": right, "result": ok})
    results = [t["result"] for t in trace]
    result = all(results) if config.get("logic", "and") == "and" else any(results)
    return result, trace
