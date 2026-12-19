import { createTheme, type MantineColorsTuple } from "@mantine/core";

// Slate brand (primary actions, navigation) — Swiss/minimal, high-contrast neutrals.
const brand: MantineColorsTuple = [
  "#f1f5f9", "#e2e8f0", "#cbd5e1", "#94a3b8", "#64748b", "#475569", "#334155", "#1e293b", "#0f172a", "#020617",
];

export const theme = createTheme({
  primaryColor: "brand",
  primaryShade: 7,
  colors: { brand },
  fontFamily: "'Fira Sans', system-ui, -apple-system, 'Segoe UI', sans-serif",
  fontFamilyMonospace: "'Fira Code', ui-monospace, Consolas, monospace",
  headings: { fontFamily: "'Fira Sans', system-ui, sans-serif", fontWeight: "600" },
  defaultRadius: "sm",
  cursorType: "pointer",
  components: {
    Button: { defaultProps: { size: "sm" } },
    TextInput: { defaultProps: { size: "sm" } },
    Table: { defaultProps: { verticalSpacing: "xs", highlightOnHover: true } },
    Paper: { defaultProps: { withBorder: true, radius: "sm" } },
  },
});

/** Run status → label (PDF wording) and color. */
export const RUN_STATUS: Record<string, { label: string; color: string }> = {
  succeeded: { label: "Success", color: "green" },
  failed: { label: "Failed", color: "red" },
  paused: { label: "Paused", color: "yellow" },
  queued: { label: "Queued", color: "gray" },
  running: { label: "Running", color: "blue" },
  suspended: { label: "Suspended", color: "orange" },
  cancelled: { label: "Cancelled", color: "gray" },
};
