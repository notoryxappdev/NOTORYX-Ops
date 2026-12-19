/** Words and colours for "source down" versus "nothing heard", from /api/sources. */

export type Source = {
  id: string;
  kind: "radio" | "mqtt" | "corescope";
  name: string;
  state: string;
  status: "live" | "quiet" | "connecting" | "down" | "dark" | "off";
  error: string | null;
  up_since: number | null;
  down_since: number | null;
  last_packet: number | null;
  last_healthy: number | null;
};

export type SourceSummary = {
  state: "none" | "all_down" | "some_down" | "connecting" | "dark" | "quiet" | "ok";
  text: string;
  down: number;
  reachable: number;
  last_packet: number | null;
};

export type ObserverStatus = "live" | "quiet" | "silent" | "source_down" | "dark" | "unknown";

export type Sources = { now: number; sources: Source[]; summary: SourceSummary; quiet_after_s: number };

const KIND: Record<string, string> = { radio: "Station radio", mqtt: "MQTT broker", corescope: "CoreScope server" };

export function kindLabel(kind: string): string {
  return KIND[kind] || kind;
}

/** Pill class and short label for one source. "Quiet" is not an error: the source is fine, the mesh is not talking. */
export function sourcePill(status: Source["status"]): { cls: string; label: string } {
  switch (status) {
    case "live": return { cls: "ok", label: "Live" };
    case "quiet": return { cls: "info", label: "Connected, quiet" };
    case "connecting": return { cls: "warn", label: "Connecting" };
    case "down": return { cls: "bad", label: "Unreachable" };
    case "dark": return { cls: "plain", label: "Cut (dark)" };
    default: return { cls: "plain", label: "Off" };
  }
}

export function observerPill(status: ObserverStatus | null | undefined): { cls: string; label: string; hint: string } {
  switch (status) {
    case "live": return { cls: "ok", label: "Live", hint: "Packets from this observer are coming in." };
    case "quiet": return { cls: "info", label: "Quiet", hint: "Its feed is up and nothing points at a fault: it has just heard nothing lately." };
    case "silent": return { cls: "warn", label: "Not reporting", hint: "Its feed is up and other observers on it report, but this one has stopped (or said it went offline)." };
    case "source_down": return { cls: "bad", label: "Source down", hint: "The radio, broker or server its packets come through can't be reached, so nothing from it can arrive." };
    case "dark": return { cls: "plain", label: "Cut (dark)", hint: "The station is dark, so the feed this observer comes through is cut until Go live." };
    default: return { cls: "plain", label: "Not heard lately", hint: "Its feed is no longer set up, so only its last packet is known." };
  }
}

/** One line under a source: why it is in that state and when it was last healthy. */
export function sourceDetail(s: Source, ago: (t: number | null | undefined) => string): string {
  if (s.status === "off") return "Not set up.";
  if (s.status === "dark") return `Cut by Go dark.${s.last_healthy ? ` Last healthy ${ago(s.last_healthy)}.` : ""}`;
  if (s.status === "connecting") return "First connection since the station started.";
  if (s.status === "down") {
    const healthy = s.last_healthy ? `last healthy ${ago(s.last_healthy)}` : "not reached since the station started";
    return `Can't be reached: ${healthy}${s.error ? ` (${s.error})` : ""}.`;
  }
  if (s.status === "quiet") return `Connected, but nothing heard${s.last_packet ? ` since ${ago(s.last_packet)}` : " yet"}.`;
  return `Connected. Last packet ${ago(s.last_packet)}.`;
}

/** What to say where the live packet list is empty. */
export function emptyFeedText(summary: SourceSummary | null | undefined): string {
  if (!summary) return "Waiting for packets…";
  if (summary.state === "ok") return "Waiting for packets… every source is connected.";
  return summary.text;
}

/** Whether the map should call attention to its sources (something is down, cut or the mesh has gone quiet). */
export function needsAttention(summary: SourceSummary | null | undefined): boolean {
  return !!summary && summary.state !== "ok" && summary.state !== "connecting";
}
