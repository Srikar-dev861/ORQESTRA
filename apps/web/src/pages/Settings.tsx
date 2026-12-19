import { ConfirmButton } from "../components/ConfirmButton";
import { StatusBadge } from "../components/RunStatus";
import { Alert, Button, Code, CopyButton, Group, Modal, Paper, Select, Stack, Table, Text, TextInput, Title } from "@mantine/core";
import { notifications } from "@mantine/notifications";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { api, errorMessage, unwrap } from "../api/client";
import { Page } from "../components/Page";
import { useFormatTime } from "../lib/hooks";

const TZS = (Intl as unknown as { supportedValuesOf?: (k: string) => string[] }).supportedValuesOf?.("timeZone") ?? ["UTC"];

export function SettingsPage() {
  const qc = useQueryClient();
  const fmt = useFormatTime();
  const settings = useQuery({ queryKey: ["settings"], queryFn: () => unwrap(api.GET("/api/settings")) });
  const secrets = useQuery({ queryKey: ["secrets"], queryFn: () => unwrap(api.GET("/api/settings/secrets")) });
  const [tz, setTz] = useState<string | null>(null);
  const [revealed, setRevealed] = useState<string | null>(null);
  const [credName, setCredName] = useState("");
  const [credValue, setCredValue] = useState("");
  useEffect(() => { if (settings.data) setTz(settings.data.timezone); }, [settings.data]);
  const err = (e: unknown) => notifications.show({ message: errorMessage(e), color: "red" });

  const saveTz = useMutation({
    mutationFn: () => unwrap(api.PATCH("/api/settings", { body: { timezone: tz! } })),
    onSuccess: () => { qc.invalidateQueries(); notifications.show({ message: "Timezone saved", color: "green" }); },
    onError: err,
  });
  const rotate = useMutation({
    mutationFn: () => unwrap(api.POST("/api/settings/secrets/webhook_signing/rotate")),
    onSuccess: (r) => { setRevealed(r.value); qc.invalidateQueries({ queryKey: ["secrets"] }); },
    onError: err,
  });
  const setCred = useMutation({
    mutationFn: () => unwrap(api.PUT("/api/settings/credentials/{name}", { params: { path: { name: credName } }, body: { value: credValue } })),
    onSuccess: () => { setCredName(""); setCredValue(""); qc.invalidateQueries({ queryKey: ["secrets"] }); notifications.show({ message: "Credential stored", color: "green" }); },
    onError: err,
  });
  const revoke = useMutation({
    mutationFn: (name: string) => unwrap(api.POST("/api/settings/credentials/{name}/revoke", { params: { path: { name } } })),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["secrets"] }),
    onError: err,
  });

  return (
    <Page title="Settings" subtitle="Organisation-wide configuration">
      <Paper p="md">
        <Title order={3} mb="sm">General</Title>
        <Group align="flex-end">
          <Select label="Timezone" description="All times in the app are shown in this timezone" data={TZS} searchable value={tz} onChange={setTz} w={320} />
          <Button onClick={() => saveTz.mutate()} loading={saveTz.isPending} disabled={!tz || tz === settings.data?.timezone}>Save</Button>
        </Group>
        <Text size="sm" mt="md">Trigger rate limit: <b>{settings.data?.rate_limit_per_min ?? "…"}</b> requests per minute <Text span c="dimmed">(set by the platform admin)</Text></Text>
      </Paper>
      <Paper p="md">
        <Title order={3} mb="xs">Webhook signing secret</Title>
        <Text size="sm" c="dimmed" mb="sm">Callers sign trigger requests with this secret (HMAC-SHA256). The value is shown only once after rotation; the previous value keeps working for 24 hours.</Text>
        <Button variant="default" onClick={() => rotate.mutate()} loading={rotate.isPending}>Rotate signing secret</Button>
      </Paper>
      <Paper p="md">
        <Title order={3} mb="xs">Outbound credentials</Title>
        <Text size="sm" c="dimmed" mb="sm">Use in webhook headers as <Code>{"{{secrets.name}}"}</Code>. Values are encrypted and never shown again.</Text>
        <Group align="flex-end" mb="sm">
          <TextInput label="Name" placeholder="crm_api_key" value={credName} onChange={(e) => setCredName(e.currentTarget.value)} />
          <TextInput label="Value" type="password" value={credValue} onChange={(e) => setCredValue(e.currentTarget.value)} w={280} />
          <Button variant="default" disabled={!credName || !credValue} loading={setCred.isPending} onClick={() => setCred.mutate()}>Save credential</Button>
        </Group>
        <Table>
          <Table.Thead><Table.Tr><Table.Th>Name</Table.Th><Table.Th>Purpose</Table.Th><Table.Th>Last changed</Table.Th><Table.Th>State</Table.Th><Table.Th /></Table.Tr></Table.Thead>
          <Table.Tbody>
            {secrets.data?.map((s) => (
              <Table.Tr key={s.name}>
                <Table.Td className="mono">{s.name}</Table.Td>
                <Table.Td>{s.purpose.replace("_", " ")}</Table.Td>
                <Table.Td>{fmt(s.rotated_at ?? s.created_at)}</Table.Td>
                <Table.Td><StatusBadge status={s.revoked_at ? "revoked" : "active"} /></Table.Td>
                <Table.Td>{s.purpose === "credential" && !s.revoked_at && <ConfirmButton label="Revoke" loading={revoke.isPending} onConfirm={() => revoke.mutate(s.name)}
                  message={<>Revoke <b>{s.name}</b>? Webhooks that use it will fail until you save a new value.</>} />}</Table.Td>
              </Table.Tr>
            ))}
          </Table.Tbody>
        </Table>
      </Paper>
      <Modal opened={!!revealed} onClose={() => setRevealed(null)} title="New signing secret" closeOnClickOutside={false}>
        <Stack>
          <Alert color="yellow" variant="light">Copy it now. It will not be shown again.</Alert>
          <Code block>{revealed}</Code>
          <CopyButton value={revealed ?? ""}>{({ copied, copy }) => <Button onClick={copy}>{copied ? "Copied" : "Copy secret"}</Button>}</CopyButton>
        </Stack>
      </Modal>
    </Page>
  );
}
