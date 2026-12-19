import { Group, Paper, Stack, Text, Title } from "@mantine/core";

/** Page header (title, optional subtitle, actions) followed by the page's sections. */
export function Page({ title, subtitle, actions, children }: { title: React.ReactNode; subtitle?: React.ReactNode; actions?: React.ReactNode; children: React.ReactNode }) {
  return (
    <Stack gap="lg" maw={1280} mx="auto" w="100%">
      <Group justify="space-between" align="flex-end" wrap="wrap" gap="sm">
        <Stack gap={4}>
          <Title order={1} style={{ letterSpacing: "-0.01em" }}>{title}</Title>
          {subtitle && <Text c="dimmed" size="sm">{subtitle}</Text>}
        </Stack>
        {actions && <Group gap="xs">{actions}</Group>}
      </Group>
      {children}
    </Stack>
  );
}

/** One white surface per section. Never nest a Section inside another. */
export function Section({ title, actions, children, p = "md" }: { title?: React.ReactNode; actions?: React.ReactNode; children: React.ReactNode; p?: string | number }) {
  return (
    <Paper p={p}>
      {(title || actions) && (
        <Group justify="space-between" mb="sm" wrap="nowrap">
          {title && <Title order={3}>{title}</Title>}
          {actions && <Group gap="xs">{actions}</Group>}
        </Group>
      )}
      {children}
    </Paper>
  );
}
