// Browser-only navigation preference. Unknown or duplicate groups are discarded,
// and new groups are automatically appended after upgrades.
export function workspaceOrder(groups: readonly string[], raw: unknown): string[] {
  const saved = Array.isArray(raw) ? raw.filter((v): v is string => typeof v === "string" && groups.includes(v)) : [];
  return [...new Set([...saved, ...groups])];
}

export function moveGroup(order: readonly string[], group: string, direction: -1 | 1): string[] {
  const next = [...order];
  const from = next.indexOf(group);
  const to = from + direction;
  if (from < 0 || to < 0 || to >= next.length) return next;
  [next[from], next[to]] = [next[to], next[from]];
  return next;
}
