import { describe, expect, it } from "vitest";
import { appendMt, isUnread, loadSeen, markSeen, mergeLive, saveSeen, seedSeen, statusLabel, whoLabel, type Msg, type MtMsg } from "../chat";

const heard = (over: Partial<Msg> = {}): Msg => ({ id: 1, channel: "Public", sender: "Node A", text: "hi", received_at: 100, hops: 2, ...over });

describe("mergeLive", () => {
  it("ignores events for another channel or of another kind", () => {
    const list = [heard()];
    expect(mergeLive(list, { type: "message", channel: "#other", text: "x" }, "Public")).toBe(list);
    expect(mergeLive(list, { type: "packet", channel: "Public" }, "Public")).toBe(list);
    expect(mergeLive(list, { type: "message", channel: "Public" }, null)).toBe(list);
  });

  it("shows a sent message at once, then turns that entry into the heard one", () => {
    const sent = { type: "message_sent", sent_id: 7, channel: "Public", sender: "Station", text: "radio check", received_at: 200, hops: null, own: true, pending: true };
    let list = mergeLive([heard()], sent, "Public");
    expect(list).toHaveLength(2);
    expect(list[1].pending).toBe(true);
    // The same event twice (two open tabs share nothing, but a resend must not double it).
    expect(mergeLive(list, sent, "Public")).toBe(list);
    list = mergeLive(list, { type: "message", channel: "Public", sender: "Station", text: "radio check", received_at: 203, hops: 1, own: true, sent_id: 7, copies: 1 }, "Public");
    expect(list).toHaveLength(2);
    expect(list[1]).toMatchObject({ pending: false, own: true, hops: 1, received_at: 203 });
  });

  it("adds a heard copy of an own message when the waiting entry is not in the list", () => {
    const list = mergeLive([heard()], { type: "message", channel: "Public", sender: "Station", text: "x", received_at: 300, hops: 1, own: true, sent_id: 9 }, "Public");
    expect(list).toHaveLength(2);
  });

  it("keeps at most 500 messages", () => {
    const many = Array.from({ length: 500 }, (_, i) => heard({ id: i, received_at: i }));
    const list = mergeLive(many, { type: "message", channel: "Public", sender: "Node B", text: "new", received_at: 999, hops: 0 }, "Public");
    expect(list).toHaveLength(500);
    expect(list[499].text).toBe("new");
    expect(list[0].id).toBe(1);
  });
});

describe("labels", () => {
  it("names the sender", () => {
    expect(whoLabel(heard())).toBe("Node A");
    expect(whoLabel(heard({ sender: null }))).toBe("Unknown");
    expect(whoLabel(heard({ own: true }))).toBe("This station");
  });
  it("describes where a message stands", () => {
    expect(statusLabel(heard())).toBe("2 hops");
    expect(statusLabel(heard({ hops: 1 }))).toBe("1 hop");
    expect(statusLabel(heard({ hops: 0 }))).toBe("0 hops");
    expect(statusLabel(heard({ own: true, pending: true, hops: null }))).toBe("sent, not heard back yet");
    expect(statusLabel(heard({ own: true, hops: 1, copies: 1 }))).toBe("heard back · 1 hop");
    expect(statusLabel(heard({ own: true, hops: 2, copies: 3 }))).toBe("heard back 3 times · 2 hops");
  });
});

describe("appendMt", () => {
  const row = (id: number): MtMsg => ({ id, received_at: id, channel: 0, from_name: null, from_id: "!00000001", text: "t", hops: null, snr: null, sent: 0 });
  it("adds a new message once", () => {
    const list = appendMt([row(1)], row(2));
    expect(list.map((m) => m.id)).toEqual([1, 2]);
    expect(appendMt(list, row(2))).toBe(list);
  });
});

describe("unread marks", () => {
  const chans = [{ key: "meshcore:Public", last: 500 }, { key: "meshcore:#quiet", last: null }];

  it("treats everything as read on the very first visit", () => {
    const seen = seedSeen(null, chans);
    expect(seen).toEqual({ "meshcore:Public": 500, "meshcore:#quiet": 0 });
    expect(isUnread(seen, "meshcore:Public", 500, false)).toBe(false);
    expect(seedSeen(seen, [{ key: "x", last: 1 }])).toBe(seen);
  });

  it("marks a channel with newer messages, but never the open one", () => {
    const seen = seedSeen(null, chans);
    expect(isUnread(seen, "meshcore:Public", 501, false)).toBe(true);
    expect(isUnread(seen, "meshcore:Public", 501, true)).toBe(false);
    expect(isUnread(seen, "meshcore:#quiet", null, false)).toBe(false);
    expect(isUnread(seen, "meshcore:#new", 10, false)).toBe(true);
    expect(isUnread(null, "meshcore:Public", 501, false)).toBe(false);
  });

  it("records a look and never moves it backwards", () => {
    const seen = markSeen({ a: 10 }, "a", 20);
    expect(seen).toEqual({ a: 20 });
    expect(markSeen(seen, "a", 5)).toBe(seen);
    expect(markSeen(null, "b", 3)).toEqual({ b: 3 });
  });

  it("survives storage that is missing, broken or full", () => {
    const mem = new Map<string, string>();
    const store = { getItem: (k: string) => mem.get(k) ?? null, setItem: (k: string, v: string) => void mem.set(k, v) };
    expect(loadSeen(store)).toBeNull();
    saveSeen({ a: 1 }, store);
    expect(loadSeen(store)).toEqual({ a: 1 });
    expect(loadSeen({ getItem: () => "not json" })).toBeNull();
    expect(loadSeen({ getItem: () => "[1]" })).toBeNull();
    expect(loadSeen(null)).toBeNull();
    expect(() => saveSeen({ a: 1 }, { setItem: () => { throw new Error("full"); } })).not.toThrow();
  });
});
