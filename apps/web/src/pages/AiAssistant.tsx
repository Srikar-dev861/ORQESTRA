import { Alert, Badge, Button, Group, List, Modal, Paper, ScrollArea, Stack, Text, Textarea, TextInput } from "@mantine/core";
import { notifications } from "@mantine/notifications";
import { IconAlertTriangle, IconRefresh, IconSend, IconSparkles } from "@tabler/icons-react";
import { useMutation } from "@tanstack/react-query";
import { ReactFlow, ReactFlowProvider } from "@xyflow/react";
import { useEffect, useMemo, useRef, useState } from "react";
import { useNavigate } from "react-router";
import { api, errorMessage, unwrap } from "../api/client";
import type { components } from "../api/schema";
import { nodeTypes } from "../builder/FlowNode";
import { toFlow } from "../builder/convert";
import type { Definition } from "../builder/types";
import { Page } from "../components/Page";

type Session = components["schemas"]["SessionOut"];

const EXAMPLES = [
  "When a payment over 5000 arrives, ask a finance user to review it, then call our release endpoint if approved or the block endpoint if rejected.",
  "For high-priority tickets from paid customers, open an incident at https://example.com/incidents and let the ticket owner approve the escalation.",
];

export function AiAssistantPage() {
  const nav = useNavigate();
  const [session, setSession] = useState<Session | null>(null);
  const [text, setText] = useState("");
  const [acceptOpen, setAcceptOpen] = useState(false);
  const [name, setName] = useState("");
  const scroller = useRef<HTMLDivElement>(null);

  const start = useMutation({
    mutationFn: async () => unwrap(api.POST("/api/ai/sessions")),
    onSuccess: setSession,
    onError: (e) => notifications.show({ color: "red", message: errorMessage(e) }),
  });
  useEffect(() => { start.mutate(); }, []); // eslint-disable-line react-hooks/exhaustive-deps

  const say = useMutation({
    mutationFn: async (t: string) => unwrap(api.POST("/api/ai/sessions/{session_id}/messages",
      { params: { path: { session_id: session!.id } }, body: { text: t } })),
    onSuccess: (s) => { setSession(s); setText(""); },
    onError: (e) => notifications.show({ color: "red", title: "AI assistant", message: errorMessage(e) }),
  });
  const accept = useMutation({
    mutationFn: async () => unwrap(api.POST("/api/ai/sessions/{session_id}/accept",
      { params: { path: { session_id: session!.id } }, body: { name } })),
    onSuccess: (r) => { notifications.show({ color: "green", message: "Saved as a draft. Review it and publish when ready." }); nav(`/workflows/${r.workflow_id}`); },
    onError: (e) => notifications.show({ color: "red", message: errorMessage(e) }),
  });
  const discard = useMutation({
    mutationFn: async () => unwrap(api.POST("/api/ai/sessions/{session_id}/discard", { params: { path: { session_id: session!.id } } })),
    onSuccess: () => { setSession(null); start.mutate(); },
  });

  useEffect(() => { scroller.current?.scrollTo({ top: scroller.current.scrollHeight }); }, [session?.messages.length, say.isPending]);

  const flow = useMemo(() => session?.draft_definition ? toFlow(session.draft_definition as unknown as Definition) : null, [session?.draft_definition]);
  const send = () => { const t = text.trim(); if (t && !say.isPending) say.mutate(t); };

  return (
    <Page title="AI assistant" subtitle="Describe a workflow. The assistant proposes it, you review it, and accepting saves a draft. Nothing is published automatically."
      actions={<Button variant="default" leftSection={<IconRefresh size={16} />} onClick={() => discard.mutate()} disabled={!session}>New conversation</Button>}>
      <div style={{ display: "grid", gridTemplateColumns: "minmax(340px, 420px) 1fr", gap: 16, height: "calc(100vh - 170px)" }}>
        <Paper withBorder style={{ display: "flex", flexDirection: "column", minHeight: 0 }}>
          <ScrollArea viewportRef={scroller} style={{ flex: 1 }} p="md">
            <Stack gap="sm">
              {session?.messages.length === 0 && (
                <Stack gap="xs">
                  <Text size="sm" c="dimmed">Try one of these, or write your own:</Text>
                  {EXAMPLES.map((e) => <Paper key={e} withBorder p="xs" style={{ cursor: "pointer" }} onClick={() => setText(e)}><Text size="sm">{e}</Text></Paper>)}
                </Stack>
              )}
              {session?.messages.map((m, i) => (
                <Paper key={i} p="sm" radius="md" bg={m.role === "user" ? "brand.0" : "gray.0"} ml={m.role === "user" ? 40 : 0} mr={m.role === "user" ? 0 : 40}>
                  <Group gap={6} mb={4}>
                    <Text size="xs" fw={600} c="dimmed">{m.role === "user" ? "You" : "Assistant"}</Text>
                    {m.kind === "workflow" && <Badge size="xs" color="green" variant="light">workflow proposed</Badge>}
                    {m.kind === "invalid" && <Badge size="xs" color="red" variant="light">not valid</Badge>}
                  </Group>
                  <Text size="sm" style={{ whiteSpace: "pre-wrap" }}>{m.text}</Text>
                  {m.questions && m.questions.length > 0 && <List size="sm" mt={4}>{m.questions.map((q) => <List.Item key={q}>{q}</List.Item>)}</List>}
                  {m.issues && m.issues.length > 0 && (
                    <List size="xs" mt={4} c="red.8">{m.issues.slice(0, 5).map((x, j) => <List.Item key={j}>{x.node_id ? `${x.node_id}: ` : ""}{String(x.message)}</List.Item>)}</List>
                  )}
                </Paper>
              ))}
              {say.isPending && <Text size="sm" c="dimmed">Thinking… validating the proposal…</Text>}
            </Stack>
          </ScrollArea>
          <Stack gap={6} p="sm" style={{ borderTop: "1px solid var(--mantine-color-gray-3)" }}>
            <Textarea placeholder="Describe the workflow, or ask for a change…" autosize minRows={2} maxRows={6} value={text}
              onChange={(e) => setText(e.currentTarget.value)} aria-label="Message to the AI assistant"
              onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); send(); } }} disabled={!session || session.status !== "open"} />
            <Group justify="space-between">
              <Text size="xs" c="dimmed">Enter to send, Shift+Enter for a new line</Text>
              <Button size="xs" leftSection={<IconSend size={14} />} onClick={send} loading={say.isPending} disabled={!text.trim()}>Send</Button>
            </Group>
          </Stack>
        </Paper>

        <Paper withBorder style={{ display: "flex", flexDirection: "column", minHeight: 0 }}>
          <Group justify="space-between" p="sm" style={{ borderBottom: "1px solid var(--mantine-color-gray-3)" }}>
            <Group gap={6}><IconSparkles size={16} /><Text fw={600} size="sm">Proposal preview</Text>
              {flow && <Badge size="sm" color="green" variant="light">passes validation</Badge>}</Group>
            <Button size="xs" disabled={!flow || session?.status !== "open"} onClick={() => setAcceptOpen(true)}>Accept as draft</Button>
          </Group>
          <div style={{ flex: 1, minHeight: 0 }}>
            {flow ? (
              <ReactFlowProvider><ReactFlow nodes={flow.nodes} edges={flow.edges} nodeTypes={nodeTypes} fitView fitViewOptions={{ padding: 0.2, maxZoom: 1 }}
                nodesConnectable={false} nodesDraggable={false} proOptions={{ hideAttribution: true }} /></ReactFlowProvider>
            ) : (
              <Stack align="center" justify="center" h="100%" p="xl">
                <Text c="dimmed" size="sm" ta="center" maw={360}>The proposed workflow appears here once it passes the same validation as the builder.</Text>
              </Stack>
            )}
          </div>
          <Alert color="gray" variant="light" icon={<IconAlertTriangle size={16} />} radius={0}>
            <Text size="xs">The assistant only sees task types, user names and credential names. It never sees secret values, and it can't publish or run anything.</Text>
          </Alert>
        </Paper>
      </div>

      <Modal opened={acceptOpen} onClose={() => setAcceptOpen(false)} title="Save as a draft workflow">
        <Stack>
          <TextInput label="Workflow name" value={name} onChange={(e) => setName(e.currentTarget.value)} data-autofocus />
          <Group justify="flex-end">
            <Button variant="default" onClick={() => setAcceptOpen(false)}>Cancel</Button>
            <Button onClick={() => accept.mutate()} loading={accept.isPending} disabled={!name.trim()}>Save draft</Button>
          </Group>
        </Stack>
      </Modal>
    </Page>
  );
}
