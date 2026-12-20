import { ActionIcon, Badge, Button, Group, Menu, Modal, NumberInput, Paper, PasswordInput, Select, Stack, Table, Text, TextInput } from "@mantine/core";
import { useForm } from "@mantine/form";
import { useDisclosure } from "@mantine/hooks";
import { notifications } from "@mantine/notifications";
import { IconDots, IconPlus } from "@tabler/icons-react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { api, errorMessage, unwrap } from "../api/client";
import type { components } from "../api/schema";
import { Page } from "../components/Page";

type Tenant = components["schemas"]["TenantOut"];
const STATUS_COLOR: Record<string, string> = { active: "green", suspended: "orange", deleting: "red" };
const TZS = (Intl as unknown as { supportedValuesOf?: (k: string) => string[] }).supportedValuesOf?.("timeZone") ?? ["UTC"];

export function PlatformTenantsPage() {
  const qc = useQueryClient();
  const tenants = useQuery({ queryKey: ["tenants"], queryFn: () => unwrap(api.GET("/api/platform/tenants")), refetchInterval: 5000 });
  const [createOpen, createCtl] = useDisclosure(false);
  const [userFor, setUserFor] = useState<Tenant | null>(null);
  const [limitFor, setLimitFor] = useState<Tenant | null>(null);
  const [deleteFor, setDeleteFor] = useState<Tenant | null>(null);

  const done = (msg: string) => { notifications.show({ message: msg, color: "green" }); qc.invalidateQueries({ queryKey: ["tenants"] }); };
  const fail = (e: unknown) => notifications.show({ message: errorMessage(e), color: "red" });
  const action = useMutation({
    mutationFn: async ({ t, op }: { t: Tenant; op: "suspend" | "reactivate" }) =>
      op === "suspend"
        ? unwrap(api.POST("/api/platform/tenants/{tenant_id}/suspend", { params: { path: { tenant_id: t.id } } }))
        : unwrap(api.POST("/api/platform/tenants/{tenant_id}/reactivate", { params: { path: { tenant_id: t.id } } })),
    onSuccess: (t) => done(`${t.name} is now ${t.status}`),
    onError: fail,
  });

  return (
    <Page title="Tenants" subtitle="Provision, suspend and delete organisations"
      actions={<Button leftSection={<IconPlus size={16} stroke={1.75} />} onClick={createCtl.open}>New tenant</Button>}>
      <Paper>
        <Table>
          <Table.Thead><Table.Tr><Table.Th>Name</Table.Th><Table.Th>Slug</Table.Th><Table.Th>Status</Table.Th><Table.Th>Rate limit</Table.Th><Table.Th>Run quota</Table.Th><Table.Th w={40} /></Table.Tr></Table.Thead>
          <Table.Tbody>
            {tenants.data?.map((t) => (
              <Table.Tr key={t.id}>
                <Table.Td fw={500}>{t.name}</Table.Td>
                <Table.Td className="mono">{t.slug}</Table.Td>
                <Table.Td><Badge color={STATUS_COLOR[t.status] ?? "gray"} variant="light">{t.status}</Badge></Table.Td>
                <Table.Td>{t.rate_limit_per_min}/min</Table.Td>
                <Table.Td>{t.max_concurrent_runs} at once</Table.Td>
                <Table.Td>
                  <Menu position="bottom-end">
                    <Menu.Target><ActionIcon variant="subtle" color="gray" aria-label={`Actions for ${t.name}`}><IconDots size={16} stroke={1.75} /></ActionIcon></Menu.Target>
                    <Menu.Dropdown>
                      <Menu.Item disabled={t.status === "deleting"} onClick={() => setUserFor(t)}>Add user</Menu.Item>
                      <Menu.Item disabled={t.status === "deleting"} onClick={() => setLimitFor(t)}>Change rate limit</Menu.Item>
                      {t.status === "active" && <Menu.Item onClick={() => action.mutate({ t, op: "suspend" })}>Suspend</Menu.Item>}
                      {t.status === "suspended" && <Menu.Item onClick={() => action.mutate({ t, op: "reactivate" })}>Reactivate</Menu.Item>}
                      <Menu.Divider />
                      <Menu.Item color="red" disabled={t.status === "deleting"} onClick={() => setDeleteFor(t)}>Delete tenant and all data</Menu.Item>
                    </Menu.Dropdown>
                  </Menu>
                </Table.Td>
              </Table.Tr>
            ))}
          </Table.Tbody>
        </Table>
        {tenants.data?.length === 0 && <Text p="md" c="dimmed">No tenants yet.</Text>}
      </Paper>
      <CreateTenantModal opened={createOpen} onClose={createCtl.close} onDone={(n) => { createCtl.close(); done(`Tenant ${n} created`); }} />
      <AddUserModal tenant={userFor} onClose={() => setUserFor(null)} onDone={() => { setUserFor(null); done("User created"); }} />
      <RateLimitModal tenant={limitFor} onClose={() => setLimitFor(null)} onDone={() => { setLimitFor(null); done("Rate limit updated"); }} />
      <DeleteModal tenant={deleteFor} onClose={() => setDeleteFor(null)} onDone={() => { setDeleteFor(null); done("Deletion started"); }} />
    </Page>
  );
}

function CreateTenantModal({ opened, onClose, onDone }: { opened: boolean; onClose: () => void; onDone: (name: string) => void }) {
  const form = useForm({
    initialValues: { name: "", slug: "", timezone: "UTC", rate_limit_per_min: 60, max_concurrent_runs: 10, admin_name: "", admin_email: "", admin_password: "" },
    validate: { slug: (v) => (/^[a-z0-9-]{3,40}$/.test(v) ? null : "3–40 lowercase letters, digits or dashes"), admin_password: (v) => (v.length >= 8 ? null : "At least 8 characters") },
  });
  const m = useMutation({
    mutationFn: (v: typeof form.values) => unwrap(api.POST("/api/platform/tenants", { body: {
      name: v.name, slug: v.slug, timezone: v.timezone, rate_limit_per_min: v.rate_limit_per_min, max_concurrent_runs: v.max_concurrent_runs,
      admin: { email: v.admin_email, display_name: v.admin_name, password: v.admin_password, role: "org_admin" } } })),
    onSuccess: (t) => { form.reset(); onDone(t.name); },
    onError: (e) => notifications.show({ message: errorMessage(e), color: "red" }),
  });
  return (
    <Modal opened={opened} onClose={onClose} title="New tenant">
      <form onSubmit={form.onSubmit((v) => m.mutate(v))}>
        <Stack>
          <TextInput label="Organisation name" required {...form.getInputProps("name")} />
          <TextInput label="Slug" description="Used at sign-in" required {...form.getInputProps("slug")} />
          <Select label="Timezone" data={TZS} searchable {...form.getInputProps("timezone")} />
          <NumberInput label="Trigger rate limit (per minute)" min={1} {...form.getInputProps("rate_limit_per_min")} />
          <NumberInput label="Runs executing at once" description="Extra runs wait in the queue, so one busy tenant cannot take every worker." min={1} max={1000} {...form.getInputProps("max_concurrent_runs")} />
          <Text fw={500} size="sm" mt="xs">First organisation admin</Text>
          <TextInput label="Name" required {...form.getInputProps("admin_name")} />
          <TextInput label="Email" required {...form.getInputProps("admin_email")} />
          <PasswordInput label="Initial password" required {...form.getInputProps("admin_password")} />
          <Group justify="flex-end"><Button type="submit" loading={m.isPending}>Create tenant</Button></Group>
        </Stack>
      </form>
    </Modal>
  );
}

function AddUserModal({ tenant, onClose, onDone }: { tenant: Tenant | null; onClose: () => void; onDone: () => void }) {
  const form = useForm({ initialValues: { display_name: "", email: "", password: "", role: "org_user" as "org_user" | "org_admin" } });
  const m = useMutation({
    mutationFn: (v: typeof form.values) => unwrap(api.POST("/api/platform/tenants/{tenant_id}/users", { params: { path: { tenant_id: tenant!.id } }, body: v })),
    onSuccess: () => { form.reset(); onDone(); },
    onError: (e) => notifications.show({ message: errorMessage(e), color: "red" }),
  });
  return (
    <Modal opened={!!tenant} onClose={onClose} title={`Add user to ${tenant?.name ?? ""}`}>
      <form onSubmit={form.onSubmit((v) => m.mutate(v))}>
        <Stack>
          <TextInput label="Name" required {...form.getInputProps("display_name")} />
          <TextInput label="Email" required {...form.getInputProps("email")} />
          <PasswordInput label="Initial password" required {...form.getInputProps("password")} />
          <Select label="Role" data={[{ value: "org_user", label: "User" }, { value: "org_admin", label: "Organisation admin" }]} {...form.getInputProps("role")} />
          <Group justify="flex-end"><Button type="submit" loading={m.isPending}>Create user</Button></Group>
        </Stack>
      </form>
    </Modal>
  );
}

function RateLimitModal({ tenant, onClose, onDone }: { tenant: Tenant | null; onClose: () => void; onDone: () => void }) {
  const [v, setV] = useState<number | string>(60);
  const m = useMutation({
    mutationFn: () => unwrap(api.PATCH("/api/platform/tenants/{tenant_id}", { params: { path: { tenant_id: tenant!.id } }, body: { rate_limit_per_min: Number(v) } })),
    onSuccess: onDone,
    onError: (e) => notifications.show({ message: errorMessage(e), color: "red" }),
  });
  return (
    <Modal opened={!!tenant} onClose={onClose} title={`Rate limit for ${tenant?.name ?? ""}`}>
      <Stack>
        <NumberInput label="Trigger requests per minute" min={1} value={v} onChange={setV} placeholder={String(tenant?.rate_limit_per_min ?? "")} />
        <Group justify="flex-end"><Button onClick={() => m.mutate()} loading={m.isPending}>Save</Button></Group>
      </Stack>
    </Modal>
  );
}

function DeleteModal({ tenant, onClose, onDone }: { tenant: Tenant | null; onClose: () => void; onDone: () => void }) {
  const [typed, setTyped] = useState("");
  const m = useMutation({
    mutationFn: () => unwrap(api.DELETE("/api/platform/tenants/{tenant_id}", { params: { path: { tenant_id: tenant!.id } } })),
    onSuccess: () => { setTyped(""); onDone(); },
    onError: (e) => notifications.show({ message: errorMessage(e), color: "red" }),
  });
  return (
    <Modal opened={!!tenant} onClose={onClose} title="Delete tenant">
      <Stack>
        <Text size="sm">This permanently deletes <b>{tenant?.name}</b> and all of its users, workflows, runs, tasks and checkpoints. Type the slug <code>{tenant?.slug}</code> to confirm.</Text>
        <TextInput value={typed} onChange={(e) => setTyped(e.currentTarget.value)} aria-label="Type the slug to confirm" />
        <Group justify="flex-end"><Button color="red" disabled={typed !== tenant?.slug} loading={m.isPending} onClick={() => m.mutate()}>Delete permanently</Button></Group>
      </Stack>
    </Modal>
  );
}
