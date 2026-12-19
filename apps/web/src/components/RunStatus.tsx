import { Badge } from "@mantine/core";
import { IconCheck, IconCircleDashed, IconClock, IconLoader2, IconPlayerPause, IconX } from "@tabler/icons-react";
import { RUN_STATUS } from "../theme";

const ICONS: Record<string, typeof IconCheck> = {
  succeeded: IconCheck, completed: IconCheck, active: IconCheck,
  failed: IconX, rejected: IconX, disabled: IconX,
  paused: IconPlayerPause, suspended: IconPlayerPause,
  running: IconLoader2, queued: IconClock, open: IconCircleDashed, pending: IconCircleDashed, cancelled: IconCircleDashed,
};
const OTHER: Record<string, { label: string; color: string }> = {
  completed: { label: "Completed", color: "green" },
  rejected: { label: "Rejected", color: "red" },
  open: { label: "Open", color: "blue" },
  pending: { label: "Open", color: "blue" },
  active: { label: "Active", color: "green" },
  disabled: { label: "Disabled", color: "gray" },
  revoked: { label: "Revoked", color: "gray" },
  archived: { label: "Archived", color: "gray" },
  draft: { label: "Draft", color: "gray" },
  deactivated: { label: "Deactivated", color: "gray" },
  waiting: { label: "Waiting", color: "yellow" },
};

/** The one place a run, task or user status becomes colour + icon + word. */
export function StatusBadge({ status, label }: { status: string; label?: string }) {
  const s = RUN_STATUS[status] ?? OTHER[status] ?? { label: status, color: "gray" };
  const Icon = ICONS[status] ?? IconCircleDashed;
  return (
    <Badge color={s.color} leftSection={<Icon size={14} stroke={2} aria-hidden />} styles={{ root: { paddingInline: 8, height: 22 } }}>
      {label ?? s.label}
    </Badge>
  );
}

export function RunStatus({ status }: { status: string }) {
  return <StatusBadge status={status} />;
}
