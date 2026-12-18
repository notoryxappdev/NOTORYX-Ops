import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { Node, Packet, TYPE_LABEL, TYPE_PILL, clock, copyText, useApi, useLive } from "../api";
import { Hop, HopFinder, TraceLine, hopText, nodeLabel, pathMeaning, routeLabel, senderHop } from "../trace";

type Detail = {
  decoded: any;
  message: { channel: string; sender: string | null; text: string } | null;
  receptions: Packet[];
  channel_name?: string | null;
  channel_verified?: boolean;
};

function CopyButton({ text, what }: { text: string; what: string }) {
  const [done, setDone] = useState<string | null>(null);
  useEffect(() => {
    if (!done) return;
    const t = setTimeout(() => setDone(null), 2000);
    return () => clearTimeout(t);
  }, [done]);
  return (
    <>
      <button type="button" className="small-btn" aria-label={`Copy ${what}`}
        onClick={() => copyText(text).then(() => setDone("Copied")).catch((e) => setDone(e.message || "Couldn't copy"))}>
        Copy
      </button>
      <span className="small faint" role="status">{done}</span>
    </>
  );
}

function HopLine({ n, hop }: { n: string; hop: Hop }) {
  return (
    <li className={`hop ${hop.state}`}>
      <span className="hopn" aria-hidden="true">{n}</span>
      <span className="mono seltext">{hop.hash.toUpperCase()}</span>
      {hop.state === "known" && <span className="seltext">{nodeLabel(hop.node!)}{hop.node!.node_type ? <span className="faint"> · {hop.node!.node_type}</span> : null}</span>}
      {hop.state === "hidden" && <span className="faint">ignored node</span>}
      {hop.state === "unknown" && <span className="faint">not a known node</span>}
      {hop.state === "shared" && (
        <span>
          <span className="pill warn">shared by {hop.candidates.length}</span>{" "}
          <span className="faint small seltext">{hop.candidates.slice(0, 4).map(nodeLabel).join(", ")}{hop.candidates.length > 4 ? ` and ${hop.candidates.length - 4} more` : ""}</span>
        </span>
      )}
    </li>
  );
}

/**
 * Everything the station stores about one packet, for the Live map. One copy heard is "picked" at a time:
 * its path is the one listed here and drawn on the map (onPick tells the map which).
 */
export default function PacketDetail({
  hash,
  copyId,
  find,
  byKey,
  line,
  onPick,
  onFit,
  onClose,
}: {
  hash: string;
  /** The copy the user clicked, when the row stood for one. */
  copyId?: number | null;
  find: HopFinder;
  byKey: Map<string, Node>;
  /** The picked copy's path as the map drew it, to say how much of it could be placed. */
  line?: TraceLine | null;
  onPick: (copy: Packet | null) => void;
  onFit?: () => void;
  onClose: () => void;
}) {
  const { data, error, reload } = useApi<Detail>(`/api/packets/${hash}`);
  const [picked, setPicked] = useState<number | null>(copyId ?? null);
  useEffect(() => setPicked(copyId ?? null), [copyId, hash]);
  // Another copy of this packet just arrived: add it to the list.
  useLive((ev) => {
    if (ev.type === "packet" && ev.hash === hash) reload();
  });
  useEffect(() => {
    const esc = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", esc);
    return () => window.removeEventListener("keydown", esc);
  }, [onClose]);

  const fresh = data && data.receptions[0]?.hash === hash ? data : null;
  const copies = fresh?.receptions || [];
  const copy = copies.find((r) => r.id === picked) || copies[0] || null;
  useEffect(() => {
    onPick(copy);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [copy?.id]);

  const d = fresh?.decoded;
  const hops = copy ? copy.path.map((h) => find(h)!).filter(Boolean) : [];
  const meaning = copy ? pathMeaning(copy.route, copy.ptype) : null;
  const sender = copy ? senderHop(copy, find, byKey) : null;
  const pathText = copy ? copy.path.join(" > ") : "";
  const observers = new Set(copies.map((r) => r.observer)).size;
  const first = copies[0]?.received_at;
  const last = copies[copies.length - 1]?.received_at;
  const facts: [string, React.ReactNode][] = !copy || !d ? [] : ([
    ["Type", TYPE_LABEL[copy.ptype] || copy.ptype],
    ["Route", routeLabel(copy.route)],
    ["Hops", `${copy.hops}${copy.hops === 0 ? " (heard straight from the sender)" : ""}`],
    ["Hash size", `${copy.hash_size} byte${copy.hash_size > 1 ? "s" : ""} per hop`],
    ["Channel", d.channel_hash ? `${String(d.channel_hash).toUpperCase()}${fresh!.channel_name ? ` · ${fresh!.channel_name}${fresh!.channel_verified ? "" : " (matched by hash only)"}` : " · no key for this channel"}` : null],
    ["From > to", d.src_hash ? `${String(d.src_hash).toUpperCase()} > ${String(d.dest_hash ?? "?").toUpperCase()}` : null],
    ["Sender", d.advert ? `${d.advert.name ?? "?"} (${d.advert.node_type})` : fresh!.message?.sender ? `${fresh!.message.sender} (name inside the message)` : sender ? hopText(sender) : null],
    ["Sender key", d.advert?.public_key ?? null],
  ] as [string, React.ReactNode][]).filter(([, v]) => v != null && v !== "");

  return (
    <aside className="overlay pkdetail" aria-label="Packet detail">
      <div className="row" style={{ marginBottom: 6 }}>
        <strong>Packet</strong>
        {copy && <span className={`pill ${TYPE_PILL[copy.ptype] || "plain"}`}>{TYPE_LABEL[copy.ptype] || copy.ptype}</span>}
        <span style={{ flex: 1 }} />
        <button type="button" className="small-btn" onClick={onClose} aria-label="Close packet detail and show all routes">Close</button>
      </div>
      {error && !fresh && <div className="err">{error === "Packet not found." ? "This packet is no longer stored." : error}</div>}
      {!fresh && !error && <div className="empty small">Loading…</div>}
      {fresh && copy && (
        <div className="stack">
          <div className="seltext">{fresh.message ? <><strong>{fresh.message.channel}</strong> · {fresh.message.sender || "?"}: {fresh.message.text}</> : copy.summary}</div>
          <div className="kv">
            <span className="k">Hash</span>
            <span className="mono seltext" data-testid="pk-hash">{hash}</span>
            <CopyButton text={hash} what="packet hash" />
          </div>
          <table className="facts">
            <tbody>
              {facts.map(([k, v]) => (
                <tr key={k}><th scope="row">{k}</th><td className="seltext" style={{ wordBreak: "break-word" }}>{v}</td></tr>
              ))}
            </tbody>
          </table>

          <div>
            <div className="row">
              <strong className="small">{meaning!.title}</strong>
              {copies.length > 1 && <span className="faint small">copy heard {clock(copy.received_at)}</span>}
              <span style={{ flex: 1 }} />
              {copy.path.length > 0 && <CopyButton text={pathText} what="path" />}
            </div>
            {copy.path.length > 0 && <div className="mono seltext small" data-testid="pk-path" style={{ wordBreak: "break-all" }}>{pathText}</div>}
            <ol className="hops" aria-label={meaning!.title}>
              {meaning!.taken && sender && <HopLine n="S" hop={sender} />}
              {hops.map((h, i) => <HopLine key={i} n={String(i + 1)} hop={h} />)}
              {hops.length === 0 && <li className="faint small">{meaning!.taken ? "No repeater in between: this copy came straight from the sender." : "No hops listed."}</li>}
            </ol>
            <div className="faint small">{meaning!.note}</div>
            {line && (
              <div className="row small" style={{ marginTop: 4 }}>
                <span className="muted" role="status">
                  {line.stops.length < 2
                    ? "Not enough of this path has a known place to draw it."
                    : `On the map: ${line.placed} of ${line.total} hop${line.total === 1 ? "" : "s"}${line.legs.some((l) => l.gap) ? ". Dotted legs skip hops with no single known place" : ""}.`}
                </span>
                {line.stops.length >= 2 && onFit && <button type="button" className="small-btn" onClick={onFit}>Show whole path</button>}
              </div>
            )}
          </div>

          <div>
            <strong className="small">
              Heard {copies.length} time{copies.length === 1 ? "" : "s"}
              {copies.length > 1 && first != null && last != null ? ` over ${Math.max(0, last - first).toFixed(1)} s` : ""}
              {observers > 1 ? ` by ${observers} observers` : ""}
            </strong>
            <table className="copies">
              <thead>
                <tr><th>Time</th><th>Observer</th><th>Hops</th><th>SNR</th><th>RSSI</th></tr>
              </thead>
              <tbody>
                {copies.map((r) => (
                  <tr key={r.id} className={`click ${r.id === copy.id ? "sel" : ""}`} tabIndex={0} aria-selected={r.id === copy.id}
                    aria-label={`Copy heard ${clock(r.received_at)} by ${r.observer}, ${r.hops} hops. Show its path.`}
                    onClick={() => setPicked(r.id)}
                    onKeyDown={(e) => (e.key === "Enter" || e.key === " ") && (e.preventDefault(), setPicked(r.id))}>
                    <td className="mono">{clock(r.received_at)}</td>
                    <td className="ell" style={{ maxWidth: 90 }} title={r.observer}>{r.observer}</td>
                    <td title={r.path.join(" > ") || "direct"}>{r.hops}</td>
                    <td>{r.snr ?? "—"}</td>
                    <td>{r.rssi ?? "—"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
            {copies.length > 1 && <div className="faint small">Each copy took its own path. Pick a row to list and draw that one.</div>}
          </div>
          <div className="row small">
            <Link to={`/packets?hash=${hash}`}>Open in Packets</Link>
            <span className="faint">raw bytes and full decode</span>
          </div>
        </div>
      )}
    </aside>
  );
}
