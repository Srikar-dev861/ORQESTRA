import { AppShell, Burger, Group, Text, Tooltip, UnstyledButton } from "@mantine/core";
import { useDisclosure, useMediaQuery } from "@mantine/hooks";
import {
  IconBell, IconBuilding, IconChecklist, IconFileText, IconHistory, IconLogout, IconRobot, IconSettings,
  IconSitemap, IconTemplate, IconUsers,
} from "@tabler/icons-react";
import { Navigate, NavLink, Outlet, useLocation } from "react-router";
import { auth } from "../auth/store";
import { useMe, useSession } from "../lib/hooks";
import { NotificationBell } from "./NotificationBell";
import classes from "./Shell.module.css";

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

function initials(name: string) {
  return name.replace(/\(.*?\)/g, "").split(/\s+/).filter((p) => /^[A-Za-z]/.test(p)).map((p) => p[0]).slice(0, 2).join("").toUpperCase() || "?";
}

export function Shell({ audience }: { audience: "tenant" | "platform" }) {
  const session = useSession();
  const me = useMe();
  const loc = useLocation();
  const [opened, { toggle, close }] = useDisclosure(false);
  const mobile = useMediaQuery("(max-width: 48em)") ?? false;
  if (!session || session.aud !== audience) {
    return <Navigate to={audience === "platform" ? "/platform/login" : "/login"} replace state={{ from: loc.pathname }} />;
  }
  const isAdmin = me.data?.user.role === "org_admin";
  const items = audience === "platform" ? PLATFORM_NAV : TENANT_NAV.filter((i) => !i.admin || isAdmin);
  // The builder uses the full content area (canvas + inspector), so it gets no page padding.
  const fullBleed = /^\/workflows\/[^/]+/.test(loc.pathname);
  const orgLabel = audience === "platform" ? "Platform" : me.data?.tenant_name;
  const name = me.data?.user.display_name ?? (audience === "platform" ? "Super admin" : "");
  const roleLabel = audience === "platform" ? "Super admin" : isAdmin ? "Organisation admin" : "User";

  return (
    <AppShell
      navbar={{ width: 232, breakpoint: "sm", collapsed: { mobile: !opened } }}
      header={{ height: 48, collapsed: !mobile }}
      padding={fullBleed ? 0 : "lg"}
      classNames={{ main: classes.main, header: classes.mobileHeader }}
    >
      <AppShell.Header hiddenFrom="sm">
        <Group h="100%" px="md" gap="sm">
          <Burger opened={opened} onClick={toggle} size="sm" color="white" aria-label="Open navigation" />
          <Text className={classes.wordmark}>ORQESTRA</Text>
        </Group>
      </AppShell.Header>
      <AppShell.Navbar className={classes.nav}>
        <div className={classes.top}>
          <Group justify="space-between" wrap="nowrap">
            <Text className={classes.wordmark}>ORQESTRA</Text>
            {audience === "tenant" && <NotificationBell />}
          </Group>
          {orgLabel && (
            <div className={classes.org}>
              <Text className={classes.orgCaption}>{audience === "platform" ? "Workspace" : "Organisation"}</Text>
              <Text className={classes.orgName} truncate>{orgLabel}</Text>
            </div>
          )}
        </div>
        <nav aria-label="Main" className={classes.list}>
          {items.map((i) => {
            const active = loc.pathname.startsWith(i.to);
            return (
              <NavLink key={i.to} to={i.to} onClick={close} className={classes.link} data-active={active || undefined}>
                <i.icon size={18} stroke={1.75} />
                <span>{i.label}</span>
              </NavLink>
            );
          })}
        </nav>
        <div className={classes.user}>
          <span className={classes.avatar} aria-hidden>{initials(name || "?")}</span>
          <div className={classes.userText}>
            <Text className={classes.userName} truncate>{name}</Text>
            <Text className={classes.userRole}>{roleLabel}</Text>
          </div>
          <Tooltip label="Log out">
            <UnstyledButton aria-label="Log out" onClick={() => auth.clear()} className={classes.logout}><IconLogout size={18} stroke={1.75} /></UnstyledButton>
          </Tooltip>
        </div>
      </AppShell.Navbar>
      <AppShell.Main>
        <Outlet />
      </AppShell.Main>
    </AppShell>
  );
}

export { IconBell };
