// @vitest-environment jsdom
import { describe, expect, it } from "vitest";
import type { Node } from "../api";
import { hopText, makeHopFinder, pathMeaning, recentPacketsHtml, routeLabel, senderHop, traceGeoJson, traceLine } from "../trace";

function node(key: string, name: string, type = "repeater", lat: number | null = null, lon: number | null = null, extra: Partial<Node> = {}): Node {
  return { public_key: key.padEnd(64, "0"), prefix: key.slice(0, 2), name, node_type: type, lat, lon, first_seen: 1, last_seen: 2, adverts: 1, best_snr: null, direct_observers: [], ...extra };
}

const NODES = [
  node("a1", "Relay A", "repeater", 40, -75),
  node("b2aa", "Relay B", "repeater", 41, -74),
  node("b2bb", "Relay B twin", "repeater", 42, -73),
  node("c3", "Relay C", "repeater", 43, -72),
  node("c3ff", "Handheld C", "companion", 10, 10),
  node("d4", "No place", "repeater"),
  node("e5", "Hidden", "repeater", 44, -71, { ignored: true }),
  node("f6", "Handheld F", "companion", 39, -76),
  node("f6ee", "Handheld F2", "companion", 38, -77),
];
const find = makeHopFinder(NODES);

describe("path hashes to nodes", () => {
  it("names a hop only when one node fits, and says so when several share the hash", () => {
    expect(hopText(find("A1")!)).toBe("A1 · Relay A");
    const shared = find("b2")!;
    expect(shared.state).toBe("shared");
    expect(shared.node).toBeNull();
    expect(shared.candidates.map((n) => n.name)).toEqual(["Relay B", "Relay B twin"]);
    expect(hopText(shared)).toBe("B2 · shared by 2 nodes");
    expect(hopText(find("99")!)).toBe("99 · not a known node");
    expect(find(null)).toBeNull();
  });

  it("uses longer hashes to tell apart nodes that share the first byte", () => {
    expect(find("b2bb")!.node!.name).toBe("Relay B twin");
    expect(find("b2cc")!.state).toBe("unknown");
  });

  it("prefers relays for hops, but not for senders", () => {
    expect(find("c3")!.node!.name).toBe("Relay C");
    expect(find("c3", false)!.state).toBe("shared");
    expect(find("f6")!.state).toBe("shared"); // no relay fits, so the two handhelds stay ambiguous
  });

  it("keeps an ignored node's name out", () => {
    const h = find("e5")!;
    expect(h.state).toBe("hidden");
    expect(hopText(h)).toBe("E5 · ignored node");
  });

  it("finds the sender by full key for an advert and by hash otherwise", () => {
    const byKey = new Map(NODES.map((n) => [n.public_key, n]));
    expect(senderHop({ node_key: NODES[0].public_key }, find, byKey)!.node!.name).toBe("Relay A");
    expect(senderHop({ node_key: "77".repeat(32) }, find, byKey)!.state).toBe("unknown");
    expect(senderHop({ src_hash: "a1" }, find, byKey)!.node!.name).toBe("Relay A");
    expect(senderHop({ src_hash: "f6" }, find, byKey)!.state).toBe("shared");
    expect(senderHop({}, find, byKey)).toBeNull();
  });
});

describe("what a hop list means", () => {
  it("differs for flood, direct and trace packets", () => {
    expect(pathMeaning("flood", "group_text")).toMatchObject({ title: "Path taken", taken: true });
    expect(pathMeaning("transport_flood", "advert").taken).toBe(true);
    expect(pathMeaning("direct", "text")).toMatchObject({ title: "Hops still ahead", taken: false });
    expect(pathMeaning("flood", "trace")).toMatchObject({ title: "Trace route", taken: false });
    expect(routeLabel("flood")).toBe("Flood");
    expect(routeLabel("transport_direct")).toBe("Direct (with transport codes)");
  });
});

describe("a path as a line on the map", () => {
  it("runs sender, hops in order, then the station, numbering hops by their place in the path", () => {
    const line = traceLine({ path: ["a1", "c3"], find, sender: NODES[7], heardAt: [-70, 45] });
    expect(line.stops.map((s) => s.tag)).toEqual(["S", "1", "2", "Rx"]);
    expect(line.stops.map((s) => s.at)).toEqual([[-76, 39], [-75, 40], [-72, 43], [-70, 45]]);
    expect(line.legs.every((l) => !l.gap)).toBe(true);
    expect([line.placed, line.total]).toEqual([2, 2]);
  });

  it("skips hops with no single known place and marks the leg that jumps them", () => {
    const line = traceLine({ path: ["a1", "b2", "d4", "e5", "99", "c3"], find });
    expect(line.stops.map((s) => s.tag)).toEqual(["1", "6"]);
    expect(line.legs).toEqual([{ from: [-75, 40], to: [-72, 43], gap: true }]);
    expect([line.placed, line.total]).toEqual([1 + 1, 6]);
    const fc = traceGeoJson(line);
    expect(fc.legs.features[0].properties).toEqual({ gap: 1 });
    expect(fc.stops.features.map((f) => f.properties!.tag)).toEqual(["1", "6"]);
  });

  it("draws nothing for an empty or unplaceable path", () => {
    expect(traceLine({ path: [], find }).stops).toEqual([]);
    expect(traceLine({ path: ["99"], find }).legs).toEqual([]);
    expect(traceGeoJson(null).legs.features).toEqual([]);
  });

  it("keeps one marker for a place the path comes back to, with every leg still drawn", () => {
    const line = traceLine({ path: ["a1", "c3", "a1"], find });
    expect(line.stops.map((s) => s.tag)).toEqual(["1·3", "2"]);
    expect(line.legs).toEqual([{ from: [-75, 40], to: [-72, 43], gap: false }, { from: [-72, 43], to: [-75, 40], gap: false }]);
  });

  it("shares one marker when two stops are in the same place", () => {
    const line = traceLine({ path: ["a1"], find, sender: NODES[0] });
    expect(line.stops).toHaveLength(1);
    expect(line.stops[0].tag).toBe("S·1");
  });
});

describe("node popup packet list", () => {
  const base = { public_key: "a1".padEnd(64, "0"), prefix: "a1", hours: 24 };
  it("makes one button per packet carrying its hash, and escapes what it shows", () => {
    const html = recentPacketsHtml(
      { ...base, shares_prefix_with: 2, packets: [
        { id: 7, hash: "abc123", received_at: 100, ptype: "group_text", hops: 2, path: ["c3", "a1"], summary: "Public · <b>Tester</b>", role: "through", copies: 2 },
        { id: 8, hash: "def456", received_at: 90, ptype: "advert", hops: 0, path: [], summary: "Relay A (repeater)", role: "from", copies: 1 },
      ] },
      (t) => `t${t}`,
    );
    const box = document.createElement("div");
    box.innerHTML = html;
    const rows = [...box.querySelectorAll<HTMLButtonElement>("button[data-hash]")];
    expect(rows.map((b) => [b.dataset.hash, b.dataset.id])).toEqual([["abc123", "7"], ["def456", "8"]]);
    expect(rows[0].textContent).toContain("via");
    expect(rows[0].textContent).toContain("<b>Tester</b>");
    expect(box.querySelector("b")).toBeNull();
    expect(rows[1].textContent).toContain("from");
    expect(box.textContent).toContain("Prefix A1 is shared with 2 other nodes");
  });

  it("says so when nothing was heard", () => {
    expect(recentPacketsHtml({ ...base, shares_prefix_with: 0, packets: [] }, String)).toContain("No packets heard from or through this node in the last 24 h");
  });
});
