import { Button, Group, Popover, Stack, Text } from "@mantine/core";
import { useState, type ReactNode } from "react";

/**
 * A small red text button that asks once before a destructive action.
 * The action itself is unchanged; this only adds the confirmation step.
 */
export function ConfirmButton({ label, confirmLabel, message, onConfirm, loading }: {
  label: string; confirmLabel?: string; message: ReactNode; onConfirm: () => void; loading?: boolean;
}) {
  const [open, setOpen] = useState(false);
  return (
    <Popover opened={open} onChange={setOpen} position="bottom-end" withArrow shadow="md" trapFocus returnFocus>
      <Popover.Target>
        <Button size="xs" variant="subtle" color="red" onClick={() => setOpen((o) => !o)}>{label}</Button>
      </Popover.Target>
      <Popover.Dropdown maw={300}>
        <Stack gap="sm">
          <Text size="sm">{message}</Text>
          <Group justify="flex-end" gap="xs">
            <Button size="xs" variant="default" onClick={() => setOpen(false)}>Cancel</Button>
            <Button size="xs" color="red" loading={loading} onClick={() => { onConfirm(); setOpen(false); }}>{confirmLabel ?? label}</Button>
          </Group>
        </Stack>
      </Popover.Dropdown>
    </Popover>
  );
}
