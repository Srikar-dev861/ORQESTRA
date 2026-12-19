import { ConfirmButton } from "../components/ConfirmButton";
import { StatusBadge } from "../components/RunStatus";
import { ActionIcon, Button, Checkbox, Group, Modal, Paper, Select, Stack, Table, TagsInput, Text, TextInput } from "@mantine/core";
import { notifications } from "@mantine/notifications";
import { IconPlus, IconTrash } from "@tabler/icons-react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { api, errorMessage, unwrap } from "../api/client";
import { Page } from "../components/Page";

type Field = { key: string; label: string; type: string; required: boolean; default: unknown; options: string[] };
const TYPES = [
  { value: "text", label: "Text" }, { value: "number", label: "Number" }, { value: "date", label: "Date" },
  { value: "single_select", label: "Single select" }, { value: "multi_select", label: "Multi select" },
  { value: "file", label: "File upload" }, { value: "user", label: "User picker" },
];
const blank = (): Field => ({ key: "", label: "", type: "text", required: false, default: null, options: [] });
const slug = (s: string) => s.toLowerCase().replace(/[^a-z0-9]+/g, "_").replace(/^_+|_+$/g, "").replace(/^(\d)/, "f_$1").slice(0, 40);

export function TaskTypesPage() {
  const qc = useQueryClient();
  const list = useQuery({ queryKey: ["task-types", "all"], queryFn: () => unwrap(api.GET("/api/task-types", { params: { query: { include_archived: true } } })) });
  const [editing, setEditing] = useState<{ id?: string; name: string; fields: Field[] } | null>(null);
  const save = useMutation({
    mutationFn: async () => {
      const body = { name: editing!.name, fields: editing!.fields.map((f) => ({ ...f, default: f.default === "" ? null : f.default, options: f.type.endsWith("select") ? f.options : [] })) } as any;
      return editing!.id
        ? unwrap(api.PUT("/api/task-types/{task_type_id}", { params: { path: { task_type_id: editing!.id } }, body }))
        : unwrap(api.POST("/api/task-types", { body }));
    },
    onSuccess: () => { setEditing(null); qc.invalidateQueries({ queryKey: ["task-types"] }); notifications.show({ message: "Task type saved", color: "green" }); },
    onError: (e) => notifications.show({ message: errorMessage(e), color: "red" }),
  });
  const archive = useMutation({
    mutationFn: (tid: string) => unwrap(api.POST("/api/task-types/{task_type_id}/archive", { params: { path: { task_type_id: tid } } })),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["task-types"] }),
  });
  const setField = (i: number, patch: Partial<Field>) => setEditing((e) => e && { ...e, fields: e.fields.map((f, j) => (j === i ? { ...f, ...patch } : f)) });

  return (
    <Page title="Task types" subtitle="Each type defines the form a person fills in at a Task node"
      actions={<Button leftSection={<IconPlus size={16} stroke={1.75} />} onClick={() => setEditing({ name: "", fields: [blank()] })}>New task type</Button>}>
      <Paper>
        <Table>
          <Table.Thead><Table.Tr><Table.Th>Name</Table.Th><Table.Th>Fields</Table.Th><Table.Th>Status</Table.Th><Table.Th /></Table.Tr></Table.Thead>
          <Table.Tbody>
            {list.data?.map((t) => (
              <Table.Tr key={t.id}>
                <Table.Td fw={500}>{t.name}</Table.Td>
                <Table.Td><Text size="sm" c="dimmed">{t.fields.map((f) => `${f.label}${f.required ? " *" : ""}`).join(", ") || "No fields"}</Text></Table.Td>
                <Table.Td><StatusBadge status={t.archived ? "archived" : "active"} /></Table.Td>
                <Table.Td><Group gap="xs" justify="flex-end">
                  <Button size="xs" variant="default" onClick={() => setEditing({ id: t.id, name: t.name, fields: t.fields as Field[] })}>Edit</Button>
                  {!t.archived && <ConfirmButton label="Archive" loading={archive.isPending} onConfirm={() => archive.mutate(t.id)}
                    message={<>Archive <b>{t.name}</b>? New task steps can no longer use it. Existing tasks are not affected.</>} />}
                </Group></Table.Td>
              </Table.Tr>
            ))}
          </Table.Tbody>
        </Table>
        {list.data?.length === 0 && <Text p="md" c="dimmed">No task types yet.</Text>}
      </Paper>
      <Modal opened={!!editing} onClose={() => setEditing(null)} title={editing?.id ? "Edit task type" : "New task type"} size="xl">
        {editing && (
          <Stack>
            <TextInput label="Name" value={editing.name} onChange={(e) => setEditing({ ...editing, name: e.currentTarget.value })} required />
            {editing.id && <Text size="xs" c="dimmed">Changes apply to tasks created from now on. Open tasks keep the form they were created with.</Text>}
            {editing.fields.map((f, i) => (
              <div key={i} className="divided-row">
                <Group align="flex-end" gap="xs" wrap="nowrap">
                  <TextInput label="Label" value={f.label} style={{ flex: 1 }} onChange={(e) => { const label = e.currentTarget.value; setField(i, { label, key: f.key && f.key !== slug(f.label) ? f.key : slug(label) }); }} />
                  <TextInput label="Key" value={f.key} w={140} classNames={{ input: "mono" }} onChange={(e) => setField(i, { key: e.currentTarget.value })} />
                  <Select label="Type" data={TYPES} value={f.type} w={150} allowDeselect={false} onChange={(v) => setField(i, { type: v!, default: null })} />
                  <Checkbox label="Required" checked={f.required} mb={8} onChange={(e) => setField(i, { required: e.currentTarget.checked })} />
                  <ActionIcon variant="subtle" color="gray" mb={4} aria-label="Remove field" onClick={() => setEditing({ ...editing, fields: editing.fields.filter((_, j) => j !== i) })}><IconTrash size={14} stroke={1.75} /></ActionIcon>
                </Group>
                <Group gap="xs" mt={4} align="flex-end">
                  {f.type.endsWith("select") && <TagsInput label="Options" value={f.options} onChange={(v) => setField(i, { options: v })} style={{ flex: 1 }} placeholder="Type an option and press Enter" />}
                  {f.type === "single_select" && <Select label="Default" data={f.options} value={(f.default as string) ?? null} clearable w={160} onChange={(v) => setField(i, { default: v })} />}
                  {(f.type === "text" || f.type === "number" || f.type === "date") &&
                    <TextInput label="Default" type={f.type === "date" ? "date" : "text"} value={(f.default as string) ?? ""} w={200}
                      onChange={(e) => setField(i, { default: e.currentTarget.value === "" ? null : f.type === "number" ? Number(e.currentTarget.value) : e.currentTarget.value })} />}
                </Group>
              </div>
            ))}
            <Group justify="space-between">
              <Button variant="default" size="xs" leftSection={<IconPlus size={14} stroke={1.75} />} onClick={() => setEditing({ ...editing, fields: [...editing.fields, blank()] })}>Add field</Button>
              <Button loading={save.isPending} onClick={() => save.mutate()}>Save</Button>
            </Group>
          </Stack>
        )}
      </Modal>
    </Page>
  );
}
