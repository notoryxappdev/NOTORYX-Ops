import { useEffect, useMemo, useRef, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { ago, api, clock, useApi, useLive } from "../api";
import { useMe } from "../auth";

const BASE = "/api/addons/meshtastic";
const MAX_BYTES = 200;

export type MtDm = {
  id: number;
  peer_num: number;
  peer_id: string;
  direction: "in" | "out";
  text: string;
  at: number;
  state: "sending" | "sent" | "relayed" | "delivered" | "unconfirmed" | "failed" | "received";
  error: string | null;
  packet_id: number | null;
  reply_to: number | null;
  hops: number | null;
  snr: number | null;
  rssi: number | null;
  trip_ms: number | null;
  ack_hops: number | null;
  read: boolean;
};
type Convo = { peer_num: number; peer_id: string; name: string | null; last_text: string; last_direction: string; last_state: string; last_at: number; unread: number; last_heard: number | null };
type MtNode = { num: number; id: string; long_name: string | null; short_name: string | null; last_heard: number | null };
type Listing = { conversations: Convo[]; unread: number; radio: { connected: boolean; dark: boolean } };

/** Adds or replaces one message in a thread, keeping time order. */
export function upsertDm(msgs: MtDm[], dm: MtDm): MtDm[] {
  return msgs.some((m) => m.id === dm.id) ? msgs.map((m) => (m.id === dm.id ? dm : m)) : [...msgs, dm];
}

/** Direct messages through the station's Meshtastic radio, with delivery receipts. */
export function MeshtasticDms() {
  const [params, setParams] = useSearchParams();
  const raw = params.get("node");
  const sel = raw && /^\d+$/.test(raw) ? Number(raw) : null;
  const { data, reload } = useApi<Listing>(`${BASE}/dms`, 30000);
  const [msgs, setMsgs] = useState<MtDm[]>([]);
  const [node, setNode] = useState<MtNode | null>(null);
  const [picking, setPicking] = useState(false);
  const [replyTo, setReplyTo] = useState<MtDm | null>(null);
  const end = useRef<HTMLDivElement>(null);
  const select = (num: number | null) => {
    const p = new URLSearchParams(params);
    if (num == null) p.delete("node");
    else p.set("node", String(num));
    setParams(p);
  };

  useEffect(() => {
    setMsgs([]);
    setReplyTo(null);
    if (sel == null) return;
    api<{ messages: MtDm[]; node: MtNode | null }>(`${BASE}/dms/${sel}`).then((r) => {
      setMsgs(r.messages);
      setNode(r.node);
      if (r.messages.some((m) => m.direction === "in" && !m.read)) api(`${BASE}/dms/${sel}/read`, { method: "POST" }).then(reload);
    });
  }, [sel]);

  useEffect(() => {
    end.current?.scrollIntoView({ block: "end" });
  }, [msgs.length, sel]);

  useLive((ev: any) => {
    if (ev.type !== "mt_dm") return;
    const dm = ev.dm as MtDm;
    if (dm.peer_num === sel) {
      setMsgs((m) => upsertDm(m, dm));
      if (dm.direction === "in" && !dm.read && document.visibilityState === "visible") api(`${BASE}/dms/${sel}/read`, { method: "POST" });
    }
    if (dm.direction === "in" || !data?.conversations.some((c) => c.peer_num === dm.peer_num)) reload();
  });

  const convos = data?.conversations || [];
  const current = convos.find((c) => c.peer_num === sel);
  const byPacket = useMemo(() => new Map(msgs.filter((m) => m.packet_id != null).map((m) => [m.packet_id, m])), [msgs]);
  const offline = !data?.radio.connected || data?.radio.dark;

  return (
    <>
      {data && !data.radio.connected && <div className="card warn small">The station's Meshtastic radio isn't connected. Messages can be read, not sent. Set it up on the <a href="/addons/meshtastic/">Meshtastic page</a>.</div>}
      {data?.radio.dark && <div className="card warn small">The station is dark, so nothing is sent until an admin presses Go live.</div>}
      <div className="grid2" style={{ gridTemplateColumns: "minmax(220px, 300px) minmax(0, 1fr)" }}>
        <div className="card" style={{ padding: 6, alignSelf: "start" }}>
          <button className="primary" style={{ width: "100%", marginBottom: 6 }} onClick={() => setPicking((p) => !p)} aria-expanded={picking}>
            {picking ? "Close" : "New message"}
          </button>
          {picking && <NodePicker onPick={(n) => (setPicking(false), select(n))} />}
          {convos.length === 0 && !picking && <div className="empty small">No Meshtastic conversations yet.</div>}
          {convos.map((c) => (
            <button
              key={c.peer_num}
              onClick={() => select(c.peer_num)}
              aria-pressed={c.peer_num === sel}
              style={{
                display: "block", width: "100%", textAlign: "left", border: 0, marginBottom: 2,
                background: c.peer_num === sel ? "var(--accent-bg)" : "transparent",
                color: c.peer_num === sel ? "var(--accent)" : undefined,
              }}
            >
              <div className="row" style={{ justifyContent: "space-between" }}>
                <strong style={{ overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{c.name || c.peer_id}</strong>
                {c.unread > 0 && <span className="pill warn" aria-label={`${c.unread} unread`}>{c.unread}</span>}
              </div>
              <div className="small faint" style={{ overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
                {c.last_direction === "out" ? "You: " : ""}{c.last_text}
              </div>
              <div className="small faint">{ago(c.last_at)}</div>
            </button>
          ))}
        </div>
        <div className="card">
          {sel == null ? (
            <div className="empty">Pick a conversation, or start one with New message.</div>
          ) : (
            <>
              <div className="row" style={{ justifyContent: "space-between" }}>
                <h2 style={{ margin: 0 }}>{node?.long_name || current?.name || `!${sel.toString(16).padStart(8, "0")}`}</h2>
                <span className="small faint mono">
                  !{sel.toString(16).padStart(8, "0")}{(node?.last_heard || current?.last_heard) ? ` · last heard ${ago(node?.last_heard || current?.last_heard)}` : ""}
                </span>
              </div>
              <div className="chat" aria-live="polite" style={{ marginTop: 8 }}>
                {msgs.length === 0 && <div className="empty">No messages yet. Say hello.</div>}
                {msgs.map((m) => (
                  <MtBubble key={m.id} m={m} quoted={m.reply_to != null ? byPacket.get(m.reply_to) : undefined} onReply={offline ? undefined : setReplyTo} />
                ))}
                <div ref={end} />
              </div>
              <MtDmCompose
                to={sel}
                disabled={offline}
                replyTo={replyTo}
                onCancelReply={() => setReplyTo(null)}
                onSent={(dm) => (setReplyTo(null), setMsgs((m) => upsertDm(m, dm)), reload())}
              />
            </>
          )}
        </div>
      </div>
    </>
  );
}

function MtBubble({ m, quoted, onReply }: { m: MtDm; quoted?: MtDm; onReply?: (m: MtDm) => void }) {
  const me = useMe();
  const out = m.direction === "out";
  const trouble = m.state === "failed" || m.state === "unconfirmed";
  return (
    <div className="msg" style={{ display: "flex", justifyContent: out ? "flex-end" : "flex-start" }}>
      <div style={{
        maxWidth: "75%", padding: "6px 10px", borderRadius: 10,
        background: out ? "var(--accent-bg)" : "var(--panel-2, rgba(127,127,127,0.12))",
        border: m.state === "failed" ? "1px solid var(--bad, #d55)" : "1px solid transparent",
      }}>
        {quoted && <div className="small faint" style={{ borderInlineStart: "2px solid currentColor", paddingInlineStart: 6, marginBottom: 4 }}>↩ {quoted.text}</div>}
        <div style={{ whiteSpace: "pre-wrap", overflowWrap: "anywhere" }}>{m.text}</div>
        <div className="small faint" style={{ marginTop: 2 }}>
          {clock(m.at)}
          {out ? <> · <MtStatus m={m} /></> : <>{m.hops != null ? ` · ${m.hops === 0 ? "direct" : `${m.hops} hops`}` : ""}{m.snr != null ? ` · SNR ${m.snr}` : ""}{m.rssi != null ? ` · RSSI ${m.rssi}` : ""}</>}
          {!out && onReply && me?.can_change && m.packet_id != null && (
            <> · <button type="button" className="small-btn" onClick={() => onReply(m)} aria-label={`Reply to "${m.text}"`}>Reply</button></>
          )}
        </div>
        {trouble && m.error && <div className={`small ${m.state === "failed" ? "err" : "faint"}`}>{m.error}</div>}
      </div>
    </div>
  );
}

/** What the radio proved about a message, in words. Each state comes from a packet, never a guess. */
export function MtStatus({ m }: { m: MtDm }) {
  switch (m.state) {
    case "sending": return <span>sending…</span>;
    case "sent": return <span title="The radio sent it. Waiting for a receipt.">✓ sent</span>;
    case "relayed": return <span title="A neighbouring node passed it on. Waiting for the recipient's receipt.">✓ passed on</span>;
    case "delivered":
      return (
        <span style={{ color: "var(--ok, #3a3)" }} title="The recipient's node sent a receipt back.">
          ✓✓ delivered{m.trip_ms != null ? ` in ${(m.trip_ms / 1000).toFixed(1)} s` : ""}{m.ack_hops ? ` · receipt over ${m.ack_hops} hop${m.ack_hops === 1 ? "" : "s"}` : ""}
        </span>
      );
    case "unconfirmed": return <span title="It was passed on, but no receipt came back.">? no receipt</span>;
    case "failed": return <span className="err">✗ not delivered</span>;
    default: return null;
  }
}

function MtDmCompose({ to, disabled, replyTo, onCancelReply, onSent }: {
  to: number; disabled?: boolean; replyTo: MtDm | null; onCancelReply: () => void; onSent: (dm: MtDm) => void;
}) {
  const me = useMe();
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  if (!me?.can_change) return <div className="small faint" style={{ marginTop: 8 }}>Sign in as an operator to send messages.</div>;
  const bytes = new TextEncoder().encode(text.trim()).length;
  const tooLong = bytes > MAX_BYTES;
  function send(e: React.FormEvent) {
    e.preventDefault();
    if (!text.trim() || tooLong || busy || disabled) return;
    setBusy(true);
    setErr(null);
    api<MtDm>(`${BASE}/dms/${to}`, { method: "POST", body: { text: text.trim(), reply_to: replyTo?.packet_id ?? null } })
      .then((dm) => (setText(""), onSent(dm)))
      .catch((x) => setErr(x.message))
      .finally(() => setBusy(false));
  }
  return (
    <form className="compose" onSubmit={send}>
      {replyTo && (
        <div className="row small" style={{ marginBottom: 4 }}>
          <span className="faint" style={{ overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>Replying to “{replyTo.text}”</span>
          <button type="button" className="small-btn" onClick={onCancelReply}>Cancel reply</button>
        </div>
      )}
      <div className="row" style={{ alignItems: "flex-end" }}>
        <label className="field" style={{ flex: 1, minWidth: 200 }}>
          <span className="flabel">Message</span>
          <input value={text} maxLength={400} placeholder={disabled ? "The Meshtastic radio isn't available" : "Message"} disabled={disabled} onChange={(e) => setText(e.target.value)} autoFocus />
        </label>
        <button type="submit" className="primary" disabled={busy || disabled || !text.trim() || tooLong}>{busy ? "Sending…" : "Send"}</button>
      </div>
      <div className="row small" style={{ marginTop: 6 }}>
        <span className="faint">Only this node can read it. The radio retries on its own and reports what happened.</span>
        <span className={tooLong ? "err" : "faint"} style={{ marginLeft: "auto" }}>{bytes}/{MAX_BYTES}</span>
      </div>
      {err && <div className="small err" style={{ marginTop: 4 }}>{err}</div>}
    </form>
  );
}

function NodePicker({ onPick }: { onPick: (num: number) => void }) {
  const { data, error } = useApi<MtNode[]>(`${BASE}/nodes`);
  const [q, setQ] = useState("");
  const list = useMemo(() => {
    const s = q.trim().toLowerCase();
    return (data || []).filter((n) => !s || [n.long_name, n.short_name, n.id].some((v) => (v || "").toLowerCase().includes(s)));
  }, [data, q]);
  return (
    <div style={{ marginBottom: 8 }}>
      <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search Meshtastic nodes" aria-label="Search Meshtastic nodes" style={{ width: "100%", marginBottom: 4 }} autoFocus />
      {error && <div className="small err">{error}</div>}
      {!data && !error && <div className="small faint">Asking the radio…</div>}
      {data && list.length === 0 && <div className="small faint">No match. Only nodes the Meshtastic radio has heard can be messaged.</div>}
      <div style={{ maxHeight: 280, overflowY: "auto" }}>
        {list.map((n) => (
          <button key={n.num} onClick={() => onPick(n.num)} style={{ display: "block", width: "100%", textAlign: "left", border: 0, background: "transparent" }}>
            {n.long_name || n.id} <span className="small faint mono">{n.id}</span>
          </button>
        ))}
      </div>
    </div>
  );
}
