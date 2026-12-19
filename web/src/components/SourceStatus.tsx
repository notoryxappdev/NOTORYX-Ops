import { ago } from "../api";
import { Sources, kindLabel, sourceDetail, sourcePill } from "../sourceStatus";

/** Every packet source with its status: unreachable, or connected and just quiet, and when it was last healthy. */
export function SourceList({ data, compact = false, open = false }: { data: Sources; compact?: boolean; open?: boolean }) {
  const shown = data.sources.filter((s) => s.status !== "off" || s.kind === "radio");
  const s = data.summary;
  const headCls = s.state === "all_down" ? "bad" : s.state === "some_down" ? "warn" : s.state === "quiet" ? "info" : s.state === "ok" ? "ok" : "plain";
  const head = { none: "No sources", all_down: "All sources down", some_down: `${s.down} down`, connecting: "Connecting", dark: "Feeds cut", quiet: "All quiet", ok: "All connected" }[s.state];
  const rows = (
    <div className="stack" style={{ gap: 4, marginTop: 4 }}>
      {shown.map((src) => {
        const p = sourcePill(src.status);
        return (
          <div key={src.id} style={{ maxWidth: compact ? 230 : undefined }}>
            <div className="row" style={{ gap: 6 }}>
              <span className={`pill ${p.cls}`}>{p.label}</span>
              <strong className="ell">{src.name}</strong>
              {!compact && <span className="faint small">{kindLabel(src.kind)}</span>}
            </div>
            <div className="small faint">{sourceDetail(src, ago)}</div>
          </div>
        );
      })}
    </div>
  );
  if (!compact) return rows;
  return (
    <details open={open} style={{ marginTop: 4 }}>
      <summary className="small" style={{ cursor: "pointer" }}>
        Sources <span className={`pill ${headCls}`}>{head}</span>
      </summary>
      {s.state !== "ok" && <div className="small" style={{ maxWidth: 230, marginTop: 4 }}>{s.text}</div>}
      {rows}
    </details>
  );
}
