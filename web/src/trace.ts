import { Node, Packet, TYPE_LABEL, TYPE_PILL } from "./api";

/**
 * Following one packet: turning the short hashes in a path into nodes, and a path into a line on the map.
 *
 * A path hash is only the first byte or so of a node's key, so several nodes can share one. A hash is
 * tied to a node only when exactly one node fits; otherwise every node that fits is listed.
 */

export type HopState = "known" | "shared" | "unknown" | "hidden";

export type Hop = {
  hash: string;
  /** The one node this hash points at. Null unless state is "known" or "hidden". */
  node: Node | null;
  /** Every node whose key starts with the hash (the pool the pick was made from). */
  candidates: Node[];
  state: HopState;
};

export type HopFinder = (hash: string | null | undefined, relaysFirst?: boolean) => Hop | null;

const isRelay = (n: Node) => n.node_type === "repeater" || n.node_type === "room";

/**
 * Look up path hashes among the known nodes. With relaysFirst (the default, right for hops, since only
 * repeaters and room servers pass packets on) other node types are only considered when no relay fits.
 */
export function makeHopFinder(nodes: Node[]): HopFinder {
  const by = new Map<string, Node[]>();
  for (const n of nodes) {
    const p = n.public_key.slice(0, 2).toLowerCase();
    if (!by.has(p)) by.set(p, []);
    by.get(p)!.push(n);
  }
  return (hash, relaysFirst = true) => {
    if (!hash) return null;
    const h = hash.toLowerCase();
    const fits = (by.get(h.slice(0, 2)) || []).filter((n) => n.public_key.toLowerCase().startsWith(h));
    const relays = relaysFirst ? fits.filter(isRelay) : [];
    const pool = relays.length ? relays : fits;
    if (pool.length === 0) return { hash: h, node: null, candidates: [], state: "unknown" };
    if (pool.length > 1) return { hash: h, node: null, candidates: pool, state: "shared" };
    return { hash: h, node: pool[0], candidates: pool, state: pool[0].ignored ? "hidden" : "known" };
  };
}

export function nodeLabel(n: Node): string {
  return n.name || n.public_key.slice(0, 8);
}

/** One hop in words: "A1 · Hilltop", "A1 · shared by 3 nodes", "A1 · not a known node". */
export function hopText(h: Hop): string {
  const tag = h.hash.toUpperCase();
  if (h.state === "known") return `${tag} · ${nodeLabel(h.node!)}`;
  if (h.state === "hidden") return `${tag} · ignored node`;
  if (h.state === "shared") return `${tag} · shared by ${h.candidates.length} nodes`;
  return `${tag} · not a known node`;
}

/** What a packet's hop list means, which depends on how it is routed. */
export function pathMeaning(route: string, ptype: string): { title: string; note: string; taken: boolean } {
  if (ptype === "trace") return { title: "Trace route", note: "The route this trace was asked to follow.", taken: false };
  if (route.includes("direct"))
    return {
      title: "Hops still ahead",
      note: "A direct packet carries the hops it still has to pass. Each repeater removes itself, so hops already taken are not in the packet.",
      taken: false,
    };
  return { title: "Path taken", note: "Repeaters that passed this copy on, in order, ending with the one heard.", taken: true };
}

export function routeLabel(route: string): string {
  const kind = route.includes("direct") ? "Direct" : route.includes("flood") ? "Flood" : route;
  return route.startsWith("transport") ? `${kind} (with transport codes)` : kind;
}

export type TraceStop = { at: [number, number]; tag: string; name: string };
export type TraceLine = {
  /** Places along the path, in order: the sender (S), each hop by its number, the listening station (Rx). */
  stops: TraceStop[];
  /** One entry per leg between stops. gap marks a leg that skips hops with no known place. */
  legs: { from: [number, number]; to: [number, number]; gap: boolean }[];
  /** How many hops could be put on the map, out of how many the path has. */
  placed: number;
  total: number;
};

function place(n: Node | null | undefined): [number, number] | null {
  if (!n || n.ignored || n.lat == null || n.lon == null) return null;
  if (!Number.isFinite(n.lat) || !Number.isFinite(n.lon) || Math.abs(n.lat) > 90 || Math.abs(n.lon) > 180) return null;
  return [n.lon, n.lat];
}

/**
 * The places a path runs through. Hops that are shared, unknown, ignored or without a position are left
 * out, and the leg that jumps over them is marked as a gap so the map can draw it differently.
 */
export function traceLine(opts: {
  path: string[];
  find: HopFinder;
  sender?: Node | null;
  /** Where the copy was heard, when that is this station's own radio and its position is known. */
  heardAt?: [number, number] | null;
}): TraceLine {
  const stops: TraceStop[] = [];
  const legs: TraceLine["legs"] = [];
  let skipped = false;
  let placed = 0;
  let here: TraceStop | null = null;
  const add = (at: [number, number], tag: string, name: string) => {
    // A place the path comes back to keeps one marker carrying each of its numbers ("1·3").
    const seen = stops.find((x) => x.at[0] === at[0] && x.at[1] === at[1]);
    if (seen) seen.tag = `${seen.tag}·${tag}`;
    const stop = seen || { at, tag, name };
    if (!seen) stops.push(stop);
    if (here && here !== stop) legs.push({ from: here.at, to: stop.at, gap: skipped });
    here = stop;
    skipped = false;
  };
  const from = place(opts.sender);
  if (from) add(from, "S", nodeLabel(opts.sender!));
  opts.path.forEach((hash, i) => {
    const hop = opts.find(hash);
    const at = hop?.state === "known" ? place(hop.node) : null;
    if (!at) {
      skipped = true;
      return;
    }
    placed += 1;
    add(at, String(i + 1), nodeLabel(hop!.node!));
  });
  if (opts.heardAt) add(opts.heardAt, "Rx", "This station");
  return { stops, legs, placed, total: opts.path.length };
}

export function traceGeoJson(line: TraceLine | null): { legs: GeoJSON.FeatureCollection; stops: GeoJSON.FeatureCollection } {
  return {
    legs: {
      type: "FeatureCollection",
      features: (line?.legs || []).map((l) => ({
        type: "Feature",
        geometry: { type: "LineString", coordinates: [l.from, l.to] },
        properties: { gap: l.gap ? 1 : 0 },
      })),
    },
    stops: {
      type: "FeatureCollection",
      features: (line?.stops || []).map((s) => ({
        type: "Feature",
        geometry: { type: "Point", coordinates: s.at },
        properties: { tag: s.tag, name: s.name },
      })),
    },
  };
}

export function escapeHtml(s: string) {
  return s.replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]!);
}

export type NodePackets = {
  public_key: string;
  prefix: string;
  shares_prefix_with: number;
  hours: number;
  packets: (Pick<Packet, "id" | "hash" | "received_at" | "ptype" | "hops" | "path" | "summary"> & { role: "from" | "through"; copies: number })[];
};

/** The node popup's list of recent packets. Each row is a button carrying the packet hash in data-hash. */
export function recentPacketsHtml(data: NodePackets, time: (t: number) => string): string {
  if (!data.packets.length) return `<div class="faint small">No packets heard from or through this node in the last ${Math.round(data.hours)} h.</div>`;
  const rows = data.packets
    .map((p) => {
      const role = p.role === "from" ? "from" : "via";
      const label = `${TYPE_LABEL[p.ptype] || p.ptype} ${role} this node, ${p.summary || ""}. Show its path.`;
      return (
        `<button type="button" class="popup-pk" data-hash="${escapeHtml(p.hash)}" data-id="${Number(p.id)}" aria-label="${escapeHtml(label)}">` +
        `<span class="mono faint">${escapeHtml(time(p.received_at))}</span>` +
        `<span class="pill ${TYPE_PILL[p.ptype] || "plain"}">${escapeHtml(TYPE_LABEL[p.ptype] || p.ptype)}</span>` +
        `<span class="faint">${role}</span>` +
        `<span class="ell">${escapeHtml(p.summary || "")}</span></button>`
      );
    })
    .join("");
  const shared =
    data.shares_prefix_with > 0
      ? `<div class="faint small">Prefix ${escapeHtml(data.prefix.toUpperCase())} is shared with ${data.shares_prefix_with} other node${data.shares_prefix_with > 1 ? "s" : ""}, so some of these may be theirs.</div>`
      : "";
  return `<div class="small muted">Recent packets, from or via this node</div>${rows}${shared}`;
}

/** Who sent a packet: by full key for an advert, else by the one-byte sender hash (any node type can send). */
export function senderHop(p: { node_key?: string | null; src_hash?: string | null }, find: HopFinder, byKey: Map<string, Node>): Hop | null {
  if (p.node_key) {
    const n = byKey.get(p.node_key) || null;
    const hash = p.node_key.slice(0, 2).toLowerCase();
    return n ? { hash, node: n, candidates: [n], state: n.ignored ? "hidden" : "known" } : { hash, node: null, candidates: [], state: "unknown" };
  }
  return find(p.src_hash, false);
}
