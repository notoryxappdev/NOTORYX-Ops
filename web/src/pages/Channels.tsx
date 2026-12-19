import { useEffect, useMemo, useState } from "react";
import { ago, api, clock, useApi, useLive } from "../api";
import { decodeMessage, encode, isSarneg, loadKeys, parseKeys, SARNEG_MARKER, saveKeys, wordFor, type SarnegKeys } from "../sarneg";
import { useMe } from "../auth";
import { MeshTabs, MeshtasticChannels, useMeshTab } from "../components/Meshtastic";
import { useStickToEnd } from "../chatScroll";
import { mergeLive, statusLabel, whoLabel, type Msg } from "../chat";
import { useUnread } from "../useUnread";

export default function Channels() {
  const { data, reload } = useApi<any>("/api/channels", 30000);
  const [sel, setSel] = useState<string | null>(null);
  const [msgs, setMsgs] = useState<Msg[]>([]);
  const channel = sel ?? data?.channels?.[0]?.name ?? null;
  const [keys, setKeys] = useState<SarnegKeys | null>(() => loadKeys());
  const [mesh, setMesh, meshes] = useMeshTab();
  const chat = useStickToEnd<HTMLDivElement>(`${mesh}:${channel}`, msgs);
  // Which channels the station radio itself holds. Ops can read a channel from its key alone, but the radio
  // can only send on one it has in a slot.
  const [radio, setRadio] = useState<RadioChannels | null>(null);
  const loadRadio = () => api<RadioChannels>("/api/channels/radio").then(setRadio).catch(() => setRadio(null));
  useEffect(() => {
    loadRadio();
  }, []);

  useEffect(() => {
    if (!channel) return;
    setMsgs([]);
    api<Msg[]>(`/api/messages?channel=${encodeURIComponent(channel)}&limit=300`).then((m) => setMsgs(m.reverse()));
  }, [channel]);

  const chans = useMemo(
    () => (data?.channels ? (data.channels as any[]).map((c) => ({ key: `meshcore:${c.name}`, last: c.last as number | null })) : null),
    [data],
  );
  const { unread, bump } = useUnread(chans, mesh === "meshcore" && channel ? `meshcore:${channel}` : null);

  useLive((ev: any) => {
    if (ev.type !== "message" && ev.type !== "message_sent") return;
    setMsgs((m) => mergeLive(m, ev, channel));
    if (ev.type === "message" && typeof ev.channel === "string") bump(`meshcore:${ev.channel}`, ev.received_at);
  });

  return (
    <>
      <div className="top">
        <h1>Channels</h1>
        <MeshTabs mesh={mesh} onChange={setMesh} meshes={meshes} />
        <span className="muted small">
          {mesh === "meshtastic" ? "Channels on the station's Meshtastic radio." : "Group messages for channels whose keys are in the station settings."}
        </span>
      </div>
      {mesh === "meshtastic" ? <MeshtasticChannels /> : (
      <div className="grid2" style={{ gridTemplateColumns: "minmax(200px, 260px) minmax(0, 1fr)" }}>
        <div>
          <div className="card" style={{ padding: 6 }}>
            {(data?.channels || []).map((c: any) => (
              <button
                key={c.name}
                onClick={() => setSel(c.name)}
                aria-pressed={c.name === channel}
                style={{
                  display: "block",
                  width: "100%",
                  textAlign: "left",
                  border: 0,
                  marginBottom: 2,
                  background: c.name === channel ? "var(--accent-bg)" : "transparent",
                  color: c.name === channel ? "var(--accent)" : undefined,
                }}
              >
                <div style={unread(`meshcore:${c.name}`) ? { fontWeight: 700 } : undefined}>
                  {c.name}
                  {unread(`meshcore:${c.name}`) && <span className="unread-dot" role="img" aria-label="new messages" />}
                </div>
                <div className="small faint">{c.messages} messages · {ago(c.last)}</div>
              </button>
            ))}
          </div>
          <SarnegCard keys={keys} onChange={(k) => (saveKeys(k), setKeys(k))} />
          {data?.unknown?.length > 0 && <OtherChannels unknown={data.unknown} onChange={reload} />}
        </div>
        <div className="card">
          <h2>{channel || "No channels"}</h2>
          <div className="chat" aria-live="polite" ref={chat} tabIndex={0} aria-label={`Messages on ${channel || "this channel"}`}>
            {msgs.length === 0 && <div className="empty">No messages on this channel yet.</div>}
            {msgs.map((m, i) => (
              <div className={m.own ? "msg own" : "msg"} key={m.id ?? (m.sent_id != null ? `s${m.sent_id}` : `${m.received_at}-${i}`)}>
                <div className="row">
                  <span className="who">{whoLabel(m)}</span>
                  <span className="faint small">{[clock(m.received_at), statusLabel(m)].filter(Boolean).join(" · ")}</span>
                </div>
                <div>{m.text}</div>
                {isSarneg(m.text) && <SarnegLine text={m.text} at={m.received_at} keys={keys} />}
              </div>
            ))}
          </div>
          {channel && <Compose channel={channel} keys={keys} missing={missingOnRadio(radio, channel)} freeSlots={radio?.free_slots ?? 0} onAdded={loadRadio} />}
        </div>
      </div>
      )}
    </>
  );
}

type Unknown = { hash: string; packets_24h: number; name?: string | null };

/**
 * Channels heard that the station has no key for. A hashtag channel's key comes from its name, so the
 * station tests a built-in list of names, and any the user types, against packets it has stored.
 */
function OtherChannels({ unknown, onChange }: { unknown: Unknown[]; onChange: () => void }) {
  const me = useMe();
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState<{ ok: boolean; text: string } | null>(null);
  const named = unknown.filter((u) => u.name);
  const rest = unknown.filter((u) => !u.name);

  function add(name: string) {
    setNote(null);
    api("/api/channels/add", { method: "POST", body: { channel: name } })
      .then(() => {
        setNote({ ok: true, text: `${name} added. New messages on it show from now on.` });
        onChange();
      })
      .catch((err) => setNote({ ok: false, text: err.message }));
  }

  function tryNames(e: React.FormEvent) {
    e.preventDefault();
    const names = text.split(/[\s,]+/).filter(Boolean);
    if (!names.length || busy) return;
    setBusy(true);
    setNote(null);
    api<{ found: { hash: string; name: string }[] }>("/api/channels/guess", { method: "POST", body: { names } })
      .then((r) => {
        setNote(r.found.length
          ? { ok: true, text: `Found: ${r.found.map((f) => f.name).join(", ")}.` }
          : { ok: true, text: "None of those names match a channel heard today." });
        if (r.found.length) {
          setText("");
          onChange();
        }
      })
      .catch((err) => setNote({ ok: false, text: err.message }))
      .finally(() => setBusy(false));
  }

  return (
    <div className="card">
      <h2>Other channels heard</h2>
      <div className="small muted" style={{ marginBottom: 6 }}>
        The station has no key for these, so it cannot read them. Names are never sent on air. A hashtag
        channel can be found by testing its name; a private channel cannot.
      </div>
      {named.map((u) => (
        <div key={u.hash} className="row small" style={{ alignItems: "center" }}>
          <span><b>{u.name}</b> <span className="faint mono">hash {u.hash}</span></span>
          <span className="faint">{u.packets_24h} packets today</span>
          {me?.is_admin && <button type="button" onClick={() => add(u.name!)} aria-label={`Add ${u.name}`}>Add</button>}
        </div>
      ))}
      {me?.can_change && (
        <form onSubmit={tryNames} style={{ margin: "8px 0" }}>
          <label className="small" htmlFor="try-names">Try hashtag names</label>
          <div className="row">
            <input id="try-names" style={{ flex: 1, minWidth: 120 }} value={text} placeholder="#hikers, #mytown" autoComplete="off" spellCheck={false} onChange={(e) => setText(e.target.value)} />
            <button type="submit" disabled={busy || !text.trim()}>{busy ? "Checking…" : "Check"}</button>
          </div>
        </form>
      )}
      {note && <div className={`small ${note.ok ? "" : "err"}`} role="status" style={{ marginBottom: 6 }}>{note.text}</div>}
      {rest.length > 0 && (
        <details>
          <summary className="small">{rest.length} with no name found</summary>
          {rest.map((u) => (
            <div key={u.hash} className="row small">
              <span className="mono">hash {u.hash}</span>
              <span className="faint">{u.packets_24h} packets today</span>
            </div>
          ))}
        </details>
      )}
    </div>
  );
}

const MAX_BYTES = 140;

type RadioChannels = { connected: boolean; free_slots: number; channels: Record<string, number | null> };

/** True only when the radio answered and does not hold this channel. An older station or no radio gives false. */
export function missingOnRadio(radio: RadioChannels | null, channel: string): boolean {
  return !!radio?.connected && channel in radio.channels && radio.channels[channel] == null;
}

/** Send a message on the selected channel through the station radio, optionally as SARNEG numbers. */
function Compose({ channel, keys, missing, freeSlots, onAdded }: {
  channel: string; keys: SarnegKeys | null; missing: boolean; freeSlots: number; onAdded: () => void;
}) {
  const me = useMe();
  const [text, setText] = useState("");
  const [asSarneg, setAsSarneg] = useState(false);
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState<{ ok: boolean; text: string } | null>(null);
  const [adding, setAdding] = useState(false);
  useEffect(() => setNote(null), [channel]);
  if (!me?.can_change) return null;

  function addToRadio() {
    setAdding(true);
    setNote(null);
    api<{ radio_slot: number }>("/api/channels/radio", { method: "POST", body: { channel } })
      .then((r) => {
        setNote({ ok: true, text: `${channel} is on the station radio now, in slot ${r.radio_slot + 1}. You can send.` });
        onAdded();
      })
      .catch((err) => setNote({ ok: false, text: err.message }))
      .finally(() => setAdding(false));
  }

  const word = keys ? wordFor(keys, Date.now()) : null;
  const out = asSarneg && word ? `${SARNEG_MARKER} ${encode(text.trim(), word)}` : text.trim();
  const bytes = new TextEncoder().encode(out).length;
  const tooLong = bytes > MAX_BYTES;

  function send(e: React.FormEvent) {
    e.preventDefault();
    if (!out || tooLong || busy) return;
    setBusy(true);
    setNote(null);
    api("/api/channels/send", { method: "POST", body: { channel, text: out } })
      .then(() => {
        setText("");
        setNote({ ok: true, text: "Sent. It is marked heard back when a repeater passes it on." });
      })
      .catch((err) => setNote({ ok: false, text: err.message }))
      .finally(() => setBusy(false));
  }

  return (
    <form className="compose" onSubmit={send}>
      {missing && (
        <div className="row small" role="status" style={{ marginBottom: 8, alignItems: "center" }}>
          <span style={{ flex: 1, minWidth: 200 }}>
            The station can read {channel}, but the station radio does not have it yet, so it cannot send here.{" "}
            {freeSlots > 0
              ? "Add it to the radio to send. Nothing goes on air."
              : "Every channel slot on the radio is in use. Free one in your MeshCore app first."}
          </span>
          {freeSlots > 0 && <button type="button" onClick={addToRadio} disabled={adding}>{adding ? "Adding…" : "Add to radio"}</button>}
        </div>
      )}
      <div className="row" style={{ alignItems: "flex-end" }}>
        <label className="field" style={{ flex: 1, minWidth: 200 }}>
          <span className="flabel">Send on {channel}</span>
          <input value={text} maxLength={300} placeholder={asSarneg ? "Numbers to code, e.g. 17S 4823" : "Message"} onChange={(e) => setText(e.target.value)} />
        </label>
        <button type="submit" className="primary" disabled={busy || !out || tooLong || missing}>{busy ? "Sending…" : "Send"}</button>
      </div>
      <div className="row small" style={{ marginTop: 6 }}>
        <label className="row" style={{ gap: 6 }}>
          <input type="checkbox" checked={asSarneg} disabled={!word} onChange={(e) => setAsSarneg(e.target.checked)} />
          Send numbers as SARNEG
        </label>
        {!word && <span className="faint">Set a code word in the SARNEG card to use this.</span>}
        <span className={tooLong ? "err" : "faint"} style={{ marginLeft: "auto" }}>{bytes}/{MAX_BYTES}</span>
      </div>
      {asSarneg && word && text.trim() && <div className="small faint mono" style={{ marginTop: 4 }}>Goes out as: {out}</div>}
      {note && <div className={`small ${note.ok ? "" : "err"}`} style={{ marginTop: 4 }}>{note.text}</div>}
      <div className="small faint" style={{ marginTop: 4 }}>Everyone with this channel's key can read it. SARNEG hides numbers from casual readers but is not encryption.</div>
    </form>
  );
}

/** Under a "[SARNEG]" message: click to show its numbers. */
function SarnegLine({ text, at, keys }: { text: string; at: number; keys: SarnegKeys | null }) {
  const [open, setOpen] = useState(false);
  const decoded = keys ? decodeMessage(text, wordFor(keys, at)) : null;
  const label = !open ? "SARNEG · click to decode" : decoded == null ? "SARNEG · set a code word to decode" : `Decoded: ${decoded}`;
  return (
    <button
      onClick={() => setOpen((o) => !o)}
      aria-label={open ? label : "Decode SARNEG numbers"}
      className={open && decoded != null ? "mono small" : "small"}
      style={{ border: 0, background: "transparent", padding: "2px 0", color: "var(--accent)", textAlign: "left" }}
    >
      {label}
    </button>
  );
}

/** The SARNEG code word for decoding, kept in this browser only. */
function SarnegCard({ keys, onChange }: { keys: SarnegKeys | null; onChange: (k: SarnegKeys | null) => void }) {
  const [text, setText] = useState("");
  const [err, setErr] = useState<string | null>(null);
  const [shown, setShown] = useState(false);
  const today = keys ? wordFor(keys, new Date()) : null;
  return (
    <div className="card">
      <h2>SARNEG code word</h2>
      <div className="small muted" style={{ marginBottom: 6 }}>
        Decodes numbers sent as SARNEG letters by NOTORYX apps. Kept in this browser only, never sent to the
        station. SARNEG is not encryption.
      </div>
      {keys ? (
        <>
          <div className="row small">
            <span>Today: <span className="mono">{shown ? today : "••••••••••"}</span></span>
            <button onClick={() => setShown((v) => !v)}>{shown ? "Hide" : "Show"}</button>
            <button onClick={() => (onChange(null), setShown(false))}>Forget</button>
          </div>
          {Object.keys(keys.daily).length > 0 && (
            <div className="small faint">{Object.keys(keys.daily).length} dated words</div>
          )}
        </>
      ) : (
        <form
          onSubmit={(e) => {
            e.preventDefault();
            try {
              onChange(parseKeys(text));
              setText("");
              setErr(null);
            } catch (x) {
              setErr((x as Error).message);
            }
          }}
        >
          <label className="small" htmlFor="sarneg-word">Word or shared text (SARNEG1:…)</label>
          <input
            id="sarneg-word"
            className="mono"
            autoComplete="off"
            spellCheck={false}
            value={text}
            onChange={(e) => setText(e.target.value)}
            placeholder="BLACKHORSE"
            style={{ width: "100%" }}
          />
          {err && <div className="small" role="alert" style={{ color: "var(--bad, #e5484d)" }}>{err}</div>}
          <button type="submit" style={{ marginTop: 6 }}>Use this word</button>
        </form>
      )}
    </div>
  );
}
