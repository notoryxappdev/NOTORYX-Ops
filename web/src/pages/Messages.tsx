import { useEffect, useMemo, useRef, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { ago, api, clock, useApi, useLive } from "../api";
import { useMe } from "../auth";
import { MeshTabs, useMeshTab } from "../components/Meshtastic";
import { MeshtasticDms } from "../components/MeshtasticDms";
import { ReticulumDms } from "../components/ReticulumDms";

type Dm = {
  id: number;
  contact_key: string;
  direction: "in" | "out";
  text: string;
  at: number;
  state: "sending" | "sent" | "delivered" | "failed" | "received";
  attempts: number;
  flood: boolean;
  trip_ms: number | null;
  snr: number | null;
  hops: number | null;
  relays: string[];
  observers: string[];
  read: boolean;
  error: string | null;
};
type Convo = { contact_key: string; name: string | null; node_type: string | null; last_text: string; last_direction: string; last_state: string; last_at: number; unread: number; last_seen: number | null };
type Contact = { public_key: string; name: string | null; node_type: string | null };

const MAX_BYTES = 150;

export default function Messages() {
  const [mesh, setMesh, meshes] = useMeshTab(["meshcore", "meshtastic", "reticulum"]);
  return (
    <>
      <div className="top">
        <h1>Messages</h1>
        <MeshTabs mesh={mesh} onChange={setMesh} meshes={meshes} />
        <span className="muted small">
          {mesh === "meshtastic"
            ? "Direct messages through the station's Meshtastic radio, with delivery receipts from the recipient."
            : mesh === "reticulum"
              ? "End-to-end encrypted LXMF messages over Reticulum, with the recipient's delivery proof."
              : "Direct messages through the station radio, with delivery receipts and who passed each one on."}
        </span>
      </div>
      {mesh === "meshtastic" ? <MeshtasticDms /> : mesh === "reticulum" ? <ReticulumDms /> : <MeshCoreMessages />}
    </>
  );
}

function MeshCoreMessages() {
  const [params, setParams] = useSearchParams();
  const sel = params.get("to")?.toLowerCase() || null;
  const { data, reload } = useApi<{ conversations: Convo[]; unread: number; radio: { connected: boolean; shared: boolean } }>("/api/dms", 30000);
  const [msgs, setMsgs] = useState<Dm[]>([]);
  const [node, setNode] = useState<any>(null);
  const [picking, setPicking] = useState(false);
  const end = useRef<HTMLDivElement>(null);
  const select = (key: string | null) => setParams(key ? { to: key } : {});  // also leaves the other meshes' tabs

  useEffect(() => {
    if (!sel) return;
    setMsgs([]);
    api<{ messages: Dm[]; node: any }>(`/api/dms/${sel}`).then((r) => {
      setMsgs(r.messages);
      setNode(r.node);
      if (r.messages.some((m) => m.direction === "in" && !m.read)) api(`/api/dms/${sel}/read`, { method: "POST" }).then(reload);
    });
  }, [sel]);

  useEffect(() => {
    end.current?.scrollIntoView({ block: "end" });
  }, [msgs.length, sel]);

  useLive((ev) => {
    if (ev.type === "dm") {
      const dm = ev.dm as Dm;
      if (dm.contact_key === sel) {
        setMsgs((m) => (m.some((x) => x.id === dm.id) ? m.map((x) => (x.id === dm.id ? dm : x)) : [...m, dm]));
        if (dm.direction === "in" && !dm.read && document.visibilityState === "visible") api(`/api/dms/${sel}/read`, { method: "POST" });
      }
      if (dm.direction === "in" || !data?.conversations.some((c) => c.contact_key === dm.contact_key)) reload();
    }
  });

  const convos = data?.conversations || [];
  const current = convos.find((c) => c.contact_key === sel);
  const title = node?.name || current?.name || (sel ? sel.slice(0, 12) : "");

  return (
    <>
      {data && !data.radio.connected && <div className="card warn small">The station radio isn't connected. Messages can be read, not sent.</div>}
      {data?.radio.shared && <div className="card warn small">An app is using the station radio through radio sharing. New messages show up in that app until it disconnects.</div>}
      <div className="grid2" style={{ gridTemplateColumns: "minmax(220px, 300px) minmax(0, 1fr)" }}>
        <div>
          <div className="card" style={{ padding: 6 }}>
            <button className="primary" style={{ width: "100%", marginBottom: 6 }} onClick={() => setPicking((p) => !p)} aria-expanded={picking}>
              {picking ? "Close" : "New message"}
            </button>
            {picking && <ContactPicker onPick={(k) => (setPicking(false), select(k))} />}
            {convos.length === 0 && !picking && <div className="empty small">No conversations yet.</div>}
            {convos.map((c) => (
              <button
                key={c.contact_key}
                onClick={() => select(c.contact_key)}
                aria-pressed={c.contact_key === sel}
                style={{
                  display: "block", width: "100%", textAlign: "left", border: 0, marginBottom: 2,
                  background: c.contact_key === sel ? "var(--accent-bg)" : "transparent",
                  color: c.contact_key === sel ? "var(--accent)" : undefined,
                }}
              >
                <div className="row" style={{ justifyContent: "space-between" }}>
                  <strong style={{ overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{c.name || c.contact_key.slice(0, 12)}</strong>
                  {c.unread > 0 && <span className="pill warn" aria-label={`${c.unread} unread`}>{c.unread}</span>}
                </div>
                <div className="small faint" style={{ overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
                  {c.last_direction === "out" ? "You: " : ""}{c.last_text}
                </div>
                <div className="small faint">{ago(c.last_at)}</div>
              </button>
            ))}
          </div>
        </div>
        <div className="card">
          {!sel ? (
            <div className="empty">Pick a conversation, or start one with New message.</div>
          ) : (
            <>
              <div className="row" style={{ justifyContent: "space-between" }}>
                <h2 style={{ margin: 0 }}>{title}</h2>
                <span className="small faint">
                  {node?.node_type || current?.node_type || "node"}{(node?.last_seen || current?.last_seen) ? ` · last heard ${ago(node?.last_seen || current?.last_seen)}` : ""}
                </span>
              </div>
              <div className="chat" aria-live="polite" style={{ marginTop: 8 }}>
                {msgs.length === 0 && <div className="empty">No messages yet. Say hello.</div>}
                {msgs.map((m) => <Bubble key={m.id} m={m} />)}
                <div ref={end} />
              </div>
              <Compose to={sel} disabled={!data?.radio.connected || data?.radio.shared} onSent={(dm) => (setMsgs((m) => (m.some((x) => x.id === dm.id) ? m : [...m, dm])), reload())} />
            </>
          )}
        </div>
      </div>
    </>
  );
}

function Bubble({ m }: { m: Dm }) {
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
          {out ? <> · <Status m={m} /></> : <>{m.hops != null ? ` · ${m.hops === 0 ? "direct" : `${m.hops} hops`}` : ""}{m.snr != null ? ` · SNR ${m.snr}` : ""}</>}
        </div>
        {out && (m.relays.length > 0 || m.observers.length > 0) && (
          <div className="small faint" title={`Relays: ${m.relays.join(", ") || "none"}\nObservers: ${m.observers.join(", ") || "none"}`}>
            {m.relays.length > 0 && <>relayed by {m.relays.length} repeater{m.relays.length === 1 ? "" : "s"} <span className="mono">({m.relays.join(" ")})</span></>}
            {m.relays.length > 0 && m.observers.length > 0 && " · "}
            {m.observers.length > 0 && <>heard by {m.observers.length} observer{m.observers.length === 1 ? "" : "s"}</>}
          </div>
        )}
        {m.state === "failed" && m.error && <div className="small err">{m.error}</div>}
      </div>
    </div>
  );
}

function Status({ m }: { m: Dm }) {
  const tries = m.attempts > 1 ? ` · try ${m.attempts}${m.flood ? " (flood)" : ""}` : m.flood ? " · flood" : "";
  switch (m.state) {
    case "sending": return <span>sending…</span>;
    case "sent": return <span title="Transmitted. Waiting for the delivery receipt.">✓ sent{tries}</span>;
    case "delivered": return <span style={{ color: "var(--ok, #3a3)" }} title="Delivery receipt received.">✓✓ delivered{m.trip_ms ? ` in ${(m.trip_ms / 1000).toFixed(1)} s` : ""}{tries}</span>;
    case "failed": return <span className="err">✗ not delivered{tries}</span>;
    default: return null;
  }
}

function Compose({ to, disabled, onSent }: { to: string; disabled?: boolean; onSent: (dm: Dm) => void }) {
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
    api<Dm>(`/api/dms/${to}`, { method: "POST", body: { text: text.trim() } })
      .then((dm) => (setText(""), onSent(dm)))
      .catch((x) => setErr(x.message))
      .finally(() => setBusy(false));
  }
  return (
    <form className="compose" onSubmit={send}>
      <div className="row" style={{ alignItems: "flex-end" }}>
        <label className="field" style={{ flex: 1, minWidth: 200 }}>
          <span className="flabel">Message</span>
          <input value={text} maxLength={300} placeholder={disabled ? "The station radio isn't available" : "Message"} disabled={disabled} onChange={(e) => setText(e.target.value)} autoFocus />
        </label>
        <button type="submit" className="primary" disabled={busy || disabled || !text.trim() || tooLong}>{busy ? "Sending…" : "Send"}</button>
      </div>
      <div className="row small" style={{ marginTop: 6 }}>
        <span className="faint">Only this node can read it. Up to 3 tries; the last one floods.</span>
        <span className={tooLong ? "err" : "faint"} style={{ marginLeft: "auto" }}>{bytes}/{MAX_BYTES}</span>
      </div>
      {err && <div className="small err" style={{ marginTop: 4 }}>{err}</div>}
    </form>
  );
}

function ContactPicker({ onPick }: { onPick: (key: string) => void }) {
  const { data, error } = useApi<Contact[]>("/api/dms-contacts");
  const [q, setQ] = useState("");
  const list = useMemo(() => (data || []).filter((c) => !q || (c.name || "").toLowerCase().includes(q.toLowerCase()) || c.public_key.startsWith(q.toLowerCase())), [data, q]);
  return (
    <div style={{ marginBottom: 8 }}>
      <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search the radio's contacts" aria-label="Search contacts" style={{ width: "100%", marginBottom: 4 }} autoFocus />
      {error && <div className="small err">{error}</div>}
      {!data && !error && <div className="small faint">Asking the radio…</div>}
      {data && list.length === 0 && <div className="small faint">No match. Only nodes in the station radio's contacts can be messaged.</div>}
      <div style={{ maxHeight: 280, overflowY: "auto" }}>
        {list.map((c) => (
          <button key={c.public_key} onClick={() => onPick(c.public_key)} style={{ display: "block", width: "100%", textAlign: "left", border: 0, background: "transparent" }}>
            {c.name || c.public_key.slice(0, 12)} <span className="small faint">{c.node_type || ""}</span>
          </button>
        ))}
      </div>
    </div>
  );
}
