import { useEffect, useMemo, useRef, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { ago, api, clock, useApi, useLive } from "../api";
import { useMe } from "../auth";

const BASE = "/api/addons/reticulum";
const MAX_CHARS = 2000;
const HASH = /^[0-9a-f]{32}$/;

export type RnDm = {
  id: number;
  peer: string;
  direction: "in" | "out";
  text: string;
  at: number;
  state: "sending" | "finding_path" | "sent" | "delivered" | "failed" | "received";
  error: string | null;
  delivered_at: number | null;
  rssi: number | null;
  snr: number | null;
  read: boolean;
};
type Peer = { hash: string; name: string | null; hops: number | null; last_heard?: number };
type Convo = { peer: string; name: string | null; last_text: string; last_direction: string; last_at: number; unread: number; last_heard: number | null };
export type RnStatusInfo = {
  state: "off" | "starting" | "running" | "stopped" | "dark";
  enabled: boolean;
  address: string | null;
  name: string | null;
  local: boolean;
  tcp: string[];
  own_config: boolean;
  error: string | null;
  interfaces: { name: string; type: string; online: boolean }[];
  announce_ready: boolean | null;
  dark: boolean;
};

/** Adds or replaces one message in a thread. */
export function upsertRn(msgs: RnDm[], dm: RnDm): RnDm[] {
  return msgs.some((m) => m.id === dm.id) ? msgs.map((m) => (m.id === dm.id ? dm : m)) : [...msgs, dm];
}

/** A Reticulum address as people read it: <hex>, broken in two for the eye. */
export const showHash = (h: string) => `<${h}>`;

/** LXMF direct messages over Reticulum, through the Reticulum add-on. */
export function ReticulumDms() {
  const [params, setParams] = useSearchParams();
  const raw = params.get("peer")?.toLowerCase() || null;
  const sel = raw && HASH.test(raw) ? raw : null;
  const { data, reload } = useApi<{ conversations: Convo[]; unread: number; status: RnStatusInfo }>(`${BASE}/dms`, 30000);
  const [status, setStatus] = useState<RnStatusInfo | null>(null);
  const [msgs, setMsgs] = useState<RnDm[]>([]);
  const [peer, setPeer] = useState<Peer | null>(null);
  const [picking, setPicking] = useState(false);
  const end = useRef<HTMLDivElement>(null);
  const select = (h: string | null) => {
    const p = new URLSearchParams(params);
    if (h == null) p.delete("peer");
    else p.set("peer", h);
    setParams(p);
  };

  useEffect(() => {
    if (data) setStatus(data.status);
  }, [data]);

  useEffect(() => {
    setMsgs([]);
    setPeer(null);
    if (sel == null) return;
    api<{ messages: RnDm[]; peer: Peer }>(`${BASE}/dms/${sel}`).then((r) => {
      setMsgs(r.messages);
      setPeer(r.peer);
      if (r.messages.some((m) => m.direction === "in" && !m.read)) api(`${BASE}/dms/${sel}/read`, { method: "POST" }).then(reload);
    });
  }, [sel]);

  useEffect(() => {
    end.current?.scrollIntoView?.({ block: "end" });
  }, [msgs.length, sel]);

  useLive((ev: any) => {
    if (ev.type === "rn_status") setStatus(ev.status);
    if (ev.type === "rn_peer" && ev.peer?.hash === sel) setPeer(ev.peer);
    if (ev.type !== "rn_dm") return;
    const dm = ev.dm as RnDm;
    if (dm.peer === sel) {
      setMsgs((m) => upsertRn(m, dm));
      if (dm.direction === "in" && !dm.read && document.visibilityState === "visible") api(`${BASE}/dms/${sel}/read`, { method: "POST" });
    }
    if (dm.direction === "in" || !data?.conversations.some((c) => c.peer === dm.peer)) reload();
  });

  const convos = data?.conversations || [];
  const current = convos.find((c) => c.peer === sel);
  const offline = status?.state !== "running";

  return (
    <>
      <ReticulumStatus status={status} onChange={setStatus} />
      <div className="grid2" style={{ gridTemplateColumns: "minmax(220px, 300px) minmax(0, 1fr)" }}>
        <div className="card" style={{ padding: 6, alignSelf: "start" }}>
          <button className="primary" style={{ width: "100%", marginBottom: 6 }} onClick={() => setPicking((p) => !p)} aria-expanded={picking}>
            {picking ? "Close" : "New message"}
          </button>
          {picking && <PeerPicker own={status?.address || null} onPick={(h) => (setPicking(false), select(h))} />}
          {convos.length === 0 && !picking && <div className="empty small">No Reticulum conversations yet.</div>}
          {convos.map((c) => (
            <button
              key={c.peer}
              onClick={() => select(c.peer)}
              aria-pressed={c.peer === sel}
              style={{
                display: "block", width: "100%", textAlign: "left", border: 0, marginBottom: 2,
                background: c.peer === sel ? "var(--accent-bg)" : "transparent",
                color: c.peer === sel ? "var(--accent)" : undefined,
              }}
            >
              <div className="row" style={{ justifyContent: "space-between" }}>
                <strong style={{ overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{c.name || c.peer.slice(0, 12)}</strong>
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
                <h2 style={{ margin: 0 }}>{peer?.name || current?.name || "Unnamed peer"}</h2>
                <span className="small faint mono" style={{ overflowWrap: "anywhere" }}>
                  {showHash(sel)}
                  {peer?.hops != null ? ` · ${peer.hops} hop${peer.hops === 1 ? "" : "s"}` : ""}
                  {peer?.last_heard ? ` · heard ${ago(peer.last_heard)}` : ""}
                </span>
              </div>
              <div className="chat" aria-live="polite" style={{ marginTop: 8 }}>
                {msgs.length === 0 && <div className="empty">No messages yet. Say hello.</div>}
                {msgs.map((m) => <RnBubble key={m.id} m={m} />)}
                <div ref={end} />
              </div>
              <RnCompose to={sel} disabled={offline} onSent={(dm) => (setMsgs((m) => upsertRn(m, dm)), reload())} />
            </>
          )}
        </div>
      </div>
    </>
  );
}

function RnBubble({ m }: { m: RnDm }) {
  const out = m.direction === "out";
  return (
    <div className="msg" style={{ display: "flex", justifyContent: out ? "flex-end" : "flex-start" }}>
      <div style={{
        maxWidth: "75%", padding: "6px 10px", borderRadius: 10,
        background: out ? "var(--accent-bg)" : "var(--panel-2, rgba(127,127,127,0.12))",
        border: m.state === "failed" ? "1px solid var(--bad, #d55)" : "1px solid transparent",
      }}>
        <div style={{ whiteSpace: "pre-wrap", overflowWrap: "anywhere" }}>{m.text}</div>
        <div className="small faint" style={{ marginTop: 2 }}>
          {clock(m.at)}
          {out ? <> · <RnStatus m={m} /></> : <>{m.snr != null ? ` · SNR ${m.snr}` : ""}{m.rssi != null ? ` · RSSI ${m.rssi}` : ""}</>}
        </div>
        {m.state === "failed" && m.error && <div className="small err">{m.error}</div>}
      </div>
    </div>
  );
}

/** What Reticulum proved about a message. "Delivered" means the recipient's signed proof came back. */
export function RnStatus({ m }: { m: RnDm }) {
  switch (m.state) {
    case "sending": return <span>sending…</span>;
    case "finding_path": return <span title="Asking the network how to reach this address.">finding a path…</span>;
    case "sent": return <span title="On its way. Waiting for the recipient's delivery proof.">✓ sent</span>;
    case "delivered":
      return (
        <span style={{ color: "var(--ok, #3a3)" }} title="The recipient sent back a signed delivery proof.">
          ✓✓ delivered{m.delivered_at != null ? ` in ${Math.max(0, m.delivered_at - m.at).toFixed(1)} s` : ""}
        </span>
      );
    case "failed": return <span className="err">✗ not delivered</span>;
    default: return null;
  }
}

const STATE_WORDS: Record<RnStatusInfo["state"], string> = {
  off: "off",
  starting: "starting…",
  running: "running",
  stopped: "stopped",
  dark: "stopped while the station is dark",
};

/** Whether Reticulum is running, the station's address, and (for admins) how it connects. */
export function ReticulumStatus({ status, onChange }: { status: RnStatusInfo | null; onChange: (s: RnStatusInfo) => void }) {
  const me = useMe();
  const [editing, setEditing] = useState(false);
  const [msg, setMsg] = useState<string | null>(null);
  if (!status) return null;
  const online = status.interfaces.filter((i) => i.online).length;
  function announce() {
    setMsg(null);
    api(`${BASE}/announce`, { method: "POST" })
      .then(() => setMsg(status?.announce_ready === false
        ? "Announcing as soon as the one-time stamp is ready."
        : "Announced. Peers on the network will list this station."))
      .catch((x) => setMsg(x.message));
  }
  return (
    <div className="card small" style={{ marginBottom: 10 }}>
      <div className="row" style={{ justifyContent: "space-between", flexWrap: "wrap", gap: 8 }}>
        <span>
          Reticulum is <strong>{STATE_WORDS[status.state]}</strong>
          {status.state === "running" && <> · {online} of {status.interfaces.length} interface{status.interfaces.length === 1 ? "" : "s"} up</>}
        </span>
        <span className="row" style={{ gap: 6 }}>
          {status.state === "running" && me?.can_change && <button type="button" className="small-btn" onClick={announce}>Announce</button>}
          {me?.is_admin && <button type="button" className="small-btn" onClick={() => setEditing((e) => !e)} aria-expanded={editing}>{editing ? "Close settings" : "Settings"}</button>}
        </span>
      </div>
      {status.address && (
        <div style={{ marginTop: 4 }}>
          This station's address: <span className="mono" style={{ overflowWrap: "anywhere", userSelect: "all" }}>{showHash(status.address)}</span>
        </div>
      )}
      {status.state === "running" && status.announce_ready === false && (
        <div className="faint" style={{ marginTop: 4 }}>
          Making a one-time proof-of-work stamp for this station's address. Until it's ready (a few minutes on a
          slow computer), other peers can't find the station. It's kept, so this happens only once.
        </div>
      )}
      {!status.enabled && <div className="faint" style={{ marginTop: 4 }}>Off until an admin turns it on under Settings.</div>}
      {status.state === "dark" && <div className="faint" style={{ marginTop: 4 }}>Go live starts it again.</div>}
      {status.error && <div className="err" style={{ marginTop: 4 }}>{status.error}</div>}
      {msg && <div style={{ marginTop: 4 }}>{msg}</div>}
      {editing && <ReticulumSettings status={status} onSaved={(s) => (onChange(s), setEditing(false))} />}
    </div>
  );
}

function ReticulumSettings({ status, onSaved }: { status: RnStatusInfo; onSaved: (s: RnStatusInfo) => void }) {
  const [enabled, setEnabled] = useState(status.enabled);
  const [name, setName] = useState(status.name || "");
  const [local, setLocal] = useState(status.local);
  const [hubs, setHubs] = useState(status.tcp.join("\n"));
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  function save(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setErr(null);
    const tcp = hubs.split(/[\s,]+/).map((h) => h.trim()).filter(Boolean);
    api<RnStatusInfo>(`${BASE}/settings`, { method: "PUT", body: { enabled, name, local, tcp } })
      .then(onSaved)
      .catch((x) => setErr(x.message))
      .finally(() => setBusy(false));
  }
  return (
    <form onSubmit={save} style={{ marginTop: 8, display: "grid", gap: 8, maxWidth: 520 }}>
      <label className="row" style={{ gap: 6 }}>
        <input type="checkbox" checked={enabled} onChange={(e) => setEnabled(e.target.checked)} /> Turn on Reticulum
      </label>
      <label className="field">
        <span className="flabel">Name other peers see</span>
        <input value={name} maxLength={32} onChange={(e) => setName(e.target.value)} />
      </label>
      {status.own_config ? (
        <div className="faint">Uses the Reticulum config folder set in the station's config file, as it is.</div>
      ) : (
        <>
          <label className="row" style={{ gap: 6 }}>
            <input type="checkbox" checked={local} onChange={(e) => setLocal(e.target.checked)} /> Find peers on the local network (Wi-Fi or Ethernet)
          </label>
          <label className="field">
            <span className="flabel">Hubs to connect to, one host:port per line (optional)</span>
            <textarea rows={2} value={hubs} placeholder="rns.example.net:4242" onChange={(e) => setHubs(e.target.value)} />
          </label>
        </>
      )}
      <div className="faint">
        Once on, the station announces its address, public key and name, and sends the messages you write. The
        Station page lists this under "What leaves this station". Go dark stops all of it.
      </div>
      <div className="row" style={{ gap: 6 }}>
        <button type="submit" className="primary" disabled={busy}>{busy ? "Saving…" : "Save"}</button>
        {err && <span className="err">{err}</span>}
      </div>
    </form>
  );
}

function RnCompose({ to, disabled, onSent }: { to: string; disabled?: boolean; onSent: (dm: RnDm) => void }) {
  const me = useMe();
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  if (!me?.can_change) return <div className="small faint" style={{ marginTop: 8 }}>Sign in as an operator to send messages.</div>;
  const tooLong = text.trim().length > MAX_CHARS;
  function send(e: React.FormEvent) {
    e.preventDefault();
    if (!text.trim() || tooLong || busy || disabled) return;
    setBusy(true);
    setErr(null);
    api<RnDm>(`${BASE}/dms/${to}`, { method: "POST", body: { text: text.trim() } })
      .then((dm) => (setText(""), onSent(dm)))
      .catch((x) => setErr(x.message))
      .finally(() => setBusy(false));
  }
  return (
    <form className="compose" onSubmit={send}>
      <div className="row" style={{ alignItems: "flex-end" }}>
        <label className="field" style={{ flex: 1, minWidth: 200 }}>
          <span className="flabel">Message</span>
          <textarea rows={2} value={text} placeholder={disabled ? "Reticulum isn't running" : "Message"} disabled={disabled}
            onChange={(e) => setText(e.target.value)}
            onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey) send(e); }} />
        </label>
        <button type="submit" className="primary" disabled={busy || disabled || !text.trim() || tooLong}>{busy ? "Sending…" : "Send"}</button>
      </div>
      <div className="row small" style={{ marginTop: 6 }}>
        <span className="faint">End-to-end encrypted: only this address can read it.</span>
        <span className={tooLong ? "err" : "faint"} style={{ marginLeft: "auto" }}>{text.trim().length}/{MAX_CHARS}</span>
      </div>
      {err && <div className="small err" style={{ marginTop: 4 }}>{err}</div>}
    </form>
  );
}

function PeerPicker({ own, onPick }: { own: string | null; onPick: (h: string) => void }) {
  const { data, error } = useApi<Peer[]>(`${BASE}/peers`, 30000);
  const [q, setQ] = useState("");
  const typed = q.trim().toLowerCase().replace(/[<>\s]/g, "");
  const list = useMemo(() => {
    const s = q.trim().toLowerCase();
    return (data || []).filter((p) => p.hash !== own && (!s || [p.name, p.hash].some((v) => (v || "").toLowerCase().includes(s))));
  }, [data, q, own]);
  return (
    <div style={{ marginBottom: 8 }}>
      <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search peers or paste an address" aria-label="Search peers or paste an address" style={{ width: "100%", marginBottom: 4 }} autoFocus />
      {HASH.test(typed) && typed !== own && (
        <button type="button" className="small-btn" style={{ marginBottom: 4 }} onClick={() => onPick(typed)}>Message {showHash(typed)}</button>
      )}
      {error && <div className="small err">{error}</div>}
      {data && list.length === 0 && !HASH.test(typed) && <div className="small faint">No peers heard yet. Paste someone's LXMF address, or wait for them to announce.</div>}
      <div style={{ maxHeight: 280, overflowY: "auto" }}>
        {list.map((p) => (
          <button key={p.hash} onClick={() => onPick(p.hash)} style={{ display: "block", width: "100%", textAlign: "left", border: 0, background: "transparent" }}>
            {p.name || "Unnamed peer"} <span className="small faint mono">{p.hash.slice(0, 12)}…{p.hops != null ? ` · ${p.hops} hop${p.hops === 1 ? "" : "s"}` : ""}</span>
          </button>
        ))}
      </div>
    </div>
  );
}
