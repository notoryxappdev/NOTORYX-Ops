import { describe, expect, it } from "vitest";
import { Source, emptyFeedText, needsAttention, observerPill, sourceDetail, sourcePill } from "../sourceStatus";

const ago = (t: number | null | undefined) => (t ? `${t}s-ago` : "never");
const base: Source = {
  id: "mqtt:B", kind: "mqtt", name: "B", state: "connected", status: "live", error: null,
  up_since: 1, down_since: null, last_packet: 100, last_healthy: 200,
};

describe("source status words", () => {
  it("never shows a quiet source as broken", () => {
    expect(sourcePill("quiet").cls).not.toBe("bad");
    expect(sourcePill("down").cls).toBe("bad");
    expect(observerPill("source_down").label).toBe("Source down");
    expect(observerPill("quiet").cls).not.toBe("bad");
  });

  it("says when a down source was last healthy and why", () => {
    const d = sourceDetail({ ...base, status: "down", error: "refused", last_healthy: 50 }, ago);
    expect(d).toContain("last healthy 50s-ago");
    expect(d).toContain("refused");
    expect(sourceDetail({ ...base, status: "down", last_healthy: null }, ago)).toContain("not reached since the station started");
    expect(sourceDetail({ ...base, status: "quiet" }, ago)).toContain("nothing heard since 100s-ago");
  });

  it("explains an empty feed with the station summary", () => {
    expect(emptyFeedText(null)).toBe("Waiting for packets…");
    const down = { state: "all_down", text: "No packet source can be reached (B).", down: 1, reachable: 0, last_packet: null } as const;
    expect(emptyFeedText(down)).toContain("can be reached");
    expect(needsAttention(down)).toBe(true);
    expect(needsAttention({ ...down, state: "ok" })).toBe(false);
  });
});
