import { ActionIcon, Badge, Button, Group, Menu, Modal, Paper, Stack, Table, Text, TextInput } from "@mantine/core";
import { notifications } from "@mantine/notifications";
import { IconDots, IconPlus } from "@tabler/icons-react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Link, useNavigate } from "react-router";
import { api, errorMessage, unwrap } from "../api/client";
import type { components } from "../api/schema";
import { Page } from "../components/Page";
import { useFormatTime } from "../lib/hooks";

type W = components["schemas"]["WorkflowOut"];
const STATUS: Record<string, string> = { active: "green", draft: "gray", archived: "orange" };

export function WorkflowsPage() {
  const qc = useQueryClient();
  const nav = useNavigate();
  const fmt = useFormatTime();
  const list = useQuery({ queryKey: ["workflows"], queryFn: () => unwrap(api.GET("/api/workflows")) });
  const [creating, setCreating] = useState(false);
  const [renaming, setRenaming] = useState<W | null>(null);
  const [deleting, setDeleting] = useState<W | null>(null);
  const [name, setName] = useState("");
  const refresh = () => qc.invalidateQueries({ queryKey: ["workflows"] });
  const fail = (e: unknown) => notifications.show({ message: errorMessage(e), color: "red" });

  const create = useMutation({
    mutationFn: () => unwrap(api.POST("/api/workflows", { body: { name } })),
    onSuccess: (w) => { setCreating(false); setName(""); nav(`/workflows/${w.id}`); },
    onError: fail,
  });
  const rename = useMutation({
    mutationFn: () => unwrap(api.PATCH("/api/workflows/{workflow_id}", { params: { path: { workflow_id: renaming!.id } }, body: { name } })),
    onSuccess: () => { setRenaming(null); setName(""); refresh(); },
    onError: fail,
  });
  const op = useMutation({
    mutationFn: async ({ w, kind }: { w: W; kind: "duplicate" | "archive" | "unarchive" | "delete" }) => {
      const p = { params: { path: { workflow_id: w.id } } };
      if (kind === "duplicate") return unwrap(api.POST("/api/workflows/{workflow_id}/duplicate", p));
      if (kind === "archive") return unwrap(api.POST("/api/workflows/{workflow_id}/archive", p));
      if (kind === "unarchive") return unwrap(api.POST("/api/workflows/{workflow_id}/unarchive", p));
      return unwrap(api.DELETE("/api/workflows/{workflow_id}", p));
    },
    onSuccess: (_, v) => { setDeleting(null); refresh(); notifications.show({ message: `Workflow ${v.kind === "delete" ? "deleted" : v.kind + "d"}`, color: "green" }); },
    onError: fail,
  });

  return (
    <Page title="Workflows" subtitle="Each workflow starts from its own API trigger"
      actions={<Button leftSection={<IconPlus size={16} />} onClick={() => { setName(""); setCreating(true); }}>New workflow</Button>}>
      <Paper>
        <Table>
          <Table.Thead><Table.Tr><Table.Th>Name</Table.Th><Table.Th>Status</Table.Th><Table.Th>Live version</Table.Th><Table.Th>Updated</Table.Th><Table.Th w={40} /></Table.Tr></Table.Thead>
          <Table.Tbody>
            {list.data?.map((w) => (
              <Table.Tr key={w.id}>
                <Table.Td><Text component={Link} to={`/workflows/${w.id}`} fw={500} c="brand.8">{w.name}</Text></Table.Td>
                <Table.Td><Group gap={6}><Badge variant="light" color={STATUS[w.status]}>{w.status}</Badge>
                  {w.has_unpublished_changes && w.live_version_number && <Badge variant="outline" color="gray" size="sm">unpublished changes</Badge>}</Group></Table.Td>
                <Table.Td>{w.live_version_number ? `v${w.live_version_number}` : "—"}</Table.Td>
                <Table.Td>{fmt(w.updated_at)}</Table.Td>
                <Table.Td>
                  <Menu position="bottom-end">
                    <Menu.Target><ActionIcon variant="subtle" color="gray" aria-label={`Actions for ${w.name}`}><IconDots size={16} /></ActionIcon></Menu.Target>
                    <Menu.Dropdown>
                      <Menu.Item component={Link} to={`/workflows/${w.id}`}>Open builder</Menu.Item>
                      <Menu.Item component={Link} to={`/runs?workflow=${w.id}`}>Run history</Menu.Item>
                      <Menu.Item onClick={() => { setName(w.name); setRenaming(w); }}>Rename</Menu.Item>
                      <Menu.Item onClick={() => op.mutate({ w, kind: "duplicate" })}>Duplicate</Menu.Item>
                      {w.status === "archived"
                        ? <Menu.Item onClick={() => op.mutate({ w, kind: "unarchive" })}>Unarchive</Menu.Item>
                        : <Menu.Item onClick={() => op.mutate({ w, kind: "archive" })}>Archive</Menu.Item>}
                      <Menu.Divider />
                      <Menu.Item color="red" onClick={() => setDeleting(w)}>Delete</Menu.Item>
                    </Menu.Dropdown>
                  </Menu>
                </Table.Td>
              </Table.Tr>
            ))}
          </Table.Tbody>
        </Table>
        {list.data?.length === 0 && <Text p="md" c="dimmed">No workflows yet. Create one or ask the AI assistant.</Text>}
      </Paper>
      <Modal opened={creating || !!renaming} onClose={() => { setCreating(false); setRenaming(null); }} title={renaming ? "Rename workflow" : "New workflow"}>
        <form onSubmit={(e) => { e.preventDefault(); if (renaming) rename.mutate(); else create.mutate(); }}>
          <Stack>
            <TextInput label="Name" value={name} onChange={(e) => setName(e.currentTarget.value)} required data-autofocus />
            <Group justify="flex-end"><Button type="submit" loading={create.isPending || rename.isPending}>{renaming ? "Save" : "Create"}</Button></Group>
          </Stack>
        </form>
      </Modal>
      <Modal opened={!!deleting} onClose={() => setDeleting(null)} title="Delete workflow">
        <Stack>
          <Text size="sm">Delete <b>{deleting?.name}</b>? Its trigger URL stops working. Run history is kept, and paused runs can still finish.</Text>
          <Group justify="flex-end"><Button color="red" loading={op.isPending} onClick={() => op.mutate({ w: deleting!, kind: "delete" })}>Delete</Button></Group>
        </Stack>
      </Modal>
    </Page>
  );
}
