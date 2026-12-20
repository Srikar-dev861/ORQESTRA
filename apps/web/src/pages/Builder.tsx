import { Alert, Anchor, Badge, Button, Code, Drawer, Group, Kbd, Paper, ScrollArea, Stack, Table, Text, Title, Tooltip, UnstyledButton } from "@mantine/core";
import { notifications } from "@mantine/notifications";
import { IconAlertTriangle, IconCheck, IconChecks, IconChevronRight, IconDeviceFloppy, IconGitBranch, IconHistory, IconMap, IconUserCheck, IconWorldUpload } from "@tabler/icons-react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  Background, BackgroundVariant, ConnectionLineType, Controls, MiniMap, Panel, ReactFlow, ReactFlowProvider, useEdgesState, useNodesState, useReactFlow,
  type Connection, type Edge, type Node, type OnConnectEnd,
} from "@xyflow/react";
import { useCallback, useEffect, useMemo, useState } from "react";
import { Link, useParams } from "react-router";
import { ApiError, api, errorMessage, unwrap } from "../api/client";
import { AiDock } from "../builder/AiDock";
import { ConfigPanel } from "../builder/ConfigPanel";
import { nodeTypes, type FlowNodeData } from "../builder/FlowNode";
import { styledEdge, toDefinition, toFlow } from "../builder/convert";
import type { DefNode, Definition, Issue, NodeType } from "../builder/types";
import { HANDLES, defaultConfig } from "../builder/types";
import { useFormatTime } from "../lib/hooks";
import classes from "./Builder.module.css";

const DRAG_TYPE = "application/x-orqestra-step";

export function BuilderPage() {
  return <ReactFlowProvider><Builder /></ReactFlowProvider>;
}

const PALETTE: { type: NodeType; label: string; icon: typeof IconGitBranch; prefix: string; key: string }[] = [
  { type: "condition", label: "Condition", icon: IconGitBranch, prefix: "check", key: "C" },
  { type: "webhook", label: "Webhook", icon: IconWorldUpload, prefix: "call", key: "W" },
  { type: "task", label: "Task", icon: IconUserCheck, prefix: "task", key: "T" },
];
const NODE_W = 220;
const GAP_X = 300;
const GAP_Y = 150;

type QuickAdd = { x: number; y: number; flow: { x: number; y: number }; source: string; handle: string };

function isTyping(e: KeyboardEvent) {
  const t = e.target as HTMLElement | null;
  return !!t && (t.isContentEditable || ["INPUT", "TEXTAREA", "SELECT"].includes(t.tagName));
}

function Builder() {
  const { id } = useParams();
  const qc = useQueryClient();
  const fmt = useFormatTime();
  const rf = useReactFlow();
  const wf = useQuery({ queryKey: ["workflow", id], queryFn: () => unwrap(api.GET("/api/workflows/{workflow_id}", { params: { path: { workflow_id: id! } } })) });
  const [nodes, setNodes, onNodesChange] = useNodesState<Node<FlowNodeData>>([]);
  const [edges, setEdges, onEdgesChange] = useEdgesState<Edge>([]);
  const [selected, setSelected] = useState<string | null>(null);
  const [issues, setIssues] = useState<Issue[]>([]);
  const [dirty, setDirty] = useState(false);
  const [versionsOpen, setVersionsOpen] = useState(false);
  const [validMsg, setValidMsg] = useState<string | null>(null);
  const [showMap, setShowMap] = useState(false);
  const [quick, setQuick] = useState<QuickAdd | null>(null);
  const [aiOpen, setAiOpen] = useState(false);

  /** Load an AI proposal into the editor as unsaved changes. Saving still goes through Save draft. */
  const applyProposal = (d: Definition) => {
    const f = toFlow(d);
    setNodes(f.nodes);
    setEdges(f.edges);
    setSelected(null);
    setIssues([]);
    setValidMsg(null);
    setDirty(true);
    setTimeout(() => rf.fitView({ padding: "32px", maxZoom: 1, duration: 250 }), 50);
    notifications.show({ message: "Proposal loaded. Review it, then Save draft to keep it." });
  };

  // Load once per workflow fetch.
  useEffect(() => {
    if (!wf.data) return;
    const f = toFlow(wf.data.draft_definition as Definition);
    setNodes(f.nodes);
    setEdges(f.edges);
    setDirty(false);
    setTimeout(() => rf.fitView({ padding: "32px", maxZoom: 1 }), 50);
  }, [wf.data?.id, wf.data?.updated_at]);

  // Keep issue markers on nodes in sync.
  useEffect(() => {
    setNodes((ns) => ns.map((n) => ({ ...n, data: { ...n.data, issueCount: issues.filter((i) => i.node_id === n.id).length } })));
  }, [issues]);

  // Highlight the selected node's edges so a path is easy to follow.
  useEffect(() => {
    setEdges((es) => es.map((e) => {
      const on = !!selected && (e.source === selected || e.target === selected);
      return { ...e, animated: false, zIndex: on ? 1 : 0, style: { ...e.style, stroke: on ? "#0D5462" : "#8A939E", strokeWidth: on ? 2 : 1.5 } };
    }));
  }, [selected, edges.length]);

  useEffect(() => {
    const h = (e: BeforeUnloadEvent) => { if (dirty) { e.preventDefault(); } };
    window.addEventListener("beforeunload", h);
    return () => window.removeEventListener("beforeunload", h);
  }, [dirty]);

  const definition = useMemo(() => toDefinition(nodes, edges), [nodes, edges]);
  const selectedNode = nodes.find((n) => n.id === selected)?.data.node;

  const connect = useCallback((source: string, handle: string, target: string) => {
    setEdges((es) => {
      // An output may feed several steps: they run as parallel branches. Only an exact duplicate is skipped.
      const rest = es.filter((e) => !(e.source === source && (e.sourceHandle ?? "next") === handle && e.target === target));
      return [...rest, styledEdge({ id: `e_${source}_${handle}_${target}`, source, target, source_handle: handle }, nodes.map((n) => n.data.node))];
    });
    setDirty(true);
  }, [nodes, setEdges]);

  const onConnect = useCallback((c: Connection) => {
    if (!c.source || !c.target || c.source === c.target) return;
    const target = nodes.find((n) => n.id === c.target);
    if (target?.data.node.type === "trigger") return;
    connect(c.source, c.sourceHandle ?? "next", c.target);
  }, [nodes, connect]);

  // Dropping a connection on empty canvas offers to add the next step right there, already connected.
  const onConnectEnd: OnConnectEnd = useCallback((event, state) => {
    if (state.isValid || !state.fromNode || state.fromHandle?.type !== "source") return;
    const pt = "changedTouches" in event ? event.changedTouches[0] : event;
    const bounds = (document.querySelector(".react-flow") as HTMLElement).getBoundingClientRect();
    setQuick({
      x: pt.clientX - bounds.left, y: pt.clientY - bounds.top,
      flow: rf.screenToFlowPosition({ x: pt.clientX, y: pt.clientY }),
      source: state.fromNode.id, handle: state.fromHandle.id ?? "next",
    });
  }, [rf]);

  const nextId = (prefix: string) => {
    let i = 1;
    while (nodes.some((n) => n.id === `${prefix}_${i}`)) i++;
    return `${prefix}_${i}`;
  };

  /** Free output on a node (first handle with no edge), used to auto-connect a new step. */
  const freeHandle = (nodeId: string) => {
    const n = nodes.find((x) => x.id === nodeId);
    if (!n) return undefined;
    return HANDLES[n.data.node.type].find((h) => !edges.some((e) => e.source === nodeId && (e.sourceHandle ?? "next") === h.id))?.id;
  };

  const addNode = (type: NodeType, prefix: string, at?: { position: { x: number; y: number }; source: string; handle: string }, drop?: { x: number; y: number }) => {
    const nid = nextId(prefix);
    let position: { x: number; y: number };
    let from: { source: string; handle: string } | undefined = at ? { source: at.source, handle: at.handle } : undefined;
    if (drop) {
      // Dragged from the toolbar: place it where it was dropped, unconnected.
      position = { x: drop.x - NODE_W / 2, y: drop.y - 40 };
    } else if (at) {
      position = { x: at.position.x, y: at.position.y - 50 };
    } else {
      const anchorId = selected ?? nodes.find((n) => n.data.node.type === "trigger")?.id;
      const anchor = nodes.find((n) => n.id === anchorId);
      if (anchor) {
        const handle = freeHandle(anchor.id);
        const siblings = edges.filter((e) => e.source === anchor.id).length;
        position = { x: anchor.position.x + GAP_X, y: anchor.position.y + siblings * GAP_Y };
        // Nudge down until the spot is clear so new steps never stack on each other.
        while (nodes.some((n) => Math.abs(n.position.x - position.x) < NODE_W && Math.abs(n.position.y - position.y) < 120)) position.y += GAP_Y;
        if (handle) from = { source: anchor.id, handle };
      } else {
        const c = rf.screenToFlowPosition({ x: window.innerWidth / 2, y: window.innerHeight / 2 });
        position = { x: c.x - NODE_W / 2, y: c.y - 50 };
      }
    }
    const node: DefNode = { id: nid, type, position, config: defaultConfig(type) };
    setNodes((ns) => [...ns.map((n) => ({ ...n, selected: false })), { id: nid, type, position, deletable: true, selected: true, data: { node, issueCount: 0 } }]);
    if (from) {
      const src = nodes.find((n) => n.id === from!.source)?.data.node;
      setEdges((es) => [
        ...es.filter((e) => !(e.source === from!.source && (e.sourceHandle ?? "next") === from!.handle)),
        styledEdge({ id: `e_${from!.source}_${from!.handle}_${nid}`, source: from!.source, target: nid, source_handle: from!.handle }, src ? [src] : []),
      ]);
    }
    setSelected(nid);
    setDirty(true);
    setQuick(null);
    // React Flow applies the click selection after this handler; settle it on the new step.
    setTimeout(() => setNodes((ns) => ns.map((n) => (n.selected === (n.id === nid) ? n : { ...n, selected: n.id === nid }))), 0);
    if (!drop) rf.setCenter(position.x + NODE_W / 2, position.y + 60, { zoom: rf.getZoom(), duration: 250 });
  };

  const updateNode = (n: DefNode) => {
    setNodes((ns) => ns.map((x) => (x.id === n.id ? { ...x, data: { ...x.data, node: n } } : x)));
    setDirty(true);
  };
  const deleteNode = (nodeId: string) => {
    setNodes((ns) => ns.filter((n) => n.id !== nodeId));
    setEdges((es) => es.filter((e) => e.source !== nodeId && e.target !== nodeId));
    setSelected(null);
    setDirty(true);
  };

  const save = useMutation({
    mutationFn: () => unwrap(api.PUT("/api/workflows/{workflow_id}/draft", { params: { path: { workflow_id: id! } }, body: { definition: definition as any } })),
    onSuccess: () => { setDirty(false); qc.invalidateQueries({ queryKey: ["workflows"] }); notifications.show({ message: "Draft saved", color: "green" }); },
    onError: (e) => notifications.show({ message: errorMessage(e), color: "red" }),
  });
  const validate = useMutation({
    mutationFn: () => unwrap(api.POST("/api/workflows/validate", { body: { definition: definition as any } })),
    onSuccess: (r) => { setIssues(r.issues); setValidMsg(r.valid ? "No problems found. Ready to publish." : null); },
  });
  const publish = useMutation({
    mutationFn: async () => {
      await unwrap(api.PUT("/api/workflows/{workflow_id}/draft", { params: { path: { workflow_id: id! } }, body: { definition: definition as any } }));
      return unwrap(api.POST("/api/workflows/{workflow_id}/publish", { params: { path: { workflow_id: id! } } }));
    },
    onSuccess: (w) => {
      setIssues([]); setDirty(false); setValidMsg(null);
      qc.invalidateQueries({ queryKey: ["workflow", id] }); qc.invalidateQueries({ queryKey: ["workflows"] }); qc.invalidateQueries({ queryKey: ["versions", id] });
      notifications.show({ message: `Published version ${w.live_version_number}`, color: "green" });
    },
    onError: (e) => {
      if (e instanceof ApiError && Array.isArray(e.details)) setIssues(e.details as Issue[]);
      notifications.show({ message: errorMessage(e), color: "red" });
    },
  });

  // Keyboard: Ctrl/Cmd+S saves; C, W, T add a step; Escape clears the selection.
  useEffect(() => {
    const h = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "s") { e.preventDefault(); if (!save.isPending) save.mutate(); return; }
      if (isTyping(e) || e.ctrlKey || e.metaKey || e.altKey) return;
      if (e.key === "Escape") { setQuick(null); setSelected(null); return; }
      const p = PALETTE.find((x) => x.key === e.key.toUpperCase());
      if (p) { e.preventDefault(); addNode(p.type, p.prefix); }
    };
    window.addEventListener("keydown", h);
    return () => window.removeEventListener("keydown", h);
  });

  if (wf.isError) return <Alert color="red" m="lg" title="Workflow not found">This workflow does not exist in your organisation.</Alert>;
  if (!wf.data) return <Text c="dimmed" p="lg">Loading…</Text>;
  const w = wf.data;

  return (
    <div className={classes.root}>
      <header className={classes.bar}>
        <Group gap={6} wrap="nowrap" className={classes.crumbs}>
          <Anchor component={Link} to="/workflows" c="dimmed" size="sm">Workflows</Anchor>
          <IconChevronRight size={14} stroke={1.75} color="var(--text-tertiary)" />
          <Title order={2} size="h3" className={classes.name}>{w.name}</Title>
          <Text size="sm" c="dimmed" className={classes.state}>
            {w.live_version_number ? `Live v${w.live_version_number}` : "Not published"}
            {dirty ? " · unsaved" : ""}
          </Text>
        </Group>
        <Group gap="xs" wrap="nowrap">
          <Button variant="subtle" color="gray" leftSection={<IconHistory size={16} stroke={1.75} />} onClick={() => setVersionsOpen(true)}>Versions</Button>
          <Tooltip label={<>Save draft <Kbd size="xs">Ctrl</Kbd> <Kbd size="xs">S</Kbd></>}>
            <Button variant="default" leftSection={<IconDeviceFloppy size={16} stroke={1.75} />} loading={save.isPending} onClick={() => save.mutate()}>Save draft</Button>
          </Tooltip>
          <Button variant="default" leftSection={<IconChecks size={16} stroke={1.75} />} loading={validate.isPending} onClick={() => validate.mutate()}>Validate</Button>
          <Button loading={publish.isPending} onClick={() => publish.mutate()}>Publish{w.live_version_number ? ` v${w.live_version_number + 1}` : ""}</Button>
        </Group>
      </header>

      <div className={classes.body}>
        <div className={classes.canvas}>
          <ReactFlow nodes={nodes} edges={edges} nodeTypes={nodeTypes}
            onNodesChange={(ch) => { onNodesChange(ch); if (ch.toArray().some((c) => c.type === "position" || c.type === "remove")) setDirty(true); }}
            onEdgesChange={(ch) => { onEdgesChange(ch); if (ch.toArray().some((c) => c.type === "remove")) setDirty(true); }}
            onConnect={onConnect} onConnectEnd={onConnectEnd}
            onNodeClick={(_, n) => { setSelected(n.id); setQuick(null); }} onPaneClick={() => { setSelected(null); setQuick(null); }}
            onNodesDelete={(ds) => { if (ds.some((d) => d.id === selected)) setSelected(null); }}
            onMoveStart={() => setQuick(null)}
            onDragOver={(e) => { if (e.dataTransfer.types.includes(DRAG_TYPE)) { e.preventDefault(); e.dataTransfer.dropEffect = "move"; } }}
            onDrop={(e) => {
              const p = PALETTE.find((x) => x.type === e.dataTransfer.getData(DRAG_TYPE));
              if (!p) return;
              e.preventDefault();
              addNode(p.type, p.prefix, undefined, rf.screenToFlowPosition({ x: e.clientX, y: e.clientY }));
            }}
            deleteKeyCode={["Backspace", "Delete"]} fitView fitViewOptions={{ padding: "32px", maxZoom: 1 }} proOptions={{ hideAttribution: true }}
            snapToGrid snapGrid={[8, 8]} connectionLineType={ConnectionLineType.Bezier} connectionLineStyle={{ stroke: "#0D5462", strokeWidth: 2 }}
            connectionRadius={28} minZoom={0.15} maxZoom={1.75} defaultEdgeOptions={{ interactionWidth: 24 }}>
            <Background variant={BackgroundVariant.Dots} gap={16} size={1.2} color="#C4CAD1" />
            <Panel position="top-left">
              <Paper className={classes.palette} p={4} shadow="xs">
                <Text size="xs" c="dimmed" px={8}>Add step</Text>
                {PALETTE.map((p) => (
                  <Tooltip key={p.type} label={<>Click or drag to add {p.label.toLowerCase()} <Kbd size="xs">{p.key}</Kbd></>}>
                    <UnstyledButton className={classes.paletteBtn} onClick={() => addNode(p.type, p.prefix)}
                      draggable onDragStart={(e) => { e.dataTransfer.setData(DRAG_TYPE, p.type); e.dataTransfer.effectAllowed = "move"; }}>
                      <p.icon size={16} stroke={1.75} /> {p.label}
                    </UnstyledButton>
                  </Tooltip>
                ))}
              </Paper>
            </Panel>
            {(issues.length > 0 || validMsg) && (
              <Panel position="top-center">
                {validMsg ? (
                  <Alert color="green" icon={<IconCheck size={16} stroke={1.75} />} p="xs" withCloseButton onClose={() => setValidMsg(null)} className={classes.notice}>{validMsg}</Alert>
                ) : (
                  <Alert color="red" icon={<IconAlertTriangle size={16} stroke={1.75} />} p="xs" className={classes.notice}
                    title={`${issues.length} problem${issues.length > 1 ? "s" : ""} to fix before publishing`}>
                    <ScrollArea.Autosize mah={96}>
                      {issues.map((i, k) => (
                        <Text key={k} size="sm" className={i.node_id ? classes.issueLink : undefined} onClick={() => i.node_id && setSelected(i.node_id)}>
                          {i.node_id ? <Code>{i.node_id}</Code> : null} {i.message}
                        </Text>
                      ))}
                    </ScrollArea.Autosize>
                  </Alert>
                )}
              </Panel>
            )}
            <Controls showInteractive={false} position="bottom-right" className={classes.controls}>
              <button type="button" className="react-flow__controls-button" aria-label={showMap ? "Hide minimap" : "Show minimap"} title="Minimap" onClick={() => setShowMap((v) => !v)}>
                <IconMap size={14} stroke={1.75} />
              </button>
            </Controls>
            {showMap && <MiniMap position="bottom-left" pannable zoomable nodeColor="#CFE5E8" nodeStrokeColor="#0D5462" maskColor="rgba(246,247,249,.7)" className={classes.minimap} />}
          </ReactFlow>
          {quick && (
            <Paper className={classes.quick} style={{ left: quick.x, top: quick.y }} shadow="md" p={4}>
              <Text size="xs" c="dimmed" px={8} py={4}>Add a step from <span className="mono">{quick.handle}</span></Text>
              {PALETTE.map((p) => (
                <UnstyledButton key={p.type} className={classes.paletteBtn} data-autofocus
                  onClick={() => addNode(p.type, p.prefix, { position: quick.flow, source: quick.source, handle: quick.handle })}>
                  <p.icon size={16} stroke={1.75} /> {p.label}
                </UnstyledButton>
              ))}
            </Paper>
          )}
          <AiDock open={aiOpen} onOpenChange={setAiOpen} onApply={applyProposal} current={() => definition}
            canvasHasSteps={nodes.some((n) => n.data.node.type !== "trigger")} />
        </div>

        <aside className={classes.inspector} aria-label="Step settings">
          {selectedNode
            ? <ConfigPanel key={selectedNode.id} node={selectedNode} allNodes={nodes.map((n) => n.data.node)} issues={issues.filter((i) => i.node_id === selectedNode.id)}
                triggerUrl={w.trigger_url} onChange={updateNode} onDelete={() => deleteNode(selectedNode.id)} />
            : <Stack gap="lg">
                <Stack gap={4}>
                  <Title order={3}>Build the flow</Title>
                  <Text size="sm" c="dimmed">Select a step to edit it here.</Text>
                </Stack>
                <Stack gap="xs">
                  <Text size="sm"><b>Add a step.</b> Use the toolbar or press <Kbd size="xs">C</Kbd> <Kbd size="xs">W</Kbd> <Kbd size="xs">T</Kbd>. It's placed after the selected step and connected to its next free output. Or drag a toolbar button onto the canvas to drop a step exactly there.</Text>
                  <Text size="sm"><b>Connect.</b> Drag from an output on the right of a step to another step. Drop on empty canvas to add a new step there.</Text>
                  <Text size="sm"><b>Remove.</b> Select a step or a line and press <Kbd size="xs">Delete</Kbd>.</Text>
                  <Text size="sm" c="dimmed">Conditions need both true and false connected; tasks need completed and rejected.</Text>
                </Stack>
                <Stack gap={4}>
                  <Text size="sm" fw={500}>Trigger URL</Text>
                  <Code block className={classes.url}>{w.trigger_url}</Code>
                </Stack>
              </Stack>}
        </aside>
      </div>
      <VersionsDrawer open={versionsOpen} onClose={() => setVersionsOpen(false)} workflowId={id!} fmt={fmt}
        onRolledBack={() => { qc.invalidateQueries({ queryKey: ["workflow", id] }); qc.invalidateQueries({ queryKey: ["workflows"] }); }} />
    </div>
  );
}

function VersionsDrawer({ open, onClose, workflowId, fmt, onRolledBack }: { open: boolean; onClose: () => void; workflowId: string; fmt: (s?: string | null) => string; onRolledBack: () => void }) {
  const qc = useQueryClient();
  const versions = useQuery({ queryKey: ["versions", workflowId], queryFn: () => unwrap(api.GET("/api/workflows/{workflow_id}/versions", { params: { path: { workflow_id: workflowId } } })), enabled: open });
  const rollback = useMutation({
    mutationFn: (vid: string) => unwrap(api.POST("/api/workflows/{workflow_id}/rollback", { params: { path: { workflow_id: workflowId } }, body: { version_id: vid } })),
    onSuccess: (w) => { qc.invalidateQueries({ queryKey: ["versions", workflowId] }); onRolledBack(); notifications.show({ message: `Live version is now v${w.live_version_number}`, color: "green" }); },
    onError: (e) => notifications.show({ message: errorMessage(e), color: "red" }),
  });
  return (
    <Drawer opened={open} onClose={onClose} title={<Title order={3}>Published versions</Title>} position="right" size="md">
      <Text size="sm" c="dimmed" mb="md">Rolling back points the live version at an earlier one. New runs use it; runs already started stay on their own version.</Text>
      <Table>
        <Table.Thead><Table.Tr><Table.Th>Version</Table.Th><Table.Th>Published</Table.Th><Table.Th /></Table.Tr></Table.Thead>
        <Table.Tbody>
          {versions.data?.map((v) => (
            <Table.Tr key={v.id}>
              <Table.Td><span className="mono">v{v.version_number}</span> {v.is_live && <Badge color="green" ml={6}>Live</Badge>}</Table.Td>
              <Table.Td>{fmt(v.published_at)}</Table.Td>
              <Table.Td ta="right">{!v.is_live && <Button size="xs" variant="default" loading={rollback.isPending} onClick={() => rollback.mutate(v.id)}>Roll back to this</Button>}</Table.Td>
            </Table.Tr>
          ))}
        </Table.Tbody>
      </Table>
      {versions.data?.length === 0 && <Text size="sm" c="dimmed">Nothing published yet.</Text>}
    </Drawer>
  );
}
