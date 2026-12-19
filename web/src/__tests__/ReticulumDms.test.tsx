// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

type Call = { path: string; method: string; body?: any };
let calls: Call[] = [];
let sockets: FakeSocket[] = [];
let status: any;
const ME = "aa".repeat(16);
const PEER = "0123456789abcdef0123456789abcdef";
const OTHER = "fedcba9876543210fedcba9876543210";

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

const dm = (over: any) => ({ id: 1, peer: PEER, direction: "in", text: "", at: 1000, state: "received", error: null, delivered_at: null, rssi: null, snr: null, read: true, ...over });

function answer(path: string, method: string, body: any): unknown {
  const p = new URL(path, "http://station.test").pathname;
  if (p === "/api/auth/me") return { accounts_on: false, user: null, local: true, public_map: false, can_change: true, is_admin: true };
  if (p === "/api/addons") return [{ id: "reticulum", name: "Reticulum" }];
  if (p === "/api/addons/reticulum/dms")
    return { conversations: [{ peer: PEER, name: "Hut", last_text: "anyone there?", last_direction: "in", last_at: 1000, unread: 0, last_heard: null }], unread: 0, status };
  if (p === "/api/addons/reticulum/peers") return [{ hash: PEER, name: "Hut", hops: 2, last_heard: 1000 }, { hash: ME, name: "Me", hops: 0 }];
  if (p === `/api/addons/reticulum/dms/${PEER}` && method === "GET") return { messages: [dm({ text: "anyone there?" })], peer: { hash: PEER, name: "Hut", hops: 2 } };
  if (p === `/api/addons/reticulum/dms/${OTHER}` && method === "GET") return { messages: [], peer: { hash: OTHER, name: null } };
  if (p === `/api/addons/reticulum/dms/${PEER}` && method === "POST") return dm({ id: 2, direction: "out", text: body.text, state: "sending", at: 1010 });
  if (p === "/api/addons/reticulum/settings" && method === "PUT") return { ...status, ...body, state: "starting" };
  throw new Error(`unexpected request ${method} ${path}`);
}

beforeEach(() => {
  calls = [];
  sockets = [];
  status = { state: "running", enabled: true, address: ME, name: "Base", local: true, tcp: [], own_config: false, error: null,
    interfaces: [{ name: "Local network", type: "AutoInterface", online: true }], announce_ready: false, dark: false };
  localStorage.clear();
  vi.stubGlobal("WebSocket", FakeSocket as unknown as typeof WebSocket);
  vi.stubGlobal("fetch", async (path: string, init?: RequestInit) => {
    const method = init?.method || "GET";
    const body = init?.body ? JSON.parse(String(init.body)) : undefined;
    calls.push({ path, method, body });
    return new Response(JSON.stringify(answer(path, method, body)), { status: 200, headers: { "Content-Type": "application/json" } });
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

describe("Messages page, Reticulum", () => {
  it("offers only the meshes whose add-ons are loaded", async () => {
    await open("/messages?mesh=reticulum");
    await screen.findByRole("tab", { name: "Reticulum" });
    expect(screen.queryByRole("tab", { name: "Meshtastic" })).toBeNull();
    expect(screen.getByRole("tab", { name: "Reticulum" }).getAttribute("aria-selected")).toBe("true");
  });

  it("shows the address and stamp note, sends, and follows the delivery proof", async () => {
    await open(`/messages?mesh=reticulum&peer=${PEER}`);
    await screen.findByRole("heading", { name: "Hut" });
    await waitFor(() => expect(screen.getAllByText("anyone there?").length).toBe(2)); // list and thread
    expect(screen.getByText(`<${ME}>`)).toBeTruthy();
    expect(screen.getByText(/one-time proof-of-work stamp/)).toBeTruthy();

    fireEvent.change(screen.getByPlaceholderText("Message"), { target: { value: "  on my way  " } });
    fireEvent.click(screen.getByRole("button", { name: "Send" }));
    await waitFor(() => expect(calls.some((c) => c.method === "POST" && c.path.endsWith(`/dms/${PEER}`))).toBe(true));
    expect(calls.find((c) => c.method === "POST" && c.path.endsWith(`/dms/${PEER}`))!.body).toEqual({ text: "on my way" });
    await screen.findByText("sending…");

    push({ type: "rn_dm", dm: dm({ id: 2, direction: "out", text: "on my way", state: "finding_path", at: 1010 }) });
    await screen.findByText("finding a path…");
    push({ type: "rn_dm", dm: dm({ id: 2, direction: "out", text: "on my way", state: "delivered", at: 1010, delivered_at: 1012.5 }) });
    expect(await screen.findByText("✓✓ delivered in 2.5 s")).toBeTruthy();

    push({ type: "rn_dm", dm: dm({ id: 3, direction: "out", text: "second", state: "failed", at: 1020, error: "No path to that address." }) });
    expect(await screen.findByText("No path to that address.")).toBeTruthy();
  });

  it("starts a conversation with a pasted address, never the station's own", async () => {
    await open("/messages?mesh=reticulum");
    await screen.findByText(/Reticulum is/); // MeshCore's page shows first, until the add-on list arrives
    fireEvent.click(screen.getByRole("button", { name: "New message" }));
    expect(await screen.findByRole("button", { name: /^Hut\s*0123456789ab… · 2 hops$/ })).toBeTruthy();
    expect(screen.queryByRole("button", { name: /^Me / })).toBeNull();
    fireEvent.change(screen.getByLabelText("Search peers or paste an address"), { target: { value: ` <${OTHER.toUpperCase()}> ` } });
    fireEvent.click(screen.getByRole("button", { name: `Message <${OTHER}>` }));
    expect(await screen.findByText("Unnamed peer")).toBeTruthy();
  });

  it("lets an admin turn it on and add a hub", async () => {
    status = { ...status, state: "off", enabled: false, address: null };
    await open("/messages?mesh=reticulum");
    expect(await screen.findByText(/Off until an admin turns it on/)).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Settings" }));
    fireEvent.click(screen.getByLabelText("Turn on Reticulum"));
    fireEvent.change(screen.getByLabelText(/Hubs to connect to/), { target: { value: "rns.example.net:4242\n" } });
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(calls.some((c) => c.method === "PUT")).toBe(true));
    expect(calls.find((c) => c.method === "PUT")!.body).toEqual({ enabled: true, name: "Base", local: true, tcp: ["rns.example.net:4242"] });
    expect(await screen.findByText("starting…")).toBeTruthy();
  });
});
