import { ActionIcon, Badge, Button, Group, Popover, Stack, Text, Tooltip } from "@mantine/core";
import { IconArrowDownRight, IconRefresh, IconSparkles } from "@tabler/icons-react";
import { useState } from "react";
import { AiChat, useAiSession } from "../components/AiChat";
import type { Definition } from "./types";
import classes from "./AiDock.module.css";

/**
 * The AI assistant docked at the bottom right of the builder.
 * It uses the same session endpoints as the assistant page. "Apply to canvas" only loads the
 * proposal into the editor as unsaved changes; Save draft (the existing endpoint) persists it.
 */
export function AiDock({ open, onOpenChange, canvasHasSteps, onApply, current }: {
  open: boolean; onOpenChange: (o: boolean) => void; canvasHasSteps: boolean; onApply: (d: Definition) => void;
  current: () => Definition;
}) {
  // The assistant always sees the canvas as it is now, so "add a reviewer after the webhook" edits these steps.
  const ai = useAiSession(open, () => current() as unknown as Record<string, unknown>);
  const { session, discard } = ai;
  const [confirm, setConfirm] = useState(false);
  const proposal = session?.draft_definition as unknown as Definition | null | undefined;
  const steps = proposal?.nodes?.filter((n) => n.type !== "trigger").length ?? 0;
  const apply = () => { if (proposal) { onApply(proposal); setConfirm(false); } };

  if (!open) {
    return (
      <Button className={classes.fab} leftSection={<IconSparkles size={16} stroke={1.75} />} onClick={() => onOpenChange(true)}>
        Ask AI
      </Button>
    );
  }

  return (
    <section className={classes.dock} aria-label="AI assistant">
      <Group justify="space-between" px="md" py={10} className={classes.head} wrap="nowrap">
        <Group gap={8} wrap="nowrap">
          <IconSparkles size={16} stroke={1.75} color="var(--brand-700)" aria-hidden />
          <Text fw={500} size="sm">AI assistant</Text>
        </Group>
        <Group gap={2} wrap="nowrap">
          <Tooltip label="New conversation"><ActionIcon variant="subtle" color="gray" aria-label="New conversation" onClick={() => discard.mutate()} disabled={!session}><IconRefresh size={16} stroke={1.75} /></ActionIcon></Tooltip>
          <Tooltip label="Minimise"><ActionIcon variant="subtle" color="gray" aria-label="Minimise AI assistant" onClick={() => onOpenChange(false)}><IconArrowDownRight size={16} stroke={1.75} /></ActionIcon></Tooltip>
        </Group>
      </Group>

      {proposal && (
        <Group justify="space-between" px="md" py={8} className={classes.proposal} wrap="nowrap">
          <Stack gap={0}>
            <Group gap={6}><Text size="sm" fw={500}>Proposal ready</Text><Badge color="green">Passes validation</Badge></Group>
            <Text size="xs" c="dimmed">{steps} step{steps === 1 ? "" : "s"} · loads as unsaved changes</Text>
          </Stack>
          {canvasHasSteps ? (
            <Popover opened={confirm} onChange={setConfirm} position="top-end" withArrow shadow="md" trapFocus>
              <Popover.Target><Button size="xs" onClick={() => setConfirm((c) => !c)}>Apply to canvas</Button></Popover.Target>
              <Popover.Dropdown maw={280}>
                <Stack gap="sm">
                  <Text size="sm">The proposal is built from the steps on your canvas plus the changes you asked for. Applying swaps it in. Nothing is saved until you press Save draft, and reloading the page discards it.</Text>
                  <Group justify="flex-end" gap="xs">
                    <Button size="xs" variant="default" onClick={() => setConfirm(false)}>Cancel</Button>
                    <Button size="xs" onClick={apply}>Replace steps</Button>
                  </Group>
                </Stack>
              </Popover.Dropdown>
            </Popover>
          ) : (
            <Button size="xs" onClick={apply}>Apply to canvas</Button>
          )}
        </Group>
      )}

      <AiChat ai={ai} compact />
      <Text size="xs" c="dimmed" px="md" pb={8}>Sees task types, user and credential names only. It can't see this canvas, publish or run anything.</Text>
    </section>
  );
}
