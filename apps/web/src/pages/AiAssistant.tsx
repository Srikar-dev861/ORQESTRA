import { Badge, Button, Group, Modal, Paper, Stack, Text, TextInput } from "@mantine/core";
import { notifications } from "@mantine/notifications";
import { IconLock, IconRefresh, IconSparkles } from "@tabler/icons-react";
import { useMutation } from "@tanstack/react-query";
import { ReactFlow, ReactFlowProvider } from "@xyflow/react";
import { useMemo, useState } from "react";
import { useNavigate } from "react-router";
import { api, errorMessage, unwrap } from "../api/client";
import { nodeTypes } from "../builder/FlowNode";
import { toFlow } from "../builder/convert";
import type { Definition } from "../builder/types";
import { AiChat, useAiSession } from "../components/AiChat";
import { Page } from "../components/Page";

export function AiAssistantPage() {
  const nav = useNavigate();
  const ai = useAiSession();
  const { session, discard } = ai;
  const [acceptOpen, setAcceptOpen] = useState(false);
  const [name, setName] = useState("");

  const accept = useMutation({
    mutationFn: async () => unwrap(api.POST("/api/ai/sessions/{session_id}/accept",
      { params: { path: { session_id: session!.id } }, body: { name } })),
    onSuccess: (r) => { notifications.show({ color: "green", message: "Saved as a draft. Review it and publish when ready." }); nav(`/workflows/${r.workflow_id}`); },
    onError: (e) => notifications.show({ color: "red", message: errorMessage(e) }),
  });

  const flow = useMemo(() => session?.draft_definition ? toFlow(session.draft_definition as unknown as Definition) : null, [session?.draft_definition]);

  return (
    <Page title="AI assistant" subtitle="Describe a new workflow. The assistant proposes it, you review it, and accepting saves a draft. To change an open workflow, use Ask AI inside its builder."
      actions={<Button variant="default" leftSection={<IconRefresh size={16} stroke={1.75} />} onClick={() => discard.mutate()} disabled={!session}>New conversation</Button>}>
      <div style={{ display: "grid", gridTemplateColumns: "minmax(340px, 420px) 1fr", gap: 24, height: "calc(100dvh - 190px)", minHeight: 480 }}>
        <Paper style={{ display: "flex", flexDirection: "column", minHeight: 0, overflow: "hidden" }}>
          <AiChat ai={ai} />
        </Paper>

        <Paper style={{ display: "flex", flexDirection: "column", minHeight: 0, overflow: "hidden" }}>
          <Group justify="space-between" px="md" py="sm" style={{ borderBottom: "1px solid var(--border-default)" }}>
            <Group gap={8}><IconSparkles size={16} stroke={1.75} aria-hidden /><Text fw={500} size="sm">Proposal preview</Text>
              {flow && <Badge color="green">Passes validation</Badge>}</Group>
            <Button size="xs" disabled={!flow || session?.status !== "open"} onClick={() => setAcceptOpen(true)}>Accept as draft</Button>
          </Group>
          <div style={{ flex: 1, minHeight: 0, background: "var(--bg-canvas)" }}>
            {flow ? (
              <ReactFlowProvider><ReactFlow nodes={flow.nodes} edges={flow.edges} nodeTypes={nodeTypes} fitView fitViewOptions={{ padding: "40px", maxZoom: 1 }}
                nodesConnectable={false} nodesDraggable={false} proOptions={{ hideAttribution: true }} /></ReactFlowProvider>
            ) : (
              <Stack align="center" justify="center" h="100%" p="xl">
                <Text c="dimmed" size="sm" ta="center" maw={360}>The proposed workflow appears here once it passes the same validation as the builder.</Text>
              </Stack>
            )}
          </div>
          <Group gap={8} px="md" py="xs" wrap="nowrap" style={{ borderTop: "1px solid var(--border-default)" }}>
            <IconLock size={16} stroke={1.75} color="var(--text-tertiary)" aria-hidden style={{ flex: "none" }} />
            <Text size="xs" c="dimmed">The assistant only sees task types, user names and credential names. It never sees secret values, and it can't publish or run anything.</Text>
          </Group>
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
