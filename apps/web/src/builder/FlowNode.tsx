import { Tooltip } from "@mantine/core";
import { IconAlertTriangle, IconBolt, IconCheck, IconGitBranch, IconPlayerPause, IconUserCheck, IconWorldUpload, IconX } from "@tabler/icons-react";
import { Handle, Position, type NodeProps } from "@xyflow/react";
import type { DefNode, NodeType } from "./types";
import { HANDLES } from "./types";
import classes from "./FlowNode.module.css";

const META: Record<NodeType, { title: string; icon: typeof IconBolt; color: string }> = {
  trigger: { title: "API trigger", icon: IconBolt, color: "#0D5462" },
  condition: { title: "Condition", icon: IconGitBranch, color: "#0D5462" },
  webhook: { title: "Outbound webhook", icon: IconWorldUpload, color: "#0D5462" },
  task: { title: "Human task", icon: IconUserCheck, color: "#0D5462" },
};

function summary(n: DefNode): string {
  const c = n.config ?? {};
  if (n.type === "condition") {
    const rules = (c.rules ?? []) as any[];
    if (rules.length === 0) return "No rules yet";
    return rules.map((r) => `${String(r.left ?? "").replace(/^\{\{|\}\}$/g, "").replace(/^trigger\.payload\./, "")} ${r.op} ${r.op === "is_empty" ? "" : r.right ?? ""}`).join(c.logic === "or" ? " or " : " and ");
  }
  if (n.type === "webhook") return c.url ? `${c.method ?? "POST"} ${String(c.url).replace(/^https?:\/\//, "")}` : "No URL yet";
  if (n.type === "task") return c.title || "No title yet";
  return "Signed POST request";
}

const STATUS_ICON: Record<string, typeof IconCheck> = { succeeded: IconCheck, failed: IconX, paused: IconPlayerPause };

export type FlowNodeData = { node: DefNode; issueCount: number; status?: string; taken?: string[] };

/**
 * Harbour workflow node: icon tile, type above title, a mono summary, then one row per output.
 * Each output row carries its own handle, so a branch is always labelled where it leaves the node.
 */
export function FlowNode({ data, selected }: NodeProps & { data: FlowNodeData }) {
  const n = data.node;
  const m = META[n.type];
  const handles = HANDLES[n.type];
  const state = data.issueCount > 0 ? "error" : data.status ?? undefined;
  const StatusIcon = data.status ? STATUS_ICON[data.status] : undefined;
  return (
    <div className={classes.node} data-selected={selected || undefined} data-state={state} data-type={n.type}>
      {n.type !== "trigger" && <Handle type="target" position={Position.Left} className={classes.target} />}
      <div className={classes.head}>
        <span className={classes.tile}><m.icon size={16} stroke={1.75} aria-hidden /></span>
        <div className={classes.titles}>
          <span className={classes.type}>{m.title}</span>
          <span className={classes.title}>{n.label || n.id}</span>
        </div>
        {data.issueCount > 0 && (
          <Tooltip label={`${data.issueCount} problem${data.issueCount > 1 ? "s" : ""} to fix`}>
            <span className={classes.issue} aria-label={`${data.issueCount} problems`}><IconAlertTriangle size={16} stroke={1.75} /></span>
          </Tooltip>
        )}
        {StatusIcon && <span className={classes.status} data-status={data.status} aria-label={data.status}><StatusIcon size={14} stroke={2} /></span>}
      </div>
      <div className={classes.summary}>{summary(n)}</div>
      <div className={classes.id}>{n.id}</div>
      <div className={classes.outs}>
        {handles.map((h) => (
          <div key={h.id} className={classes.out} data-taken={data.taken?.includes(h.id) || undefined}>
            <span>{h.label || "next"}</span>
            <Handle id={h.id} type="source" position={Position.Right} className={classes.source} />
          </div>
        ))}
      </div>
    </div>
  );
}

export const nodeTypes = { trigger: FlowNode, condition: FlowNode, webhook: FlowNode, task: FlowNode };
export { META };
