// Binary search over ascending packet timestamps. Duplicates at boundaries
// belong to exactly one (from, to] frame.
export function upperBound(rows: readonly { t: number }[], timestamp: number): number {
  let lo = 0;
  let hi = rows.length;
  while (lo < hi) {
    const mid = lo + Math.floor((hi - lo) / 2);
    if (rows[mid].t <= timestamp) lo = mid + 1;
    else hi = mid;
  }
  return lo;
}

export function lowerBound(rows: readonly { t: number }[], timestamp: number): number {
  let lo = 0;
  let hi = rows.length;
  while (lo < hi) {
    const mid = lo + Math.floor((hi - lo) / 2);
    if (rows[mid].t < timestamp) lo = mid + 1;
    else hi = mid;
  }
  return lo;
}

export function replayBatch<T extends { t: number }>(rows: readonly T[], from: number, to: number): T[] {
  return rows.slice(upperBound(rows, from), upperBound(rows, to));
}
