import { useEffect, useRef, useState } from "react";
import { ago, api, clock, copyText, useApi, useLive } from "../api";
import { useMe } from "../auth";
import { alarmWord, coords, DarkState, SosAlarm as Alarm } from "../emergency";

const QUIET = "notoryx-ops-sos-quiet";

/** Three short tones, repeated while an alarm is open. Browsers only allow sound after someone has clicked the page. */
function useAlarmTone(on: boolean) {
  useEffect(() => {
    if (!on) return;
    const Ctx: typeof AudioContext | undefined = (window as any).AudioContext || (window as any).webkitAudioContext;
    if (!Ctx) return;
    let ctx: AudioContext | null = null;
    const beep = () => {
      try {
        ctx = ctx || new Ctx();
        if (ctx.state === "suspended") void ctx.resume().catch(() => {});
        for (let i = 0; i < 3; i++) {
          const osc = ctx.createOscillator();
          const gain = ctx.createGain();
          osc.frequency.value = 880;
          gain.gain.value = 0.12;
          osc.connect(gain).connect(ctx.destination);
          osc.start(ctx.currentTime + i * 0.3);
          osc.stop(ctx.currentTime + i * 0.3 + 0.18);
        }
      } catch {
        /* no sound on this screen: the alarm is still on it */
      }
    };
    beep();
    const t = setInterval(beep, 6000);
    return () => {
      clearInterval(t);
      void ctx?.close().catch(() => {});
    };
  }, [on]);
}

/**
 * The SOS alarm. While any alarm is unacknowledged it covers the whole page, on every page, until an
 * operator acknowledges it. Someone who can't acknowledge (a viewer) may shrink it to a bar so they
 * can keep reading the map; it never goes away on its own.
 */
export default function SosAlarm() {
  const me = useMe();
  const canAck = !!me?.can_change;
  const { data, reload } = useApi<Alarm[]>("/api/sos?open=true", 15000);
  const { data: dark, reload: reloadDark } = useApi<DarkState>("/api/dark", 60000);
  useLive((e) => {
    if (e.type === "sos") reload();
    if (e.type === "dark") reloadDark();
  });
  const alarms = data || [];
  const [small, setSmall] = useState(false);
  const [quiet, setQuiet] = useState(() => {
    try {
      return sessionStorage.getItem(QUIET) === "1";
    } catch {
      return false;
    }
  });
  const [notes, setNotes] = useState<Record<number, string>>({});
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  const [, setTick] = useState(0);
  const first = useRef<HTMLButtonElement | null>(null);
  const newest = alarms.reduce((m, a) => Math.max(m, a.last_at), 0);
  const count = alarms.length;

  // A new alarm, or a repeat of one, brings the full screen back.
  useEffect(() => {
    if (count) setSmall(false);
  }, [count, newest]);
  useEffect(() => {
    if (count && !small) first.current?.focus();
  }, [count, small]);
  useEffect(() => {
    if (!count) return;
    const t = setInterval(() => setTick((x) => x + 1), 15000);
    return () => clearInterval(t);
  }, [count]);
  useAlarmTone(count > 0 && !quiet);

  if (!count) return null;

  function silence(v: boolean) {
    setQuiet(v);
    try {
      sessionStorage.setItem(QUIET, v ? "1" : "0");
    } catch {
      /* private window */
    }
  }

  async function acknowledge(a: Alarm) {
    setBusy(true);
    setErr("");
    try {
      await api(`/api/sos/${a.id}/ack`, { method: "POST", body: { note: notes[a.id] || "" } });
    } catch (e: any) {
      setErr(String(e.message || e));
    } finally {
      setBusy(false);
      reload();
    }
  }

  if (small) {
    return (
      <div className="sos-bar" role="alert">
        <strong>{count === 1 ? `${alarmWord(alarms[0])} from ${alarms[0].sender}` : `${count} SOS alarms`}</strong>
        <span>Not acknowledged yet</span>
        <button type="button" onClick={() => setSmall(false)}>Show</button>
      </div>
    );
  }

  return (
    <div className="sos-screen" role="alertdialog" aria-modal="true" aria-labelledby="sos-title">
      <div className="sos-box">
        <h1 id="sos-title" className="sos-title">
          {count === 1 ? alarmWord(alarms[0]) : `${count} SOS ALARMS`}
        </h1>
        {alarms.map((a, i) => {
          const where = coords(a.lat, a.lon);
          return (
            <section key={a.id} className="sos-alarm" aria-label={`${alarmWord(a)} from ${a.sender}`}>
              <div className="sos-who">
                {count > 1 && <span className="pill bad">{alarmWord(a)}</span>} {a.sender}
              </div>
              {a.all_clear_at && (
                <div className="sos-clear" role="status">
                  {a.sender} sent an all clear {ago(a.all_clear_at)}. Acknowledge to close this alarm.
                </div>
              )}
              <dl className="sos-facts">
                <dt>Time</dt>
                <dd>
                  First heard {clock(a.first_at, false)} ({ago(a.first_at)})
                  {a.count > 1 && <>. Heard {a.count} times, last {ago(a.last_at)}</>}
                </dd>
                <dt>Position</dt>
                <dd>
                  {where ? (
                    <>
                      <span className="mono sos-pos">{where}</span>{" "}
                      <button type="button" className="small" onClick={() => copyText(where).catch((e) => setErr(e.message))}>Copy</button>
                      {a.position_stale ? <div className="sos-faint">This is the position their radio last advertised. It may be old.</div> : null}
                    </>
                  ) : (
                    "No position sent"
                  )}
                </dd>
                {a.battery != null && (
                  <>
                    <dt>Battery</dt>
                    <dd>{a.battery}%</dd>
                  </>
                )}
                <dt>Heard on</dt>
                <dd>{a.channel === "direct" ? "A direct message to the station radio" : a.channel || "Unknown"}{a.network === "meshtastic" ? " (Meshtastic)" : ""}</dd>
              </dl>
              {canAck ? (
                <div className="sos-ack">
                  <input
                    aria-label={`Note for the alarm from ${a.sender} (optional)`}
                    placeholder="Note (optional): who is going, what was agreed"
                    maxLength={200}
                    value={notes[a.id] || ""}
                    onChange={(e) => setNotes({ ...notes, [a.id]: e.target.value })}
                  />
                  <button type="button" className="sos-btn" ref={i === 0 ? first : undefined} disabled={busy} onClick={() => acknowledge(a)}>
                    Acknowledge
                  </button>
                </div>
              ) : null}
            </section>
          );
        })}
        {err && <div className="sos-err" role="alert">{err}</div>}
        <div className="sos-foot">
          <span>
            {canAck
              ? `Acknowledging records ${me?.user?.username || "this station"} and the time. It does not send anything to the sender.`
              : "Only an operator or an admin can acknowledge an alarm."}
            {" "}A sender's name is what their radio says it is, so confirm who it is by voice or message.
            {dark?.dark ? " The station is dark, so this alarm was not sent to Discord, ntfy or a webhook." : ""}
          </span>
          <span className="sos-foot-btns">
            <button type="button" onClick={() => silence(!quiet)}>{quiet ? "Sound on" : "Silence the sound"}</button>
            {!canAck && <button type="button" onClick={() => setSmall(true)}>Shrink to a bar</button>}
          </span>
        </div>
      </div>
    </div>
  );
}
