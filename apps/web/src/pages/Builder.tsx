import { Alert, Badge, Button, Drawer, Group, Paper, ScrollArea, Stack, Table, Text, Title, Tooltip } from "@mantine/core";
import { notifications } from "@mantine/notifications";
import { IconArrowLeft, IconDeviceFloppy, IconGitBranch, IconHistory, IconRocket, IconChecks, IconUserCheck, IconWorldUpload } from "@tabler/icons-react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Background, Controls, ReactFlow, ReactFlowProvider, useEdgesState, useNodesState, useReactFlow, type Connection, type Edge, type Node } from "@xyflow/react";
import { useCallback, useEffect, useMemo, useState } from "react";
import { Link, useParams } from "react-router";
import { ApiError, api, errorMessage, unwrap } from "../api/client";
import { ConfigPanel } from "../builder/ConfigPanel";
import { nodeTypes, type FlowNodeData } from "../builder/FlowNode";
import { styledEdge, toDefinition, toFlow } from "../builder/convert";
import type { DefNode, Definition, Issue, NodeType } from "../builder/types";
import { defaultConfig } from "../builder/types";
import { useFormatTime } from "../lib/hooks";

export function BuilderPage() {
  return <ReactFlowProvider><Builder /></ReactFlowProvider>;
}

const PALETTE: { type: NodeType; label: string; icon: typeof IconGitBranch; prefix: string }[] = [
  { type: "condition", label: "Condition", icon: IconGitBranch, prefix: "check" },
  { type: "webhook", label: "Webhook", icon: IconWorldUpload, prefix: "call" },
  { type: "task", label: "Task", icon: IconUserCheck, prefix: "task" },
];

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

  // Load once per workflow fetch.
  useEffect(() => {
    if (!wf.data) return;
    const f = toFlow(wf.data.draft_definition as Definition);
    setNodes(f.nodes);
    setEdges(f.edges);
    setDirty(false);
    setTimeout(() => rf.fitView({ padding: 0.3, maxZoom: 1 }), 50);
  }, [wf.data?.id, wf.data?.updated_at]);

  // Keep issue badges on nodes in sync.
  useEffect(() => {
    setNodes((ns) => ns.map((n) => ({ ...n, data: { ...n.data, issueCount: issues.filter((i) => i.node_id === n.id).length } })));
  }, [issues]);

  useEffect(() => {
    const h = (e: BeforeUnloadEvent) => { if (dirty) { e.preventDefault(); } };
    window.addEventListener("beforeunload", h);
    return () => window.removeEventListener("beforeunload", h);
  }, [dirty]);

  const definition = useMemo(() => toDefinition(nodes, edges), [nodes, edges]);
  const selectedNode = nodes.find((n) => n.id === selected)?.data.node;

  const onConnect = useCallback((c: Connection) => {
    if (!c.source || !c.target || c.source === c.target) return;
    const target = nodes.find((n) => n.id === c.target);
    if (target?.data.node.type === "trigger") return;
    const handle = c.sourceHandle ?? "next";
    setEdges((es) => {
      const rest = es.filter((e) => !(e.source === c.source && (e.sourceHandle ?? "next") === handle)); // one edge per output
      return [...rest, styledEdge({ id: `e_${c.source}_${handle}_${c.target}`, source: c.source!, target: c.target!, source_handle: handle }, nodes.map((n) => n.data.node))];
    });
    setDirty(true);
  }, [nodes, setEdges]);

  const addNode = (type: NodeType, prefix: string) => {
    let i = 1;
    while (nodes.some((n) => n.id === `${prefix}_${i}`)) i++;
    const id = `${prefix}_${i}`;
    const center = rf.screenToFlowPosition({ x: window.innerWidth / 2, y: window.innerHeight / 2 });
    const node: DefNode = { id, type, position: { x: center.x - 115 + nodes.length * 12, y: center.y - 50 }, config: defaultConfig(type) };
    setNodes((ns) => [...ns, { id, type, position: node.position, deletable: true, data: { node, issueCount: 0 } }]);
    setSelected(id);
    setDirty(true);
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
    onSuccess: (r) => { setIssues(r.issues); setValidMsg(r.valid ? "Valid: ready to publish" : null); },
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

  if (!wf.data) return <Text c="dimmed">Loading…</Text>;
  const w = wf.data;
  const generalIssues = issues.filter((i) => !i.node_id);

  return (
    <Stack gap="xs" h="calc(100vh - 84px)">
      <Group justify="space-between">
        <Group gap="sm">
          <Button component={Link} to="/workflows" variant="subtle" color="gray" size="xs" leftSection={<IconArrowLeft size={14} />}>Workflows</Button>
          <Title order={4}>{w.name}</Title>
          <Badge variant="light" color={w.status === "active" ? "green" : w.status === "archived" ? "orange" : "gray"}>{w.status}</Badge>
          {w.live_version_number && <Badge variant="outline" color="gray">live v{w.live_version_number}</Badge>}
          {dirty && <Badge color="yellow" variant="light">unsaved changes</Badge>}
        </Group>
        <Group gap="xs">
          {PALETTE.map((p) => (
            <Tooltip key={p.type} label={`Add ${p.label.toLowerCase()} node`}>
              <Button variant="default" size="xs" leftSection={<p.icon size={14} />} onClick={() => addNode(p.type, p.prefix)}>{p.label}</Button>
            </Tooltip>
          ))}
          <Button variant="default" size="xs" leftSection={<IconHistory size={14} />} onClick={() => setVersionsOpen(true)}>Versions</Button>
          <Button variant="default" size="xs" leftSection={<IconDeviceFloppy size={14} />} loading={save.isPending} onClick={() => save.mutate()}>Save draft</Button>
          <Button variant="default" size="xs" leftSection={<IconChecks size={14} />} loading={validate.isPending} onClick={() => validate.mutate()}>Validate</Button>
          <Button size="xs" leftSection={<IconRocket size={14} />} loading={publish.isPending} onClick={() => publish.mutate()}>Publish</Button>
        </Group>
      </Group>
      {validMsg && <Alert color="green" variant="light" p="xs" withCloseButton onClose={() => setValidMsg(null)}>{validMsg}</Alert>}
      {issues.length > 0 && (
        <Alert color="red" variant="light" p="xs" title={`${issues.length} problem${issues.length > 1 ? "s" : ""} to fix before publishing`}>
          <ScrollArea.Autosize mah={90}>
            {issues.map((i, k) => (
              <Text key={k} size="xs" style={{ cursor: i.node_id ? "pointer" : undefined }} onClick={() => i.node_id && setSelected(i.node_id)}>
                {i.node_id ? <b>{i.node_id}: </b> : null}{i.message}
              </Text>
            ))}
          </ScrollArea.Autosize>
        </Alert>
      )}
      {generalIssues.length === 0 && null}
      <Group align="stretch" gap="xs" style={{ flex: 1, minHeight: 0 }} wrap="nowrap">
        <Paper style={{ flex: 1, minWidth: 0 }}>
          <ReactFlow nodes={nodes} edges={edges} nodeTypes={nodeTypes}
            onNodesChange={(ch) => { onNodesChange(ch); if (ch.toArray().some((c) => c.type === "position" || c.type === "remove")) setDirty(true); }}
            onEdgesChange={(ch) => { onEdgesChange(ch); if (ch.toArray().some((c) => c.type === "remove")) setDirty(true); }}
            onConnect={onConnect}
            onNodeClick={(_, n) => setSelected(n.id)} onPaneClick={() => setSelected(null)}
            onNodesDelete={(ds) => { if (ds.some((d) => d.id === selected)) setSelected(null); }}
            deleteKeyCode={["Backspace", "Delete"]} fitView fitViewOptions={{ padding: 0.3, maxZoom: 1 }} proOptions={{ hideAttribution: true }}>
            <Background gap={16} color="#e2e8f0" />
            <Controls showInteractive={false} />
          </ReactFlow>
        </Paper>
        <Paper w={380} p="sm" style={{ overflow: "auto" }}>
          {selectedNode
            ? <ConfigPanel key={selectedNode.id} node={selectedNode} allNodes={nodes.map((n) => n.data.node)} issues={issues.filter((i) => i.node_id === selectedNode.id)}
                triggerUrl={w.trigger_url} onChange={updateNode} onDelete={() => deleteNode(selectedNode.id)} />
            : <Stack gap="xs">
                <Title order={5}>Build your workflow</Title>
                <Text size="sm" c="dimmed">Add nodes from the toolbar, drag from a node's coloured output dot to another node to connect them, and click a node to configure it. Press Delete to remove a selected node or edge.</Text>
                <Text size="sm" c="dimmed">Conditions need both true and false connected; tasks need completed and rejected connected.</Text>
                <Text size="sm" fw={500} mt="sm">Trigger URL</Text>
                <Text size="xs" className="mono" style={{ wordBreak: "break-all" }}>{w.trigger_url}</Text>
              </Stack>}
        </Paper>
      </Group>
      <VersionsDrawer open={versionsOpen} onClose={() => setVersionsOpen(false)} workflowId={id!} fmt={fmt}
        onRolledBack={() => { qc.invalidateQueries({ queryKey: ["workflow", id] }); qc.invalidateQueries({ queryKey: ["workflows"] }); }} />
    </Stack>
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
    <Drawer opened={open} onClose={onClose} title="Published versions" position="right" size="md">
      <Text size="sm" c="dimmed" mb="sm">Rolling back points the live version at an earlier one. New runs use it; runs already started stay on their own version.</Text>
      <Table>
        <Table.Thead><Table.Tr><Table.Th>Version</Table.Th><Table.Th>Published</Table.Th><Table.Th /></Table.Tr></Table.Thead>
        <Table.Tbody>
          {versions.data?.map((v) => (
            <Table.Tr key={v.id}>
              <Table.Td>v{v.version_number} {v.is_live && <Badge size="xs" color="green" ml={4}>live</Badge>}</Table.Td>
              <Table.Td>{fmt(v.published_at)}</Table.Td>
              <Table.Td>{!v.is_live && <Button size="xs" variant="default" loading={rollback.isPending} onClick={() => rollback.mutate(v.id)}>Roll back to this</Button>}</Table.Td>
            </Table.Tr>
          ))}
        </Table.Tbody>
      </Table>
      {versions.data?.length === 0 && <Text size="sm" c="dimmed">Nothing published yet.</Text>}
    </Drawer>
  );
}
