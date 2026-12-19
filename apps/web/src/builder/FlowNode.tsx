import { Badge, Group, Paper, Stack, Text } from "@mantine/core";
import { IconBolt, IconGitBranch, IconUserCheck, IconWorldUpload } from "@tabler/icons-react";
import { Handle, Position, type NodeProps } from "@xyflow/react";
import type { DefNode, NodeType } from "./types";
import { HANDLES } from "./types";

const META: Record<NodeType, { title: string; icon: typeof IconBolt; color: string }> = {
  trigger: { title: "API trigger", icon: IconBolt, color: "#7c3aed" },
  condition: { title: "Condition", icon: IconGitBranch, color: "#2563eb" },
  webhook: { title: "Outbound webhook", icon: IconWorldUpload, color: "#0891b2" },
  task: { title: "Human task", icon: IconUserCheck, color: "#d97706" },
};

function summary(n: DefNode): string {
  const c = n.config ?? {};
  if (n.type === "condition") return (c.rules ?? []).map((r: any) => `${r.left} ${r.op} ${r.op === "is_empty" ? "" : r.right ?? ""}`).join(c.logic === "or" ? " OR " : " AND ");
  if (n.type === "webhook") return `${c.method ?? ""} ${c.url ?? ""}`;
  if (n.type === "task") return c.title ?? "";
  return "POST /api/hooks/…";
}

export type FlowNodeData = { node: DefNode; issueCount: number; status?: string };

export function FlowNode({ data, selected }: NodeProps & { data: FlowNodeData }) {
  const n = data.node;
  const m = META[n.type];
  const handles = HANDLES[n.type];
  const border = data.issueCount > 0 ? "2px solid #dc2626" : selected ? "2px solid #0f172a" : "1px solid #cbd5e1";
  return (
    <Paper w={230} p={0} radius="sm" style={{ border, background: "white", boxShadow: "0 1px 2px rgba(15,23,42,.08)" }}>
      {n.type !== "trigger" && <Handle type="target" position={Position.Left} style={{ width: 10, height: 10, background: "#475569" }} />}
      <Group gap={6} px="xs" py={6} style={{ borderBottom: "1px solid #e2e8f0", borderTop: `3px solid ${m.color}`, borderRadius: "4px 4px 0 0" }}>
        <m.icon size={16} color={m.color} aria-hidden />
        <Text size="xs" fw={600} c="dimmed" tt="uppercase">{m.title}</Text>
        {data.issueCount > 0 && <Badge size="xs" color="red" ml="auto">{data.issueCount}</Badge>}
        {data.status && <Badge size="xs" ml="auto" color={data.status === "succeeded" ? "green" : data.status === "failed" ? "red" : "yellow"}>{data.status}</Badge>}
      </Group>
      <Stack gap={2} px="xs" py={6}>
        <Text size="sm" fw={500} lineClamp={1}>{n.label || n.id}</Text>
        <Text size="xs" c="dimmed" lineClamp={2} className="mono">{summary(n)}</Text>
        <Text size="10px" c="dimmed" className="mono">id: {n.id}</Text>
      </Stack>
      {handles.map((h, i) => (
        <div key={h.id}>
          <Handle id={h.id} type="source" position={Position.Right}
            style={{ top: handles.length === 1 ? "50%" : `${30 + i * 40}%`, width: 10, height: 10, background: h.color }} />
          {h.label && <Text size="10px" fw={600} style={{ position: "absolute", right: -6, transform: "translateX(100%)", top: `calc(${handles.length === 1 ? 50 : 30 + i * 40}% - 8px)`, color: h.color, paddingLeft: 6 }}>{h.label}</Text>}
        </div>
      ))}
    </Paper>
  );
}

export const nodeTypes = { trigger: FlowNode, condition: FlowNode, webhook: FlowNode, task: FlowNode };
export { META };
