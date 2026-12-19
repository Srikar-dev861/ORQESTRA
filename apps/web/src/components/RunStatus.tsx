import { Badge } from "@mantine/core";
import { RUN_STATUS } from "../theme";

export function RunStatus({ status }: { status: string }) {
  const s = RUN_STATUS[status] ?? { label: status, color: "gray" };
  return <Badge variant="light" color={s.color}>{s.label}</Badge>;
}
