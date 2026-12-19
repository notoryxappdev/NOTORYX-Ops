import { describe, expect, it } from "vitest";
import { moveGroup, workspaceOrder } from "../workspace";

describe("workspace order", () => {
  const groups = ["Live", "Network", "Fleet", "System"];
  it("restores valid unique groups and appends new groups", () => {
    expect(workspaceOrder(groups, ["Fleet", "unknown", "Fleet", "Live", 42])).toEqual(["Fleet", "Live", "Network", "System"]);
    expect(workspaceOrder(groups, null)).toEqual(groups);
  });
  it("moves safely without mutating the previous order", () => {
    expect(moveGroup(groups, "Fleet", -1)).toEqual(["Live", "Fleet", "Network", "System"]);
    expect(moveGroup(groups, "Live", -1)).toEqual(groups);
    expect(moveGroup(groups, "missing", 1)).toEqual(groups);
    expect(groups).toEqual(["Live", "Network", "Fleet", "System"]);
  });
});
