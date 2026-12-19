import { Badge, Button, Group, Modal, Paper, Select, Stack, Table, Tabs, Text } from "@mantine/core";
import { notifications } from "@mantine/notifications";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Link } from "react-router";
import { api, errorMessage, unwrap } from "../api/client";
import type { components } from "../api/schema";
import { Page } from "../components/Page";
import { useFormatTime, useMe } from "../lib/hooks";

type T = components["schemas"]["TaskOut"];
const COLOR: Record<string, string> = { open: "yellow", completed: "green", rejected: "red", cancelled: "gray" };

function TaskTable({ rows, showAssignee, onReassign }: { rows: T[]; showAssignee?: boolean; onReassign?: (t: T) => void }) {
  const fmt = useFormatTime();
  if (rows.length === 0) return <Text p="md" c="dimmed">Nothing here.</Text>;
  return (
    <Table>
      <Table.Thead><Table.Tr><Table.Th>Task</Table.Th><Table.Th>Workflow</Table.Th>{showAssignee && <Table.Th>Assignee</Table.Th>}<Table.Th>Status</Table.Th><Table.Th>Created</Table.Th>{onReassign && <Table.Th />}</Table.Tr></Table.Thead>
      <Table.Tbody>
        {rows.map((t) => (
          <Table.Tr key={t.id}>
            <Table.Td><Text component={Link} to={`/tasks/${t.id}`} fw={500} c="brand.8">{t.title}</Text></Table.Td>
            <Table.Td>{t.workflow_name}</Table.Td>
            {showAssignee && <Table.Td>{t.assignee_name ? <>{t.assignee_name}{t.assignee_active === false && <Badge ml={6} size="xs" color="gray">deactivated</Badge>}</> : <Badge size="sm" color="orange" variant="light">unassigned</Badge>}</Table.Td>}
            <Table.Td><Badge variant="light" color={COLOR[t.status]}>{t.status}</Badge></Table.Td>
            <Table.Td>{fmt(t.created_at)}</Table.Td>
            {onReassign && <Table.Td><Button size="xs" variant="default" onClick={() => onReassign(t)}>Reassign</Button></Table.Td>}
          </Table.Tr>
        ))}
      </Table.Tbody>
    </Table>
  );
}

export function TasksPage() {
  const me = useMe();
  const admin = me.data?.user.role === "org_admin";
  const qc = useQueryClient();
  const mine = useQuery({ queryKey: ["tasks", "mine"], queryFn: () => unwrap(api.GET("/api/tasks/mine")), refetchInterval: 10_000 });
  const done = useQuery({ queryKey: ["tasks", "mine-done"], queryFn: () => unwrap(api.GET("/api/tasks/mine", { params: { query: { include_done: true } } })) });
  const needs = useQuery({ queryKey: ["tasks", "needs"], queryFn: () => unwrap(api.GET("/api/tasks/needs-reassignment")), enabled: admin, refetchInterval: 10_000 });
  const all = useQuery({ queryKey: ["tasks", "all"], queryFn: () => unwrap(api.GET("/api/tasks")), enabled: admin });
  const [reassign, setReassign] = useState<T | null>(null);
  return (
    <Page title="Tasks" subtitle="Workflows pause here until a person completes or rejects the task">
      <Paper>
        <Tabs defaultValue="mine">
          <Tabs.List px="sm">
            <Tabs.Tab value="mine">My open tasks {mine.data && mine.data.length > 0 && <Badge ml={4} size="xs">{mine.data.length}</Badge>}</Tabs.Tab>
            <Tabs.Tab value="history">My history</Tabs.Tab>
            {admin && <Tabs.Tab value="needs">Needs reassignment {needs.data && needs.data.length > 0 && <Badge ml={4} size="xs" color="orange">{needs.data.length}</Badge>}</Tabs.Tab>}
            {admin && <Tabs.Tab value="all">All tasks</Tabs.Tab>}
          </Tabs.List>
          <Tabs.Panel value="mine"><TaskTable rows={mine.data ?? []} /></Tabs.Panel>
          <Tabs.Panel value="history"><TaskTable rows={(done.data ?? []).filter((t) => t.status !== "open")} /></Tabs.Panel>
          {admin && <Tabs.Panel value="needs"><TaskTable rows={needs.data ?? []} showAssignee onReassign={setReassign} /></Tabs.Panel>}
          {admin && <Tabs.Panel value="all"><TaskTable rows={all.data ?? []} showAssignee onReassign={(t) => t.status === "open" && setReassign(t)} /></Tabs.Panel>}
        </Tabs>
      </Paper>
      <ReassignModal task={reassign} onClose={() => setReassign(null)} onDone={() => { setReassign(null); qc.invalidateQueries({ queryKey: ["tasks"] }); }} />
    </Page>
  );
}

export function ReassignModal({ task, onClose, onDone }: { task: { id: string; title: string } | null; onClose: () => void; onDone: () => void }) {
  const users = useQuery({ queryKey: ["directory"], queryFn: () => unwrap(api.GET("/api/users/directory")), enabled: !!task });
  const [uid, setUid] = useState<string | null>(null);
  const m = useMutation({
    mutationFn: () => unwrap(api.POST("/api/tasks/{task_id}/reassign", { params: { path: { task_id: task!.id } }, body: { user_id: uid! } })),
    onSuccess: () => { notifications.show({ message: "Task reassigned and the new assignee notified", color: "green" }); setUid(null); onDone(); },
    onError: (e) => notifications.show({ message: errorMessage(e), color: "red" }),
  });
  return (
    <Modal opened={!!task} onClose={onClose} title={`Reassign “${task?.title ?? ""}”`}>
      <Stack>
        <Select label="New assignee" searchable data={(users.data ?? []).map((u) => ({ value: u.id, label: u.display_name }))} value={uid} onChange={setUid} />
        <Group justify="flex-end"><Button disabled={!uid} loading={m.isPending} onClick={() => m.mutate()}>Reassign</Button></Group>
      </Stack>
    </Modal>
  );
}
