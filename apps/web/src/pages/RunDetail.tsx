import { Alert, Anchor, Button, Collapse, Group, Kbd, Paper, SimpleGrid, Stack, Text, Title, Tooltip, UnstyledButton } from "@mantine/core";
import { IconAlertTriangle, IconChevronDown, IconChevronLeft, IconChevronRight, IconPlayerPause } from "@tabler/icons-react";
import { useQuery } from "@tanstack/react-query";
import { ReactFlow, ReactFlowProvider, useReactFlow } from "@xyflow/react";
import { useEffect, useMemo, useState } from "react";
import { Link, useParams } from "react-router";
import { api, unwrap } from "../api/client";
import { nodeTypes } from "../builder/FlowNode";
import { toFlow } from "../builder/convert";
import type { Definition } from "../builder/types";
import { Json } from "../components/Json";
import { StatusBadge } from "../components/RunStatus";
import { useFormatTime } from "../lib/hooks";
import classes from "./RunDetail.module.css";

const LIVE = new Set(["queued", "running"]);
const STEP_STATUS: Record<string, string> = { succeeded: "succeeded", failed: "failed", waiting: "paused", running: "running" };

export function RunDetailPage() {
  const { id } = useParams();
  const fmt = useFormatTime();
  const q = useQuery({
    queryKey: ["run", id],
    queryFn: () => fetchRun(id!),
    refetchInterval: (query) => (query.state.status === "error" ? false : query.state.data && !LIVE.has(query.state.data.status) && query.state.data.status !== "paused" ? false : 2000),
  });
  const r = q.data;
  const [step, setStep] = useState<number | null>(null);
  const [open, setOpen] = useState<Set<number>>(new Set());

  // Arrow keys walk the executed path (replay).
  useEffect(() => {
    if (!r || r.nodes.length === 0) return;
    const h = (e: KeyboardEvent) => {
      const t = e.target as HTMLElement;
      if (["INPUT", "TEXTAREA"].includes(t.tagName)) return;
      if (e.key === "ArrowRight" || e.key === "ArrowDown") { e.preventDefault(); setStep((s) => Math.min((s ?? -1) + 1, r.nodes.length - 1)); }
      if (e.key === "ArrowLeft" || e.key === "ArrowUp") { e.preventDefault(); setStep((s) => Math.max((s ?? 1) - 1, 0)); }
    };
    window.addEventListener("keydown", h);
    return () => window.removeEventListener("keydown", h);
  }, [r?.nodes.length]);

  if (q.isError) return <Alert color="red" title="Run not found">This run does not exist in your organisation.</Alert>;
  if (!r) return <Text c="dimmed">Loading…</Text>;
  const duration = r.finished_at && r.started_at ? `${((+new Date(r.finished_at) - +new Date(r.started_at)) / 1000).toFixed(2)} s` : "—";
  const openTask = r.tasks.find((t) => t.status === "open");
  const toggle = (i: number) => setOpen((s) => { const n = new Set(s); n.has(i) ? n.delete(i) : n.add(i); return n; });

  return (
    <Stack gap="lg" maw={1280} mx="auto" w="100%">
      <Stack gap={6}>
        <Group gap={6}>
          <Anchor component={Link} to="/runs" size="sm" c="dimmed">Run history</Anchor>
          <IconChevronRight size={14} stroke={1.75} color="var(--text-tertiary)" />
          <Text size="sm" c="dimmed">{r.workflow_name} <span className="mono">v{r.version_number}</span></Text>
        </Group>
        <Group gap="sm" align="center">
          <Title order={1} className="mono" style={{ fontSize: 20, fontWeight: 500 }}>run {r.id.slice(0, 8)}</Title>
          <StatusBadge status={r.status} />
        </Group>
      </Stack>

      {openTask && (
        <Alert color="blue" icon={<IconPlayerPause size={16} stroke={1.75} />} p="sm">
          Waiting for <b>{openTask.assignee_name ?? "an assignee (needs reassignment)"}</b> to complete{" "}
          <Anchor component={Link} to={`/tasks/${openTask.id}`}>{openTask.title}</Anchor>.
        </Alert>
      )}
      {r.error != null && (
        <Alert color="red" icon={<IconAlertTriangle size={16} stroke={1.75} />} title="Run error" p="sm"><Json value={r.error} /></Alert>
      )}

      <Paper p="md">
        <SimpleGrid cols={{ base: 2, md: 4 }} spacing="lg" verticalSpacing="md">
          <KV label="Created" value={fmt(r.created_at)} />
          <KV label="Finished" value={fmt(r.finished_at)} />
          <KV label="Duration" value={duration} />
          <KV label="Mode" value={r.mode} />
          <KV label="Source IP" value={r.source_ip} mono />
          <KV label="Signed with" value={`${r.signed_with} secret`} />
          <KV label="Idempotency key" value={r.idempotency_key ?? "—"} mono />
          <KV label="User agent" value={r.user_agent || "—"} />
        </SimpleGrid>
      </Paper>

      <div className={classes.split}>
        <Paper className={classes.graph} p={0}>
          <ReactFlowProvider><RunGraph run={r} step={step} /></ReactFlowProvider>
        </Paper>
        <Paper className={classes.steps} p={0}>
          <Group justify="space-between" px="md" py="sm" className={classes.stepsHead}>
            <Stack gap={0}>
              <Title order={3}>Steps</Title>
              <Text size="xs" c="dimmed">Replay with <Kbd size="xs">←</Kbd> <Kbd size="xs">→</Kbd></Text>
            </Stack>
            <Group gap={4}>
              <Tooltip label="Previous step"><Button variant="default" size="xs" px={8} disabled={r.nodes.length === 0 || (step ?? 0) <= 0} onClick={() => setStep((s) => Math.max((s ?? 1) - 1, 0))} aria-label="Previous step"><IconChevronLeft size={16} stroke={1.75} /></Button></Tooltip>
              <Tooltip label="Next step"><Button variant="default" size="xs" px={8} disabled={r.nodes.length === 0 || (step ?? -1) >= r.nodes.length - 1} onClick={() => setStep((s) => Math.min((s ?? -1) + 1, r.nodes.length - 1))} aria-label="Next step"><IconChevronRight size={16} stroke={1.75} /></Button></Tooltip>
            </Group>
          </Group>
          <ol className={classes.list}>
            {r.nodes.map((n, i) => (
              <li key={`${n.node_id}-${n.attempt}`} className={classes.item} data-active={step === i || undefined}>
                <UnstyledButton className={classes.itemBtn} onClick={() => { setStep(i); toggle(i); }} aria-expanded={open.has(i)}>
                  <span className={classes.num}>{i + 1}</span>
                  <Stack gap={0} style={{ flex: 1, minWidth: 0 }}>
                    <Text size="sm" fw={500} className="mono" truncate>{n.node_id}</Text>
                    <Text size="xs" c="dimmed">{n.node_type}{n.attempt > 1 || n.node_type === "webhook" ? ` · attempt ${n.attempt}` : ""} · {fmt(n.started_at)}</Text>
                  </Stack>
                  <StatusBadge status={STEP_STATUS[n.status] ?? n.status} label={n.status === "waiting" ? "Waiting" : undefined} />
                  <IconChevronDown size={16} stroke={1.75} className={classes.chev} data-open={open.has(i) || undefined} />
                </UnstyledButton>
                <Collapse expanded={open.has(i)} transitionDuration={200}>
                  <Stack gap="xs" className={classes.detail}>
                    <Text size="xs" c="dimmed">Input</Text><Json value={n.input} />
                    <Text size="xs" c="dimmed">Output</Text><Json value={n.output} />
                    {n.error != null && <><Text size="xs" c="red.7">Error</Text><Json value={n.error} /></>}
                  </Stack>
                </Collapse>
              </li>
            ))}
          </ol>
          {r.nodes.length === 0 && <Text size="sm" c="dimmed" p="md">Waiting for a worker to start this run…</Text>}
        </Paper>
      </div>

      {r.tasks.length > 0 && (
        <Paper p="md">
          <Title order={3} mb="sm">Tasks</Title>
          <Stack gap="xs">
            {r.tasks.map((t) => (
              <Group key={t.id} gap="sm" wrap="nowrap">
                <Anchor component={Link} to={`/tasks/${t.id}`} size="sm">{t.title}</Anchor>
                <StatusBadge status={t.status} />
                <Text size="sm" c="dimmed">{t.assignee_name ?? "Unassigned (needs reassignment)"}</Text>
                {t.comment && <Text size="sm" c="dimmed">· “{t.comment}”</Text>}
              </Group>
            ))}
          </Stack>
        </Paper>
      )}

      <SimpleGrid cols={{ base: 1, md: r.output != null ? 2 : 1 }} spacing="lg">
        <Paper p="md"><Title order={3} mb="sm">Trigger payload</Title><Json value={r.trigger_payload} /></Paper>
        {r.output != null && <Paper p="md"><Title order={3} mb="sm">Final output</Title><Json value={r.output} /></Paper>}
      </SimpleGrid>
    </Stack>
  );
}

const fetchRun = (id: string) => unwrap(api.GET("/api/runs/{run_id}", { params: { path: { run_id: id } } }));
type RunData = Awaited<ReturnType<typeof fetchRun>>;

/** Read-only run graph. The executed path is drawn solid; the selected replay step is ringed and centred. */
function RunGraph({ run, step }: { run: RunData; step: number | null }) {
  const rf = useReactFlow();
  const flow = useMemo(() => {
    const f = toFlow(run.definition as Definition);
    const last: Record<string, string> = {};
    for (const n of run.nodes) last[n.node_id] = STEP_STATUS[n.status] ?? n.status;
    const visited = new Set(Object.keys(last));
    const current = step != null ? run.nodes[step]?.node_id : undefined;
    const taken = (src: string, tgt: string) => visited.has(src) && visited.has(tgt);
    f.nodes = f.nodes.map((n) => ({
      ...n, draggable: false, selectable: false, selected: n.id === current,
      style: { opacity: visited.has(n.id) ? 1 : 0.45 },
      data: { ...n.data, status: last[n.id], taken: f.edges.filter((e) => e.source === n.id && taken(e.source, e.target)).map((e) => e.sourceHandle ?? "next") },
    }));
    f.edges = f.edges.map((e) => {
      const on = taken(e.source, e.target);
      const failed = on && last[e.target] === "failed";
      return { ...e, style: { stroke: on ? (failed ? "#D0342C" : "#1F8A4C") : "#C4CAD1", strokeWidth: on ? 2 : 1.25, opacity: on ? 1 : 0.6 } };
    });
    return f;
  }, [run, step]);

  useEffect(() => {
    const t = setTimeout(() => rf.fitView({ padding: "40px", maxZoom: 1 }), 60);
    return () => clearTimeout(t);
  }, [run.id]);

  useEffect(() => {
    if (step == null) return;
    const n = flow.nodes.find((x) => x.id === run.nodes[step]?.node_id);
    if (n) rf.setCenter(n.position.x + 110, n.position.y + 60, { zoom: Math.max(rf.getZoom(), 0.8), duration: 250 });
  }, [step]);

  return (
    <ReactFlow nodes={flow.nodes} edges={flow.edges} nodeTypes={nodeTypes} fitView fitViewOptions={{ padding: "40px", maxZoom: 1 }}
      nodesConnectable={false} elementsSelectable={false} proOptions={{ hideAttribution: true }} minZoom={0.3}
      zoomOnScroll={false} preventScrolling={false} zoomOnPinch panOnDrag />
  );
}

function KV({ label, value, mono }: { label: string; value: string; mono?: boolean }) {
  return (
    <Stack gap={2} style={{ minWidth: 0 }}>
      <Text size="xs" c="dimmed">{label}</Text>
      <Text size="sm" className={mono ? "mono" : undefined} style={{ wordBreak: "break-all" }}>{value}</Text>
    </Stack>
  );
}
