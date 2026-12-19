import type { Edge, Node } from "@xyflow/react";
import type { FlowNodeData } from "./FlowNode";
import type { DefEdge, DefNode, Definition, Issue } from "./types";
import { HANDLES } from "./types";

/** Simple left-to-right layered layout, used when positions are missing or all identical (API- or AI-made graphs). */
export function autoLayout(def: Definition): Definition {
  const ns = def.nodes ?? [];
  const distinct = new Set(ns.map((n) => `${n.position?.x ?? 0},${n.position?.y ?? 0}`));
  if (ns.length <= 1 || distinct.size > 1) return def;
  const depth: Record<string, number> = {};
  const start = ns.find((n) => n.type === "trigger")?.id ?? ns[0].id;
  const queue = [start];
  depth[start] = 0;
  while (queue.length) {
    const u = queue.shift()!;
    for (const e of def.edges ?? []) if (e.source === u && depth[e.target] === undefined) { depth[e.target] = depth[u] + 1; queue.push(e.target); }
  }
  const perLevel: Record<number, number> = {};
  return {
    ...def,
    nodes: ns.map((n) => {
      const d = depth[n.id] ?? 0;
      const i = (perLevel[d] = (perLevel[d] ?? -1) + 1);
      return { ...n, position: { x: 60 + d * 320, y: 80 + i * 170 } };
    }),
  };
}

export function toFlow(input: Definition, issues: Issue[] = []): { nodes: Node<FlowNodeData>[]; edges: Edge[] } {
  const def = autoLayout(input);
  const nodes = (def.nodes ?? []).map((n) => ({
    id: n.id,
    type: n.type,
    position: n.position ?? { x: 0, y: 0 },
    deletable: n.type !== "trigger",
    data: { node: n, issueCount: issues.filter((i) => i.node_id === n.id).length },
  }));
  const edges = (def.edges ?? []).map((e) => styledEdge(e, def.nodes));
  return { nodes, edges };
}

export function styledEdge(e: DefEdge, nodes: DefNode[]): Edge {
  const src = nodes.find((n) => n.id === e.source);
  const h = src ? HANDLES[src.type].find((x) => x.id === e.source_handle) : undefined;
  return {
    id: e.id, source: e.source, target: e.target, sourceHandle: e.source_handle,
    style: { stroke: h?.color ?? "#64748b", strokeWidth: 1.6 },
  };
}

export function toDefinition(nodes: Node<FlowNodeData>[], edges: Edge[]): Definition {
  return {
    schema_version: 1,
    nodes: nodes.map((n) => ({ ...n.data.node, position: { x: Math.round(n.position.x), y: Math.round(n.position.y) } })),
    edges: edges.map((e) => ({ id: e.id, source: e.source, target: e.target, source_handle: e.sourceHandle ?? "next" })),
  };
}
