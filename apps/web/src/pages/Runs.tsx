import { Button, Group, Paper, Select, Table, Text } from "@mantine/core";
import { useInfiniteQuery, useQuery } from "@tanstack/react-query";
import { Link, useSearchParams } from "react-router";
import { api, unwrap } from "../api/client";
import { Page } from "../components/Page";
import { RunStatus } from "../components/RunStatus";
import { useFormatTime } from "../lib/hooks";
import { RUN_STATUS } from "../theme";

export function RunsPage() {
  const fmt = useFormatTime();
  const [params, setParams] = useSearchParams();
  const workflow = params.get("workflow");
  const status = params.get("status");
  const wfs = useQuery({ queryKey: ["workflows"], queryFn: () => unwrap(api.GET("/api/workflows")) });
  const runs = useInfiniteQuery({
    queryKey: ["runs", workflow, status],
    initialPageParam: undefined as string | undefined,
    queryFn: ({ pageParam }) => unwrap(api.GET("/api/runs", { params: { query: { workflow_id: workflow ?? undefined, status: status ?? undefined, before: pageParam, limit: 50 } } })),
    getNextPageParam: (p) => p.next_before ?? undefined,
    refetchInterval: 5000,
  });
  const set = (k: string, v: string | null) => { const p = new URLSearchParams(params); if (v) p.set(k, v); else p.delete(k); setParams(p); };
  const rows = runs.data?.pages.flatMap((p) => p.items) ?? [];
  return (
    <Page title="Run history" subtitle="Every execution, newest first. Refreshes automatically."
      actions={<>
        <Select placeholder="All workflows" clearable w={240} value={workflow} onChange={(v) => set("workflow", v)}
          data={(wfs.data ?? []).map((w) => ({ value: w.id, label: w.name }))} />
        <Select placeholder="All statuses" clearable w={160} value={status} onChange={(v) => set("status", v)}
          data={Object.entries(RUN_STATUS).map(([value, s]) => ({ value, label: s.label }))} />
      </>}>
      <Paper>
        <Table>
          <Table.Thead><Table.Tr><Table.Th>Started</Table.Th><Table.Th>Workflow</Table.Th><Table.Th>Version</Table.Th><Table.Th>Status</Table.Th><Table.Th>Mode</Table.Th><Table.Th>Run id</Table.Th></Table.Tr></Table.Thead>
          <Table.Tbody>
            {rows.map((r) => (
              <Table.Tr key={r.id}>
                <Table.Td style={{ whiteSpace: "nowrap" }}>{fmt(r.created_at)}</Table.Td>
                <Table.Td><Text component={Link} to={`/runs/${r.id}`} fw={500} c="brand.8">{r.workflow_name}</Text></Table.Td>
                <Table.Td>v{r.version_number}</Table.Td>
                <Table.Td><RunStatus status={r.status} /></Table.Td>
                <Table.Td>{r.mode}</Table.Td>
                <Table.Td className="mono"><Link to={`/runs/${r.id}`}>{r.id.slice(0, 8)}</Link></Table.Td>
              </Table.Tr>
            ))}
          </Table.Tbody>
        </Table>
        {rows.length === 0 && !runs.isLoading && <Text p="md" c="dimmed">No runs yet. Trigger a published workflow through its URL.</Text>}
        {runs.hasNextPage && <Group justify="center" p="sm"><Button variant="default" onClick={() => runs.fetchNextPage()}>Load more</Button></Group>}
      </Paper>
    </Page>
  );
}
