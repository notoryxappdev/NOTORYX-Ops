/** Shared pieces for the SOS alarm, the status board and the go dark switch. */

export type SosAlarm = {
  id: number;
  kind: "sos" | "help";
  sender: string;
  sender_key: string | null;
  channel: string | null;
  network: string;
  first_at: number;
  last_at: number;
  count: number;
  lat: number | null;
  lon: number | null;
  position_at: number | null;
  position_stale: number;
  battery: number | null;
  text: string;
  all_clear_at: number | null;
  acked_at: number | null;
  acked_by: string | null;
  ack_note: string;
  open: boolean;
};

export type BoardEntry = {
  name: string;
  public_key: string | null;
  status: string | null;
  label: string | null;
  note: string;
  at: number | null;
  lat: number | null;
  lon: number | null;
  position_stale: boolean;
  battery: number | null;
  channel: string | null;
  urgent: boolean;
  overdue?: boolean;
  overdue_s?: number | null;
  last_heard?: number | null;
};

export type BoardTeam = {
  id: number;
  name: string;
  checkin_minutes: number;
  watch_since: number | null;
  members: BoardEntry[];
  urgent: number;
  overdue: number;
};

export type Board = { now: number; teams: BoardTeam[]; others: BoardEntry[]; choices: number[] };

export type DarkState = { dark: boolean; since: number | null; by: string | null };

/** Pill colour for a check-in status. */
export function statusPill(status: string | null): string {
  if (status === "sos" || status === "help") return "bad";
  if (status === "delayed") return "warn";
  if (status === "returning" || status === "moving") return "blue";
  if (status === "ok" || status === "camp" || status === "arrived" || status === "clear") return "ok";
  return "plain";
}

/** "45 min", "2 h", "1 h 30 min": a length of time in whole minutes, said plainly. */
export function span(seconds: number): string {
  const m = Math.max(1, Math.round(seconds / 60));
  if (m < 60) return `${m} min`;
  const h = Math.floor(m / 60);
  const rest = m % 60;
  return rest ? `${h} h ${rest} min` : `${h} h`;
}

/** What the interval picker shows for a number of minutes. */
export function intervalLabel(minutes: number): string {
  if (!minutes) return "Off";
  return `Every ${span(minutes * 60)}`;
}

/** Latitude and longitude the way the phone apps send them. */
export function coords(lat: number | null, lon: number | null): string | null {
  return lat == null || lon == null ? null : `${lat.toFixed(5)}, ${lon.toFixed(5)}`;
}

/** The headline word for an alarm. */
export function alarmWord(a: Pick<SosAlarm, "kind">): string {
  return a.kind === "help" ? "NEED HELP" : "SOS";
}
