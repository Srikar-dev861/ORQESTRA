import { Paper, Text } from "@mantine/core";
import { Page } from "../components/Page";

export function Placeholder({ title }: { title: string }) {
  return <Page title={title}><Paper p="lg"><Text c="dimmed">Coming in the next phase.</Text></Paper></Page>;
}
