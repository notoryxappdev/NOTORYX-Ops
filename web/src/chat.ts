/** Shared, UI-free logic for the Channels page: merging live events into a message list, labels, unread marks. */

export type Msg = {
  id?: number | null;
  channel: string;
  sender: string | null;
  text: string;
  received_at: number;
  hops: number | null;
  /** Sent by this station. */
  own?: boolean;
  /** Sent by this station and not heard back from a repeater yet. */
  pending?: boolean;
  sent_id?: number | null;
  /** How many times the station heard this message (each repeater that passed it on is one). */
  copies?: number;
};

export type MtMsg = {
  id: number;
  received_at: number;
  channel: number;
  from_name: string | null;
  from_id: string;
  from_num?: number | null;
  text: string;
  hops: number | null;
  snr: number | null;
  sent: number;
};

const KEEP = 500;

/**
 * Fold one live station event into a MeshCore channel's message list (oldest first).
 * A message this station sends shows at once as waiting; when a repeater passes it back,
 * that same entry becomes the heard message instead of a second line appearing.
 */
export function mergeLive(msgs: Msg[], ev: any, channel: string | null): Msg[] {
  if (!channel || ev?.channel !== channel) return msgs;
  if (ev.type === "message_sent") {
    if (msgs.some((m) => m.sent_id != null && m.sent_id === ev.sent_id)) return msgs;
    return [...msgs, ev as Msg].slice(-KEEP);
  }
  if (ev.type === "message") {
    if (ev.sent_id != null) {
      const at = msgs.findIndex((m) => m.pending && m.sent_id === ev.sent_id);
      if (at >= 0) return msgs.map((m, i) => (i === at ? ({ ...ev, pending: false } as Msg) : m));
    }
    return [...msgs, ev as Msg].slice(-KEEP);
  }
  return msgs;
}

/** Who a MeshCore message is shown as coming from. */
export function whoLabel(m: Msg): string {
  return m.own ? "This station" : m.sender || "Unknown";
}

/** The small status text after the time on a MeshCore message. */
export function statusLabel(m: Msg): string {
  if (m.pending) return "sent, not heard back yet";
  const hops = m.hops == null ? "" : `${m.hops} ${m.hops === 1 ? "hop" : "hops"}`;
  if (!m.own) return hops;
  const copies = m.copies && m.copies > 1 ? `heard back ${m.copies} times` : "heard back";
  return hops ? `${copies} · ${hops}` : copies;
}

/** Add one Meshtastic message from a live event, unless the list already has it. */
export function appendMt(msgs: MtMsg[], row: MtMsg): MtMsg[] {
  if (msgs.some((m) => m.id === row.id)) return msgs;
  return [...msgs, row].slice(-KEEP);
}

// ---- unread marks ---------------------------------------------------------------------------

/** When each channel was last looked at, in seconds. Keys are "meshcore:<name>" or "meshtastic:<index>". */
export type Seen = Record<string, number>;

const SEEN_KEY = "notoryx-ops-chat-seen";

export function loadSeen(store: Pick<Storage, "getItem"> | null = safeStorage()): Seen | null {
  try {
    const raw = store?.getItem(SEEN_KEY);
    if (!raw) return null;
    const v = JSON.parse(raw);
    return v && typeof v === "object" && !Array.isArray(v) ? (v as Seen) : null;
  } catch {
    return null;
  }
}

export function saveSeen(seen: Seen, store: Pick<Storage, "setItem"> | null = safeStorage()): void {
  try {
    store?.setItem(SEEN_KEY, JSON.stringify(seen));
  } catch {
    /* private mode or a full disk: unread marks just do not persist */
  }
}

function safeStorage(): Storage | null {
  try {
    return typeof localStorage === "undefined" ? null : localStorage;
  } catch {
    return null;
  }
}

/**
 * Start the record if there is none yet: the very first time, every channel counts as read,
 * so a new install does not light up everything. An existing record is returned untouched;
 * a channel that turns up later is unread as soon as it has messages.
 */
export function seedSeen(seen: Seen | null, channels: { key: string; last: number | null | undefined }[]): Seen {
  if (seen) return seen;
  const out: Seen = {};
  for (const c of channels) out[c.key] = c.last ?? 0;
  return out;
}

/** Does this channel have messages newer than the last look? The open channel never does. */
export function isUnread(seen: Seen | null, key: string, last: number | null | undefined, open: boolean): boolean {
  if (open || !seen || last == null) return false;
  return last > (seen[key] ?? 0);
}

/** Record that a channel was looked at now (never moves backwards). */
export function markSeen(seen: Seen | null, key: string, at: number): Seen {
  const cur = seen?.[key] ?? 0;
  if (seen && cur >= at) return seen;
  return { ...(seen || {}), [key]: Math.max(cur, at) };
}
