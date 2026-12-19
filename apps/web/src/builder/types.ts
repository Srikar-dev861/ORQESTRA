// Mirrors the backend WorkflowDefinition (app/engine/definition.py).
export type NodeType = "trigger" | "condition" | "webhook" | "task";
export type Rule = { left: string; op: string; right?: unknown };
export type DefNode = {
  id: string;
  type: NodeType;
  position: { x: number; y: number };
  label?: string | null;
  config: Record<string, any>;
};
export type DefEdge = { id: string; source: string; target: string; source_handle: string };
export type Definition = { schema_version: 1; nodes: DefNode[]; edges: DefEdge[] };
export type Issue = { node_id?: string | null; field?: string | null; message: string };

export const HANDLES: Record<NodeType, { id: string; label: string; color: string }[]> = {
  trigger: [{ id: "next", label: "", color: "#64748b" }],
  condition: [{ id: "true", label: "true", color: "#16a34a" }, { id: "false", label: "false", color: "#dc2626" }],
  webhook: [{ id: "next", label: "success", color: "#16a34a" }, { id: "failure", label: "failure", color: "#dc2626" }],
  task: [{ id: "completed", label: "completed", color: "#16a34a" }, { id: "rejected", label: "rejected", color: "#dc2626" }],
};

export const OPERATORS = ["==", "!=", ">", ">=", "<", "<=", "contains", "starts_with", "is_empty"];

export function defaultConfig(type: NodeType): Record<string, any> {
  switch (type) {
    case "condition":
      return { logic: "and", rules: [{ left: "{{trigger.payload.}}", op: "==", right: "" }] };
    case "webhook":
      return { method: "POST", url: "", headers: {}, body: null, timeout_seconds: 10, retry: { attempts: 1, backoff_seconds: 1 }, on_failure: "halt" };
    case "task":
      return { task_type_id: "", title: "", instructions: "", assignee: { mode: "static", user_id: "" } };
    default:
      return { sample_payload: {} };
  }
}
