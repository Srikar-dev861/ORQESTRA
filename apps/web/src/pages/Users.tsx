import { ConfirmButton } from "../components/ConfirmButton";
import { StatusBadge } from "../components/RunStatus";
import { Button, Group, Modal, Paper, PasswordInput, Select, Stack, Table, TextInput } from "@mantine/core";
import { useForm } from "@mantine/form";
import { useDisclosure } from "@mantine/hooks";
import { notifications } from "@mantine/notifications";
import { IconPlus } from "@tabler/icons-react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, errorMessage, unwrap } from "../api/client";
import { Page } from "../components/Page";
import { useFormatTime, useMe } from "../lib/hooks";

export function UsersPage() {
  const qc = useQueryClient();
  const me = useMe();
  const fmt = useFormatTime();
  const users = useQuery({ queryKey: ["users"], queryFn: () => unwrap(api.GET("/api/users")) });
  const [open, ctl] = useDisclosure(false);
  const form = useForm({ initialValues: { display_name: "", email: "", password: "", role: "org_user" as "org_user" | "org_admin" } });
  const create = useMutation({
    mutationFn: (v: typeof form.values) => unwrap(api.POST("/api/users", { body: v })),
    onSuccess: () => { form.reset(); ctl.close(); qc.invalidateQueries({ queryKey: ["users"] }); notifications.show({ message: "User created", color: "green" }); },
    onError: (e) => notifications.show({ message: errorMessage(e), color: "red" }),
  });
  const deactivate = useMutation({
    mutationFn: (id: string) => unwrap(api.POST("/api/users/{user_id}/deactivate", { params: { path: { user_id: id } } })),
    onSuccess: () => { qc.invalidateQueries({ queryKey: ["users"] }); notifications.show({ message: "User deactivated. Their open tasks now need reassignment.", color: "green" }); },
    onError: (e) => notifications.show({ message: errorMessage(e), color: "red" }),
  });
  return (
    <Page title="Users" subtitle="People in your organisation" actions={<Button leftSection={<IconPlus size={16} stroke={1.75} />} onClick={ctl.open}>New user</Button>}>
      <Paper>
        <Table>
          <Table.Thead><Table.Tr><Table.Th>Name</Table.Th><Table.Th>Email</Table.Th><Table.Th>Role</Table.Th><Table.Th>Status</Table.Th><Table.Th>Created</Table.Th><Table.Th /></Table.Tr></Table.Thead>
          <Table.Tbody>
            {users.data?.map((u) => (
              <Table.Tr key={u.id}>
                <Table.Td fw={500}>{u.display_name}</Table.Td>
                <Table.Td>{u.email}</Table.Td>
                <Table.Td>{u.role === "org_admin" ? "Admin" : "User"}</Table.Td>
                <Table.Td><StatusBadge status={u.is_active ? "active" : "deactivated"} /></Table.Td>
                <Table.Td>{fmt(u.created_at)}</Table.Td>
                <Table.Td>{u.is_active && u.id !== me.data?.user.id &&
                  <ConfirmButton label="Deactivate" loading={deactivate.isPending} onConfirm={() => deactivate.mutate(u.id)}
                    message={<>Deactivate <b>{u.display_name}</b>? They can no longer sign in, and their open tasks will need reassignment.</>} />}</Table.Td>
              </Table.Tr>
            ))}
          </Table.Tbody>
        </Table>
      </Paper>
      <Modal opened={open} onClose={ctl.close} title="New user">
        <form onSubmit={form.onSubmit((v) => create.mutate(v))}>
          <Stack>
            <TextInput label="Name" required {...form.getInputProps("display_name")} />
            <TextInput label="Email" required {...form.getInputProps("email")} />
            <PasswordInput label="Initial password" description="At least 8 characters" required {...form.getInputProps("password")} />
            <Select label="Role" data={[{ value: "org_user", label: "User" }, { value: "org_admin", label: "Organisation admin" }]} {...form.getInputProps("role")} />
            <Group justify="flex-end"><Button type="submit" loading={create.isPending}>Create</Button></Group>
          </Stack>
        </form>
      </Modal>
    </Page>
  );
}
