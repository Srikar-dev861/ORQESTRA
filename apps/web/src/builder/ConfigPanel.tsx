import { ActionIcon, Alert, Button, Code, Divider, Group, Menu, NumberInput, SegmentedControl, Select, Stack, Text, TextInput, Textarea, Title } from "@mantine/core";
import { IconBraces, IconPlus, IconTrash } from "@tabler/icons-react";
import { useQuery } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { api, unwrap } from "../api/client";
import type { DefNode, Issue } from "./types";
import { OPERATORS } from "./types";

type Props = {
  node: DefNode;
  allNodes: DefNode[];
  issues: Issue[];
  triggerUrl?: string;
  onChange: (n: DefNode) => void;
  onDelete: () => void;
};

/** Paths offered by the "insert variable" menu: trigger payload keys + upstream node outputs. */
function variablesFor(node: DefNode, all: DefNode[]): string[] {
  const trig = all.find((n) => n.type === "trigger");
  const payload = (trig?.config.sample_payload ?? {}) as Record<string, unknown>;
  const flat: string[] = [];
  const walk = (obj: unknown, prefix: string) => {
    if (obj && typeof obj === "object" && !Array.isArray(obj)) {
      for (const [k, v] of Object.entries(obj)) { flat.push(`${prefix}.${k}`); if (v && typeof v === "object") walk(v, `${prefix}.${k}`); }
    }
  };
  walk(payload, "trigger.payload");
  const outputs: Record<string, string[]> = { condition: ["result"], webhook: ["status_code", "body", "ok"], task: ["outcome", "form", "comment", "completed_by"] };
  for (const n of all) if (n.id !== node.id && outputs[n.type]) for (const o of outputs[n.type]) flat.push(`nodes.${n.id}.output.${o}`);
  return flat.map((p) => `{{${p}}}`);
}

function VarInput({ label, value, onChange, vars, error, placeholder, description }: { label: string; value: string; onChange: (v: string) => void; vars: string[]; error?: string; placeholder?: string; description?: string }) {
  return (
    <TextInput label={label} value={value ?? ""} onChange={(e) => onChange(e.currentTarget.value)} error={error} placeholder={placeholder} description={description}
      classNames={{ input: "mono" }}
      rightSection={vars.length > 0 && (
        <Menu position="bottom-end" withinPortal>
          <Menu.Target><ActionIcon variant="subtle" color="gray" aria-label="Insert variable"><IconBraces size={16} stroke={1.75} /></ActionIcon></Menu.Target>
          <Menu.Dropdown mah={260} style={{ overflow: "auto" }}>
            {vars.map((v) => <Menu.Item key={v} className="mono" onClick={() => onChange((value ?? "") + v)}>{v}</Menu.Item>)}
          </Menu.Dropdown>
        </Menu>
      )} />
  );
}

function JsonArea({ label, value, onChange, description, minRows = 4 }: { label: string; value: unknown; onChange: (v: unknown) => void; description?: string; minRows?: number }) {
  const [text, setText] = useState(() => (value == null ? "" : typeof value === "string" ? value : JSON.stringify(value, null, 2)));
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => { setText(value == null ? "" : typeof value === "string" ? value : JSON.stringify(value, null, 2)); }, [JSON.stringify(value)]);
  return (
    <Textarea label={label} description={description} value={text} autosize minRows={minRows} maxRows={14} classNames={{ input: "mono" }} error={err}
      onChange={(e) => setText(e.currentTarget.value)}
      onBlur={() => {
        if (text.trim() === "") { setErr(null); onChange(null); return; }
        try { onChange(JSON.parse(text)); setErr(null); } catch { onChange(text); setErr(null); }
      }} />
  );
}

export function ConfigPanel({ node, allNodes, issues, triggerUrl, onChange, onDelete }: Props) {
  const c = node.config;
  const set = (patch: Record<string, any>) => onChange({ ...node, config: { ...c, ...patch } });
  const fieldErr = (f: string) => issues.find((i) => i.field === f || i.field?.startsWith(f + "."))?.message;
  const vars = variablesFor(node, allNodes);
  const taskTypes = useQuery({ queryKey: ["task-types"], queryFn: () => unwrap(api.GET("/api/task-types")), enabled: node.type === "task" });
  const users = useQuery({ queryKey: ["directory"], queryFn: () => unwrap(api.GET("/api/users/directory")), enabled: node.type === "task" });
  const general = issues.filter((i) => !i.field || i.field.startsWith("handle:"));

  return (
    <Stack gap="sm">
      <Group justify="space-between" align="flex-start" wrap="nowrap">
        <Stack gap={2} style={{ minWidth: 0 }}>
          <Text size="xs" c="dimmed">{{ trigger: "API trigger", condition: "Condition", webhook: "Outbound webhook", task: "Human task" }[node.type]}</Text>
          <Title order={3} lineClamp={1}>{node.label || node.id}</Title>
          <Text size="xs" c="dimmed"><span className="mono">{node.id}</span> · used in templates</Text>
        </Stack>
        {node.type !== "trigger" && <ActionIcon color="red" variant="subtle" onClick={onDelete} aria-label="Delete step"><IconTrash size={16} stroke={1.75} /></ActionIcon>}
      </Group>
      {general.map((i, k) => <Alert key={k} color="red" variant="light" p="xs">{i.message}</Alert>)}
      <TextInput label="Label" value={node.label ?? ""} onChange={(e) => onChange({ ...node, label: e.currentTarget.value || null })} />
      <Divider />

      {node.type === "trigger" && (
        <>
          <Text size="sm" fw={500}>Webhook URL</Text>
          <Code block>{triggerUrl ?? "Save the workflow to get its URL"}</Code>
          <Text size="xs" c="dimmed">POST JSON signed with the organisation signing secret: header <Code>X-Signature: t=&lt;unix&gt;,v1=&lt;hmac_sha256(secret, t + "." + body)&gt;</Code>. Optional headers: <Code>Idempotency-Key</Code>, <Code>X-Mode: sync</Code>. See <Code>scripts/trigger.ps1</Code>.</Text>
          <JsonArea label="Sample payload" description="Used only to suggest variables like {{trigger.payload.priority}}" value={c.sample_payload ?? {}}
            onChange={(v) => set({ sample_payload: typeof v === "object" && v ? v : {} })} minRows={6} />
        </>
      )}

      {node.type === "condition" && (
        <>
          <SegmentedControl value={c.logic ?? "and"} onChange={(v) => set({ logic: v })} data={[{ value: "and", label: "All rules (AND)" }, { value: "or", label: "Any rule (OR)" }]} />
          {(c.rules ?? []).map((r: any, i: number) => (
            <Stack key={i} gap={4} className="divided-row">
              <VarInput label={`Rule ${i + 1}: value`} value={r.left} vars={vars} error={fieldErr(`rules.${i}.left`)}
                onChange={(v) => set({ rules: c.rules.map((x: any, j: number) => (j === i ? { ...x, left: v } : x)) })} />
              <Group gap="xs" align="flex-end" wrap="nowrap">
                <Select label="Operator" data={OPERATORS} value={r.op} w={130} allowDeselect={false}
                  onChange={(v) => set({ rules: c.rules.map((x: any, j: number) => (j === i ? { ...x, op: v, right: v === "is_empty" ? null : x.right ?? "" } : x)) })} />
                {r.op !== "is_empty" && (
                  <TextInput label="Compare with" style={{ flex: 1 }} classNames={{ input: "mono" }} value={r.right == null ? "" : String(r.right)} error={fieldErr(`rules.${i}.right`)}
                    onChange={(e) => set({ rules: c.rules.map((x: any, j: number) => (j === i ? { ...x, right: e.currentTarget.value } : x)) })} />
                )}
                <ActionIcon variant="subtle" color="gray" disabled={c.rules.length <= 1} aria-label="Remove rule" mb={6}
                  onClick={() => set({ rules: c.rules.filter((_: any, j: number) => j !== i) })}><IconTrash size={14} stroke={1.75} /></ActionIcon>
              </Group>
            </Stack>
          ))}
          <Button variant="default" size="xs" leftSection={<IconPlus size={14} stroke={1.75} />} onClick={() => set({ rules: [...(c.rules ?? []), { left: "", op: "==", right: "" }] })}>Add rule</Button>
        </>
      )}

      {node.type === "webhook" && (
        <>
          <Group grow align="flex-start">
            <Select label="Method" data={["GET", "POST", "PUT", "PATCH", "DELETE"]} value={c.method} allowDeselect={false} onChange={(v) => set({ method: v })} />
            <Select label="On failure" value={c.on_failure} allowDeselect={false} onChange={(v) => set({ on_failure: v })}
              data={[{ value: "halt", label: "Halt the run" }, { value: "branch", label: "Follow failure branch" }]} />
          </Group>
          <VarInput label="URL" value={c.url} vars={vars} error={fieldErr("url")} placeholder="https://api.example.com/tickets/{{trigger.payload.id}}"
            description="Host must be fixed; templates allowed in path and query" onChange={(v) => set({ url: v })} />
          <Text size="sm" fw={500}>Headers</Text>
          {Object.entries(c.headers ?? {}).map(([k, v], i) => (
            <Group key={i} gap="xs" wrap="nowrap" align="flex-start">
              <TextInput placeholder="Header" value={k} classNames={{ input: "mono" }} w={140}
                onChange={(e) => { const entries = Object.entries(c.headers); entries[i] = [e.currentTarget.value, v]; set({ headers: Object.fromEntries(entries) }); }} />
              <TextInput placeholder="Value or {{secrets.name}}" value={String(v)} classNames={{ input: "mono" }} style={{ flex: 1 }} error={fieldErr(`headers.${k}`)}
                onChange={(e) => set({ headers: { ...c.headers, [k]: e.currentTarget.value } })} />
              <ActionIcon variant="subtle" color="gray" mt={6} aria-label="Remove header"
                onClick={() => { const h = { ...c.headers }; delete h[k]; set({ headers: h }); }}><IconTrash size={14} stroke={1.75} /></ActionIcon>
            </Group>
          ))}
          <Button variant="default" size="xs" leftSection={<IconPlus size={14} stroke={1.75} />} onClick={() => set({ headers: { ...(c.headers ?? {}), [`X-Header-${Object.keys(c.headers ?? {}).length + 1}`]: "" } })}>Add header</Button>
          <JsonArea label="Body" description="JSON or text; strings may contain {{templates}}" value={c.body} onChange={(v) => set({ body: v })} />
          {fieldErr("body") && <Text c="red" size="xs">{fieldErr("body")}</Text>}
          <Group grow>
            <NumberInput label="Timeout (s)" min={1} max={30} value={c.timeout_seconds} onChange={(v) => set({ timeout_seconds: Number(v) || 10 })} />
            <NumberInput label="Attempts" min={1} max={5} value={c.retry?.attempts ?? 1} onChange={(v) => set({ retry: { ...c.retry, attempts: Number(v) || 1 } })} />
            <NumberInput label="Backoff (s)" min={0} max={30} value={c.retry?.backoff_seconds ?? 1} onChange={(v) => set({ retry: { ...c.retry, backoff_seconds: Number(v) } })} />
          </Group>
        </>
      )}

      {node.type === "task" && (
        <>
          <Select label="Task type" data={(taskTypes.data ?? []).map((t) => ({ value: t.id, label: t.name }))} value={c.task_type_id || null}
            error={fieldErr("task_type_id")} onChange={(v) => set({ task_type_id: v ?? "" })} placeholder="Choose a task type" />
          <VarInput label="Title" value={c.title} vars={vars} error={fieldErr("title")} placeholder="Approve ticket {{trigger.payload.ticket_id}}" onChange={(v) => set({ title: v })} />
          <Textarea label="Instructions" value={c.instructions ?? ""} autosize minRows={2} onChange={(e) => set({ instructions: e.currentTarget.value })} />
          <SegmentedControl value={c.assignee?.mode ?? "static"}
            onChange={(v) => set({ assignee: v === "static" ? { mode: "static", user_id: "" } : { mode: "dynamic", template: "{{trigger.payload.assignee_id}}" } })}
            data={[{ value: "static", label: "Specific user" }, { value: "dynamic", label: "From payload" }]} />
          {c.assignee?.mode === "dynamic"
            ? <VarInput label="Assignee user id" value={c.assignee.template} vars={vars} error={fieldErr("assignee")}
                description="Resolved at run time to a user id in this organisation" onChange={(v) => set({ assignee: { mode: "dynamic", template: v } })} />
            : <Select label="Assignee" searchable data={(users.data ?? []).map((u) => ({ value: u.id, label: u.display_name }))} value={c.assignee?.user_id || null}
                error={fieldErr("assignee")} onChange={(v) => set({ assignee: { mode: "static", user_id: v ?? "" } })} />}
        </>
      )}
    </Stack>
  );
}
