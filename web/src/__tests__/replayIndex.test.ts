import { describe, expect, it } from "vitest";
import { lowerBound, upperBound, replayBatch } from "../replayIndex";

describe("replay index", () => {
  const rows = [1, 2, 2, 4, 9].map((t) => ({ t }));
  it("handles duplicate timestamps and strictly exclusive start", () => {
    expect(lowerBound(rows, 2)).toBe(1);
    expect(upperBound(rows, 2)).toBe(3);
    expect(replayBatch(rows, 1, 2)).toEqual([{ t: 2 }, { t: 2 }]);
    expect(replayBatch(rows, 2, 4)).toEqual([{ t: 4 }]);
  });
  it("matches linear filtering on large histories", () => {
    const many = Array.from({ length: 10000 }, (_, i) => ({ t: Math.floor(i / 4) }));
    for (const [from, to] of [[-1, 0], [2, 15], [1234, 1300], [2499, 2500], [7, 7]]) {
      expect(replayBatch(many, from, to)).toEqual(many.filter((r) => r.t > from && r.t <= to));
    }
    expect(upperBound([], 2)).toBe(0);
    expect(lowerBound(rows, 99)).toBe(rows.length);
  });
});
