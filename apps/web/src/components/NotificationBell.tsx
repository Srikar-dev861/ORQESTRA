import { ActionIcon, Indicator, Menu, Text } from "@mantine/core";
import { IconBell } from "@tabler/icons-react";

// Replaced by the real notifications list in the tasks phase.
export function NotificationBell() {
  return (
    <Menu position="bottom-end" width={320}>
      <Menu.Target>
        <Indicator disabled size={8} color="red">
          <ActionIcon variant="subtle" color="gray.3" aria-label="Notifications"><IconBell size={18} /></ActionIcon>
        </Indicator>
      </Menu.Target>
      <Menu.Dropdown><Text size="sm" p="sm" c="dimmed">No notifications</Text></Menu.Dropdown>
    </Menu>
  );
}
