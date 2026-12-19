import { expect, it } from "vitest";
import { MAX_ANIMATIONS, pushBounded, shouldPublish } from "../animationBudget";
it("limits a burst of 100,000 animations to the newest items", () => {
  const items: number[] = [];
  for (let i = 0; i < 100000; i++) pushBounded(items, i);
  expect(items.length).toBe(MAX_ANIMATIONS);
  expect(items[0]).toBe(100000 - MAX_ANIMATIONS);
  expect(items[items.length - 1]).toBe(99999);
});
it("clears once after activity and repopulates recreated sources", () => {
  expect(shouldPublish(true, false, false)).toBe(true);
  expect(shouldPublish(false, true, false)).toBe(true);
  expect(shouldPublish(false, false, false)).toBe(false);
  expect(shouldPublish(false, false, true)).toBe(true);
});
