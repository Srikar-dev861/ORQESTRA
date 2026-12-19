import { ActionIcon, Indicator, Menu, Stack, Text, UnstyledButton } from "@mantine/core";
import { IconBell } from "@tabler/icons-react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useNavigate } from "react-router";
import { api, unwrap } from "../api/client";
import { useFormatTime } from "../lib/hooks";

export function NotificationBell() {
  const qc = useQueryClient();
  const nav = useNavigate();
  const fmt = useFormatTime();
  const q = useQuery({ queryKey: ["notifications"], queryFn: () => unwrap(api.GET("/api/notifications")), refetchInterval: 10_000 });
  const read = useMutation({
    mutationFn: (id: string) => unwrap(api.POST("/api/notifications/{notification_id}/read", { params: { path: { notification_id: id } } })),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["notifications"] }),
  });
  const unread = q.data?.unread ?? 0;
  return (
    <Menu position="bottom-start" width={340}>
      <Menu.Target>
        <Indicator disabled={unread === 0} label={unread} size={16} color="red" offset={4}>
          <ActionIcon variant="transparent" style={{ color: "var(--nav-text)" }} aria-label={`Notifications, ${unread} unread`}><IconBell size={18} stroke={1.75} /></ActionIcon>
        </Indicator>
      </Menu.Target>
      <Menu.Dropdown>
        {(q.data?.items ?? []).length === 0 && <Text size="sm" p="sm" c="dimmed">No notifications</Text>}
        {(q.data?.items ?? []).slice(0, 10).map((n) => (
          <Menu.Item key={n.id} onClick={() => { read.mutate(n.id); nav(String((n.payload as any).link ?? "/tasks")); }}
            style={{ background: n.read ? undefined : "var(--brand-50)" }}>
            <Stack gap={0}>
              <Text size="sm" fw={n.read ? 400 : 600}>New task: {String((n.payload as any).title ?? "")}</Text>
              <Text size="xs" c="dimmed">{fmt(n.created_at)}</Text>
            </Stack>
          </Menu.Item>
        ))}
      </Menu.Dropdown>
    </Menu>
  );
}
export { UnstyledButton };
