import { useState } from "react";
import { ago, api, useApi, useLive } from "../api";
import { useMe } from "../auth";
import { DarkState } from "../emergency";

/** The go dark switch, on the Station page. Admins only; everyone else sees the state. */
export default function GoDarkCard() {
  const me = useMe();
  const { data, reload } = useApi<DarkState>("/api/dark", 20000);
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  useLive((e) => {
    if (e.type === "dark") reload();
  });
  if (!data) return null;
  const dark = data.dark;

  function set(next: boolean) {
    const ask = next
      ? "Go dark? The station stops transmitting and cuts every connection out, until someone chooses Go live. It keeps receiving."
      : "Go live? The station may transmit again, and everything you turned on under Settings connects out again.";
    if (!window.confirm(ask)) return;
    setBusy(true);
    setErr("");
    api("/api/dark", { method: "POST", body: { dark: next } })
      .catch((e) => setErr(String(e.message || e)))
      .finally(() => {
        setBusy(false);
        reload();
      });
  }

  return (
    <div className="card" id="go-dark">
      <h2>
        Go dark <span className={`pill ${dark ? "bad" : "ok"}`}>{dark ? "Dark" : "Live"}</span>
      </h2>
      <div className="small muted" style={{ marginBottom: 8 }}>
        One switch for when the station must stay quiet. It stays set through a restart or a power cut.
      </div>
      <ul className="small dark-list">
        <li><strong>Stops transmitting:</strong> messages, field reports, fleet checks, clock sync, bulk settings, traces, route finding and radio sharing.</li>
        <li><strong>Cuts every connection out:</strong> alerts to Discord, ntfy or a webhook, MQTT, Home Assistant, PostgreSQL, meshmayhem.org sharing, linked stations, the public map, map and elevation downloads, weather radar, and update checks.</li>
        <li><strong>Keeps working:</strong> receiving, storing packets, and this dashboard on your network. An SOS still raises the alarm on screen. It is sent to your alert channels only after Go live, if nobody has acknowledged it by then.</li>
        <li><strong>Can't stop:</strong> what a radio's own firmware sends by itself, such as the acknowledgement of a direct message, or a Meshtastic radio passing on packets. For full radio silence, power the radio off.</li>
      </ul>
      {dark && (
        <div className="small" style={{ marginBottom: 8 }}>
          Dark{data.since ? ` since ${ago(data.since)}` : ""}{data.by ? `, set by ${data.by}` : ""}.
        </div>
      )}
      {me?.is_admin ? (
        <button type="button" className={dark ? "primary" : "danger"} disabled={busy} onClick={() => set(!dark)}>
          {dark ? "Go live" : "Go dark"}
        </button>
      ) : (
        <div className="small faint">Only an admin can change this.</div>
      )}
      {err && <div className="err" role="alert" style={{ marginTop: 6 }}>{err}</div>}
    </div>
  );
}
