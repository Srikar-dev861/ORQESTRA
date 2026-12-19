import { Button, Code, Group, Paper, Select, Table, Text } from "@mantine/core";
import { useInfiniteQuery } from "@tanstack/react-query";
import { useState } from "react";
import { api, unwrap } from "../api/client";
import { Page } from "../components/Page";
import { useFormatTime } from "../lib/hooks";

const ENTITY = ["tenant", "user", "tenant_settings", "tenant_secret", "workflow", "task_type", "task", "ai_session"];

export function AuditPage() {
  const fmt = useFormatTime();
  const [entity, setEntity] = useState<string | null>(null);
  const q = useInfiniteQuery({
    queryKey: ["audit", entity],
    initialPageParam: undefined as number | undefined,
    queryFn: ({ pageParam }) => unwrap(api.GET("/api/audit", { params: { query: { entity_type: entity ?? undefined, before_id: pageParam, limit: 50 } } })),
    getNextPageParam: (last) => last.next_before_id ?? undefined,
  });
  const rows = q.data?.pages.flatMap((p) => p.items) ?? [];
  return (
    <Page title="Audit log" subtitle="Every write action in your organisation, newest first"
      actions={<Select placeholder="All entities" clearable data={ENTITY} value={entity} onChange={setEntity} w={200} />}>
      <Paper>
        <Table>
          <Table.Thead><Table.Tr><Table.Th>Time</Table.Th><Table.Th>Action</Table.Th><Table.Th>Actor</Table.Th><Table.Th>Entity</Table.Th><Table.Th>Details</Table.Th></Table.Tr></Table.Thead>
          <Table.Tbody>
            {rows.map((r) => (
              <Table.Tr key={r.id}>
                <Table.Td style={{ whiteSpace: "nowrap" }}>{fmt(r.created_at)}</Table.Td>
                <Table.Td><Text size="sm" className="mono">{r.action}</Text></Table.Td>
                <Table.Td><Text size="sm">{r.actor_type}</Text><Text size="xs" c="dimmed" className="mono">{r.actor_id?.slice(0, 8)}</Text></Table.Td>
                <Table.Td><Text size="sm">{r.entity_type}</Text><Text size="xs" c="dimmed" className="mono">{r.entity_id?.slice(0, 8)}</Text></Table.Td>
                <Table.Td>{Object.keys(r.changes).length > 0 && <Code style={{ whiteSpace: "pre-wrap", wordBreak: "break-all", display: "block", maxWidth: 520 }}>{JSON.stringify(r.changes)}</Code>}</Table.Td>
              </Table.Tr>
            ))}
          </Table.Tbody>
        </Table>
        {q.hasNextPage && <Group justify="center" p="sm"><Button variant="default" onClick={() => q.fetchNextPage()} loading={q.isFetchingNextPage}>Load more</Button></Group>}
      </Paper>
    </Page>
  );
}
