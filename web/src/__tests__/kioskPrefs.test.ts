import { expect, it } from "vitest";
import { kioskWidgets } from "../kioskPrefs";
it("validates saved widgets while preserving intentional empty selection", () => {
  expect(kioskWidgets(null)).toEqual(["battery", "traffic", "nodes"]);
  expect(kioskWidgets(["nodes", "nodes", "unknown", "battery"])).toEqual(["battery", "nodes"]);
  expect(kioskWidgets([])).toEqual([]);
  expect(kioskWidgets({})).toEqual(["battery", "traffic", "nodes"]);
});
