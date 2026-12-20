import { Badge, Box, Button, Group, List, ScrollArea, Stack, Text, Textarea, UnstyledButton } from "@mantine/core";
import { notifications } from "@mantine/notifications";
import { IconSend } from "@tabler/icons-react";
import { useMutation } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import { api, errorMessage, unwrap } from "../api/client";
import type { components } from "../api/schema";

export type AiSession = components["schemas"]["SessionOut"];

export const AI_EXAMPLES = [
  "When a payment over 5000 arrives, ask a finance user to review it, then call our release endpoint if approved or the block endpoint if rejected.",
  "For high-priority tickets from paid customers, open an incident at https://example.com/incidents and let the ticket owner approve the escalation.",
];

/** Session lifecycle for the AI assistant. Same endpoints the assistant page has always used. */
export function useAiSession(enabled = true, currentDefinition?: () => Record<string, unknown> | undefined) {
  const [session, setSession] = useState<AiSession | null>(null);
  const start = useMutation({
    mutationFn: async () => unwrap(api.POST("/api/ai/sessions")),
    onSuccess: setSession,
    onError: (e) => notifications.show({ color: "red", message: errorMessage(e) }),
  });
  useEffect(() => { if (enabled && !session && !start.isPending) start.mutate(); }, [enabled]); // eslint-disable-line react-hooks/exhaustive-deps
  const say = useMutation({
    mutationFn: async (t: string) => unwrap(api.POST("/api/ai/sessions/{session_id}/messages",
      { params: { path: { session_id: session!.id } }, body: { text: t, current_definition: currentDefinition?.() ?? null } })),
    onSuccess: setSession,
    onError: (e) => notifications.show({ color: "red", title: "AI assistant", message: errorMessage(e) }),
  });
  const discard = useMutation({
    mutationFn: async () => unwrap(api.POST("/api/ai/sessions/{session_id}/discard", { params: { path: { session_id: session!.id } } })),
    onSuccess: () => { setSession(null); start.mutate(); },
  });
  return { session, say, discard };
}

/** Conversation list and composer. One surface: messages are separated by spacing, not nested cards. */
export function AiChat({ ai, compact }: { ai: ReturnType<typeof useAiSession>; compact?: boolean }) {
  const { session, say } = ai;
  const [text, setText] = useState("");
  const scroller = useRef<HTMLDivElement>(null);
  useEffect(() => { scroller.current?.scrollTo({ top: scroller.current.scrollHeight }); }, [session?.messages.length, say.isPending]);
  const send = () => { const t = text.trim(); if (t && !say.isPending) say.mutate(t, { onSuccess: () => setText("") }); };

  return (
    <Stack gap={0} style={{ flex: 1, minHeight: 0 }}>
      <ScrollArea viewportRef={scroller} style={{ flex: 1 }} px="md" py="sm">
        <Stack gap="sm">
          {session?.messages.length === 0 && (
            <Stack gap="xs">
              <Text size="sm" c="dimmed">Describe the workflow in plain words. Try one of these:</Text>
              {AI_EXAMPLES.map((e) => <UnstyledButton key={e} className="example-prompt" onClick={() => setText(e)}><Text size="sm">{e}</Text></UnstyledButton>)}
            </Stack>
          )}
          {session?.messages.map((m, i) => (
            <Box key={i} className="chat-msg" data-role={m.role} ml={m.role === "user" ? (compact ? 24 : 40) : 0} mr={m.role === "user" ? 0 : (compact ? 24 : 40)}>
              <Group gap={6} mb={2}>
                <Text size="xs" fw={500} c="dimmed">{m.role === "user" ? "You" : "Assistant"}</Text>
                {m.kind === "workflow" && <Badge color="blue">Proposed workflow</Badge>}
                {m.kind === "invalid" && <Badge color="red">Not valid</Badge>}
              </Group>
              <Text size="sm" style={{ whiteSpace: "pre-wrap" }}>{m.text}</Text>
              {m.questions && m.questions.length > 0 && <List size="sm" mt={4}>{m.questions.map((q) => <List.Item key={q}>{q}</List.Item>)}</List>}
              {m.issues && m.issues.length > 0 && (
                <List size="xs" mt={4} c="red.8">{m.issues.slice(0, 5).map((x, j) => <List.Item key={j}>{x.node_id ? `${x.node_id}: ` : ""}{String(x.message)}</List.Item>)}</List>
              )}
            </Box>
          ))}
          {say.isPending && <Text size="sm" c="dimmed">Thinking… validating the proposal…</Text>}
        </Stack>
      </ScrollArea>
      <Stack gap={6} p="sm" style={{ borderTop: "1px solid var(--border-default)" }}>
        <Textarea placeholder="Describe the workflow, or ask for a change…" autosize minRows={2} maxRows={compact ? 4 : 6} value={text}
          onChange={(e) => setText(e.currentTarget.value)} aria-label="Message to the AI assistant"
          onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); send(); } }} disabled={!session || session.status !== "open"} />
        <Group justify="space-between">
          <Text size="xs" c="dimmed">Enter to send · Shift+Enter for a new line</Text>
          <Button size="xs" leftSection={<IconSend size={14} stroke={1.75} />} onClick={send} loading={say.isPending} disabled={!text.trim()}>Send</Button>
        </Group>
      </Stack>
    </Stack>
  );
}
