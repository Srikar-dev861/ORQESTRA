import { createTheme, rem, type MantineColorsTuple } from "@mantine/core";

/**
 * Harbour design system: cool neutral greys and one committed teal accent.
 * Values follow the approved spec; matching CSS variables live in styles.css.
 */
const brand: MantineColorsTuple = [
  "#EAF4F5", "#CFE5E8", "#A8CFD5", "#7FB3BB", "#4F97A3", "#1F7F8F", "#13697A", "#0D5462", "#0A4450", "#0B2730",
];
// Cool neutral ramp; shades 6+ pass 4.5:1 on white (Mantine's default "dimmed" did not).
const gray: MantineColorsTuple = [
  "#F6F7F9", "#EEF0F3", "#DDE1E6", "#C4CAD1", "#8A939E", "#737C87", "#636D79", "#4E5966", "#2B333D", "#151B22",
];
const green: MantineColorsTuple = ["#E7F4EC", "#CDE9D8", "#A3D6B7", "#74C092", "#4AA971", "#2F9A5C", "#1F8A4C", "#17633A", "#11502F", "#0B3D23"];
const yellow: MantineColorsTuple = ["#FDF3D7", "#FAE6AE", "#F4D27A", "#ECBC4A", "#D9A02D", "#C78A22", "#B7791F", "#7A5200", "#634300", "#4A3200"];
const red: MantineColorsTuple = ["#FCEBEA", "#F8D3D0", "#F0A9A4", "#E77D76", "#DD564E", "#D63F37", "#D0342C", "#A8231B", "#8A1C16", "#6B1511"];
const blue: MantineColorsTuple = ["#EAF0FB", "#D2DFF7", "#A9C2EF", "#7EA3E6", "#5786DD", "#3F73D9", "#2F64D6", "#1F4FB0", "#1A428F", "#14336E"];

export const theme = createTheme({
  primaryColor: "brand",
  primaryShade: 7,
  colors: { brand, gray, green, yellow, orange: yellow, red, blue },
  black: "#151B22",
  fontFamily: "'IBM Plex Sans', system-ui, -apple-system, 'Segoe UI', sans-serif",
  fontFamilyMonospace: "'IBM Plex Mono', ui-monospace, Consolas, monospace",
  headings: {
    fontFamily: "'IBM Plex Sans', system-ui, sans-serif",
    fontWeight: "600",
    sizes: {
      h1: { fontSize: rem(24), lineHeight: "1.333" },
      h2: { fontSize: rem(18), lineHeight: "1.444" },
      h3: { fontSize: rem(16), lineHeight: "1.5" },
      h4: { fontSize: rem(14), lineHeight: "1.43" },
    },
  },
  fontSizes: { xs: rem(12), sm: rem(13), md: rem(14), lg: rem(16), xl: rem(18) },
  lineHeights: { xs: "1.333", sm: "1.385", md: "1.43", lg: "1.5", xl: "1.444" },
  spacing: { xs: rem(8), sm: rem(12), md: rem(16), lg: rem(24), xl: rem(32) },
  radius: { xs: rem(4), sm: rem(6), md: rem(8), lg: rem(12), xl: rem(12) },
  defaultRadius: "sm",
  shadows: {
    xs: "0 1px 2px rgba(21,27,34,.12)",
    sm: "0 1px 2px rgba(21,27,34,.12)",
    md: "0 4px 12px rgba(21,27,34,.10), 0 1px 3px rgba(21,27,34,.08)",
    lg: "0 12px 32px rgba(21,27,34,.16)",
    xl: "0 12px 32px rgba(21,27,34,.16)",
  },
  cursorType: "pointer",
  respectReducedMotion: true,
  components: {
    Button: { defaultProps: { size: "sm" } },
    ActionIcon: { defaultProps: { variant: "subtle", color: "gray" } },
    TextInput: { defaultProps: { size: "sm" } },
    Textarea: { defaultProps: { size: "sm" } },
    Select: { defaultProps: { size: "sm" } },
    NumberInput: { defaultProps: { size: "sm" } },
    PasswordInput: { defaultProps: { size: "sm" } },
    Table: { defaultProps: { verticalSpacing: 8, horizontalSpacing: "sm", highlightOnHover: true } },
    Paper: { defaultProps: { withBorder: true, radius: "md", shadow: "none" } },
    Card: { defaultProps: { withBorder: true, radius: "md", shadow: "none" } },
    Modal: { defaultProps: { radius: "lg", shadow: "lg", overlayProps: { backgroundOpacity: 0.35 }, transitionProps: { duration: 200 } } },
    Drawer: { defaultProps: { shadow: "lg", transitionProps: { duration: 250 } } },
    Menu: { defaultProps: { shadow: "md", radius: "md", transitionProps: { duration: 150 } } },
    Popover: { defaultProps: { shadow: "md", radius: "md" } },
    Tooltip: { defaultProps: { radius: "xs", openDelay: 300 } },
    Badge: { defaultProps: { radius: "xs", variant: "light", size: "md" }, styles: { root: { textTransform: "none", fontWeight: 500, letterSpacing: 0 } } },
    SegmentedControl: { defaultProps: { radius: "sm" } },
  },
});

/** Run status: label and colour. StatusBadge adds the icon; this is the only status → colour map. */
export const RUN_STATUS: Record<string, { label: string; color: string }> = {
  succeeded: { label: "Succeeded", color: "green" },
  failed: { label: "Failed", color: "red" },
  paused: { label: "Waiting for task", color: "yellow" },
  queued: { label: "Queued", color: "gray" },
  running: { label: "Running", color: "blue" },
  suspended: { label: "Suspended", color: "yellow" },
  cancelled: { label: "Cancelled", color: "gray" },
};
