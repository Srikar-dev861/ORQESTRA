"""Template syntax: {{root.path}} only (A3-3). Roots: trigger.payload, nodes.<id>.output, secrets.<name>.
A value that is exactly one template keeps the referenced type; templates inside text are stringified.
No expressions, no filters, no eval."""
import json
import re
from typing import Any, Callable

TEMPLATE = re.compile(r"\{\{\s*([^{}]+?)\s*\}\}")
_SEGMENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_-]*$|^\d+$")


class TemplateError(ValueError):
    pass


def parse_ref(expr: str) -> list[str]:
    parts = expr.strip().split(".")
    if not parts or not all(_SEGMENT.match(p) for p in parts):
        raise TemplateError(f"invalid template reference '{{{{{expr}}}}}'")
    root = parts[0]
    if root == "trigger":
        if len(parts) < 2 or parts[1] != "payload":
            raise TemplateError("trigger references must start with trigger.payload")
    elif root == "nodes":
        if len(parts) < 3 or parts[2] != "output":
            raise TemplateError("node references must look like nodes.<id>.output...")
    elif root == "secrets":
        if len(parts) != 2:
            raise TemplateError("secret references must look like secrets.<name>")
    else:
        raise TemplateError(f"unknown template root '{root}' (use trigger, nodes or secrets)")
    return parts


def refs_in(value: Any) -> list[list[str]]:
    """All references in a string or nested structure; raises TemplateError on a bad one."""
    out: list[list[str]] = []
    if isinstance(value, str):
        for m in TEMPLATE.finditer(value):
            out.append(parse_ref(m.group(1)))
        if "{{" in TEMPLATE.sub("", value):
            raise TemplateError("unclosed or malformed template")
    elif isinstance(value, dict):
        for k, v in value.items():
            out += refs_in(k) + refs_in(v)
    elif isinstance(value, list):
        for v in value:
            out += refs_in(v)
    return out


def lookup(ctx: dict, parts: list[str]) -> Any:
    cur: Any = ctx
    for p in parts:
        if isinstance(cur, dict):
            cur = cur.get(p)
        elif isinstance(cur, list) and p.isdigit():
            i = int(p)
            cur = cur[i] if i < len(cur) else None
        else:
            return None
        if cur is None:
            return None
    return cur


def _stringify(v: Any) -> str:
    if v is None:
        return ""
    if isinstance(v, (dict, list)):
        return json.dumps(v, separators=(",", ":"))
    if isinstance(v, bool):
        return "true" if v else "false"
    return str(v)


def render(value: Any, ctx: dict, secret: Callable[[str], str] | None = None) -> Any:
    """ctx = {"trigger": {"payload": ...}, "nodes": {id: {"output": ...}}}. Secrets resolved via callback."""
    def resolve(parts: list[str]) -> Any:
        if parts[0] == "secrets":
            if secret is None:
                raise TemplateError("secrets are only allowed in webhook headers")
            return secret(parts[1])
        return lookup(ctx, parts)

    if isinstance(value, str):
        m = TEMPLATE.fullmatch(value.strip())
        if m:
            return resolve(parse_ref(m.group(1)))
        return TEMPLATE.sub(lambda mm: _stringify(resolve(parse_ref(mm.group(1)))), value)
    if isinstance(value, dict):
        return {render(k, ctx, secret) if isinstance(k, str) else k: render(v, ctx, secret) for k, v in value.items()}
    if isinstance(value, list):
        return [render(v, ctx, secret) for v in value]
    return value
