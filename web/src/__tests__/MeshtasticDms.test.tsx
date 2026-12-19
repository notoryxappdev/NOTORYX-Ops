// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { upsertDm, type MtDm } from "../components/MeshtasticDms";

type Call = { path: string; method: string; body?: any };
let calls: Call[] = [];
let sockets: FakeSocket[] = [];
const PEER = 0x11111111;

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

const dm = (over: Partial<MtDm>): MtDm => ({
  id: 1, peer_num: PEER, peer_id: "!11111111", direction: "in", text: "", at: 1000, state: "received", error: null,
  packet_id: null, reply_to: null, hops: null, snr: null, rssi: null, trip_ms: null, ack_hops: null, read: true, ...over,
});

const thread = [
  dm({ id: 1, text: "anyone at the hut?", packet_id: 77, hops: 1, snr: 6 }),
  dm({ id: 2, direction: "out", text: "on my way", state: "sent", packet_id: 1001, at: 1010 }),
];

function answer(path: string, method: string): unknown {
  const p = new URL(path, "http://station.test").pathname;
  if (p === "/api/auth/me") return { accounts_on: false, user: null, local: true, public_map: false, can_change: true, is_admin: true };
  if (p === "/api/addons") return [{ id: "meshtastic", name: "Meshtastic" }];
  if (p === "/api/addons/meshtastic/dms")
    return { conversations: [{ peer_num: PEER, peer_id: "!11111111", name: "Ridge relay", last_text: "on my way", last_direction: "out", last_state: "sent", last_at: 1010, unread: 0, last_heard: null }], unread: 0, radio: { connected: true, dark: false } };
  if (p === `/api/addons/meshtastic/dms/${PEER}` && method === "GET") return { messages: thread, node: { num: PEER, id: "!11111111", long_name: "Ridge relay", short_name: "RR", last_heard: null } };
  if (p === `/api/addons/meshtastic/dms/${PEER}` && method === "POST") return dm({ id: 3, direction: "out", text: "be there soon", state: "sent", reply_to: 77, packet_id: 1002, at: 1020 });
  throw new Error(`unexpected request ${method} ${path}`);
}

beforeEach(() => {
  calls = [];
  sockets = [];
  localStorage.clear();
  Element.prototype.scrollIntoView = vi.fn(); // jsdom has no layout
  vi.stubGlobal("WebSocket", FakeSocket as unknown as typeof WebSocket);
  vi.stubGlobal("fetch", async (path: string, init?: RequestInit) => {
    const method = init?.method || "GET";
    calls.push({ path, method, body: init?.body ? JSON.parse(String(init.body)) : undefined });
    return new Response(JSON.stringify(answer(path, method)), { status: 200, headers: { "Content-Type": "application/json" } });
  });
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  vi.resetModules();
});

async function open(at: string) {
  const { default: Messages } = await import("../pages/Messages");
  render(
    <MemoryRouter initialEntries={[at]}>
      <Messages />
    </MemoryRouter>,
  );
}

describe("Messages page, Meshtastic", () => {
  it("shows a receipt as it arrives and replies to a message", async () => {
    await open(`/messages?mesh=meshtastic&node=${PEER}`);
    await screen.findByText("anyone at the hut?");
    expect(screen.getByText("✓ sent")).toBeTruthy();

    // The recipient's receipt arrives on the live feed.
    push({ type: "mt_dm", dm: { ...thread[1], state: "delivered", trip_ms: 4200, ack_hops: 2 } });
    expect(await screen.findByText(/✓✓ delivered in 4\.2 s · receipt over 2 hops/)).toBeTruthy();

    // Reply to the incoming message: the request carries its packet id.
    fireEvent.click(screen.getByRole("button", { name: 'Reply to "anyone at the hut?"' }));
    expect(screen.getByText("Replying to “anyone at the hut?”")).toBeTruthy();
    fireEvent.change(screen.getByPlaceholderText("Message"), { target: { value: "be there soon" } });
    fireEvent.click(screen.getByRole("button", { name: "Send" }));
    await waitFor(() => expect(calls.some((c) => c.method === "POST" && c.path.endsWith(`/dms/${PEER}`))).toBe(true));
    const sent = calls.find((c) => c.method === "POST" && c.path.endsWith(`/dms/${PEER}`))!;
    expect(sent.body).toEqual({ text: "be there soon", reply_to: 77 });
    // The reply shows the message it answers.
    expect(await screen.findByText("↩ anyone at the hut?")).toBeTruthy();
  });

  it("keeps MeshCore as the default tab", async () => {
    await open("/messages");
    expect((await screen.findByRole("tab", { name: "MeshCore" })).getAttribute("aria-selected")).toBe("true");
  });
});

describe("upsertDm", () => {
  it("replaces a message by id and appends a new one", () => {
    const a = dm({ id: 1, state: "sent" });
    expect(upsertDm([a], { ...a, state: "delivered" })).toEqual([{ ...a, state: "delivered" }]);
    expect(upsertDm([a], dm({ id: 2 })).map((m) => m.id)).toEqual([1, 2]);
  });
});
