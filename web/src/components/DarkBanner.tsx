import { useState } from "react";
import { api, clock, useApi, useLive } from "../api";
import { useMe } from "../auth";
import { DarkState } from "../emergency";

/** Shown on every page for as long as the station is dark. It can't be dismissed, only ended with Go live. */
export default function DarkBanner() {
  const me = useMe();
  const { data, reload } = useApi<DarkState>("/api/dark", 20000);
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  useLive((e) => {
    if (e.type === "dark") reload();
  });
  if (!data?.dark) return null;

  function goLive() {
    if (!window.confirm("Go live? The station may transmit again, and everything you turned on under Settings connects out again.")) return;
    setBusy(true);
    setErr("");
    api("/api/dark", { method: "POST", body: { dark: false } })
      .catch((e) => setErr(String(e.message || e)))
      .finally(() => {
        setBusy(false);
        reload();
      });
  }

  return (
    <div className="dark-banner" role="status" aria-live="polite">
      <span className="dark-mark" aria-hidden="true" />
      <div className="dark-text">
        <strong>Station is dark</strong>
        <span>
          Not transmitting, and nothing leaves the station. Still receiving.
          {data.since ? ` Since ${clock(data.since, false)}` : ""}
          {data.by ? ` by ${data.by}.` : data.since ? "." : ""}
        </span>
        {err && <span className="err" role="alert">{err}</span>}
      </div>
      {me?.is_admin ? (
        <button type="button" className="dark-live" disabled={busy} onClick={goLive}>Go live</button>
      ) : (
        <span className="dark-hint">An admin can go live</span>
      )}
    </div>
  );
}
