// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { Node, Packet } from "../api";

/** A stand-in station: canned packet answers, a record of every call, and a live socket the test can push on. */
let calls: string[] = [];
let sockets: FakeSocket[] = [];
let copied: string[] = [];
let stored: Record<string, any> = {};

class FakeSocket {
  onopen: (() => void) | null = null;
  onmessage: ((m: { data: string }) => void) | null = null;
  onclose: (() => void) | null = null;
  constructor(public url: string) {
    sockets.push(this);
  }
  close() {}
}

function push(ev: unknown) {
  act(() => sockets.forEach((s) => s.onmessage?.({ data: JSON.stringify(ev) })));
}

const HASH = "0123456789abcdef";

function copyRow(id: number, at: number, path: string[], extra: Partial<Packet> = {}): Packet {
  return { id, hash: HASH, received_at: at, observer: "Station radio", source: "radio", route: "flood", ptype: "group_text", hops: path.length, hash_size: 1, path, snr: 7.5, rssi: -92, raw: "00", channel_hash: "d1", src_hash: null, dest_hash: null, node_key: null, summary: "channel d1 · encrypted", ...extra };
}

function node(key: string, name: string, type = "repeater"): Node {
  return { public_key: key.padEnd(64, "0"), prefix: key.slice(0, 2), name, node_type: type, lat: 40, lon: -75, first_seen: 1, last_seen: 2, adverts: 1, best_snr: null, direct_observers: [] };
}
const NODES = [node("a1", "Relay A"), node("b2aa", "Relay B"), node("b2bb", "Relay B twin"), node("c3", "Relay C")];

beforeEach(() => {
  calls = [];
  sockets = [];
  copied = [];
  stored = {
    [HASH]: {
      decoded: { payload_type: "group_text", route: "flood", hops: 2, hash_size: 1, path: ["c3", "a1"], channel_hash: "d1", src_hash: null, dest_hash: null, advert: null, raw: "00" },
      message: null,
      channel_name: null,
      channel_verified: false,
      receptions: [copyRow(1, 1000, ["c3", "a1"]), copyRow(2, 1001.5, ["c3", "b2", "99"], { snr: -3, rssi: -110, observer: "Feed one", source: "mqtt" })],
    },
  };
  vi.stubGlobal("WebSocket", FakeSocket as unknown as typeof WebSocket);
  vi.stubGlobal("navigator", { ...navigator, clipboard: { writeText: async (t: string) => void copied.push(t) } });
  vi.stubGlobal("fetch", async (path: string) => {
    calls.push(path);
    const url = new URL(path, "http://station.test");
    const m = url.pathname.match(/^\/api\/packets\/([0-9a-f]+)$/);
    if (m && stored[m[1]]) return new Response(JSON.stringify(stored[m[1]]), { status: 200 });
    if (m) return new Response(JSON.stringify({ detail: "Packet not found." }), { status: 404 });
    if (url.pathname === "/api/packets") return new Response(JSON.stringify(url.searchParams.get("hash") === HASH ? stored[HASH].receptions : [copyRow(9, 500, [], { hash: "ffff000011112222", summary: "another packet" })]), { status: 200 });
    if (url.pathname === "/api/observers") return new Response("[]", { status: 200 });
    throw new Error(`unexpected request ${path}`);
  });
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  vi.resetModules();
});

async function open(props: { hash?: string; copyId?: number | null } = {}) {
  const { default: PacketDetail } = await import("../components/PacketDetail");
  const { makeHopFinder } = await import("../trace");
  const onPick = vi.fn();
  const onClose = vi.fn();
  render(
    <MemoryRouter>
      <PacketDetail hash={props.hash ?? HASH} copyId={props.copyId} find={makeHopFinder(NODES)} byKey={new Map(NODES.map((n) => [n.public_key, n]))} onPick={onPick} onClose={onClose} />
    </MemoryRouter>,
  );
  return { onPick, onClose };
}

describe("Live map packet detail", () => {
  it("shows the hash, route, hops, channel, every copy heard, and the path with nodes named", async () => {
    const { onPick } = await open();
    const panel = await screen.findByLabelText("Packet detail");
    expect((await within(panel).findByTestId("pk-hash")).textContent).toBe(HASH);
    expect(within(panel).getByText("channel d1 · encrypted")).toBeTruthy();
    expect(within(panel).getByText("Flood")).toBeTruthy();
    expect(within(panel).getByText("D1 · no key for this channel")).toBeTruthy();
    expect(within(panel).getByText("Heard 2 times over 1.5 s by 2 observers")).toBeTruthy();
    expect(within(panel).getByTestId("pk-path").textContent).toBe("c3 > a1");
    const hops = within(panel).getByRole("list", { name: "Path taken" });
    expect(within(hops).getAllByRole("listitem").map((li) => li.textContent)).toEqual(["1C3Relay C · repeater", "2A1Relay A · repeater"]);
    const rows = within(panel).getAllByRole("row").filter((r) => r.getAttribute("aria-selected") != null);
    expect(rows.map((r) => r.getAttribute("aria-selected"))).toEqual(["true", "false"]);
    expect(rows[1].textContent).toContain("-3");
    expect(rows[1].textContent).toContain("-110");
    await waitFor(() => expect(onPick).toHaveBeenLastCalledWith(expect.objectContaining({ id: 1 })));
    expect(within(panel).getByRole("link", { name: "Open in Packets" }).getAttribute("href")).toBe(`/packets?hash=${HASH}`);
  });

  it("copies the hash and the path", async () => {
    await open();
    fireEvent.click(await screen.findByRole("button", { name: "Copy packet hash" }));
    fireEvent.click(screen.getByRole("button", { name: "Copy path" }));
    await waitFor(() => expect(copied).toEqual([HASH, "c3 > a1"]));
    expect((await screen.findAllByText("Copied")).length).toBeGreaterThan(0);
  });

  it("switches to another copy's path, marking shared and unknown hops", async () => {
    const { onPick } = await open();
    const row = await screen.findByRole("row", { name: /Feed one/ });
    fireEvent.click(row);
    await waitFor(() => expect(onPick).toHaveBeenLastCalledWith(expect.objectContaining({ id: 2, path: ["c3", "b2", "99"] })));
    expect(screen.getByTestId("pk-path").textContent).toBe("c3 > b2 > 99");
    const items = within(screen.getByRole("list", { name: "Path taken" })).getAllByRole("listitem");
    expect(items[1].textContent).toContain("shared by 2");
    expect(items[1].textContent).toContain("Relay B, Relay B twin");
    expect(items[2].textContent).toContain("not a known node");
  });

  it("opens on the copy that was clicked", async () => {
    const { onPick } = await open({ copyId: 2 });
    await waitFor(() => expect(onPick).toHaveBeenLastCalledWith(expect.objectContaining({ id: 2 })));
  });

  it("adds a copy that arrives while it is open, and keeps the picked one", async () => {
    await open();
    await screen.findByText("Heard 2 times over 1.5 s by 2 observers");
    stored[HASH] = { ...stored[HASH], receptions: [...stored[HASH].receptions, copyRow(3, 1003, ["c3", "a1", "c3"])] };
    push({ type: "packet", hash: "somethingelse" });
    push({ type: "packet", hash: HASH, repeat: true });
    expect(await screen.findByText("Heard 3 times over 3.0 s by 2 observers")).toBeTruthy();
    expect(screen.getByTestId("pk-path").textContent).toBe("c3 > a1");
    expect(calls.filter((c) => c === `/api/packets/${HASH}`)).toHaveLength(2);
  });

  it("explains a direct packet's hop list and a verified channel name", async () => {
    stored[HASH] = {
      ...stored[HASH],
      message: { channel: "#testing", sender: "Tester", text: "radio check" },
      channel_name: "#testing",
      channel_verified: true,
      receptions: [copyRow(1, 1000, ["a1"], { route: "direct" })],
    };
    await open();
    expect(await screen.findByText("Hops still ahead")).toBeTruthy();
    expect(screen.getByText("D1 · #testing")).toBeTruthy();
    expect(screen.getByText(/radio check/)).toBeTruthy();
    expect(screen.getByText("Tester (name inside the message)")).toBeTruthy();
  });

  it("closes from the button and the Escape key, and says when a packet is gone", async () => {
    const { onClose } = await open({ hash: "00ff00ff00ff00ff" });
    expect(await screen.findByText("This packet is no longer stored.")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: /Close packet detail/ }));
    fireEvent.keyDown(window, { key: "Escape" });
    expect(onClose).toHaveBeenCalledTimes(2);
  });
});

describe("Packets page opened for one hash", () => {
  it("lists only that packet's copies, opens its detail, and can go back to everything", async () => {
    const { default: Packets } = await import("../pages/Packets");
    render(
      <MemoryRouter initialEntries={[`/packets?hash=${HASH}`]}>
        <Routes><Route path="/packets" element={<Packets />} /></Routes>
      </MemoryRouter>,
    );
    expect(await screen.findByText(/Showing only the copies of packet/)).toBeTruthy();
    await waitFor(() => expect(calls.some((c) => c.startsWith("/api/packets?") && c.includes(`hash=${HASH}`))).toBe(true));
    expect(await screen.findByText(`Packet ${HASH}`)).toBeTruthy();
    push({ type: "packet", ...copyRow(50, 2000, [], { hash: "ffff000011112222", summary: "unrelated live packet" }) });
    expect(screen.queryByText("unrelated live packet")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Show all packets" }));
    expect(await screen.findByText("another packet")).toBeTruthy();
    expect(screen.queryByText(/Showing only the copies of packet/)).toBeNull();
  });
});
