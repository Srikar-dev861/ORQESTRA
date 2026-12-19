import { AppShell, Badge, Group, NavLink as MNavLink, Stack, Text, UnstyledButton } from "@mantine/core";
import {
  IconBell, IconBuilding, IconChecklist, IconFileText, IconHistory, IconLogout, IconRobot, IconSettings,
  IconSitemap, IconTemplate, IconUsers,
} from "@tabler/icons-react";
import { Navigate, NavLink, Outlet, useLocation } from "react-router";
import { auth } from "../auth/store";
import { useMe, useSession } from "../lib/hooks";
import { NotificationBell } from "./NotificationBell";

type Item = { to: string; label: string; icon: React.ComponentType<{ size?: number; stroke?: number }>; admin?: boolean };
const TENANT_NAV: Item[] = [
  { to: "/workflows", label: "Workflows", icon: IconSitemap, admin: true },
  { to: "/runs", label: "Run history", icon: IconHistory, admin: true },
  { to: "/tasks", label: "My tasks", icon: IconChecklist },
  { to: "/ai", label: "AI assistant", icon: IconRobot, admin: true },
  { to: "/task-types", label: "Task types", icon: IconTemplate, admin: true },
  { to: "/users", label: "Users", icon: IconUsers, admin: true },
  { to: "/audit", label: "Audit log", icon: IconFileText, admin: true },
  { to: "/settings", label: "Settings", icon: IconSettings, admin: true },
];
const PLATFORM_NAV: Item[] = [{ to: "/platform/tenants", label: "Tenants", icon: IconBuilding }];

export function Shell({ audience }: { audience: "tenant" | "platform" }) {
  const session = useSession();
  const me = useMe();
  const loc = useLocation();
  if (!session || session.aud !== audience) {
    return <Navigate to={audience === "platform" ? "/platform/login" : "/login"} replace state={{ from: loc.pathname }} />;
  }
  const isAdmin = me.data?.user.role === "org_admin";
  const items = audience === "platform" ? PLATFORM_NAV : TENANT_NAV.filter((i) => !i.admin || isAdmin);

  return (
    <AppShell navbar={{ width: 220, breakpoint: "sm" }} header={{ height: 52 }} padding="md">
      <AppShell.Header px="md" style={{ background: "#0f172a", borderBottom: "none" }}>
        <Group h="100%" justify="space-between">
          <Group gap="xs">
            <Text fw={600} c="white">MINT</Text>
            <Text c="gray.4" size="sm">Workflow Engine</Text>
            {audience === "platform" ? <Badge color="orange" variant="filled" size="sm">Super admin</Badge>
              : me.data && <Badge color="gray" variant="light" size="sm">{me.data.tenant_name}</Badge>}
          </Group>
          <Group gap="md">
            {audience === "tenant" && <NotificationBell />}
            {me.data && <Text size="sm" c="gray.3">{me.data.user.display_name} · {me.data.user.role === "org_admin" ? "Admin" : "User"}</Text>}
            <UnstyledButton aria-label="Log out" onClick={() => auth.clear()} c="gray.3"><IconLogout size={18} /></UnstyledButton>
          </Group>
        </Group>
      </AppShell.Header>
      <AppShell.Navbar p="xs">
        <Stack gap={2}>
          {items.map((i) => (
            <MNavLink key={i.to} component={NavLink} to={i.to} label={i.label} leftSection={<i.icon size={18} stroke={1.6} />}
              active={loc.pathname.startsWith(i.to)} />
          ))}
        </Stack>
      </AppShell.Navbar>
      <AppShell.Main>
        <Outlet />
      </AppShell.Main>
    </AppShell>
  );
}

export { IconBell };
