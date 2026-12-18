// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

/** A stand-in for the station: canned API answers, a record of every call, and a live socket the test can push on. */
type Call = { path: string; method: string; body?: any };
let calls: Call[] = [];
let sockets: FakeSocket[] = [];
let channelMsgs: Record<string, any[]> = {};
let mtMsgs: any[] = [];
let radioChannels: Record<string, number | null> = {};
let freeSlots = 6;
let unknown: { hash: string; packets_24h: number; name: string | null }[] = [];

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

function answer(path: string, method: string): unknown {
  const url = new URL(path, "http://station.test");
  const p = url.pathname;
  if (p === "/api/auth/me") return { accounts_on: false, user: null, local: true, public_map: false, can_change: true, is_admin: true };
  if (p === "/api/addons") return [{ id: "meshtastic", name: "Meshtastic" }];
  if (p === "/api/channels")
    return { channels: [{ name: "Public", hash: "11", messages: 2, last: 1000 }, { name: "#testing", hash: "22", messages: 1, last: 900 }], unknown };
  if (p === "/api/channels/guess" && method === "POST") {
    unknown = unknown.map((u) => (u.hash === "7a" ? { ...u, name: "#hikers" } : u));
    return { tried: 2, found: [{ hash: "7a", name: "#hikers", packets: 3 }] };
  }
  if (p === "/api/channels/add" && method === "POST") {
    unknown = unknown.filter((u) => u.hash !== "18");
    return { channel: "#weather", added: true };
  }
  if (p === "/api/channels/radio" && method === "POST") {
    radioChannels = { ...radioChannels, "#testing": 2 };
    return { channel: "#testing", radio_slot: 2 };
  }
  if (p === "/api/channels/radio") return { connected: true, free_slots: freeSlots, channels: radioChannels };
  if (p === "/api/messages") return channelMsgs[url.searchParams.get("channel") || ""] || [];
  if (p === "/api/channels/send" && method === "POST") return { sent: true, channel: "Public", at: 2000, sent_id: 5 };
  if (p === "/api/addons/meshtastic/status") return { radio: { state: "connected" } };
  if (p === "/api/addons/meshtastic/channels") return [{ index: 0, name: "Primary", primary: true, messages: 1, last: 950 }, { index: 1, name: "ops", messages: 0, last: null }];
  if (p === "/api/addons/meshtastic/messages") return mtMsgs;
  throw new Error(`unexpected request ${method} ${path}`);
}

beforeEach(() => {
  calls = [];
  sockets = [];
  // Newest first, as the station sends them.
  channelMsgs = {
    Public: [
      { id: null, sent_id: 4, channel: "Public", sender: "Station radio", text: "still waiting", received_at: 1000, hops: null, own: true, pending: true },
      { id: 2, channel: "Public", sender: "Station radio", text: "earlier check", received_at: 990, hops: 1, own: true, sent_id: 3, copies: 2 },
      { id: 1, channel: "Public", sender: "Node A", text: "good morning", received_at: 980, hops: 3, own: false },
    ],
    "#testing": [{ id: 9, channel: "#testing", sender: "Node B", text: "test one", received_at: 900, hops: 0, own: false }],
  };
  mtMsgs = [{ id: 1, received_at: 950, channel: 0, from_name: "Node C", from_id: "!00000003", text: "mt hello", hops: 1, snr: 4, sent: 0 }];
  radioChannels = { Public: 0, "#testing": null };
  freeSlots = 6;
  unknown = [];
  localStorage.clear();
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

async function open(at = "/channels") {
  const { default: Channels } = await import("../pages/Channels");
  render(
    <MemoryRouter initialEntries={[at]}>
      <Channels />
    </MemoryRouter>,
  );
}

describe("Channels page, MeshCore", () => {
  it("names hashtag channels the station found, adds one, and tests typed names", async () => {
    unknown = [
      { hash: "18", packets_24h: 49, name: "#weather" },
      { hash: "7a", packets_24h: 3, name: null },
      { hash: "c4", packets_24h: 1, name: null },
    ];
    await open();
    const card = (await screen.findByText("Other channels heard")).closest(".card") as HTMLElement;
    expect(within(card).getByText("#weather")).toBeTruthy();
    expect(within(card).getByText("2 with no name found")).toBeTruthy();

    fireEvent.change(await within(card).findByLabelText("Try hashtag names"), { target: { value: "hikers, #mytown" } });
    fireEvent.click(within(card).getByRole("button", { name: "Check" }));
    expect(await within(card).findByText("Found: #hikers.")).toBeTruthy();
    expect(calls.find((c) => c.path === "/api/channels/guess")).toMatchObject({ body: { names: ["hikers", "#mytown"] } });
    expect(await within(card).findByText("#hikers")).toBeTruthy();
    expect(within(card).getByText("1 with no name found")).toBeTruthy();

    fireEvent.click(within(card).getByRole("button", { name: "Add #weather" }));
    expect(await within(card).findByText(/#weather added/)).toBeTruthy();
    expect(calls.find((c) => c.path === "/api/channels/add")).toMatchObject({ method: "POST", body: { channel: "#weather" } });
    await waitFor(() => expect(within(card).queryByRole("button", { name: "Add #weather" })).toBeNull());
  });

  it("offers Add to radio for a channel the radio does not hold, then lets you send", async () => {
    await open();
    await screen.findByText("good morning");
    // Public is on the radio: no notice, Send works once there is text.
    expect(screen.queryByRole("button", { name: "Add to radio" })).toBeNull();

    fireEvent.click(screen.getByRole("button", { name: /#testing/ }));
    await screen.findByText("test one");
    const add = await screen.findByRole("button", { name: "Add to radio" });
    fireEvent.change(screen.getByPlaceholderText("Message"), { target: { value: "hello" } });
    expect((screen.getByRole("button", { name: "Send" }) as HTMLButtonElement).disabled).toBe(true);

    fireEvent.click(add);
    expect(await screen.findByText(/#testing is on the station radio now, in slot 3/)).toBeTruthy();
    expect(calls.find((c) => c.path === "/api/channels/radio" && c.method === "POST")).toMatchObject({ body: { channel: "#testing" } });
    await waitFor(() => expect(screen.queryByRole("button", { name: "Add to radio" })).toBeNull());
    expect((screen.getByRole("button", { name: "Send" }) as HTMLButtonElement).disabled).toBe(false);
  });

  it("says so when the radio has no free slot", async () => {
    freeSlots = 0;
    await open();
    await screen.findByText("good morning");
    fireEvent.click(screen.getByRole("button", { name: /#testing/ }));
    expect(await screen.findByText(/Every channel slot on the radio is in use/)).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Add to radio" })).toBeNull();
  });

  it("shows the send box and labels the station's own messages", async () => {
    await open();
    expect(await screen.findByText("good morning")).toBeTruthy();
    expect(screen.getByText("Send on Public")).toBeTruthy();
    expect(screen.getByRole("button", { name: "Send" })).toBeTruthy();

    const heard = screen.getByText("earlier check").closest(".msg") as HTMLElement;
    expect(within(heard).getByText("This station")).toBeTruthy();
    expect(within(heard).getByText(/heard back 2 times · 1 hop/)).toBeTruthy();
    const waiting = screen.getByText("still waiting").closest(".msg") as HTMLElement;
    expect(within(waiting).getByText(/sent, not heard back yet/)).toBeTruthy();
    const other = screen.getByText("good morning").closest(".msg") as HTMLElement;
    expect(within(other).getByText("Node A")).toBeTruthy();
    // Oldest first, newest last, next to the send box.
    expect(Array.from(document.querySelectorAll(".msg")).map((m) => m.lastElementChild?.textContent)).toEqual(["good morning", "earlier check", "still waiting"]);
  });

  it("sends, shows the message at once, and marks it when a repeater passes it back", async () => {
    await open();
    await screen.findByText("good morning");
    fireEvent.change(screen.getByPlaceholderText("Message"), { target: { value: "  radio check  " } });
    fireEvent.click(screen.getByRole("button", { name: "Send" }));
    await waitFor(() => expect(calls.some((c) => c.path === "/api/channels/send")).toBe(true));
    expect(calls.find((c) => c.path === "/api/channels/send")).toMatchObject({ method: "POST", body: { channel: "Public", text: "radio check" } });

    push({ type: "message_sent", sent_id: 5, channel: "Public", sender: "Station radio", text: "radio check", received_at: 2000, hops: null, own: true, pending: true });
    const line = (await screen.findByText("radio check")).closest(".msg") as HTMLElement;
    expect(within(line).getByText(/sent, not heard back yet/)).toBeTruthy();

    push({ type: "message", channel: "Public", sender: "Station radio", text: "radio check", received_at: 2004, hops: 1, own: true, sent_id: 5, copies: 1 });
    expect(screen.getAllByText("radio check")).toHaveLength(1);
    expect(within(screen.getByText("radio check").closest(".msg") as HTMLElement).getByText(/heard back · 1 hop/)).toBeTruthy();
    // Nothing made the page ask for the whole list again.
    expect(calls.filter((c) => c.path.startsWith("/api/messages"))).toHaveLength(1);
  });

  it("marks a channel with new messages until it is opened", async () => {
    await open();
    await screen.findByText("good morning");
    expect(screen.queryByLabelText("new messages")).toBeNull();

    push({ type: "message", channel: "#testing", sender: "Node B", text: "test two", received_at: Date.now() / 1000 + 60, hops: 0, own: false });
    const dot = await screen.findByLabelText("new messages");
    expect(dot.closest("button")?.textContent).toContain("#testing");
    // A message in the channel on screen does not mark it.
    push({ type: "message", channel: "Public", sender: "Node A", text: "on screen", received_at: Date.now() / 1000 + 61, hops: 0, own: false });
    expect(screen.getAllByLabelText("new messages")).toHaveLength(1);

    fireEvent.click(dot.closest("button") as HTMLElement);
    await screen.findByText("test one");
    await waitFor(() => expect(screen.queryByLabelText("new messages")).toBeNull());
  });
});

describe("Channels page, Meshtastic", () => {
  it("adds a live message without asking for the list again", async () => {
    await open("/channels?mesh=meshtastic");
    expect(await screen.findByText("mt hello")).toBeTruthy();
    const before = calls.filter((c) => c.path.startsWith("/api/addons/meshtastic/messages")).length;

    push({ type: "mt_message", channel: 0, message: { id: 2, received_at: 960, channel: 0, from_name: null, from_id: "station", text: "from here", hops: 0, snr: null, sent: 1 } });
    const line = (await screen.findByText("from here")).closest(".msg") as HTMLElement;
    expect(within(line).getByText("This station")).toBeTruthy();
    push({ type: "mt_message", channel: 0, message: { id: 2, received_at: 960, channel: 0, from_name: null, from_id: "station", text: "from here", hops: 0, snr: null, sent: 1 } });
    expect(screen.getAllByText("from here")).toHaveLength(1);
    expect(calls.filter((c) => c.path.startsWith("/api/addons/meshtastic/messages"))).toHaveLength(before);
  });

  it("falls back to fetching the list for an older add-on, and marks other channels", async () => {
    await open("/channels?mesh=meshtastic");
    await screen.findByText("mt hello");
    const before = calls.filter((c) => c.path.startsWith("/api/addons/meshtastic/messages")).length;
    push({ type: "mt_message", channel: 0 });
    await waitFor(() => expect(calls.filter((c) => c.path.startsWith("/api/addons/meshtastic/messages")).length).toBe(before + 1));

    push({ type: "mt_message", channel: 1, message: { id: 3, received_at: Date.now() / 1000 + 60, channel: 1, from_name: "Node C", from_id: "!00000003", text: "elsewhere", hops: 0, snr: null, sent: 0 } });
    const dot = await screen.findByLabelText("new messages");
    expect(dot.closest("button")?.textContent).toContain("ops");
    expect(screen.queryByText("elsewhere")).toBeNull();
  });
});
