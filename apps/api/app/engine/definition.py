"""Workflow definition: one React-Flow-shaped JSON document, strictly typed per node type (A3-1).
Pure Pydantic; no database or framework imports."""
from typing import Annotated, Any, Literal, Union

from pydantic import BaseModel, ConfigDict, Field

SCHEMA_VERSION = 1
NODE_ID = r"^[a-z][a-z0-9_]{0,39}$"
OPERATORS = ("==", "!=", ">", ">=", "<", "<=", "contains", "starts_with", "is_empty")
METHODS = ("GET", "POST", "PUT", "PATCH", "DELETE")

# Outcome handles each node type can emit. An edge's source_handle must be one of these.
HANDLES: dict[str, tuple[str, ...]] = {
    "trigger": ("next",),
    "condition": ("true", "false"),
    "webhook": ("next", "failure"),
    "task": ("completed", "rejected"),
}


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Position(_Strict):
    x: float = 0
    y: float = 0


class TriggerConfig(_Strict):
    sample_payload: dict[str, Any] = Field(default_factory=dict, description="Example payload, used by the builder only")


class Rule(_Strict):
    left: str = Field(min_length=1, max_length=500)
    op: Literal["==", "!=", ">", ">=", "<", "<=", "contains", "starts_with", "is_empty"]
    right: Any = None


class ConditionConfig(_Strict):
    logic: Literal["and", "or"] = "and"
    rules: list[Rule] = Field(min_length=1, max_length=10)


class RetryPolicy(_Strict):
    attempts: int = Field(default=1, ge=1, le=5)
    backoff_seconds: float = Field(default=1, ge=0, le=30)


class WebhookConfig(_Strict):
    method: Literal["GET", "POST", "PUT", "PATCH", "DELETE"] = "POST"
    url: str = Field(min_length=1, max_length=2000)
    headers: dict[str, str] = Field(default_factory=dict, max_length=20)
    body: Any = None
    timeout_seconds: float = Field(default=10, ge=1, le=30)
    retry: RetryPolicy = Field(default_factory=RetryPolicy)
    on_failure: Literal["branch", "halt"] = "halt"


class StaticAssignee(_Strict):
    mode: Literal["static"]
    user_id: str


class DynamicAssignee(_Strict):
    mode: Literal["dynamic"]
    template: str = Field(min_length=1, max_length=200)


class TaskConfig(_Strict):
    task_type_id: str
    title: str = Field(min_length=1, max_length=200)
    instructions: str = Field(default="", max_length=2000)
    assignee: Annotated[Union[StaticAssignee, DynamicAssignee], Field(discriminator="mode")]


class _NodeBase(_Strict):
    id: str = Field(pattern=NODE_ID)
    position: Position = Field(default_factory=Position)
    label: str | None = Field(default=None, max_length=80)


class TriggerNode(_NodeBase):
    type: Literal["trigger"]
    config: TriggerConfig = Field(default_factory=TriggerConfig)


class ConditionNode(_NodeBase):
    type: Literal["condition"]
    config: ConditionConfig


class WebhookNode(_NodeBase):
    type: Literal["webhook"]
    config: WebhookConfig


class TaskNode(_NodeBase):
    type: Literal["task"]
    config: TaskConfig


Node = Annotated[Union[TriggerNode, ConditionNode, WebhookNode, TaskNode], Field(discriminator="type")]


class Edge(_Strict):
    id: str = Field(min_length=1, max_length=80)
    source: str
    target: str
    source_handle: str = "next"


class WorkflowDefinition(_Strict):
    schema_version: Literal[1] = SCHEMA_VERSION
    nodes: list[Node] = Field(max_length=50)
    edges: list[Edge] = Field(default_factory=list, max_length=100)

    def node(self, node_id: str):
        return next((n for n in self.nodes if n.id == node_id), None)


def empty_definition() -> dict:
    return {"schema_version": 1,
            "nodes": [{"id": "trigger", "type": "trigger", "position": {"x": 80, "y": 200}, "config": {"sample_payload": {}}}],
            "edges": []}
