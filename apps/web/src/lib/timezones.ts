// Browsers list canonical IANA zones only, so "UTC" and older aliases such as
// "Asia/Kolkata" can be missing. Add them, plus the saved value, so a select
// never shows blank for a timezone the server accepted.
const BASE = (Intl as unknown as { supportedValuesOf?: (k: string) => string[] }).supportedValuesOf?.("timeZone") ?? [];

export function timezoneOptions(current?: string | null): string[] {
  const all = new Set(["UTC", ...BASE]);
  if (current) all.add(current);
  return [...all].sort((a, b) => (a === "UTC" ? -1 : b === "UTC" ? 1 : a.localeCompare(b)));
}
