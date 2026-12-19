import { Accordion, Anchor, Badge, Button, Grid, Group, Paper, SimpleGrid, Stack, Table, Text, Title } from "@mantine/core";
import { IconArrowLeft } from "@tabler/icons-react";
import { useQuery } from "@tanstack/react-query";
import { ReactFlow, ReactFlowProvider } from "@xyflow/react";
import { useMemo } from "react";
import { Link, useParams } from "react-router";
import { api, unwrap } from "../api/client";
import { nodeTypes } from "../builder/FlowNode";
import { toFlow } from "../builder/convert";
import type { Definition } from "../builder/types";
import { Json } from "../components/Json";
import { RunStatus } from "../components/RunStatus";
import { useFormatTime } from "../lib/hooks";

const LIVE = new Set(["queued", "running"]);
const NODE_COLOR: Record<string, string> = { succeeded: "green", failed: "red", waiting: "yellow", running: "blue" };

export function RunDetailPage() {
  const { id } = useParams();
  const fmt = useFormatTime();
  const q = useQuery({
    queryKey: ["run", id],
    queryFn: () => unwrap(api.GET("/api/runs/{run_id}", { params: { path: { run_id: id! } } })),
    refetchInterval: (query) => (query.state.data && !LIVE.has(query.state.data.status) && query.state.data.status !== "paused" ? false : 2000),
  });
  const r = q.data;
  const flow = useMemo(() => {
    if (!r) return null;
    const f = toFlow(r.definition as Definition);
    const last: Record<string, string> = {};
    for (const n of r.nodes) last[n.node_id] = n.status;
    f.nodes = f.nodes.map((n) => ({ ...n, draggable: false, selectable: false, data: { ...n.data, status: last[n.id] } }));
    const visited = new Set(Object.keys(last));
    f.edges = f.edges.map((e) => ({ ...e, style: { ...e.style, opacity: visited.has(e.source) && visited.has(e.target) ? 1 : 0.25 } }));
    return f;
  }, [r]);
  if (!r) return <Text c="dimmed">Loading…</Text>;
  const duration = r.finished_at && r.started_at ? `${((+new Date(r.finished_at) - +new Date(r.started_at)) / 1000).toFixed(2)} s` : "—";

  return (
    <Stack gap="md">
      <Group justify="space-between">
        <Group gap="sm">
          <Button component={Link} to="/runs" variant="subtle" color="gray" size="xs" leftSection={<IconArrowLeft size={14} />}>Runs</Button>
          <Title order={4}>{r.workflow_name}</Title>
          <Badge variant="outline" color="gray">v{r.version_number}</Badge>
          <RunStatus status={r.status} />
        </Group>
        <Text size="xs" className="mono" c="dimmed">run {r.id}</Text>
      </Group>
      <SimpleGrid cols={{ base: 2, md: 4 }}>
        <Info label="Created" value={fmt(r.created_at)} />
        <Info label="Finished" value={fmt(r.finished_at)} />
        <Info label="Duration" value={duration} />
        <Info label="Mode" value={r.mode} />
        <Info label="Source IP" value={r.source_ip} />
        <Info label="Signed with" value={`${r.signed_with} secret`} />
        <Info label="Idempotency key" value={r.idempotency_key ?? "—"} />
        <Info label="User agent" value={r.user_agent || "—"} />
      </SimpleGrid>
      {r.error != null && <Paper p="sm" style={{ borderColor: "#fca5a5", background: "#fef2f2" }}><Text fw={600} c="red.8" size="sm">Run error</Text><Json value={r.error} /></Paper>}
      {r.tasks.length > 0 && (
        <Paper p="sm">
          <Text fw={600} size="sm" mb={4}>Tasks</Text>
          {r.tasks.map((t) => (
            <Group key={t.id} gap="xs">
              <Anchor component={Link} to={`/tasks/${t.id}`} size="sm">{t.title}</Anchor>
              <Badge size="sm" variant="light" color={t.status === "completed" ? "green" : t.status === "rejected" ? "red" : t.status === "open" ? "yellow" : "gray"}>{t.status}</Badge>
              <Text size="sm" c="dimmed">{t.assignee_name ?? "unassigned (needs reassignment)"}</Text>
              {t.comment && <Text size="sm" c="dimmed">· “{t.comment}”</Text>}
            </Group>
          ))}
        </Paper>
      )}
      <Grid>
        <Grid.Col span={{ base: 12, lg: 7 }}>
          <Paper h={360}>
            {flow && <ReactFlowProvider><ReactFlow nodes={flow.nodes} edges={flow.edges} nodeTypes={nodeTypes} fitView fitViewOptions={{ padding: 0.2, maxZoom: 1 }}
              nodesConnectable={false} proOptions={{ hideAttribution: true }} /></ReactFlowProvider>}
          </Paper>
        </Grid.Col>
        <Grid.Col span={{ base: 12, lg: 5 }}>
          <Paper p="sm" h={360} style={{ overflow: "auto" }}>
            <Text fw={600} size="sm" mb={4}>Trigger payload</Text>
            <Json value={r.trigger_payload} />
            {r.output != null && <><Text fw={600} size="sm" mt="sm" mb={4}>Final output</Text><Json value={r.output} /></>}
          </Paper>
        </Grid.Col>
      </Grid>
      <Paper p="sm">
        <Text fw={600} size="sm" mb="xs">Step-by-step</Text>
        <Accordion multiple variant="separated" chevronPosition="left">
          {r.nodes.map((n) => (
            <Accordion.Item key={`${n.node_id}-${n.attempt}`} value={`${n.node_id}-${n.attempt}`}>
              <Accordion.Control>
                <Group gap="sm">
                  <Text fw={500} className="mono">{n.node_id}</Text>
                  <Text size="sm" c="dimmed">{n.node_type}{n.attempt > 1 || n.node_type === "webhook" ? ` · attempt ${n.attempt}` : ""}</Text>
                  <Badge size="sm" variant="light" color={NODE_COLOR[n.status] ?? "gray"}>{n.status}</Badge>
                  <Text size="xs" c="dimmed">{fmt(n.started_at)}</Text>
                </Group>
              </Accordion.Control>
              <Accordion.Panel>
                <Table withColumnBorders={false} verticalSpacing={4}>
                  <Table.Tbody>
                    <Table.Tr><Table.Td w={80} valign="top"><Text size="sm" c="dimmed">Input</Text></Table.Td><Table.Td><Json value={n.input} /></Table.Td></Table.Tr>
                    <Table.Tr><Table.Td valign="top"><Text size="sm" c="dimmed">Output</Text></Table.Td><Table.Td><Json value={n.output} /></Table.Td></Table.Tr>
                    {n.error != null && <Table.Tr><Table.Td valign="top"><Text size="sm" c="red">Error</Text></Table.Td><Table.Td><Json value={n.error} /></Table.Td></Table.Tr>}
                  </Table.Tbody>
                </Table>
              </Accordion.Panel>
            </Accordion.Item>
          ))}
        </Accordion>
        {r.nodes.length === 0 && <Text size="sm" c="dimmed">Waiting for a worker to start this run…</Text>}
      </Paper>
    </Stack>
  );
}

function Info({ label, value }: { label: string; value: string }) {
  return (
    <Paper p="xs">
      <Text size="xs" c="dimmed">{label}</Text>
      <Text size="sm" fw={500} style={{ wordBreak: "break-all" }}>{value}</Text>
    </Paper>
  );
}
