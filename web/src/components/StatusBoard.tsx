import { useEffect, useState } from "react";
import { ago, api, clock, useApi, useLive } from "../api";
import { alarmWord, Board, BoardEntry, coords, intervalLabel, SosAlarm, span, statusPill } from "../emergency";

function Row({ e, onShow }: { e: BoardEntry; onShow?: (lat: number, lon: number) => void }) {
  const where = coords(e.lat, e.lon);
  return (
    <tr className={e.urgent ? "board-urgent" : e.overdue ? "board-late" : undefined}>
      <th scope="row">{e.name}</th>
      <td>
        {e.status ? <span className={`pill ${statusPill(e.status)}`}>{e.label}</span> : <span className="faint">No check-in yet</span>}
        {e.overdue && <span className="pill warn" style={{ marginLeft: 6 }}>Overdue by {span(e.overdue_s || 0)}</span>}
        {e.note && <div className="faint">{e.note}</div>}
      </td>
      <td title={e.at ? new Date(e.at * 1000).toLocaleString() : undefined}>{e.at ? ago(e.at) : ""}</td>
      <td>{e.battery != null ? `${e.battery}%` : ""}</td>
      <td>
        {where && onShow ? (
          <button type="button" className="small" title={e.position_stale ? `${where} (their radio's last advertised position, may be old)` : where}
            onClick={() => onShow(e.lat as number, e.lon as number)}>
            Show
          </button>
        ) : null}
      </td>
    </tr>
  );
}

/** Each team member's latest check-in, who is overdue, and the SOS alarms of the last days. */
export default function StatusBoard({ canAct, demo, onShow }: { canAct: boolean; demo: boolean; onShow?: (lat: number, lon: number) => void }) {
  const { data: board, reload } = useApi<Board>("/api/field/status", 30000);
  const { data: alarms, reload: reloadAlarms } = useApi<SosAlarm[]>("/api/sos?hours=72", 60000);
  const [msg, setMsg] = useState("");
  const [, setTick] = useState(0);
  useLive((e) => {
    if (e.type === "checkin" || e.type === "sos") reload();
    if (e.type === "sos") reloadAlarms();
  });
  useEffect(() => {
    const t = setInterval(() => setTick((x) => x + 1), 30000);
    return () => clearInterval(t);
  }, []);

  function setInterval_(teamId: number, minutes: number) {
    api(`/api/field/teams/${teamId}/checkin`, { method: "PUT", body: { minutes } })
      .then(() => setMsg(minutes ? `Overdue warning set: ${intervalLabel(minutes).toLowerCase()}.` : "Overdue warning turned off."))
      .catch((e) => setMsg(String(e.message || e)))
      .finally(reload);
  }

  const head = (
    <thead>
      <tr><th>Who</th><th>Status</th><th>When</th><th>Battery</th><th><span className="sr-only">Position</span></th></tr>
    </thead>
  );

  return (
    <div className="card" id="status-board">
      <h2>Team status</h2>
      <div className="small muted" style={{ marginBottom: 8 }}>
        The latest check-in from each team member, from the NOTORYX phone apps' check-ins and SOS, on any channel this station reads.
        Set a check-in interval to be warned when someone is overdue.
      </div>
      {board && board.teams.length === 0 && <div className="small faint">No teams yet. Create one under Teams, then add its members.</div>}
      {(board?.teams || []).map((t) => (
        <div key={t.id} className="board-team">
          <div className="row small" style={{ marginBottom: 4 }}>
            <strong style={{ flex: 1 }}>
              {t.name}
              {t.urgent > 0 && <span className="pill bad" style={{ marginLeft: 6 }}>{t.urgent} need help</span>}
              {t.overdue > 0 && <span className="pill warn" style={{ marginLeft: 6 }}>{t.overdue} overdue</span>}
            </strong>
            <label className="row small">
              Check in
              <select aria-label={`Check-in interval for ${t.name}`} value={t.checkin_minutes} disabled={!canAct}
                onChange={(e) => setInterval_(t.id, Number(e.target.value))}>
                {(board?.choices || []).map((m) => <option key={m} value={m}>{intervalLabel(m)}</option>)}
              </select>
            </label>
          </div>
          {t.members.length === 0 ? (
            <div className="small faint">No members yet.</div>
          ) : (
            <div className="tablewrap">
              <table className="small board">
                {head}
                <tbody>{t.members.map((m) => <Row key={m.public_key || m.name} e={m} onShow={onShow} />)}</tbody>
              </table>
            </div>
          )}
        </div>
      ))}
      {board && board.others.length > 0 && (
        <div className="board-team">
          <div className="small" style={{ marginBottom: 4 }}><strong>Others heard in the last day</strong></div>
          <div className="tablewrap">
            <table className="small board">
              {head}
              <tbody>{board.others.map((m) => <Row key={m.name} e={m} onShow={onShow} />)}</tbody>
            </table>
          </div>
        </div>
      )}
      <div className="board-team">
        <div className="small" style={{ marginBottom: 4 }}><strong>SOS alarms, last 3 days</strong></div>
        {(alarms || []).length === 0 && <div className="small faint">None.</div>}
        {(alarms || []).map((a) => (
          <div key={a.id} className="chanrow small">
            <span className={`pill ${a.open ? "bad" : "plain"}`}>{alarmWord(a)}</span> <strong>{a.sender}</strong> · {clock(a.first_at, false)}
            {a.count > 1 ? ` · heard ${a.count} times` : ""}
            {a.all_clear_at ? " · all clear sent" : ""}
            <div className="faint">
              {a.open ? "Not acknowledged yet" : `Acknowledged by ${a.acked_by} at ${clock(a.acked_at as number, false)}`}
              {a.ack_note ? `: ${a.ack_note}` : ""}
            </div>
          </div>
        ))}
      </div>
      {demo && canAct && (
        <div className="row small" style={{ marginTop: 10 }}>
          <button type="button" onClick={() => api("/api/sos/demo", { method: "POST" }).then(() => setMsg("A made-up SOS is on its way.")).catch((e) => setMsg(e.message))}>
            Send a demo SOS
          </button>
          <button type="button" onClick={() => api("/api/sos/demo?all_clear=true", { method: "POST" }).then(() => setMsg("A made-up all clear is on its way.")).catch((e) => setMsg(e.message))}>
            Send a demo all clear
          </button>
          <span className="faint">Demo mode only. Nothing is transmitted.</span>
        </div>
      )}
      {msg && <div className="small" role="status" style={{ marginTop: 6 }}>{msg}</div>}
    </div>
  );
}
