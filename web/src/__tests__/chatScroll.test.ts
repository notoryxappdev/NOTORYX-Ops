import { describe, expect, it } from "vitest";
import { FOLLOW_GAP, shouldFollow } from "../chatScroll";

describe("shouldFollow", () => {
  it("jumps to the end when a channel first loads, wherever the list was", () => {
    expect(shouldFollow(true, 18000)).toBe(true);
  });
  it("follows new messages while the reader is near the end", () => {
    expect(shouldFollow(false, 0)).toBe(true);
    expect(shouldFollow(false, FOLLOW_GAP - 1)).toBe(true);
  });
  it("leaves the reader alone when they have scrolled back", () => {
    expect(shouldFollow(false, FOLLOW_GAP)).toBe(false);
    expect(shouldFollow(false, 5000)).toBe(false);
  });
});
