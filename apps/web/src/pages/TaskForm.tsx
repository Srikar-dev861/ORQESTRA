import { Alert, Anchor, Button, FileInput, Group, Modal, MultiSelect, NumberInput, Paper, Select, Stack, Text, TextInput, Textarea, Title } from "@mantine/core";
import { notifications } from "@mantine/notifications";
import { IconArrowLeft } from "@tabler/icons-react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { Link, useParams } from "react-router";
import { ApiError, api, errorMessage, unwrap } from "../api/client";
import { auth } from "../auth/store";
import { StatusBadge } from "../components/RunStatus";
import { Json } from "../components/Json";
import { useFormatTime, useMe } from "../lib/hooks";
import { ReassignModal } from "./Tasks";

type Field = { key: string; label: string; type: string; required: boolean; default?: unknown; options?: string[] };

// Matches the API's hard limit. Checked here first so an oversized file never starts uploading:
// behind some proxies the server's 413 arrives as a dropped connection mid-upload.
const MAX_FILE_BYTES = 5 * 1024 * 1024;

async function uploadFile(taskId: string, file: File) {
  if (file.size > MAX_FILE_BYTES) throw new ApiError(413, "file_too_large", "File is larger than 5 MB.");
  let res: Response;
  try {
    res = await fetch(`/api/tasks/${taskId}/files?filename=${encodeURIComponent(file.name)}`, {
      method: "POST", body: file, headers: { "Content-Type": "application/octet-stream", Authorization: `Bearer ${auth.get()?.token}` },
    });
  } catch {
    throw new ApiError(0, "upload_failed", "Upload failed. Check the file is under 5 MB and try again.");
  }
  const data = await res.json();
  if (!res.ok) throw new ApiError(res.status, data?.error?.code, data?.error?.message ?? "Upload failed");
  return data as { id: string; filename: string };
}

export function TaskFormPage() {
  const { id } = useParams();
  const qc = useQueryClient();
  const me = useMe();
  const fmt = useFormatTime();
  const q = useQuery({ queryKey: ["task", id], queryFn: () => unwrap(api.GET("/api/tasks/{task_id}", { params: { path: { task_id: id! } } })) });
  const users = useQuery({ queryKey: ["directory"], queryFn: () => unwrap(api.GET("/api/users/directory")) });
  const [values, setValues] = useState<Record<string, unknown>>({});
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [uploading, setUploading] = useState<string | null>(null);
  const [rejectOpen, setRejectOpen] = useState(false);
  const [comment, setComment] = useState("");
  const [reassign, setReassign] = useState(false);
  const t = q.data;
  const fields = (t?.fields ?? []) as Field[];

  useEffect(() => {
    if (!t) return;
    const init: Record<string, unknown> = {};
    for (const f of fields) if (f.default !== null && f.default !== undefined && f.default !== "") init[f.key] = f.default;
    setValues(t.form_data ?? init);
  }, [t?.id]);

  const done = () => { qc.invalidateQueries({ queryKey: ["task", id] }); qc.invalidateQueries({ queryKey: ["tasks"] }); qc.invalidateQueries({ queryKey: ["notifications"] }); };
  const complete = useMutation({
    mutationFn: () => unwrap(api.POST("/api/tasks/{task_id}/complete", { params: { path: { task_id: id! } }, body: { form_data: values } })),
    onSuccess: () => { setErrors({}); done(); notifications.show({ message: "Task completed. The workflow continues.", color: "green" }); },
    onError: (e) => {
      if (e instanceof ApiError && Array.isArray(e.details)) setErrors(Object.fromEntries((e.details as { field: string; message: string }[]).map((d) => [d.field, d.message])));
      notifications.show({ message: errorMessage(e), color: "red" });
    },
  });
  const reject = useMutation({
    mutationFn: () => unwrap(api.POST("/api/tasks/{task_id}/reject", { params: { path: { task_id: id! } }, body: { comment: comment || null } })),
    onSuccess: () => { setRejectOpen(false); done(); notifications.show({ message: "Task rejected. The workflow follows its rejected branch.", color: "green" }); },
    onError: (e) => notifications.show({ message: errorMessage(e), color: "red" }),
  });

  if (q.isError) return <Alert color="red" title="Task not found">This task does not exist or is not visible to you.</Alert>;
  if (!t) return <Text c="dimmed">Loading…</Text>;
  const mineOpen = t.status === "open" && t.assignee_user_id === me.data?.user.id;
  const admin = me.data?.user.role === "org_admin";
  const set = (k: string, v: unknown) => setValues((s) => ({ ...s, [k]: v }));
  const userOptions = (users.data ?? []).map((u) => ({ value: u.id, label: u.display_name }));

  return (
    <Stack maw={760} gap="md">
      <Group justify="space-between">
        <Group gap="sm">
          <Button component={Link} to="/tasks" variant="subtle" color="gray" size="xs" leftSection={<IconArrowLeft size={14} stroke={1.75} />}>Tasks</Button>
          <Title order={1}>{t.title}</Title>
          <StatusBadge status={t.status} />
        </Group>
        {admin && <Anchor component={Link} to={`/runs/${t.run_id}`} size="sm">View run</Anchor>}
      </Group>
      <Text size="sm" c="dimmed">{t.workflow_name} · assigned to {t.assignee_name ?? "nobody yet"} · created {fmt(t.created_at)}</Text>
      {t.instructions && <Alert variant="light" color="blue">{t.instructions}</Alert>}
      {t.status === "open" && !mineOpen && <Alert color="gray" variant="light">This task is assigned to {t.assignee_name ?? "nobody"}. Only the assignee can act on it.
        {admin && <Button ml="sm" size="xs" variant="default" onClick={() => setReassign(true)}>Reassign</Button>}</Alert>}
      {t.comment && <Alert color="red" variant="light" title="Rejection comment">{t.comment}</Alert>}
      <Paper p="md">
        <Stack>
          {fields.map((f) => {
            const common = { label: f.label, required: f.required, error: errors[f.key], disabled: !mineOpen };
            const v = values[f.key];
            switch (f.type) {
              case "number": return <NumberInput key={f.key} {...common} value={(v as number) ?? ""} onChange={(x) => set(f.key, x === "" ? null : x)} />;
              case "date": return <TextInput key={f.key} {...common} type="date" value={(v as string) ?? ""} onChange={(e) => set(f.key, e.currentTarget.value || null)} />;
              case "single_select": return <Select key={f.key} {...common} data={f.options ?? []} value={(v as string) ?? null} onChange={(x) => set(f.key, x)} clearable />;
              case "multi_select": return <MultiSelect key={f.key} {...common} data={f.options ?? []} value={(v as string[]) ?? []} onChange={(x) => set(f.key, x)} />;
              case "user": return <Select key={f.key} {...common} searchable data={userOptions} value={(v as string) ?? null} onChange={(x) => set(f.key, x)} clearable />;
              case "file": {
                const uploaded = t.files.find((x) => x.id === v);
                return (
                  <Stack key={f.key} gap={4}>
                    <FileInput {...common} placeholder={uploaded ? uploaded.filename : "PDF, PNG, JPEG or text, up to 5 MB"} accept=".pdf,.png,.jpg,.jpeg,.txt,.csv"
                      description={uploading === f.key ? "Uploading…" : undefined} clearable
                      onChange={async (file) => {
                        if (!file) { set(f.key, null); return; }
                        setUploading(f.key);
                        try { const up = await uploadFile(t.id, file); set(f.key, up.id); setErrors((e) => ({ ...e, [f.key]: "" })); qc.invalidateQueries({ queryKey: ["task", id] }); }
                        catch (e) { setErrors((s) => ({ ...s, [f.key]: errorMessage(e) })); set(f.key, null); }
                        finally { setUploading(null); }
                      }} />
                    {uploaded && <Anchor size="xs" onClick={async () => {
                      const res = await fetch(`/api/tasks/${t.id}/files/${uploaded.id}`, { headers: { Authorization: `Bearer ${auth.get()?.token}` } });
                      const url = URL.createObjectURL(await res.blob()); const a = document.createElement("a"); a.href = url; a.download = uploaded.filename; a.click(); URL.revokeObjectURL(url);
                    }}>Download {uploaded.filename}</Anchor>}
                  </Stack>
                );
              }
              default: return <Textarea key={f.key} {...common} autosize minRows={2} value={(v as string) ?? ""} onChange={(e) => set(f.key, e.currentTarget.value)} />;
            }
          })}
          {fields.length === 0 && <Text size="sm" c="dimmed">This task type has no fields.</Text>}
          {mineOpen && (
            <Group justify="flex-end">
              <Button variant="default" color="red" onClick={() => setRejectOpen(true)}>Reject</Button>
              <Button color="green" loading={complete.isPending} disabled={!!uploading} onClick={() => complete.mutate()}>Complete</Button>
            </Group>
          )}
        </Stack>
      </Paper>
      <Paper p="md"><Title order={3} mb="sm">Trigger payload</Title><Json value={t.trigger_payload} /></Paper>
      <Modal opened={rejectOpen} onClose={() => setRejectOpen(false)} title="Reject task">
        <Stack>
          <Textarea label="Comment (optional)" autosize minRows={3} value={comment} onChange={(e) => setComment(e.currentTarget.value)} />
          <Group justify="flex-end"><Button color="red" loading={reject.isPending} onClick={() => reject.mutate()}>Reject task</Button></Group>
        </Stack>
      </Modal>
      <ReassignModal task={reassign ? t : null} onClose={() => setReassign(false)} onDone={() => { setReassign(false); done(); }} />
    </Stack>
  );
}
