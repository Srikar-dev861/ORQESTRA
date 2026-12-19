export function Json({ value }: { value: unknown }) {
  if (value === null || value === undefined) return <span className="mono" style={{ color: "var(--text-tertiary)" }}>—</span>;
  return <pre className="json">{JSON.stringify(value, null, 2)}</pre>;
}
