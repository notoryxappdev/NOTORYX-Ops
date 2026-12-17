// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { alarmWord, coords, intervalLabel, span, statusPill } from "../emergency";

/** A stand-in station: canned answers, a record of every call, and a live socket the test can push on. */
let calls: { method: string; path: string; body: any }[] = [];
let sockets: FakeSocket[] = [];
let alarms: any[] = [];
let dark: any = { dark: false, since: null, by: null };
let me: any = {};
let board: any = { now: 1000, teams: [], others: [], choices: [0, 30, 60, 120] };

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

function alarm(extra: Record<string, unknown> = {}) {
  const now = Date.now() / 1000;
  return {
    id: 7, kind: "sos", sender: "Rowan Field", sender_key: null, channel: "Public", network: "meshcore",
    first_at: now - 180, last_at: now - 30, count: 2, lat: 44.26012, lon: -72.57501, position_at: now - 30,
    position_stale: 0, battery: 41, text: "", all_clear_at: null, acked_at: null, acked_by: null, ack_note: "", open: true, ...extra,
  };
}

const OPERATOR = { accounts_on: true, user: { id: 2, username: "casey", role: "operator" }, local: false, public_map: false, can_change: true, is_admin: false };
const VIEWER = { ...OPERATOR, user: { id: 3, username: "sam", role: "viewer" }, can_change: false };
const ADMIN = { ...OPERATOR, user: { id: 1, username: "robin", role: "admin" }, is_admin: true };

beforeEach(() => {
  calls = [];
  sockets = [];
  alarms = [];
  dark = { dark: false, since: null, by: null };
  me = OPERATOR;
  board = { now: 1000, teams: [], others: [], choices: [0, 30, 60, 120] };
  vi.stubGlobal("WebSocket", FakeSocket as unknown as typeof WebSocket);
  vi.stubGlobal("confirm", () => true);
  vi.stubGlobal("fetch", async (path: string, init?: { method?: string; body?: string }) => {
    const method = init?.method || "GET";
    const url = new URL(path, "http://station.test");
    calls.push({ method, path: url.pathname + url.search, body: init?.body ? JSON.parse(init.body) : undefined });
    const ok = (v: unknown) => new Response(JSON.stringify(v), { status: 200 });
    if (url.pathname === "/api/auth/me") return ok(me);
    if (url.pathname === "/api/dark" && method === "GET") return ok(dark);
    if (url.pathname === "/api/dark" && method === "POST") {
      dark = { dark: JSON.parse(init!.body!).dark, since: Date.now() / 1000, by: me.user.username };
      return ok(dark);
    }
    if (url.pathname === "/api/sos" && url.searchParams.get("open")) return ok(alarms.filter((a) => a.open));
    if (url.pathname === "/api/sos") return ok(alarms);
    const ack = url.pathname.match(/^\/api\/sos\/(\d+)\/ack$/);
    if (ack && method === "POST") {
      const a = alarms.find((x) => x.id === Number(ack[1]));
      Object.assign(a, { open: false, acked_by: me.user.username, acked_at: Date.now() / 1000, ack_note: JSON.parse(init!.body!).note });
      return ok(a);
    }
    if (url.pathname === "/api/field/status") return ok(board);
    if (/^\/api\/field\/teams\/\d+\/checkin$/.test(url.pathname)) return ok({ minutes: JSON.parse(init!.body!).minutes });
    throw new Error(`unexpected request ${method} ${path}`);
  });
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  vi.resetModules();
});

describe("emergency helpers", () => {
  it("colours each status and names each alarm", () => {
    expect(["sos", "help", "delayed", "returning", "ok", "camp", "other", null].map(statusPill))
      .toEqual(["bad", "bad", "warn", "blue", "ok", "ok", "plain", "plain"]);
    expect(alarmWord({ kind: "sos" })).toBe("SOS");
    expect(alarmWord({ kind: "help" })).toBe("NEED HELP");
  });
  it("says times and positions plainly", () => {
    expect([20, 45 * 60, 3600, 90 * 60].map(span)).toEqual(["1 min", "45 min", "1 h", "1 h 30 min"]);
    expect([0, 30, 120, 1440].map(intervalLabel)).toEqual(["Off", "Every 30 min", "Every 2 h", "Every 24 h"]);
    expect(coords(44.260123, -72.575)).toBe("44.26012, -72.57500");
    expect(coords(null, -72.5)).toBeNull();
  });
});

describe("SOS alarm", () => {
  async function show() {
    const { default: SosAlarm } = await import("../components/SosAlarm");
    render(<SosAlarm />);
  }

  it("shows nothing while there is no alarm", async () => {
    await show();
    await waitFor(() => expect(calls.some((c) => c.path === "/api/sos?open=true")).toBe(true));
    expect(screen.queryByRole("alertdialog")).toBeNull();
  });

  it("covers the page with the sender, position and time, and records the acknowledgement", async () => {
    alarms = [alarm()];
    await show();
    const box = await screen.findByRole("alertdialog");
    expect(within(box).getByRole("heading", { name: "SOS" })).toBeTruthy();
    expect(within(box).getByText("Rowan Field")).toBeTruthy();
    expect(within(box).getByText("44.26012, -72.57501")).toBeTruthy();
    expect(within(box).getByText("41%")).toBeTruthy();
    expect(box.textContent).toContain("Heard 2 times");
    expect(box.textContent).toContain("First heard");
    fireEvent.change(within(box).getByLabelText("Note for the alarm from Rowan Field (optional)"), { target: { value: "Team sent" } });
    fireEvent.click(within(box).getByRole("button", { name: "Acknowledge" }));
    await waitFor(() => expect(screen.queryByRole("alertdialog")).toBeNull());
    expect(calls.find((c) => c.method === "POST")).toEqual({ method: "POST", path: "/api/sos/7/ack", body: { note: "Team sent" } });
  });

  it("appears on an open page the moment the station hears one", async () => {
    await show();
    await waitFor(() => expect(calls.length).toBeGreaterThan(0));
    expect(screen.queryByRole("alertdialog")).toBeNull();
    alarms = [alarm({ lat: null, lon: null, battery: null, count: 1 })];
    push({ type: "sos", id: 7, event: "new" });
    const box = await screen.findByRole("alertdialog");
    expect(within(box).getByText("No position sent")).toBeTruthy();
  });

  it("lists several alarms in one screen, each acknowledged on its own", async () => {
    alarms = [alarm(), alarm({ id: 8, sender: "Sage Hollow", kind: "help" })];
    await show();
    const box = await screen.findByRole("alertdialog");
    expect(within(box).getByRole("heading", { name: "2 SOS ALARMS" })).toBeTruthy();
    expect(within(box).getAllByRole("button", { name: "Acknowledge" })).toHaveLength(2);
    fireEvent.click(within(within(box).getByLabelText("NEED HELP from Sage Hollow")).getByRole("button", { name: "Acknowledge" }));
    await waitFor(() => expect(within(screen.getByRole("alertdialog")).getAllByRole("button", { name: "Acknowledge" })).toHaveLength(1));
    expect(screen.getByRole("alertdialog").textContent).toContain("Rowan Field");
  });

  it("shows an all clear but still asks for the acknowledgement", async () => {
    alarms = [alarm({ all_clear_at: Date.now() / 1000 - 60 })];
    await show();
    const box = await screen.findByRole("alertdialog");
    expect(box.textContent).toContain("Rowan Field sent an all clear");
    expect(within(box).getByRole("button", { name: "Acknowledge" })).toBeTruthy();
  });

  it("gives a viewer no way to acknowledge, only to shrink it, and a repeat brings it back", async () => {
    me = VIEWER;
    alarms = [alarm()];
    await show();
    const box = await screen.findByRole("alertdialog");
    await waitFor(() => expect(within(box).queryByRole("button", { name: "Acknowledge" })).toBeNull());
    expect(box.textContent).toContain("Only an operator or an admin can acknowledge an alarm.");
    fireEvent.click(within(box).getByRole("button", { name: "Shrink to a bar" }));
    expect(screen.queryByRole("alertdialog")).toBeNull();
    expect(screen.getByRole("alert").textContent).toContain("SOS from Rowan Field");
    alarms = [alarm({ last_at: Date.now() / 1000, count: 3 })];
    push({ type: "sos", id: 7, event: "repeat" });
    expect(await screen.findByRole("alertdialog")).toBeTruthy();
  });

  it("says when a dark station kept the alarm off the alert channels", async () => {
    dark = { dark: true, since: 1, by: "robin" };
    alarms = [alarm()];
    await show();
    const box = await screen.findByRole("alertdialog");
    await waitFor(() => expect(box.textContent).toContain("The station is dark, so this alarm was not sent to Discord, ntfy or a webhook."));
  });
});

describe("dark banner", () => {
  async function show() {
    const { default: DarkBanner } = await import("../components/DarkBanner");
    render(<DarkBanner />);
  }

  it("is absent while the station is live", async () => {
    await show();
    await waitFor(() => expect(calls.some((c) => c.path === "/api/dark")).toBe(true));
    expect(screen.queryByText("Station is dark")).toBeNull();
  });

  it("stays up while dark, with no way to dismiss it, and lets an admin go live", async () => {
    me = ADMIN;
    dark = { dark: true, since: Date.now() / 1000 - 600, by: "robin" };
    await show();
    const banner = await screen.findByRole("status");
    expect(within(banner).getByText("Station is dark")).toBeTruthy();
    expect(banner.textContent).toContain("Not transmitting, and nothing leaves the station. Still receiving.");
    expect(banner.textContent).toContain("by robin.");
    expect(within(banner).getAllByRole("button").map((b) => b.textContent)).toEqual(["Go live"]);
    fireEvent.click(within(banner).getByRole("button", { name: "Go live" }));
    await waitFor(() => expect(screen.queryByText("Station is dark")).toBeNull());
    expect(calls.find((c) => c.method === "POST")).toEqual({ method: "POST", path: "/api/dark", body: { dark: false } });
  });

  it("gives an operator no Go live button", async () => {
    dark = { dark: true, since: null, by: null };
    await show();
    const banner = await screen.findByRole("status");
    await waitFor(() => expect(within(banner).getByText("An admin can go live")).toBeTruthy());
    expect(within(banner).queryByRole("button")).toBeNull();
  });

  it("appears on an open page when someone else goes dark", async () => {
    await show();
    await waitFor(() => expect(calls.length).toBeGreaterThan(0));
    dark = { dark: true, since: Date.now() / 1000, by: "robin" };
    push({ type: "dark", dark: true });
    expect(await screen.findByText("Station is dark")).toBeTruthy();
  });
});

describe("status board", () => {
  it("shows each member's check-in, flags who is overdue or needs help, and sets the interval", async () => {
    const entry = (name: string, extra: Record<string, unknown>) => ({
      name, public_key: name, status: null, label: null, note: "", at: null, lat: null, lon: null, position_stale: false,
      battery: null, channel: null, urgent: false, overdue: false, overdue_s: null, ...extra,
    });
    const now = Date.now() / 1000;
    board = {
      now, choices: [0, 30, 60, 120], others: [entry("Passing Walker", { status: "moving", label: "On my way", at: now - 300, note: "Leaving now" })],
      teams: [{ id: 4, name: "North Crew", checkin_minutes: 60, watch_since: now - 9000, urgent: 1, overdue: 1, members: [
        entry("Sage Hollow", { status: "sos", label: "SOS", at: now - 120, urgent: true, lat: 44.2, lon: -72.5 }),
        entry("Rowan Field", { status: "ok", label: "I'm OK", at: now - 6000, overdue: true, overdue_s: 2400, battery: 45 }),
        entry("Quinn Vale", { status: "camp", label: "At camp", at: now - 600 }),
        entry("Ash Marsh", {}),
      ] }],
    };
    alarms = [alarm({ open: false, acked_by: "casey", acked_at: now - 60, ack_note: "Team sent" })];
    const shown: number[][] = [];
    const { default: StatusBoard } = await import("../components/StatusBoard");
    render(<StatusBoard canAct demo={false} onShow={(lat, lon) => shown.push([lat, lon])} />);
    const rowFor = async (name: string) => (await screen.findByRole("rowheader", { name })).closest("tr") as HTMLElement;
    expect((await rowFor("Sage Hollow")).className).toBe("board-urgent");
    const late = await rowFor("Rowan Field");
    expect(late.className).toBe("board-late");
    expect(late.textContent).toContain("I'm OK");
    expect(late.textContent).toContain("Overdue by 40 min");
    expect(late.textContent).toContain("45%");
    expect((await rowFor("Quinn Vale")).textContent).toContain("At camp");
    expect((await rowFor("Ash Marsh")).textContent).toContain("No check-in yet");
    expect((await rowFor("Passing Walker")).textContent).toContain("Leaving now");
    expect(screen.getByText("1 need help")).toBeTruthy();
    expect(screen.getByText("1 overdue")).toBeTruthy();
    expect(await screen.findByText(/Acknowledged by casey at .*: Team sent/)).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Send a demo SOS" })).toBeNull();
    fireEvent.click(within(await rowFor("Sage Hollow")).getByRole("button", { name: "Show" }));
    expect(shown).toEqual([[44.2, -72.5]]);
    fireEvent.change(screen.getByLabelText("Check-in interval for North Crew"), { target: { value: "120" } });
    await waitFor(() => expect(calls.find((c) => c.method === "PUT")).toEqual({ method: "PUT", path: "/api/field/teams/4/checkin", body: { minutes: 120 } }));
    expect(await screen.findByText("Overdue warning set: every 2 h.")).toBeTruthy();
  });
});
