"""Two validation layers shared by the builder, the AI agent and publish (A3-5).

- loose: shape and size only; drafts can be saved half-built.
- strict: everything needed to publish. Errors carry node id and field so the UI can pin them.
"""
import json
import re
from dataclasses import dataclass, field

from pydantic import ValidationError

from .definition import HANDLES, WorkflowDefinition
from .templates import TEMPLATE, TemplateError, refs_in

MAX_DEFINITION_BYTES = 256 * 1024
SENSITIVE_HEADER = re.compile(r"^(authorization|proxy-authorization|cookie|x-api-key)$|token|secret|key", re.I)


@dataclass
class ValidationContext:
    task_type_ids: set[str] = field(default_factory=set)
    active_user_ids: set[str] = field(default_factory=set)
    credential_names: set[str] = field(default_factory=set)


@dataclass
class Issue:
    message: str
    node_id: str | None = None
    field: str | None = None

    def as_dict(self) -> dict:
        return {"node_id": self.node_id, "field": self.field, "message": self.message}


def validate_loose(raw: dict) -> list[Issue]:
    issues: list[Issue] = []
    if len(json.dumps(raw)) > MAX_DEFINITION_BYTES:
        issues.append(Issue("definition is larger than 256 KB"))
    if not isinstance(raw.get("nodes"), list) or not isinstance(raw.get("edges", []), list):
        issues.append(Issue("definition needs a nodes list and an edges list"))
    return issues


def _pydantic_issues(e: ValidationError, raw: dict) -> list[Issue]:
    out = []
    for err in e.errors():
        loc = list(err["loc"])
        node_id = None
        if len(loc) >= 2 and loc[0] == "nodes" and isinstance(loc[1], int):
            try:
                node_id = raw["nodes"][loc[1]].get("id")
            except (IndexError, AttributeError, KeyError):
                pass
            loc = loc[2:]
            if loc and loc[0] in HANDLES:  # discriminator tag in the path
                loc = loc[1:]
        out.append(Issue(err["msg"], node_id, ".".join(str(x) for x in loc) or None))
    return out


def parse(raw: dict) -> tuple[WorkflowDefinition | None, list[Issue]]:
    issues = validate_loose(raw)
    if issues:
        return None, issues
    try:
        return WorkflowDefinition.model_validate(raw), []
    except ValidationError as e:
        return None, _pydantic_issues(e, raw)


def _dominators(order: list[str], preds: dict[str, set[str]], entry: str) -> dict[str, set[str]]:
    nodes = set(order)
    dom = {n: set(nodes) for n in order}
    dom[entry] = {entry}
    changed = True
    while changed:
        changed = False
        for n in order:
            if n == entry:
                continue
            ps = [dom[p] for p in preds[n] if p in dom]
            new = {n} | (set.intersection(*ps) if ps else set())
            if new != dom[n]:
                dom[n], changed = new, True
    return dom


def validate_strict(raw: dict, ctx: ValidationContext) -> tuple[WorkflowDefinition | None, list[Issue]]:
    wf, issues = parse(raw)
    if wf is None:
        return None, issues

    ids = [n.id for n in wf.nodes]
    by_id = {n.id: n for n in wf.nodes}
    for dup in {i for i in ids if ids.count(i) > 1}:
        issues.append(Issue("node id is used more than once", dup, "id"))
    triggers = [n for n in wf.nodes if n.type == "trigger"]
    if len(triggers) != 1:
        issues.append(Issue(f"a workflow needs exactly one Trigger node (found {len(triggers)})"))
    if issues:
        return None, issues
    entry = triggers[0].id

    # ---- edges ----
    succ: dict[str, dict[str, list[str]]] = {i: {} for i in ids}
    preds: dict[str, set[str]] = {i: set() for i in ids}
    for e in wf.edges:
        if e.source not in by_id or e.target not in by_id:
            issues.append(Issue(f"edge {e.id} points to a node that does not exist"))
            continue
        src = by_id[e.source]
        if e.source_handle not in HANDLES[src.type]:
            issues.append(Issue(f"'{e.source_handle}' is not an output of a {src.type} node", src.id))
            continue
        if e.target == entry:
            issues.append(Issue("nothing may connect into the Trigger node", e.source))
            continue
        if e.source == e.target:
            issues.append(Issue("a node cannot connect to itself", e.source))
            continue
        if e.target in succ[e.source].get(e.source_handle, []):
            issues.append(Issue(f"output '{e.source_handle}' is connected to '{e.target}' twice", src.id))
            continue
        succ[e.source].setdefault(e.source_handle, []).append(e.target)
        preds[e.target].add(e.source)

    # ---- required outputs (A3-6) ----
    for n in wf.nodes:
        required = {"trigger": ["next"], "condition": ["true", "false"], "task": ["completed", "rejected"],
                    "webhook": ["failure"] if n.type == "webhook" and n.config.on_failure == "branch" else []}[n.type]
        for h in required:
            if h not in succ[n.id]:
                label = {"next": "outgoing", "true": "true", "false": "false", "completed": "completed",
                         "rejected": "rejected", "failure": "failure"}[h]
                issues.append(Issue(f"the {label} branch must be connected before publishing", n.id, f"handle:{h}"))

    # ---- acyclic and reachable ----
    order: list[str] = []
    state: dict[str, int] = {}

    def visit(u: str) -> bool:
        state[u] = 1
        for v in (t for ts in succ[u].values() for t in ts):
            if state.get(v) == 1:
                return False
            if v not in state and not visit(v):
                return False
        state[u] = 2
        order.append(u)
        return True

    if not visit(entry):
        issues.append(Issue("the workflow contains a loop; workflows must be acyclic"))
        return None, issues
    order.reverse()  # topological order from the trigger
    for n in wf.nodes:
        if n.id not in state:
            issues.append(Issue("node is not reachable from the Trigger", n.id))
    if issues:
        return None, issues
    dom = _dominators(order, preds, entry)

    # ---- parallel branches (one output wired to several steps) ----
    # Branches run concurrently and the run ends when every branch has ended. Two parallel branches may
    # not lead into the same step: LangGraph would run that step once per arriving branch.
    def reach(start: str) -> set[str]:
        seen, stack = set(), [start]
        while stack:
            u = stack.pop()
            if u not in seen:
                seen.add(u)
                stack.extend(t for ts in succ[u].values() for t in ts)
        return seen

    for n in wf.nodes:
        for h, targets in succ[n.id].items():
            if len(targets) < 2:
                continue
            covered: set[str] = set()
            for t in targets:
                r = reach(t)
                shared = sorted(r & covered)
                if shared:
                    issues.append(Issue(f"parallel branches from output '{h}' both lead to '{shared[0]}'; "
                                        "parallel branches must end separately", n.id, f"handle:{h}"))
                    break
                covered |= r
    if issues:
        return None, issues

    # ---- per-node config ----
    def check_refs(node_id: str, fieldname: str, value, allow_secrets: bool = False) -> None:
        try:
            refs = refs_in(value)
        except TemplateError as e:
            issues.append(Issue(str(e), node_id, fieldname))
            return
        for parts in refs:
            if parts[0] == "secrets":
                if not allow_secrets:
                    issues.append(Issue("secrets can only be used in webhook headers", node_id, fieldname))
                elif parts[1] not in ctx.credential_names:
                    issues.append(Issue(f"credential '{parts[1]}' does not exist", node_id, fieldname))
            elif parts[0] == "nodes":
                ref = parts[1]
                if ref not in by_id or by_id[ref].type == "trigger":
                    issues.append(Issue(f"'{ref}' is not a node with output", node_id, fieldname))
                elif ref == node_id or ref not in dom[node_id]:
                    issues.append(Issue(f"'{ref}' does not run on every path before this node, so its output may not exist",
                                        node_id, fieldname))

    for n in wf.nodes:
        if n.type == "condition":
            for i, r in enumerate(n.config.rules):
                check_refs(n.id, f"rules.{i}.left", r.left)
                check_refs(n.id, f"rules.{i}.right", r.right)
                if r.op != "is_empty" and r.right is None:
                    issues.append(Issue("this operator needs a value to compare with", n.id, f"rules.{i}.right"))
        elif n.type == "webhook":
            c = n.config
            first_tpl = c.url.find("{{")
            m = re.match(r"^https?://[^/?#{}\s@]+", c.url)
            if not m or first_tpl == m.end():
                issues.append(Issue("URL must start with http:// or https:// and a fixed host; templates are allowed only in the path or query",
                                    n.id, "url"))
            check_refs(n.id, "url", c.url)
            check_refs(n.id, "body", c.body)
            for hk, hv in c.headers.items():
                check_refs(n.id, f"headers.{hk}", hv, allow_secrets=True)
                if SENSITIVE_HEADER.search(hk) and hv.strip() and not TEMPLATE.fullmatch(hv.strip()) and "{{secrets." not in hv:
                    issues.append(Issue(f"header '{hk}' looks sensitive; store the value as a credential and use {{{{secrets.name}}}}",
                                        n.id, f"headers.{hk}"))
        elif n.type == "task":
            c = n.config
            if c.task_type_id not in ctx.task_type_ids:
                issues.append(Issue("choose an existing, non-archived task type", n.id, "task_type_id"))
            check_refs(n.id, "title", c.title)
            check_refs(n.id, "instructions", c.instructions)
            if c.assignee.mode == "static":
                if c.assignee.user_id not in ctx.active_user_ids:
                    issues.append(Issue("assignee must be an active user in this organisation", n.id, "assignee.user_id"))
            else:
                if not TEMPLATE.fullmatch(c.assignee.template.strip()):
                    issues.append(Issue("dynamic assignee must be a single template, e.g. {{trigger.payload.owner_id}}",
                                        n.id, "assignee.template"))
                check_refs(n.id, "assignee.template", c.assignee.template)
    return (None, issues) if issues else (wf, [])


def next_nodes(wf: WorkflowDefinition, node_id: str, outcome: str) -> list[str]:
    """Traversal rule shared by the compiler and tests: follow every edge for this outcome (several edges
    mean parallel branches), or end the branch when there is none."""
    return [e.target for e in wf.edges if e.source == node_id and e.source_handle == outcome]


def next_node(wf: WorkflowDefinition, node_id: str, outcome: str) -> str | None:
    """First target for an outcome (kept for callers that only need to know a branch exists)."""
    targets = next_nodes(wf, node_id, outcome)
    return targets[0] if targets else None
